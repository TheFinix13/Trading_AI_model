"""Runner for v2 edge-search round 1 (card: preregistrations/v2_round1_2026-12-02.md).

    python run_round1.py trials [S1,S2]   # base-cost trials, prefix-parity gate, no controls
    python run_round1.py stress [S1,S2]   # the same at 2x spread and slippage
    python run_round1.py controls S1      # nulls and capped controls for one family

Spans: 2015-01-01 to 2024-12-31 only (XAUUSD from 2017-02-27 via the loader rule). The sealed
span (2025-01-01 onward) is never requested by this script. Demo and research only. No broker code.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import round1_strategies as RS

from h2026 import CausalityError, CostModel, Ledger, run_study
from h2026.controls import run_all_controls
from h2026.data import load_bars
from h2026.engine import run_engine
from h2026.instruments import DEFAULT_SPECS

HERE = Path(__file__).resolve().parent
OUT = HERE / "outputs"
OUT.mkdir(exist_ok=True)
(HERE / "ledger").mkdir(exist_ok=True)
LEDGER = Ledger(HERE / "ledger" / "trials.jsonl")

FRE = Path("/Users/the1finix/Documents/GitHub/finance-research-experiments")
V1_DATA = Path("/Users/the1finix/Documents/GitHub/multi-pair-trading-agent/data/parquet")
SPREADS = FRE / "output" / "exness_spread_by_hour.csv"

STUDY = "v2-round1-2026-12-02"
START, END = "2015-01-01", "2024-12-31"
RISK_USD = 100.0
N_CONTROL_RUNS = 100

PATHS = {
    "EURUSD": V1_DATA / "EURUSD_H1.parquet",
    "GBPUSD": FRE / "data" / "merged_2026-12-02" / "parquet" / "GBPUSD_H1.parquet",
    "XAUUSD": FRE / "data" / "mt5_squad_2026-12-02" / "parquet" / "XAUUSD_H1.parquet",
}
SPECS = {s: DEFAULT_SPECS[s] for s in PATHS}

FAMILIES = {
    "S1": dict(factory=lambda d: RS.SessionBreakout1R(), strategy_id="round1_session_1r"),
    "S2": dict(factory=lambda d: RS.RegimeGatedSession(), strategy_id="round1_session_1r_regime"),
}
HORIZON = 16
NULLS = {"sign_flip": "sign_flip", "vol_matched_shuffle": "vol_matched_shuffle"}


def base_costs() -> CostModel:
    return CostModel.from_exness_csv(SPREADS, specs=SPECS)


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
                                card="v2_round1_2026-12-02.md", span=[START, END]),
                    factory=f["factory"], paths=PATHS, timeframe="H1",
                    ledger=LEDGER, costs=c, specs=SPECS, risk_usd=RISK_USD,
                    start=START, end=END, run_controls=False, note=f"{fid} {label}")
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
    f = FAMILIES[fid]
    costs = base_costs()
    datas = {s: load_bars(p, s, "H1", ledger=LEDGER, study_id=STUDY, start=START, end=END)
             for s, p in PATHS.items()}
    trades = []
    for s, d in datas.items():
        trades += run_engine(d, f["factory"](d), SPECS[s], costs, risk_usd=RISK_USD).trades
    t0 = time.time()
    ctrls = run_all_controls(f["factory"], datas, SPECS, costs, trades, n_runs=N_CONTROL_RUNS,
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
        raise SystemExit("usage: run_round1.py trials|stress [S1,S2] | controls S1")
