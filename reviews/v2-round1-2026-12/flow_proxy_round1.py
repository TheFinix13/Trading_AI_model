"""Flow-proxy measurement study (card section 8; registers no trial and no rule).

Per instrument, design span only: Spearman rank correlation between the Asian-session signed
tick-volume imbalance and the London move.

  imbalance(day) = sum over 00-06 UTC bars of volume * sign(close - open), / total volume
  london(day)    = (close of the last bar opening before 20:00 UTC - open of the 07:00 bar),
                   in units of that day's Asian range

Days need at least 5 range bars and a 07:00 UTC bar. Output: outputs/flow_proxy_round1.json.
Nothing here may trade without a future card.

usage: PYTHONPATH=<FRE>/harness2026 python flow_proxy_round1.py
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

HERE = Path(__file__).resolve().parent
OUT = HERE / "outputs"
FRE = Path("/Users/the1finix/Documents/GitHub/finance-research-experiments")
V1_DATA = Path("/Users/the1finix/Documents/GitHub/multi-pair-trading-agent/data/parquet")
END = "2025-01-01"   # exclusive; the sealed span is never read

FILES = {
    "EURUSD": (V1_DATA / "EURUSD_H1.parquet", "2015-01-01"),
    "GBPUSD": (FRE / "data" / "merged_2026-12-02" / "parquet" / "GBPUSD_H1.parquet", "2015-01-01"),
    "XAUUSD": (FRE / "data" / "mt5_squad_2026-12-02" / "parquet" / "XAUUSD_H1.parquet", "2017-03-01"),
}


def per_day(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for day, g in df.groupby(df.index.date):
        h = g.index.hour
        asian = g[h <= 6]
        if len(asian) < 5:
            continue
        rng = asian.high.max() - asian.low.min()
        if not rng > 0:
            continue
        o7 = g[h == 7]
        london = g[(h >= 7) & (h < 20)]
        if o7.empty or london.empty:
            continue
        sign = np.sign(asian.close - asian.open)
        vol = asian.volume.sum()
        if not vol > 0:
            continue
        rows.append(dict(day=str(day),
                         imbalance=float((asian.volume * sign).sum() / vol),
                         london=float((london.close.iloc[-1] - o7.open.iloc[0]) / rng)))
    return pd.DataFrame(rows)


def main() -> None:
    out = {}
    for sym, (path, start) in FILES.items():
        df = pd.read_parquet(path)
        df = df[(df.index >= start) & (df.index < END)]
        d = per_day(df)
        rho, p = spearmanr(d.imbalance, d.london)
        rho_abs, p_abs = spearmanr(d.imbalance.abs(), d.london.abs())
        out[sym] = dict(days=int(len(d)), rho_direction=round(float(rho), 4),
                        p_direction=round(float(p), 6),
                        rho_magnitude=round(float(rho_abs), 4),
                        p_magnitude=round(float(p_abs), 6))
        print(f"{sym}: {len(d)} days  direction rho={rho:+.4f} (p={p:.4f})  "
              f"magnitude rho={rho_abs:+.4f} (p={p_abs:.4f})")
    (OUT / "flow_proxy_round1.json").write_text(json.dumps(
        dict(written="2026-12-02", measurement_only=True,
             note="Spearman rank correlations; direction = signed imbalance vs signed London move "
                  "in range units; magnitude = |imbalance| vs |move|. No rule, no trial.",
             rows=out), indent=1))
    print("written outputs/flow_proxy_round1.json")


if __name__ == "__main__":
    main()
