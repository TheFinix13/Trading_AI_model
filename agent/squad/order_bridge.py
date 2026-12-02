"""The order bridge: the squad engine wrapped as a platform2026 ``Sleeve`` (03 section 3, link 2).

The squad engine stays the single decision authority: players observe, intend,
the tournament aggregates, the Sentinel gates, and the engine opens or closes
its own PAPER position. This bridge never re-decides anything. It watches what
the engine did on each closed H4 bar and translates it into platform signals:

* a paper position OPENED this bar -> ``Signal(action="enter")`` with the stop
  and target as PRICE DISTANCES and ``target_risk_R=1.0`` (the allocator turns
  1 R into USD from equity; the squad's own lot arithmetic is advisory and is
  carried in the tag, never used for sizing);
* a paper position CLOSED this bar while the real book still holds the squad's
  position on that symbol -> ``Signal(action="exit")``. The real position also
  carries a broker-side stop and target from the moment it is opened, so a
  dead runner can never leave an unprotected position; this exit signal only
  mirrors the engine's own decision path on bar close.

The paper fill needs the NEXT bar's open. Live, that bar is still forming when
the closed bar arrives, so the bridge synthesises a next bar whose prices are
the closed bar's close (the forming bar's open differs from the previous close
only by the inter-bar gap). The paper ledger is therefore a close-anchored
shadow reference; REAL fills, costs and exits come from the broker through the
platform port and are the only numbers the scoreboard scores.

Causality: the engine is strictly online (one closed bar in, state forward),
so the bridge inherits prefix parity from it; ``tests/squad_vm/test_bridge.py``
checks it the same way the harness checks a strategy.

Nothing in this file imports v1 order code or MetaTrader5, and nothing in it
can place an order: it returns ``Signal`` objects to the platform engine, and
only ``plat26.mt5_adapter.MT5Port`` behind the platform guards talks to MT5.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Sequence

from plat26.models import Bar as PlatBar
from plat26.sleeves import Signal, Sleeve, SleeveContext

from agent.squad.engine import SquadEngine
from agent.types import Bar as SquadBar, Timeframe

H4_SECONDS = 14400
SLEEVE_ID = "squad"


def to_squad_bar(bar: PlatBar, timeframe: Timeframe = Timeframe.H4) -> SquadBar:
    """A plat26 bar (epoch seconds, open time) as a squad bar (aware datetime)."""
    return SquadBar(
        time=datetime.fromtimestamp(int(bar.time), tz=timezone.utc),
        open=float(bar.open), high=float(bar.high), low=float(bar.low),
        close=float(bar.close), volume=float(bar.volume), timeframe=timeframe,
    )


def synth_next_bar(bar: PlatBar, timeframe: Timeframe = Timeframe.H4, tf_seconds: int = H4_SECONDS) -> SquadBar:
    """The forming bar as the paper fill bar: open (and every price) = the closed bar's close."""
    c = float(bar.close)
    return SquadBar(
        time=datetime.fromtimestamp(int(bar.time) + tf_seconds, tz=timezone.utc),
        open=c, high=c, low=c, close=c, volume=0.0, timeframe=timeframe,
    )


def _trade_levels(ot) -> tuple[float, float, float | None]:
    """(entry, stop, take_profit) of an open paper trade, from the production Trade it wraps. The production field is
    ``tp_price`` (agent/types.py Trade); the paper broker sets it to the first ladder rung. A zero or missing target is None."""
    t = ot.trade
    entry = float(t.entry_price)
    stop = float(t.stop_price)
    tp = getattr(t, "tp_price", None)
    return entry, stop, (float(tp) if tp else None)


def _side_of(ot) -> int:
    d = getattr(ot.trade.direction, "value", ot.trade.direction)
    return 1 if str(d) == "long" else -1


class SquadSleeve(Sleeve):
    """One sleeve, id ``squad``, H4, over the configured symbols. See the module docstring."""

    sleeve_id = SLEEVE_ID
    timeframe = "H4"

    def __init__(self, engine: SquadEngine, symbols: Sequence[str],
                 on_note: Callable[[str, dict], None] | None = None, newsguard=None):
        self.engine = engine
        self.symbols = tuple(symbols)
        self.on_note = on_note                      # optional: (code, detail) -> None, for the runner's journal
        # optional E034 size-down overlay (deploy/squad_vm/newsguard.py, card reviews/v2-newsguard-2026-12/CARD.md):
        # ``risk_R(symbol) -> (target_risk_R, note | None)``, asked once per ENTRY signal, never for exits or modifies.
        self.newsguard = newsguard
        if self.engine.multi_position:
            raise ValueError("the bridge supports the single-position arms only (phi41/arm3): "
                             "one position per sleeve and symbol is the platform engine's own rule")

    # ------------------------------------------------------------- warm-up
    def prepare(self, bars_by_symbol: dict[str, list[PlatBar]], *, burn_in_bars: int = 2) -> None:
        """Seed the squad engine's history and credit it toward the 200-bar warm-up gate."""
        converted = {s: [to_squad_bar(b) for b in bars] for s, bars in bars_by_symbol.items()}
        self.engine.prepare(converted)
        for sym, bars in converted.items():
            if bars:
                self.engine.seed_warmup(sym, len(bars), burn_in_bars=burn_in_bars)
        self.engine.save_state()

    # ------------------------------------------------------------- one closed bar
    def _open_keys(self, symbol: str) -> dict[int, object]:
        out = {}
        ot = self.engine.open_trades.get(symbol)
        if ot is not None:
            out[id(ot)] = ot
        return out

    def on_bar(self, symbol: str, bar: PlatBar, ctx: SleeveContext) -> list[Signal]:
        if symbol not in self.symbols:
            return []
        before = self._open_keys(symbol)
        tr = self.engine.on_bar(symbol, to_squad_bar(bar), next_bar=synth_next_bar(bar))
        signals: list[Signal] = []

        # the engine closed its paper position: mirror the decision onto the real book
        if tr.closed_trades and ctx.position is not None:
            mine = [t for t in tr.closed_trades if t.symbol == symbol]
            if mine:
                reason = mine[-1].exit_reason or "paper_close"
                signals.append(Signal(self.sleeve_id, symbol, "exit",
                                      reason_code=f"squad_{reason}"[:40],
                                      tag=f"{mine[-1].agent_id}"))
                if self.on_note:
                    self.on_note("bridge_exit", {"symbol": symbol, "reason": reason,
                                                 "agent_id": mine[-1].agent_id})

        # the engine opened a paper position: ask the platform for the same trade
        after = self._open_keys(symbol)
        for key, ot in after.items():
            if key in before:
                continue
            entry, stop, tp = _trade_levels(ot)
            stop_distance = abs(entry - stop)
            if not (stop_distance > 0):
                if self.on_note:
                    self.on_note("bridge_bad_stop", {"symbol": symbol, "entry": entry, "stop": stop})
                continue
            side = _side_of(ot)
            target_distance = None
            if tp is not None and (tp - entry) * side > 0:
                target_distance = abs(tp - entry)
            risk_R, guard_note = 1.0, None
            if self.newsguard is not None:
                risk_R, guard_note = self.newsguard.risk_R(symbol)
            signals.append(Signal(self.sleeve_id, symbol, "enter", side=side,
                                  stop_distance=stop_distance, target_distance=target_distance,
                                  target_risk_R=risk_R, tag=f"{ot.agent_id}",
                                  reason_code="squad_entry"))
            if guard_note and self.on_note:
                self.on_note("bridge_newsguard", dict(guard_note, target_risk_R=risk_R))
            if self.on_note:
                self.on_note("bridge_enter", {
                    "symbol": symbol, "side": side, "agent_id": ot.agent_id,
                    "stop_distance": stop_distance, "target_distance": target_distance,
                    "paper_entry": entry,
                    "advisory_lot": float(getattr(ot, "source_risk_dollars", 0.0)),
                })
        return signals
