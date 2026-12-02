# 13 — The E034 consequence: the Squad sizes down near scheduled US releases (2 Dec 2026)

E034 (FRE `experiments/E034_news_price_process/`, pre-registered `2a1ea03`, run `03a789b`) characterised the news price process
on EURUSD M5 over 2015–2025: realised volatility 25.5x the matched-control baseline in the 30 minutes after NFP/CPI/FOMC
releases, a 30-pip stop hit in 29.2% of event windows against 2.6% of controls (11.1x), and ZERO persistence from the first
5-minute move to the next 25–55 minutes. Verdict `characterised`: the move is large and unpredictable — a reason to size down,
not to trade. E035 (tradability) stays closed; the protocol routes a `characterised` verdict to exactly one thing, a
pre-registered size-down design. This document records that design landing.

## What changed

Card first, code second: `reviews/v2-newsguard-2026-12/CARD.md` was committed (`dda50ba`) before any implementation existed and
fixes every number. The implementation:

- `deploy/squad_vm/newsguard.py` — `NewsSizeDown`: entries decided within ±30 minutes (1800 s each side) of a high-impact USD
  event in the frozen three-CSV calendar, on a symbol with a USD leg, are emitted at `target_risk_R = 0.5` (0.25% of equity
  instead of 0.5%). Doubt (no calendar, invalid calendar, unknown spec) halves — it never sizes up.
- `agent/squad/order_bridge.py` — the bridge asks the overlay once per ENTRY signal (exits and protective modifies never pass
  through it) and journals every firing as a `bridge_newsguard` heartbeat note with the event and seconds-to-event.
- `deploy/squad_vm/wiring.py` / `runner.py` — the loaded, non-stale calendar (the same object the governor holds) is handed to
  the overlay; the runner builds it into the bridge.

Because the halving happens ABOVE the allocator, the ORDER_INTENT, the broker fill and the scoreboard's exact-lot sizing line
all see one consistent halved number. The governor's existing ±15-minute hard blackout (fail-closed on a stale calendar) is
untouched; the effective ladder is: inside 15 minutes refused, 15–30 minutes half risk, outside unchanged.

Disclosed consequence on the 1,000 USD capped account: half risk is ~2.50 USD, and a stop wider than ~25 pips cannot express
that at the broker minimum lot, so the allocator's existing `min_lot_overshoot = 1.0` rule refuses such shoulder entries —
fail-small by design, not a new refusal path.

## Review and evidence

- Tests: `tests/squad_vm/test_newsguard.py` (14) — window arithmetic, USD-leg logic, fail-safe directions, bridge emission,
  halved lot equal to the journalled intent lot, min-lot refusal, governor blackout layering. Full squad_vm suite 121 green.
- Sol (non-Claude, GPT-5.6) read the card and the diff before the implementation commit: PASS WITH NOTES
  (`reviews/v2-newsguard-2026-12/SOL_REVIEW.md`); note 1 fixed, note 2 accepted with reason.
- Judged by the goal-B process scoreboard (worst-loss and sizing lines), never by expectancy. E034 says nothing about
  direction; the honest claim is exposure reduction only.
