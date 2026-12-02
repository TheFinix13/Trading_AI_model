"""Pre-card data audit for round 1 (gate 2; no strategy outcome is computed here).

For the three candidate instruments it records, design span only (never a bar past 2024-12-31):
  - the data_trust.json entry (sha256, verdict, caveats) of the exact file the runner will load;
  - bar counts and spans actually usable;
  - the median Asian-session range (00..06 UTC, days with at least 5 range bars) in price units;
  - the median 07..09 UTC and 20 UTC spreads from the measured Exness hourly spread table;
  - the spread-only cost bound per R: (entry spread + exit spread) / median range. The stop is
    always at least one range height, so this is an upper bound on the spread cost in R units.

The cost-selector rule fixed in the card reads this table: an instrument enters the round-1
universe only when its spread-only bound is at or below 0.10 R. Forward returns are not touched.

usage: PYTHONPATH=<FRE>/harness2026 python audit_round1.py
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "outputs"
OUT.mkdir(exist_ok=True)

FRE = Path("/Users/the1finix/Documents/GitHub/finance-research-experiments")
V1_DATA = Path("/Users/the1finix/Documents/GitHub/multi-pair-trading-agent/data/parquet")
TRUST = json.loads((FRE / "data_trust.json").read_text())["files"]
SPREADS = pd.read_csv(FRE / "output" / "exness_spread_by_hour.csv")

END = "2025-01-01"           # exclusive: the sealed span is never read
BOUND_LIMIT = 0.10

FILES = {
    "EURUSD": (V1_DATA / "EURUSD_H1.parquet",
               "multi-pair-trading-agent/data/parquet/EURUSD_H1.parquet", "2015-01-01"),
    "GBPUSD": (FRE / "data" / "merged_2026-12-02" / "parquet" / "GBPUSD_H1.parquet",
               "finance-research-experiments/data/merged_2026-12-02/parquet/GBPUSD_H1.parquet",
               "2015-01-01"),
    "XAUUSD": (FRE / "data" / "mt5_squad_2026-12-02" / "parquet" / "XAUUSD_H1.parquet",
               "finance-research-experiments/data/mt5_squad_2026-12-02/parquet/XAUUSD_H1.parquet",
               "2017-03-01"),
}


def spread_price(sym: str, hours: list[int]) -> float:
    r = SPREADS[SPREADS.symbol == sym]
    sel = r[r.hour_utc.isin(hours)]
    return float((sel.median_spread_points * sel.point_size).median())


def main() -> None:
    rows = {}
    for sym, (path, rel, start) in FILES.items():
        e = TRUST[rel]
        df = pd.read_parquet(path)
        df = df[(df.index >= start) & (df.index < END)]
        hours = df.index.hour
        asian = df[hours <= 6]
        g = asian.groupby(asian.index.date)
        per_day = (g["high"].max() - g["low"].min())[g.size() >= 5]
        rng = float(per_day.median())
        ent, ext = spread_price(sym, [7, 8, 9]), spread_price(sym, [20])
        bound = (ent + ext) / rng
        rows[sym] = dict(
            file=rel, sha256=e["sha256"], verdict=e["verdict"], caveat=e["caveat"],
            bars_used=int(len(df)), span=[str(df.index.min()), str(df.index.max())],
            days_with_range=int(len(per_day)), median_asian_range=rng,
            spread_entry_0709=ent, spread_exit_20=ext,
            spread_bound_R=round(bound, 4),
            in_universe=bool(bound <= BOUND_LIMIT))
        print(f"{sym}: {len(df)} bars {rows[sym]['span'][0][:10]}..{rows[sym]['span'][1][:10]}  "
              f"range={rng:.5g}  spreads {ent:.5g}/{ext:.5g}  bound={bound:.4f} R  "
              f"{'IN' if rows[sym]['in_universe'] else 'OUT'}")
    (OUT / "data_audit_round1.json").write_text(json.dumps(
        dict(written="2026-12-02", end_exclusive=END, bound_limit=BOUND_LIMIT, rows=rows), indent=1))
    print("written outputs/data_audit_round1.json")


if __name__ == "__main__":
    main()
