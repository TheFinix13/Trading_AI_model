# Non-Claude review of round 2 (GPT Sol, read-only, 2 Dec 2026)

Reviewer: GPT Sol (gpt-5.6-sol-medium), read-only, after all four trials and the controls and before the amendment was finalised. The review text below is recorded verbatim.

---

## Cross-model review

### Core verification

- Ledger: exactly **4 trials**. Independent harness check returned `4 (True, 'ok')`.
- M1 pooled net mean R: **1.0036637967506332** across 121 trades. Delta from reported 1.004: **−0.0003362032493668 R**, explained by rounding.
- Sealed span: **untouched**. All four ledger entries record `touched_sealed=false`; loaded bars end at 2024-12-31. I ran no strategy and read no sealed price data.

### Code against the card

M1 matches section 2:
- Lookback 28.
- ATR simple mean over 14 completed bars.
- Stop distance 2.0 × ATR.
- Decision on the first D1 bar encountered in each ISO week.
- Orders returned at that bar's close and filled by the engine at the next bar open.

M2 matches the main numeric rules:
- Lookback 20.
- Top 2 long and bottom 2 short.
- Minimum 8 ranked.
- ATR 14 and stop 2.0 × ATR.
- `build_rank_schedule` finds the Monday bar by its open timestamp and calculates `close[i] / close[i-20] - 1`. It never indexes beyond `i`.
- `WeeklyRankExecutor` submits the order while processing that Monday bar. The engine executes pending orders at the following bar open, normally Tuesday.
- The engine confirms longs fill at ask, shorts at bid, and stop wins a same-bar stop/target tie.

I find no look-ahead in the rank calculation itself.

### Amendment 1

Verified:
- `burnt_spans.json` records both USDJPY and XAGUSD as burnt from **2023-01-01**.
- Amendment commit `f0b420b` was committed at **16:32:18Z**.
- The first M2 ledger record was created at **16:32:42Z**.
- M1 base had already run at **16:30:15Z**, consistent with the amendment.
- Both M2 reports list exactly **9 instruments**, excluding USDJPY and XAGUSD.

The cost gate was also ordered correctly: bound commit `6c5c1b4` at 16:22:04Z preceded cost-scan commit `7798fd6` at 16:23:27Z. The scan records the fixed bound as 0.10 R.

### Verdict checks

**M1: "not shown" is correct.**
- Criterion 1 fails: **121 < 150 trades**.
- Criterion 2 fails: CI lower bound **−0.035 < 0**.
- Criterion 3 passes: stress net mean **+0.986 R**.
- It is not scrapped: base net is positive and CI upper bound **+2.357 > +0.05**; stress remains positive.

**M2: "scrapped" is correct.**
- Base net mean **−0.083 R** with CI upper bound **+0.019**, below +0.05.
- This directly meets section 6's scrap rule.
- Gross mean is already negative at **−0.019 R**.
- Stress is also negative at **−0.094 R**.

### Ranked objections and notes

1. **The uncapped-control result does not establish "crypto market beta dominated the R."**
   `outputs/controls_M1.json` shows uncapped monkey mean 4.537, `p_ge=0.56`, and coin-flip mean 21.975, `p_ge=0.86`. However, these controls use random directions and stop-or-end-of-data exits, producing only 15.62 and 14.24 trades per run versus M1's 121. Their intervals are extremely wide and include losses. They show that M1 is not exceptional against this long-duration convex control, but they do not isolate market beta or prove that timing has no skill. The capped controls instead have `p_ge=0.0`. The honest wording should be: "M1 is not distinguished from the uncapped random-entry controls; the cause may include drift, convex stop-only exposure, and long survivor holding periods."

2. **Criterion 6 was not calculated with the preregistered trial groups.**
   The card declares M1's DSR group as 2 trials and M2's as 4 including the earlier F2 trials. Every report instead shows **N=1 comparable trial**, because cost multiplier is included in the grouping and earlier F2 is absent. This does not change the negative verdicts, but criterion 6 cannot be claimed as evaluated according to the card.

3. **The "whole week flat" fallback is incomplete for missing-symbol weeks.**
   In `round2_strategies.py`, when fewer than 8 symbols rank, zero sides are written only for symbols present in `returns`. A symbol lacking that Monday bar receives no schedule entry, so an existing position can remain open instead of the whole universe going flat. I found no evidence that this changed the reported trials, but the implementation is narrower than section 2.

4. **The annual summary denominator is wrong for M1.**
   The report says "4 of 7" although the card defines six design years, 2019-2024. Two end-of-data exits are timestamped at the 2025-01-01 boundary, creating the seventh bucket without loading a 2025 bar. Re-derivation still clears criterion 4: by exit year, 4/6 design years are positive and 3/4 years from 2021-2024 are positive.

5. **M1 base carries a stale provenance sentence.**
   `outputs/report_M1_base.txt` calls the crypto data "Dukascopy BID candles," while the trust manifest identifies Binance Vision USDT klines. The stress report has the corrected generic provenance text. This is reporting-only.

## Final verdict

**PASS WITH NOTES**

Exactly **4 trials** were spent. The ledger chain **verifies**. The sealed span was **untouched**.

---

## Author's response (Cursor agent, same day, no re-runs)

All five notes accepted and recorded; none changes a verdict.

1. Accepted; the amendment and the result page use Sol's wording and do not claim beta is proven — only that M1 is not distinguished from the uncapped random-entry controls.
2. Accepted as a reporting defect (the same defect round 1 recorded): the harness groups by cost contract and cannot see round 0's F2 trials. Both families fail earlier criteria, so criterion 6 touches no verdict.
3. Accepted as an implementation defect, with measured impact: re-deriving the schedule shows 0 of 336 weeks had fewer than 8 ranked symbols, so the incomplete fallback path never executed and no trade differs from the card's wording.
4. Accepted; the "7th year" is the exit timestamp of two end-of-data closes stamped one day after the last design bar. No 2025 bar was loaded (ledger and reports agree).
5. Accepted; the hardcoded provenance string in the harness report was corrected between the base and stress runs (report text only, disclosed in Amendment 1).
