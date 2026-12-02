"""Round-2 strategies (card: preregistrations/v2_round2_2026-12-02.md).

M1 ``CryptoTSMom``: weekly time-series momentum on daily bars. At the close of the
first D1 bar of each ISO week, the desired side is the sign of the 28-bar close-to-close
return. A flat book enters the desired side at the next bar open; a book already on the
desired side keeps its position and its original stop; an opposite book closes and
re-enters. The protective stop is 2 x ATR(14) at entry and never moves. A stop-out
leaves the book flat until the next weekly decision. All numbers are fixed in the card.

M2 ``WeeklyRankExecutor`` + ``build_rank_schedule``: weekly cross-sectional momentum on
the eleven cheap FX and metal instruments. The schedule is precomputed causally: the
decision instant of an ISO week is Tuesday 00:00 UTC (the close of Monday's D1 bar);
only symbols with a Monday bar and at least 20 prior bars are ranked, by their 20-bar
close-to-close return as of that Monday close; with fewer than 8 ranked symbols the week
is flat for everyone. Top 2 are held long, bottom 2 short, the rest flat, for one week.
Each executor reads only its own symbol's column of the schedule, keyed by the Monday
bar's open time, so every decision uses only closes at or before the entry's bar open.

Demo and research only. No broker code.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone

from h2026.data import BarData
from h2026.engine import Bar, Context, Order, Strategy

DAY = 86400


def iso_week(ts: float) -> tuple[int, int]:
    d = datetime.fromtimestamp(ts, tz=timezone.utc).isocalendar()
    return d[0], d[1]


def monday_ts(ts: float) -> float:
    return ts - ((ts + 3 * DAY) % (7 * DAY))


class _AtrMixin:
    ATR_N = 14
    STOP_ATR = 2.0

    def _atr_init(self):
        self._tr: deque[float] = deque(maxlen=self.ATR_N)
        self._prev_close: float | None = None

    def _atr_push(self, bar: Bar) -> float | None:
        if self._prev_close is None:
            tr = bar.high - bar.low
        else:
            tr = max(bar.high - bar.low, abs(bar.high - self._prev_close),
                     abs(bar.low - self._prev_close))
        self._prev_close = bar.close
        self._tr.append(tr)
        return sum(self._tr) / self.ATR_N if len(self._tr) == self.ATR_N else None

    def _orders(self, desired: int, atr: float | None, ctx: Context, tag: str):
        pos = ctx.position
        if desired == 0:
            return Order.close(tag=tag + "_flat") if pos is not None else None
        if pos is not None and pos.side == desired:
            return None                      # keep the position and its original stop
        if atr is None:
            return Order.close(tag=tag + "_noatr") if pos is not None else None
        enter = Order.enter(desired, self.STOP_ATR * atr, None, tag=tag)
        if pos is None:
            return enter
        return [Order.close(tag=tag + "_flip"), enter]


class CryptoTSMom(Strategy, _AtrMixin):
    """Weekly sign of the 28-day return, daily bars, disaster stop at 2 x ATR(14)."""
    strategy_id = "round2_crypto_tsmom"

    LOOKBACK = 28

    def __init__(self):
        super().__init__()
        self._atr_init()
        self._closes: deque[float] = deque(maxlen=self.LOOKBACK + 1)
        self._last_week: tuple[int, int] | None = None

    def on_bar(self, bar: Bar, ctx: Context):
        atr = self._atr_push(bar)
        self._closes.append(bar.close)
        wk = iso_week(bar.time)
        if wk == self._last_week:
            return None
        self._last_week = wk
        if len(self._closes) < self.LOOKBACK + 1:
            return None
        r = self._closes[-1] / self._closes[0] - 1.0
        desired = 1 if r > 0 else (-1 if r < 0 else 0)
        return self._orders(desired, atr, ctx, tag=f"tsmom_{wk[0]}w{wk[1]:02d}")


def build_rank_schedule(datas: dict[str, BarData], lookback: int = 20,
                        n_side: int = 2, min_ranked: int = 8) -> dict[str, dict[float, int]]:
    """Causal weekly rank schedule: {symbol: {monday_bar_open_time: side}}."""
    series = {}
    for sym, d in datas.items():
        times = list(d.time)
        closes = list(d.close)
        by_open = {float(t): i for i, t in enumerate(times)}
        series[sym] = (by_open, closes)
    mondays = sorted({monday_ts(float(t)) for d in datas.values() for t in d.time})
    sched: dict[str, dict[float, int]] = {s: {} for s in datas}
    for mon in mondays:
        returns = {}
        for sym, (by_open, closes) in series.items():
            i = by_open.get(mon)             # the Monday D1 bar, closing Tuesday 00:00
            if i is None or i < lookback:
                continue
            returns[sym] = closes[i] / closes[i - lookback] - 1.0
        if len(returns) < min_ranked:
            sides = {sym: 0 for sym in returns}
        else:
            ranked = sorted(returns, key=returns.get)
            sides = {sym: 0 for sym in returns}
            for sym in ranked[-n_side:]:
                sides[sym] = 1
            for sym in ranked[:n_side]:
                sides[sym] = -1
        for sym, side in sides.items():
            sched[sym][mon] = side
    return sched


class WeeklyRankExecutor(Strategy, _AtrMixin):
    """Executes one symbol's column of the precomputed causal rank schedule."""
    strategy_id = "round2_fx_xsmom"

    def __init__(self, schedule: dict[float, int]):
        super().__init__()
        self._atr_init()
        self.schedule = schedule

    def on_bar(self, bar: Bar, ctx: Context):
        atr = self._atr_push(bar)
        if float(bar.time) not in self.schedule:
            return None
        desired = self.schedule[float(bar.time)]
        wk = iso_week(bar.time)
        return self._orders(desired, atr, ctx, tag=f"xsmom_{wk[0]}w{wk[1]:02d}")
