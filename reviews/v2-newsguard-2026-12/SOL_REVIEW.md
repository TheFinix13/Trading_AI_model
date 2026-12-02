# Sol read of the newsguard diff — 2 Dec 2026

Reviewer: GPT-5.6 Sol (medium effort), read-only, after the card (`CARD.md`) was committed at `dda50ba` and before the
implementation commit. Scope: the diff of `agent/squad/order_bridge.py`, `deploy/squad_vm/wiring.py`,
`deploy/squad_vm/runner.py`, the new `deploy/squad_vm/newsguard.py` and `tests/squad_vm/test_newsguard.py`, with the gate,
scoreboard and plat26 (risk, allocator, engine) as context.

## Verdict: PASS WITH NOTES

What the reviewer verified (with its own evidence):

- **No size-up path**: the overlay outputs only 1.0 or 0.5; doubt (no calendar, invalid calendar, unknown spec) halves.
- **Exits and protective modifies bypass the overlay** (bridge asks only on entry signals; the engine's modify path never
  touches it).
- **Wall clock is the right clock** for outage replays: the exposure is real at send time, not at the historical bar time.
- **Constants and leg logic match the card** (1800 s each side, factor 0.5, `NewsCalendar.blocking` with the same three frozen
  calendars the governor holds).
- **The `Wiring` dataclass change is safe**: the only construction site was updated, new field appended last.
- **Arithmetic re-derived independently**: 0.01 EURUSD lots is ~0.10 USD/pip, so a 25-pip stop risks 2.50 USD — exactly half
  of 0.5% on the 1,000 USD account; any wider stop exceeds that at the minimum lot and is refused under
  `min_lot_overshoot = 1.0`, as the card discloses.

## Notes and what was done with them

1. **Test wording overstated the ordering** ("governor refuses first"): the bridge actually runs before the governor, so a
   blackout entry produces a `bridge_newsguard` note and is then refused as `news_blackout`. Accepted and fixed: the test was
   renamed to `test_the_governor_blackout_still_refuses_inside_15_minutes` and its comment now pins the refusal, not the
   ordering. No behaviour change.
2. **No end-to-end test of `build_engines` with the real bridge** (shoulder entry reaching ORDER_INTENT at 0.01 lots through
   the production wiring). Accepted as a residual: scripting the real SquadEngine into taking an entry at a chosen wall-clock
   minute would mean faking its roster decisions, which is the lookalike-fake trap the bridge tests were built to avoid
   (`tests/squad_vm/test_bridge.py` docstring). The chain is covered piecewise — guard arithmetic, bridge translation at 0.5 R,
   allocator halving to the exact journalled lot, and `test_runner_dry` constructing the production wiring (which now builds
   the `NewsSizeDown`) — and the reviewer itself judged the wiring correct. Revisit if the heartbeat journal from the VM shows
   `bridge_newsguard` notes that do not match halved intents.

Suite state at review: 14 newsguard tests and the full squad_vm suite (121) green; `tests/squad` (61) green.
