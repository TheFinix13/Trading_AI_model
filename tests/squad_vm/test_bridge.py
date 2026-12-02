"""The order bridge: exact translation (unit, against a scripted engine stub) and prefix parity (against the REAL squad engine:
feeding N bars then stopping gives the same decisions as the first N bars of a longer run — the bridge adds no hidden state)."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from plat26.models import Bar as PlatBar

from agent.squad.order_bridge import SLEEVE_ID, SquadSleeve, synth_next_bar, to_squad_bar

T0 = 1_700_000_000
H4 = 14_400


def plat_bar(i: int, close: float, o: float | None = None) -> PlatBar:
    o = close if o is None else o
    hi, lo = max(o, close) + 0.0004, min(o, close) - 0.0004
    return PlatBar(i, T0 + i * H4, o, hi, lo, close, 100.0)


def ctx(position=None):
    return SimpleNamespace(position=position)


# ------------------------------------------------------------------ a scripted stand-in for the squad engine
class FakeTrade:
    """Production field names ONLY (entry_price, stop_price, tp_price): the Sol review caught a lookalike fake hiding a bridge
    that read a field the real Trade does not have."""

    def __init__(self, entry, stop, direction="long", tp=None):
        self.entry_price, self.stop_price, self.tp_price = entry, stop, tp
        self.direction = SimpleNamespace(value=direction)


class FakeOpen:
    def __init__(self, trade, agent_id="isagi"):
        self.trade, self.agent_id, self.source_risk_dollars = trade, agent_id, 1.0


class FakeClosed:
    def __init__(self, symbol, agent_id="isagi", reason="stop_hit"):
        self.symbol, self.agent_id, self.exit_reason = symbol, agent_id, reason


class FakeEngine:
    """``script[bar_index]`` = ("open", FakeOpen) | ("close", FakeClosed) | None."""
    multi_position = False

    def __init__(self, script):
        self.script, self.i, self.open_trades, self.fed = script, 0, {}, []

    def on_bar(self, symbol, bar, *, bar_index=None, next_bar=None):
        self.fed.append((symbol, bar.time, next_bar.open if next_bar else None))
        act = self.script[self.i] if self.i < len(self.script) else None
        self.i += 1
        closed = []
        if act and act[0] == "open":
            self.open_trades[symbol] = act[1]
        elif act and act[0] == "close":
            self.open_trades.pop(symbol, None)
            closed = [act[1]]
        return SimpleNamespace(proposals=[], rejected=[], closed_trades=closed, thoughts=[], yields=[], sentinel_pass_count=0)


def test_enter_translated_with_distances():
    eng = FakeEngine([("open", FakeOpen(FakeTrade(1.1000, 1.0950, "long", tp=1.1100)))])
    sl = SquadSleeve(eng, ("EURUSD",))
    sigs = sl.on_bar("EURUSD", plat_bar(0, 1.1000), ctx())
    assert len(sigs) == 1
    s = sigs[0]
    assert (s.sleeve_id, s.action, s.side) == (SLEEVE_ID, "enter", 1)
    assert s.stop_distance == pytest.approx(0.0050)
    assert s.target_distance == pytest.approx(0.0100)
    assert s.target_risk_R == 1.0
    assert s.tag == "isagi"


def test_short_side_and_wrong_side_target_dropped():
    # a short whose recorded take-profit sits ABOVE entry is a wrong-side target: distance must be dropped, not sent
    eng = FakeEngine([("open", FakeOpen(FakeTrade(1.2500, 1.2550, "short", tp=1.2600)))])
    sl = SquadSleeve(eng, ("GBPUSD",))
    s = sl.on_bar("GBPUSD", plat_bar(0, 1.25), ctx())[0]
    assert s.side == -1
    assert s.stop_distance == pytest.approx(0.0050)
    assert s.target_distance is None


def test_zero_stop_distance_skipped():
    eng = FakeEngine([("open", FakeOpen(FakeTrade(1.1, 1.1, "long")))])
    notes = []
    sl = SquadSleeve(eng, ("EURUSD",), on_note=lambda c, d: notes.append(c))
    assert sl.on_bar("EURUSD", plat_bar(0, 1.1), ctx()) == []
    assert "bridge_bad_stop" in notes


def test_exit_mirrors_paper_close_only_with_real_position():
    script = [("open", FakeOpen(FakeTrade(1.1, 1.095, "long"))), ("close", FakeClosed("EURUSD"))]
    eng = FakeEngine(script)
    sl = SquadSleeve(eng, ("EURUSD",))
    sl.on_bar("EURUSD", plat_bar(0, 1.1), ctx())
    sigs = sl.on_bar("EURUSD", plat_bar(1, 1.09), ctx(position=SimpleNamespace(ticket=7)))
    assert [s.action for s in sigs] == ["exit"]
    assert sigs[0].reason_code == "squad_stop_hit"
    # the same paper close with NO real position emits nothing (nothing to close; the platform may have refused the entry)
    eng2 = FakeEngine(script)
    sl2 = SquadSleeve(eng2, ("EURUSD",))
    sl2.on_bar("EURUSD", plat_bar(0, 1.1), ctx())
    assert sl2.on_bar("EURUSD", plat_bar(1, 1.09), ctx(position=None)) == []


def test_symbol_filter_and_next_bar_anchor():
    eng = FakeEngine([None])
    sl = SquadSleeve(eng, ("EURUSD",))
    assert sl.on_bar("XAUUSD", plat_bar(0, 2000.0), ctx()) == []
    assert eng.fed == []
    bar = plat_bar(3, 1.1234)
    sl.on_bar("EURUSD", bar, ctx())
    sym, t, nxt_open = eng.fed[0]
    assert t == to_squad_bar(bar).time and nxt_open == pytest.approx(1.1234)
    assert synth_next_bar(bar).time.timestamp() == bar.time + H4


def test_multi_position_engine_refused():
    eng = FakeEngine([])
    eng.multi_position = True
    with pytest.raises(ValueError):
        SquadSleeve(eng, ("EURUSD",))


# ------------------------------------------------------------------ prefix parity with the REAL squad engine
def _real_engine(tmp_path, name):
    from agent.squad.engine import SquadEngine
    from agent.squad.roster import build_roster
    roster = build_roster(symbols=("EURUSD",), barou_v12=False, barou_v13=True)
    return SquadEngine(roster, Path(tmp_path) / name, source_label="parity_test", equity=1000.0)


def _closes(n, seed=7):
    import numpy as np
    rng = np.random.default_rng(seed)
    steps = rng.normal(0, 0.0012, n)
    px = 1.10 + np.cumsum(steps)
    return [float(x) for x in px]


def _fingerprint(sl, bars, live_from):
    out = []
    for i, b in enumerate(bars[live_from:]):
        had = "EURUSD" in sl.engine.open_trades
        sigs = sl.on_bar("EURUSD", b, ctx(position=SimpleNamespace(ticket=1) if had else None))
        out.append((b.time, tuple((s.action, s.side, round(s.stop_distance or 0, 8)) for s in sigs),
                    "EURUSD" in sl.engine.open_trades))
    return out


def test_prefix_parity_real_engine(tmp_path):
    closes = _closes(340)
    bars = [plat_bar(i, c) for i, c in enumerate(closes)]
    warm, live_a, live_b = 300, 340, 325
    a = SquadSleeve(_real_engine(tmp_path, "a"), ("EURUSD",))
    a.prepare({"EURUSD": bars[:warm]})
    fa = _fingerprint(a, bars[:live_a], warm)
    b = SquadSleeve(_real_engine(tmp_path, "b"), ("EURUSD",))
    b.prepare({"EURUSD": bars[:warm]})
    fb = _fingerprint(b, bars[:live_b], warm)
    assert fa[:len(fb)] == fb, "the first N bars of a longer run must decide exactly as a run that stops at N"
