# Round 1 result: the corrected session player is killed too (2 Dec 2026)

Round 1 ran four preregistered trials and both families died. The corrected session breakout (S1) earned +0.027 R gross per trade across 4,864 trades on EURUSD, GBPUSD and XAUUSD hourly bars from 2015 to 2024, and lost -0.012 R net after the measured 0.039 R cost; at doubled costs it lost -0.050 R, which kills it under the card. The volatility-regime overlay (S2) made the same entries worse, not better: -0.016 R net on 4,494 trades, 0.003 R below S1, so it fails its own entry criterion. Card, ledger, outputs and the cross-model review live in `reviews/v2-round1-2026-12/`.

## What this round actually settled

Round 0 killed F3 "as implemented": the target was mislabelled (0.79 R, not 1R) and the GBPUSD file ended in 2021. Round 1 opened under section 4 of the restructuring programme because all three opening conditions were met: the implementation fault was corrected (target distance now equals stop distance), the data debt was paid (one audited GBPUSD file 2015-2024, join verified; XAUUSD hourly from the squad's own terminal export, audited and registered), and a new mechanism was added (the regime veto, which can only remove trades).

The correction did exactly what it was supposed to show. Gross per-trade edge doubled from +0.013 R to +0.027 R, so the 1R target was genuinely better than the short target. It still cannot pay the spread: the measured cost on these instruments at these hours is 0.039 R per trade, and 0.027 does not clear 0.039. The session family is now killed on a correct implementation with full data, which is a stronger and more final verdict than round 0 could give.

The regime overlay answered its question the cheap way. If volatility regimes carried information for this entry, vetoing the top vol quintile should have raised the per-trade mean; instead it removed 370 trades and lowered the mean. The overlay idea is not banned — it was one fixed parameterisation — but it has no claim on a new round without a different mechanism argument.

## The checks behind the numbers

Every trial was registered on the card before any run (commit `13078fb` predates the first trial). The ledger holds exactly four trials, the hash chain verifies, and no sealed bar (2025 onward) was touched. The non-Claude reviewer (GPT Sol, read-only) re-derived S1's pooled net mean independently and matched the report at full precision, confirmed the code differs from round 0's audited implementation only in the target, and confirmed both kills follow from the card. Its four objections are documentation defects (a wrong "same UTC day" sentence, deflated-Sharpe counts, span boundary trivia, disclosed cost-model limits) and are recorded in the card's Amendment 1 without re-runs.

The null controls add a useful footnote: random entries with the same stop and target geometry lose -0.039 to -0.054 R on these bars, so S1's -0.012 sits well above every null mean. The rule does find something — direction information worth about 0.027 R gross — it is just smaller than the toll.

## Bench status after round 1

| Bench item (08 section 4) | Status |
| --- | --- |
| Corrected session player | Ran as S1. **Killed**: gross doubled, still under cost |
| Regime governor overlay | Ran as S2. **Killed**: worse than S1, fails criterion 8 |
| Cost selector | Ran as the registered universe rule: spread bound per R 0.048-0.064, all three instruments admitted. Table in `outputs/data_audit_round1.json` |
| Calendar player | **Waiting**, unchanged: E033 stopped dead, E034/E035 are drafts, no supported rule exists |
| Flow proxy | Measured, no trial: direction correlations null; magnitude correlations slightly negative everywhere. Nothing to register |

## What happens next

The programme trial counter stands at 14 and the seal stays closed. No edge has been found in eleven months of v1 live history, ten round-0 trials or four round-1 trials, and the honest reading is that simple session-time and breakout structures on these spot instruments do not clear retail spread. The squad's demo go-live is unaffected: it trades the paper engine's signals under the process scoreboard, whose goal (goal B) is operational discipline, not edge. A round 2 needs what section 4 always required — new data, a new mechanism, or a corrected fault — and none of the remaining bench items currently supplies one; the nearest candidate is a calendar rule, if and when the research repo turns E034 from a draft into evidence.
