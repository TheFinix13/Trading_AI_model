# Round-2 candidates: the two gates (2 Dec 2026)

The carry family died at gate 2 on 2 Dec: the frozen Exness Standard symbol table of 20 Nov pays zero positive swap on all 358 symbols in either direction (`reviews/v2-carry-2026-12/`, doc 11). Under the round discipline (doc 08 section 4) a new round may only open on new data, a new mechanism, or a corrected fault. This page records the replacement candidates, their gate-1 literature support, and the gate-2 cost rule — which is fixed here, in this commit, before the scan is run or read.

## 1. The candidates

**Crypto time-series momentum (BTCUSD, ETHUSD).** New asset class, therefore new data. The mechanism holds the side of the recent trend at one-to-four-week horizons. Shorts pay zero swap on this account; longs pay financing that the scan below prices per R. Trading is 24/7, so weekend exposure is managed rather than gapped.

**Cross-sectional FX momentum (rank the cheap majors weekly, long the strongest and short the weakest).** A relative-strength mechanism, which no prior round tested: F2 was absolute time-series momentum, and every killed family read single-instrument price patterns. It is still price history on the majors, so its prior is weaker and it goes second.

**Index and energy momentum** enters the scan as well, because the same export covers it, but with a disclosed handicap: the demo server holds index and energy history only from June 2023, so a surviving candidate would rest on roughly eighteen design months.

## 2. Gate 1 — what the literature says, with the honest caveats

Time-series momentum is one of the better-documented return patterns across asset classes: Moskowitz, Ooi and Pedersen (2012, Journal of Financial Economics) find one-to-twelve-month trend persistence in 58 futures and forward markets. For crypto specifically, Liu and Tsyvinski (2021, Review of Financial Studies) document strong time-series momentum in Bitcoin and Ethereum at one-to-four-week horizons, with effect sizes an order of magnitude above retail spread. For the cross-sectional variant, Menkhoff, Sarno, Schmeling and Schrimpf (2012, Journal of Financial Economics) document currency momentum of about 10 per cent a year in rank portfolios, concentrated in hard-to-trade currencies — which is itself a warning, since this account trades only the easy ones.

Three caveats go in before any enthusiasm. First, the crypto momentum literature is built mostly on 2013–2020 data, and the effect is widely reported to have weakened after 2021 as institutional participation grew; the design span must therefore include 2021–2024 and the result page must show the recent years separately, not pooled away. Second, published momentum returns are gross of retail costs; gate 2 exists precisely because the toll killed every prior family here. Third, momentum crashes: both the FX and crypto variants take their losses in sharp reversals, so any card must state its worst-case drawdown behaviour against the goal-B worst-loss line rather than quietly averaging it out.

## 3. Gate 2 — the cost rule, fixed before the scan is read

The scan is `reviews/v2-round2-2026-12/cost_scan.py`. Everything in this section is frozen now; the scan's numbers are appended in section 4 only after this page is committed.

- **Universe (21):** BTCUSD, ETHUSD; US500, USTEC, US30, DE30, UK100; USOIL, UKOIL, XNGUSD; EURUSD, GBPUSD, USDJPY, USDCHF, USDCAD, AUDUSD, NZDUSD, EURJPY, GBPJPY, XAUUSD, XAGUSD.
- **Horizons:** H4, D1 and weekly. The unit of risk (one R) at each horizon is the median bar range at that horizon over the design span — H4 range from H4 bars, daily range from D1 bars, weekly range from D1 bars resampled to weeks. The stop is always at least one range height, so cost divided by this unit is an upper bound on cost per R.
- **Design span:** all bars strictly before 2025-01-01 (the seal stays closed). Crypto ranges come from the Binance series in the trust manifest (BTCUSDT usable from 2019, ETHUSDT from 2021); indices and energies from the 2 Dec squad-terminal export (from 2023-06-26); FX and metals from the earlier squad-terminal export, from each file's trusted usable-from date.
- **Spread cost:** one entry plus one exit, each priced at the all-hours median of the measured Exness spread-by-hour table (`finance-research-experiments/output/exness_spread_by_hour.csv`), converted to price units. The fresh export's per-bar spread column is reported beside it as a cross-check of the current regime; the table remains the costing source, and a divergence above a factor of two is flagged.
- **Swap cost:** from the frozen symbol table of 20 Nov, swap mode 1 (points per lot per night), converted to price units via the symbol's digits. Holding assumption: one night at H4, three nights at D1, seven nights weekly. Admission uses the worse (more negative) side, because a momentum strategy holds whichever side the trend picks.
- **Admission bound:** a (symbol, horizon) pair is admitted when total cost per R — spread entry plus spread exit plus worst-side swap times nights, divided by the range unit — is at or below **0.10 R**, the same bound round 1 fixed. No other number admits or excludes anything.

A candidate family earns a round-2 card only if gate 1 (above) and gate 2 both admit it on the instruments it needs. If nothing clears, the death is recorded here and no trial is spent.

## 4. Scan result (appended after the rule was committed at `6c5c1b4`)

The scan admitted 28 of 63 (symbol, horizon) pairs; the full table is `reviews/v2-round2-2026-12/outputs/cost_scan.json`. The headline numbers follow.

Crypto clears with room to spare at the horizons the literature names. BTCUSD costs 0.087 R at daily and 0.048 R weekly; ETHUSD costs 0.047 R daily and 0.022 R weekly — and that is with the worst side's financing included (longs pay about 14.4 and 0.41 price units a night; shorts pay nothing). Both fail at H4 (0.156 and 0.109 R), so the lane is daily-to-weekly or nothing, which matches the one-to-four-week horizon in Liu and Tsyvinski anyway.

The cheap FX majors all clear weekly: every one of the eleven FX and metal instruments is admitted at the weekly horizon (EURUSD 0.036 R, GBPUSD 0.012 R, the dearest being XAGUSD at 0.097 R), and seven of them clear daily as well. The cross-sectional weekly ranking therefore has its full universe.

Indices and energies mostly die. UK100, US500, USOIL, UKOIL and XNGUSD are out at every horizon (XNGUSD costs 0.76 R even weekly); DE30, US30 and USTEC scrape in at weekly only — but on eighteen design months, which section 1 already named as too thin to lock parameters on. The index lane is therefore not carded in round 2.

The cross-check column showed no flag: the fresh export's current-regime spreads are at or below the measured table on every admitted instrument (BTCUSD trades today at roughly a third of its 2021–2024 median spread), so the table is the conservative side.

**Both gates admit two families: crypto time-series momentum on BTCUSD and ETHUSD at daily-to-weekly horizons, and weekly cross-sectional momentum on the eleven cheap FX and metal instruments.** Those two, and nothing else, proceed to the round-2 card.
