"""Runner for v2 edge-search round 2 (card: preregistrations/v2_round2_2026-12-02.md).

    python run_round2.py trials [M1,M2]   # base-cost trials, prefix-parity gate, no controls
    python run_round2.py stress [M1,M2]   # the same at 2x spread and slippage
    python run_round2.py controls M1      # nulls and capped controls for one family

Spans: M1 (crypto) 2019-01-01 to 2024-12-31 on the Binance design series (ETHUSDT from
2021-01-01 via the loader rule); M2 (FX and metals) 2018-07-03 to 2024-12-31 on the squad
terminal export. The sealed span (2025-01-01 onward) is never requested by this script.
Demo and research only. No broker code.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import round2_specs as SP
import round2_strategies as RS

from h2026 import CausalityError, CostModel, Ledger, run_study
from h2026.controls import run_all_controls
from h2026.data import load_bars
from h2026.engine import run_engine

HERE = Path(__file__).resolve().parent
OUT = HERE / "outputs"
OUT.mkdir(exist_ok=True)
(HERE / "ledger").mkdir(exist_ok=True)
LEDGER = Ledger(HERE / "ledger" / "trials.jsonl")

FRE = SP.FRE
BIN = FRE / "data" / "fetched_2026-11-20" / "parquet"
SQ1 = FRE / "data" / "mt5_squad_2026-12-02" / "parquet"

STUDY = "v2-round2-2026-12-02"
END = "2024-12-31"
RISK_USD = 100.0
N_CONTROL_RUNS = 100
HORIZON = 5                                   # D1 bars, the weekly holding assumption
NULLS = {"sign_flip": "sign_flip", "vol_matched_shuffle": "vol_matched_shuffle"}

SPECS = SP.build_specs()
SPREAD_CSV = OUT / "spread_by_hour_round2.csv"

M1_PATHS = {s: BIN / f"{s}_D1.parquet" for s in SP.CRYPTOS}
# Amendment 1: USDJPY and XAGUSD are burnt from 2023-01-01 (burnt_spans.json), inside the
# design span, so they leave the M2 universe before its first run. Nine instruments remain.
M2_BURNT_OUT = ("USDJPY", "XAGUSD")
M2_PATHS = {s: SQ1 / f"{s}_D1.parquet" for s in SP.FX_METALS if s not in M2_BURNT_OUT}

FAMILIES = {
    "M1": dict(paths=M1_PATHS, start="2019-01-01", strategy_id="round2_crypto_tsmom"),
    "M2": dict(paths=M2_PATHS, start="2018-07-03", strategy_id="round2_fx_xsmom"),
}


def base_costs() -> CostModel:
    if not SPREAD_CSV.exists():
        SP.write_spread_csv(SPREAD_CSV)
    return CostModel.from_exness_csv(SPREAD_CSV, specs=SPECS)


def load_family(fid: str):
    f = FAMILIES[fid]
    return {s: load_bars(p, s, "D1", ledger=LEDGER, study_id=STUDY,
                         start=f["start"], end=END) for s, p in f["paths"].items()}


def factory_for(fid: str):
    if fid == "M1":
        return lambda d: RS.CryptoTSMom()
    sched = build_m2_schedule()
    return lambda d: RS.WeeklyRankExecutor(sched[d.symbol])


_M2_SCHED = None


def build_m2_schedule():
    global _M2_SCHED
    if _M2_SCHED is None:
        _M2_SCHED = RS.build_rank_schedule(load_family("M2"))
    return _M2_SCHED


def phase_trials(arms=((1.0, "base"),), only=None) -> None:
    costs = base_costs()
    for mult, label in arms:
        c = costs if mult == 1.0 else costs.with_multiplier(mult)
        for fid, f in FAMILIES.items():
            if only and fid not in only:
                continue
            t0 = time.time()
            try:
                rep = run_study(
                    study_id=STUDY, strategy_id=f["strategy_id"],
                    params=dict(family=fid, cost=label,
                                card="v2_round2_2026-12-02.md", span=[f["start"], END]),
                    factory=factory_for(fid), paths=f["paths"], timeframe="D1",
                    ledger=LEDGER, costs=c,
                    specs={s: SPECS[s] for s in f["paths"]}, risk_usd=RISK_USD,
                    start=f["start"], end=END, run_controls=False, note=f"{fid} {label}")
            except CausalityError as err:
                print(f"[{fid}_{label}] GATE FAILED: {str(err)[:600]}", flush=True)
                continue
            tag = f"{fid}_{label}"
            (OUT / f"report_{tag}.json").write_text(json.dumps(rep.to_dict(), indent=1))
            (OUT / f"report_{tag}.txt").write_text(rep.to_text())
            rep.trades.drop(columns=["entry_dt", "exit_dt"]).to_csv(OUT / f"trades_{tag}.csv", index=False)
            print(f"[{tag}] n={rep.n_trades} netR={rep.net_mean_R:.4f} "
                  f"ci=({rep.net_ci[0]:.3f},{rep.net_ci[1]:.3f}) "
                  f"gate={'pass' if rep.gate.get('passed') else 'FAIL'} {time.time() - t0:.0f}s", flush=True)
    ok, msg = LEDGER.verify()
    print("ledger:", LEDGER.trial_count(), "trials; chain", ok, msg, flush=True)


def phase_controls(fid: str) -> None:
    costs = base_costs()
    datas = load_family(fid)
    factory = factory_for(fid)
    specs = {s: SPECS[s] for s in datas}
    trades = []
    for s, d in datas.items():
        trades += run_engine(d, factory(d), specs[s], costs, risk_usd=RISK_USD).trades
    t0 = time.time()
    ctrls = run_all_controls(factory, datas, specs, costs, trades, n_runs=N_CONTROL_RUNS,
                             risk_usd=RISK_USD, horizon_bars=HORIZON,
                             shuffle_blocks=(1, 5, 20), family_nulls=NULLS)
    (OUT / f"controls_{fid}.json").write_text(json.dumps(
        dict(family=fid, n_trades=len(trades),
             real_mean_R=float(sum(t.net_R for t in trades) / max(1, len(trades))),
             n_runs=N_CONTROL_RUNS, horizon_bars=HORIZON, controls=ctrls),
        indent=1, default=lambda o: None if (isinstance(o, float) and o != o) else str(o)))
    print(f"[{fid}] controls done in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    only = sys.argv[2].split(",") if len(sys.argv) > 2 else None
    if sys.argv[1] == "trials":
        phase_trials(((1.0, "base"),), only)
    elif sys.argv[1] == "stress":
        phase_trials(((2.0, "stress2x"),), only)
    elif sys.argv[1] == "controls":
        phase_controls(sys.argv[2])
    else:
        raise SystemExit("usage: run_round2.py trials|stress [M1,M2] | controls M1")
