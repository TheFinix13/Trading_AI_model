# Pre-registration: news size-down overlay for the Squad (the E034 consequence) — 2 Dec 2026

Written and committed BEFORE any implementation code exists, per E034's own protocol ("a future size-down design ... requires its
own pre-registration before it touches anything", `experiments/E034_news_price_process/REPORT.md` section 1). This card registers
a RISK OVERLAY for the live demo Squad, not a strategy: it grants no order authority, claims no edge, and is judged by the
goal-B process scoreboard, never by expectancy. Reviewer: a non-Claude reviewer (Sol) reads this card and the implementation
diff before the runner carries the change.

## 0. Why this exists

1. **E034 (pre-registered 2 Dec 2026 at FRE `2a1ea03`, run the same day at `03a789b`, verdict `characterised`).** Realised
   volatility in the 30 minutes after a scheduled US release (NFP, CPI, FOMC statement) is 25.5x the matched-control baseline
   (CI 22.0–29.5, n=349, all 11 years). A 30-pip EURUSD stop is hit in 29.2% of event windows against 2.6% of matched controls
   (11.1x); every stop in the 10–60 pip grid passes BH with ratio above 1. The first 5-minute move carries no information about
   the next 25–55 minutes (pooled Spearman rho +0.041, CI -0.073 to +0.155): the move is large and unpredictable — a reason to
   size down, not to trade. The tradability study (E035) stays closed.
2. **v1's own live history.** On 7 Aug 2026 (NFP) the v1 agent held two positions through the release and took its two worst
   live losses (-1.53 R and -2.40 R), tripping the daily drawdown halt. The goal-B scoreboard's worst-loss line fails a week on
   any single close worse than -1.1 R; a stop run through by a release jump is exactly how that line dies.
3. **E033 disclosure (context, not a claim).** E033 found scheduled-news BLACKOUTS did not pay for the v1 fade cell, and v1's
   seven fills within 30 minutes of releases went 7 for 7 at +1.50 R average (tiny sample). This card therefore adds no new
   hard blackout: it only reduces size. The platform's existing governor blackout (±15 minutes, see section 2) predates this
   card, was part of the reviewed go-live wiring, and is not touched in either direction.

## 1. The rule, with zero discretion

All numbers are fixed here, before implementation. There is no grid and no tunable file setting.

- **Window (the "shoulder"):** an entry decision taken at wall-clock time `t` is inside the shoulder when any high-impact event
  `e` in the frozen US calendar satisfies `e.time - 1800 s <= t <= e.time + 1800 s` (±30 minutes).
- **Calendar:** the exact three frozen CSVs the governor already uses (`cpi_release_dates.csv`, `nfp_release_dates.csv`,
  `fomc_meetings.csv`, scheduled FOMC statements only), loaded by `deploy/squad_vm/news.py`. No new calendar source.
- **Instruments:** symbols whose spec has a USD leg (`currency_base` or `currency_profit` is USD), decided by the same
  `NewsCalendar.blocking` leg logic the governor uses, with the shoulder's wider window. The Squad's current symbols
  (EURUSD, GBPUSD, USDCAD) all have a USD leg.
- **Action:** the order bridge (`agent/squad/order_bridge.py`) emits the entry `Signal` with `target_risk_R = 0.5` instead of
  `1.0`. Nothing else in the signal changes: same side, same stop and target distances, same reason code. The platform
  allocator then sizes the trade at half the base risk unit (0.5% -> 0.25% of equity), rounds the lot DOWN to the broker step
  as it always does, journals the ORDER_INTENT at the halved lot, and the governor, gate, adapter and scoreboard all see one
  consistent halved order. No code below the bridge changes.
- **Exits and protective modifies are never touched.** The overlay applies to entry signals only; closing or tightening is
  never resized, delayed or refused by this card.
- **Clock:** the runner's wall clock at decision time (the same clock the gate and governor use), NOT the bar time. A closed
  bar replayed late after an outage is sized against the calendar at the moment the order would actually reach the broker,
  which is the moment the exposure is real.

## 2. Interaction with the existing layers (stated, not discovered later)

- **Governor blackout, unchanged:** the platform governor already refuses entries on USD-leg symbols within ±900 s (15 min) of
  a high-impact USD event, and fails closed on a missing, invalid or stale calendar. That layer is not modified. Effective
  policy after this card: |t - event| <= 15 min -> entry refused (existing); 15 min < |t - event| <= 30 min -> entry at half
  risk (new); outside -> unchanged. Inside ±15 min the bridge's halving is unreachable in practice (the governor refuses
  first) and harmless.
- **Minimum-lot consequence, disclosed:** the Squad account is capped at 1,000 USD and base risk is 0.5% (~5 USD per trade).
  Half risk is ~2.50 USD. At the broker minimum lot (0.01), a stop wider than ~25 pips on a major already risks more than
  2.50 USD, so the allocator's EXISTING minimum-lot rule (`min_lot_overshoot = 1.0`: the minimum lot may not risk more than
  the desired amount) will REFUSE such entries inside the shoulder. This is intended and is the fail-small direction: when
  half size cannot be expressed, the trade is skipped rather than taken at full size into a window with 11x stop-out risk.
  It is the existing reviewed sizing rule doing its job, not a new refusal path. The refusal is journalled by the engine like
  any allocator refusal and is NOT a scoreboard breach code.
- **Fail-safe direction:** if the overlay cannot answer (calendar invalid, spec missing from the catalog), it halves. Doubt
  never sizes up. A stale calendar never reaches this code: the wiring refuses to start and the governor refuses entries.

## 3. How it is judged

By the goal-B process scoreboard only (`deploy/squad_vm/scoreboard.py`), which this card must not degrade:

- **sizing line:** every FILL must still match its ORDER_INTENT exactly and realised risk must stay at most `base_risk_frac`
  of the sizing basis. Because the halving happens ABOVE the intent journal, intents and fills stay equal; a halved trade's
  risk fraction is ~0.25%, under the 0.5% line with slack.
- **worst_loss line:** the overlay exists to defend it. No numeric success claim is registered (the shoulder-entry sample on a
  demo month will be tiny); what is registered is the mechanism and its visibility.
- **Visibility:** every halving emits a bridge note (`bridge_newsguard`) into the runner heartbeat journal with the symbol,
  event kind and seconds-to-event, so the weekly review can count exactly how often the overlay fired and what those trades did.

## 4. What this card does NOT do

No change to: the governor's blackout widths, the calendars themselves, stop or target construction, exit logic, the paper
engine's decisions, the explorer VM, or v1. No new configuration knobs (constants in code; a future change needs a new dated
amendment on this card). No claim that half-sizing improves expectancy — E034 says nothing about direction, so the honest claim
is exposure reduction only.

## 5. Amendments

None yet. Any change to the window, the factor, the calendar set or the refusal behaviour requires a dated amendment section
here BEFORE the changed code runs.
