# v2 round 1: summary against the pre-registered bar (2 Dec 2026)

| Family | n | gross mean R | net mean R | 95% CI | 2x-cost net | years +/total | gate | verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S1 | 4864 | +0.027 | -0.012 | (-0.039, +0.013) | -0.050 | 4/10 | pass | KILLED |
| S2 | 4494 | +0.025 | -0.016 | (-0.043, +0.011) | -0.055 | 2/10 | pass | KILLED |

## Per instrument (base arm, net mean R)

| Family | EURUSD | GBPUSD | XAUUSD |
| --- | --- | --- | --- |
| S1 | +0.0028 (n=1830) | -0.0269 (n=1963) | -0.0120 (n=1071) |
| S2 | -0.0031 (n=1702) | -0.0343 (n=1837) | -0.0030 (n=955) |

## Cost split per trade (base arm, R units)

| Family | spread | slippage | swap | total |
| --- | --- | --- | --- | --- |
| S1 | 0.0283 | 0.0100 | 0.0009 | 0.0392 |
| S2 | 0.0291 | 0.0103 | 0.0009 | 0.0404 |

## Null controls (base arm)

- **S1** (real net -0.012, 4864 trades):
  - monkey[uncapped]: null mean -0.054 (2.5-97.5%: -0.081 to -0.026), share of nulls at or above real 0.00
  - monkey[capped 16 bars]: null mean -0.052 (2.5-97.5%: -0.074 to -0.030), share of nulls at or above real 0.00
  - coin_flip[uncapped]: null mean -0.039 (2.5-97.5%: -0.065 to -0.010), share of nulls at or above real 0.04
  - coin_flip[capped 16 bars]: null mean -0.039 (2.5-97.5%: -0.061 to -0.010), share of nulls at or above real 0.04
  - shuffled_bars[block 1]: null mean -0.033 (2.5-97.5%: -0.055 to -0.004), share of nulls at or above real 0.08
  - shuffled_bars[block 5]: null mean -0.040 (2.5-97.5%: -0.065 to -0.008), share of nulls at or above real 0.05
  - shuffled_bars[block 20]: null mean -0.050 (2.5-97.5%: -0.079 to -0.021), share of nulls at or above real 0.02
  - null[sign_flip]: null mean -0.044 (2.5-97.5%: -0.071 to -0.023), share of nulls at or above real 0.00
  - null[vol_matched_shuffle]: null mean -0.039 (2.5-97.5%: -0.063 to -0.010), share of nulls at or above real 0.04
- **S2** (real net -0.016, 4494 trades):
  - monkey[uncapped]: null mean -0.054 (2.5-97.5%: -0.083 to -0.016), share of nulls at or above real 0.03
  - monkey[capped 16 bars]: null mean -0.051 (2.5-97.5%: -0.079 to -0.023), share of nulls at or above real 0.01
  - coin_flip[uncapped]: null mean -0.040 (2.5-97.5%: -0.068 to -0.015), share of nulls at or above real 0.08
  - coin_flip[capped 16 bars]: null mean -0.041 (2.5-97.5%: -0.066 to -0.016), share of nulls at or above real 0.03
  - shuffled_bars[block 1]: null mean -0.034 (2.5-97.5%: -0.058 to +0.002), share of nulls at or above real 0.11
  - shuffled_bars[block 5]: null mean -0.044 (2.5-97.5%: -0.070 to -0.010), share of nulls at or above real 0.04
  - shuffled_bars[block 20]: null mean -0.055 (2.5-97.5%: -0.083 to -0.020), share of nulls at or above real 0.03
  - null[sign_flip]: null mean -0.047 (2.5-97.5%: -0.074 to -0.025), share of nulls at or above real 0.01
  - null[vol_matched_shuffle]: null mean -0.042 (2.5-97.5%: -0.070 to -0.011), share of nulls at or above real 0.06

## Criterion 8: S2 against S1

S1: 4864 trades, net mean R -0.0125. S2 (regime-vetoed): 4494 trades, net mean R -0.0158. The overlay does not improve the same entries.

## Verdicts under the card

- S1: KILLED
- S2: KILLED
