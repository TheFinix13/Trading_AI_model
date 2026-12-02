# Carry family: gates 1 and 2 (2 Dec 2026)

The round-2 bench (10_ROUND2_BENCH.md section 3.2) named carry as the one untested,
literature-grade mechanism, and required two gates before any card. Both gates are now written.
The outcome is the cheap death the gate order was designed to buy: **the carry family is dead at
gate 2, before a single backtest**, because this account class pays no swap on any instrument in
any direction. The literature note stands as the record of why the mechanism was worth checking.

## Gate 1 — what the literature says

The carry trade holds the currency with the higher short-term interest rate against the lower
one and collects the differential while it waits. Its premium is among the most documented
returns in foreign exchange. Lustig and Verdelhan (2007) showed the cross-section of currency
returns lines up with interest-rate sorts; Koijen, Moskowitz, Pedersen and Vrugt (2018) measured
carry as a general phenomenon across asset classes and found it priced in FX futures over
decades. The mechanism is not a chart pattern: it reads a cash payment, which is information the
price series itself does not carry — exactly the kind of input rounds 0 and 1 said this
programme lacks.

The same literature carries the warnings. The premium is crash-prone: carry portfolios earn
steadily and then lose years of accrual in days when funding conditions tighten (Brunnermeier,
Nagel and Pedersen 2008), and the losses concentrate in high-volatility states (Menkhoff, Sarno,
Schmeling and Schrimpf 2012). In G10 pairs the differential compressed to near zero through the
2010s zero-rate era and the premium with it. And every academic measurement uses interbank
forward points; a retail account receives the differential minus the broker's markup on both
sides, which can consume it entirely. That last caveat is why gate 2 reads the broker's actual
table before anything else is done.

## Gate 2 — what the broker actually pays

Source: the frozen Exness Standard symbol snapshot of 20 Nov 2026
(`finance-research-experiments/reviews/exness_probe_2026-11-20/exness_symbols.csv`, committed on
the research repo's main at `cbe1167`). Audit script and full output:
`reviews/v2-carry-2026-12/carry_gate2_audit.py` and `carry_gate2_audit.json`. Swap mode is
points per lot per night; USD conversion uses the round-0 placeholder rates (JPY 130, CHF 0.95,
CAD 1.35), stated as such.

| Instrument | Long, USD/lot/night | Short, USD/lot/night | Best side |
| --- | --- | --- | --- |
| EURUSD | -5.50 | 0.00 | 0.00 |
| GBPUSD | -1.40 | -1.40 | -1.40 |
| USDJPY | 0.00 | -10.85 | 0.00 |
| USDCHF | 0.00 | -10.95 | 0.00 |
| USDCAD | 0.00 | -5.78 | 0.00 |
| AUDUSD | 0.00 | -2.40 | 0.00 |
| NZDUSD | -3.80 | 0.00 | 0.00 |
| EURJPY | 0.00 | -6.77 | 0.00 |
| GBPJPY | 0.00 | -14.46 | 0.00 |
| XAUUSD | -45.20 | 0.00 | 0.00 |
| XAGUSD | -27.00 | 0.00 | 0.00 |

The pattern is uniform: the side that would pay interest under interbank pricing is charged, and
the side that would receive it gets exactly zero. The scan over the complete file finds **no
positive swap value on any of the 358 symbols in either direction**. Long USDJPY — the textbook
carry trade, with a five-point rate differential behind it in 2026 — earns 0.00 on this account.
The broker's markup consumes the entire differential everywhere.

## Verdict

A carry strategy collects swap; on this account class the maximum collectable swap is zero and
every hold risks paying the charged side. There is no premium to test, so no card is written and
no trial is spent. The family is **dead at gate 2 on this broker and account type**.

Two honest qualifications. First, this kills the implementation, not the economics: the carry
premium may well exist at interbank pricing, but this programme trades a retail Standard
account, and a strategy that only works on an account we do not have is not a strategy. Second,
the gate read a demo snapshot of 20 Nov 2026; if Fiyin ever moves to an account type that
publishes positive swap (some brokers' raw-spread or swap-based tiers do), gate 2 re-runs
against that table in one minute and the family re-opens from this page. Until then the round-2
bench stands at: news lane answered (E034, violence without persistence), carry dead at gate 2,
realised-cost re-costing waiting on the squad's first fill weeks.
