# What survives if everything dies, and the round-2 bench (2 Dec 2026)

Fiyin asked the right question after round 1: if every strategy dies, what then survives, and what do we create to survive. This page answers both. The short answer is that four things survive without any edge at all, and three candidates qualify for a round 2 — one of them already drafted and waiting only on its first measurement.

## 1. What survives with no edge

The project does not depend on round 1's corpse. Four things stand regardless.

First, goal B. The squad demo go-live never needed an edge: the win condition is eight consecutive green weeks on the process scoreboard (realised cost within 1.2x of model, no loss past -1.1R, sizing exact, zero breaches, clean reconciliation, 99 per cent uptime). That run proceeds under `deploy/squad_vm/GO_LIVE_CHECKLIST.md` exactly as before, and winning it is worth more than a marginal backtest: it proves the operation can be trusted with a strategy if one ever earns its place.

Second, a number, not just a verdict. Fourteen programme trials establish the design constraint every future idea must respect: on these instruments at hourly frequency, a strategy must gross at least about 0.04 R per trade, or trade where the toll is lower, or hold long enough to amortise it. Round 1 narrowed the gap precisely — the corrected session player grossed +0.027 R against a 0.039 R toll. We now know the distance to the bar, not just that the bar was missed.

Third, the machinery. The harness guards, the audited data-trust manifest (now committed on the research repo's main at `cbe1167`), the hash-chained trial ledgers, the squad journal, and the owner-key approval chain are permanent capital. Every future card starts from them instead of rebuilding them.

Fourth, the money plan. The trio ordering never counted trading profit as a cash source until a month-end review proves it, so nothing downstream of this verdict breaks. Deposits and the dividend lane carry the cash plan while the research lane does its job honestly.

## 2. The constraint that shapes round 2

A round may only open on new data, a new mechanism, or a corrected implementation fault (08 section 4). Round 1 spent the corrected fault. Chart-pattern entries on the majors are not candidates any more: three programmes of evidence (v1 live, round 0, round 1) say they do not clear retail spread at any tested frequency. What remains must either bring information price patterns do not carry, or change the cost arithmetic itself.

## 3. The bench, in order

**3.1 News lane — nearest, drafted, and carrying the programme's only positive residue.** E033 (research repo) killed the news-blackout idea, but its autopsy produced one observation worth following: the fills that touched within 30 minutes of NFP, CPI or FOMC went seven for seven at +1.50 R average. `experiments/E034_news_price_process/` on the research repo's main is a complete draft that changes the estimand from strategy to price process — does news move price, measured on all 349 calendar events at M5, no trades, no strategy — which sidesteps E033's structural thinness (a one-trade-a-week book cannot sample a window that is half a per cent of the clock). The path: pre-register E034, run its stage 1; if the post-release process shows exploitable structure, E035 defines tradability; only then does a calendar player get a product-repo card. Fiyin's approval of this programme signs off the E034 pre-registration.

**3.2 Carry family — the one untested, literature-grade mechanism.** The carry premium (hold the positive-interest-differential side) is one of the best-documented returns in foreign exchange (Lustig and Verdelhan 2007; Koijen, Moskowitz, Pedersen and Vrugt 2018), and nothing in three rounds has tested it: every killed family read price patterns, while carry reads a payment the broker publishes. The cost arithmetic also inverts: a multi-week hold pays one spread (the same 0.01 to 0.06 R) against daily swap accrual, so the toll shrinks per unit of exposure instead of repeating per trade. The honest caveats go in before any enthusiasm: retail swap rates are the interbank differential minus the broker's markup, both sides can be negative on exotic pairs, and the premium crashes hard in risk-off episodes (the 2008 and 2020 drawdowns are the literature's own warning). Gates first, card later: gate 1 is a literature note, gate 2 audits the actual Exness swap table from `exness_symbols.csv` of 20 Nov 2026 — if the markup eats the differential, the family dies before a single backtest, which is the cheap place to die.

**3.3 Realised-cost re-costing — new data, free, flowing as soon as the squad trades.** The journal records the real bid and ask at every send, and the weekly scoreboard already compares realised cost to the modelled table. After some weeks of real fills, the measured toll replaces the bar-field estimate. The registered use: re-card a marginal family against measured cost only if the realised toll is materially lower than the model at its entry hours. EURUSD's session gross was +0.027 R against a modelled 0.039; if reality prices the entry hours cheaper, that family re-opens honestly as a new trial — and if not, it stays dead and the model is validated. Either outcome pays.

## 4. What this page does not do

It registers no trial, fixes no parameters, and opens no round. E034 runs in the research repo under its own protocol; the carry family needs its two gates written before any card exists; the re-costing waits on real fills. The trial counter stands at 14 and the seal stays closed. The bridge to round 2 is evidence, and the three lanes above are where it can come from.
