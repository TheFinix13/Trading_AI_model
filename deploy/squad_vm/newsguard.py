"""The E034 size-down overlay: half risk on entries decided within 30 minutes of a scheduled US release.

Registered BEFORE implementation in ``reviews/v2-newsguard-2026-12/CARD.md`` (all numbers fixed there; no file setting may change
them). E034 measured EURUSD realised volatility at 25.5x baseline in the 30 minutes after NFP/CPI/FOMC releases with ZERO
persistence from the first move — a reason to size down, not to trade — and a 30-pip stop hit in 29.2% of event windows against
2.6% of matched controls.

This object answers ONE question for the order bridge: at what ``target_risk_R`` should an entry signal on this symbol be emitted
RIGHT NOW? It changes nothing else. The platform allocator turns the halved R into a halved lot before the ORDER_INTENT is
journalled, so intents, fills and the scoreboard's sizing line all see one consistent number. Entries whose halved risk cannot be
expressed at the broker minimum lot are refused by the allocator's existing ``min_lot_overshoot`` rule — the fail-small direction,
disclosed in the card. Exits and protective modifies never pass through here.

The governor's own +-15-minute blackout (and its fail-closed staleness rule) is a separate, earlier layer and is not touched: this
shoulder only matters OUTSIDE the blackout. On doubt (no calendar, invalid calendar, unknown spec) the answer is half — doubt
never sizes up."""
from __future__ import annotations

from typing import Callable

SHOULDER_BEFORE_S = 1800.0          # card section 1: +-30 minutes around the release
SHOULDER_AFTER_S = 1800.0
SHOULDER_RISK_R = 0.5               # card section 1: half the base risk unit


class NewsSizeDown:
    """``risk_R(symbol)`` -> (target_risk_R, note | None). The note, when present, says why the size changed and is meant for the
    bridge's journal hook, so the weekly review can count every firing."""

    def __init__(self, news, catalog, clock: Callable):
        self.news, self.catalog, self.clock = news, catalog, clock

    def risk_R(self, symbol: str) -> tuple[float, dict | None]:
        now = self.clock().timestamp()
        try:
            spec = self.catalog[symbol]
        except Exception:                                              # noqa: BLE001 — an unknown spec cannot prove it is outside
            return SHOULDER_RISK_R, {"why": "spec_unknown", "symbol": symbol}
        if self.news is None or not self.news.valid():
            return SHOULDER_RISK_R, {"why": "calendar_untrusted", "symbol": symbol}
        ev = self.news.blocking(spec, now, SHOULDER_BEFORE_S, SHOULDER_AFTER_S)
        if ev is None:
            return 1.0, None
        return SHOULDER_RISK_R, {"why": "news_shoulder", "symbol": symbol, "event": ev.title,
                                 "seconds_to_event": round(ev.time - now, 1)}
