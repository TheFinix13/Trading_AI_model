"""Round-1 strategies (card: preregistrations/v2_round1_2026-12-02.md).

S1 ``SessionBreakout1R`` is round 0's F3 with exactly one change: the profit target is one
TRUE R (target distance = stop distance) instead of one range height. Round 0's Sol review
found the F3 target was 0.79 of the stop on the median trade, so "1R target" was overstated;
this corrects the implementation fault named in 08 section 4.1. Everything else (range window,
signal window, stop at the far side of the range measured from the signal close, time exit at
20:00 UTC, one entry per instrument per UTC day) is inherited unchanged from the audited F3 code.

S2 ``RegimeGatedSession`` is S1 behind a volatility-regime veto (Moreira-Muir class overlay:
it can only remove trades, it cannot create edge). ATR(14) on completed H1 bars (simple mean of
the last 14 true ranges); at a signal, the entry is dropped when the signal bar's ATR is above
the 0.80 quantile of the trailing window of up to 6000 prior ATR values. Fewer than 1000 prior
ATR values -> no entry (zero discretion, no warm-start guessing). All numbers are fixed in the
card; there is no grid.

Demo and research only. No broker code.
"""
from __future__ import annotations

import sys
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v2-edge-2026-12"))
from edge_strategies import SessionBreakout  # noqa: E402  (the audited round-0 implementation)

from h2026.engine import Bar, Context, Order, Strategy  # noqa: E402


class SessionBreakout1R(SessionBreakout):
    """F3 with a true 1R target: same entries, same stop, target distance = stop distance."""
    strategy_id = "round1_session_1r"

    def on_bar(self, bar: Bar, ctx: Context):
        o = super().on_bar(bar, ctx)
        if o is not None and o.kind == "enter":
            return Order.enter(o.side, o.stop_distance, o.stop_distance, tag=o.tag + "_1r")
        return o


class RegimeGatedSession(Strategy):
    """S1 behind the fixed volatility-regime veto. Exits always pass through."""
    strategy_id = "round1_session_1r_regime"

    ATR_N = 14
    WINDOW = 6000        # trailing ATR values the quantile is taken over (~1 year of H1)
    MIN_HIST = 1000      # fewer prior ATR values than this -> no entry
    QUANTILE = 0.80      # veto when the signal bar's ATR ranks above this

    def __init__(self):
        super().__init__()
        self.inner = SessionBreakout1R()
        self._tr: deque[float] = deque(maxlen=self.ATR_N)
        self._atr_hist: deque[float] = deque(maxlen=self.WINDOW)
        self._prev_close: float | None = None

    def on_bar(self, bar: Bar, ctx: Context):
        if self._prev_close is None:
            tr = bar.high - bar.low
        else:
            tr = max(bar.high - bar.low, abs(bar.high - self._prev_close),
                     abs(bar.low - self._prev_close))
        self._prev_close = bar.close
        self._tr.append(tr)
        atr = sum(self._tr) / self.ATR_N if len(self._tr) == self.ATR_N else None

        o = self.inner.on_bar(bar, ctx)
        if o is not None and o.kind == "enter":
            hist = self._atr_hist          # prior bars only; this bar's ATR is appended below
            if atr is None or len(hist) < self.MIN_HIST:
                o = None
            else:
                rank = sum(1 for v in hist if v <= atr) / len(hist)
                if rank > self.QUANTILE:
                    o = None
        if atr is not None:
            self._atr_hist.append(atr)
        return o
