"""Round-2 gate 2: universe-wide cost-per-R scan. No strategy outcome is computed.

The rule this script implements was fixed in docs/v2-revival/12_ROUND2_CANDIDATES.md
(committed before this script ran): 21 symbols; horizons H4 / D1 / weekly; one R is
the median bar range at the horizon over the design span (all bars < 2025-01-01,
from each file's trusted usable-from date); cost = spread entry + spread exit (each
the all-hours median of the measured spread-by-hour table, in price units) plus the
worse-side swap (points -> price units via digits) times the holding nights
(H4: 1, D1: 3, weekly: 7). Admitted when cost per R <= 0.10.

The fresh export's per-bar spread column is reported as a cross-check only; a
current-regime median above twice the table is flagged, never silently substituted.

usage: <FRE>/.venv/bin/python cost_scan.py
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "outputs"
OUT.mkdir(exist_ok=True)

FRE = Path("/Users/the1finix/Documents/GitHub/finance-research-experiments")
TRUST = json.loads((FRE / "data_trust.json").read_text())["files"]
SPREADS = pd.read_csv(FRE / "output" / "exness_spread_by_hour.csv")
SYMBOLS = {r["name"]: r for r in csv.DictReader(
    open(FRE / "reviews" / "exness_probe_2026-11-20" / "exness_symbols.csv"))}

END = "2025-01-01"           # exclusive: the sealed span is never read
BOUND_LIMIT = 0.10
NIGHTS = {"H4": 1, "D1": 3, "W1": 7}

SQ1 = "data/mt5_squad_2026-12-02/parquet"      # first export: FX + metals
SQ2 = "data/mt5_squad2_2026-12-02/parquet"     # second export: crypto, indices, energies
BIN = "data/fetched_2026-11-20/parquet"        # Binance klines: crypto design span

# symbol -> (store folder, file symbol). Crypto ranges come from Binance per the rule.
UNIVERSE = {s: (SQ2, s) for s in
            ("US500", "USTEC", "US30", "DE30", "UK100", "USOIL", "UKOIL", "XNGUSD")}
UNIVERSE |= {s: (SQ1, s) for s in
             ("EURUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD",
              "EURJPY", "GBPJPY", "XAUUSD", "XAGUSD")}
UNIVERSE |= {"BTCUSD": (BIN, "BTCUSDT"), "ETHUSD": (BIN, "ETHUSDT")}


def trusted_frame(store: str, fsym: str, tf: str) -> pd.DataFrame:
    rel = f"finance-research-experiments/{store}/{fsym}_{tf}.parquet"
    e = TRUST[rel]
    assert e["verdict"] != "QUARANTINED", rel
    df = pd.read_parquet(FRE / store / f"{fsym}_{tf}.parquet")
    start = e["caveat"].get("usable_from") or str(df.index.min())
    return df[(df.index >= start) & (df.index < END)]


def main() -> None:
    rows = {}
    for sym, (store, fsym) in sorted(UNIVERSE.items()):
        srow = SYMBOLS[sym + "m"]
        point = 10.0 ** -int(srow["digits"])
        swap_price = {side: float(srow[side]) * point for side in ("swap_long", "swap_short")}
        worst_swap = min(swap_price.values())          # most negative; cost = abs per night

        srows = SPREADS[SPREADS.symbol == sym]
        spread = float((srows.median_spread_points * srows.point_size).median())

        fresh_rel = f"{SQ2}/{sym}_H1.parquet"
        fresh = None
        if (FRE / fresh_rel).exists():
            fp = pd.read_parquet(FRE / fresh_rel)
            if "spread" in fp.columns:
                fresh = float(fp["spread"].median()) * point

        h4 = trusted_frame(store, fsym, "H4")
        d1 = trusted_frame(store, fsym, "D1")
        units = {
            "H4": float((h4["high"] - h4["low"]).median()),
            "D1": float((d1["high"] - d1["low"]).median()),
            "W1": float((d1["high"].resample("W").max()
                         - d1["low"].resample("W").min()).dropna().median()),
        }
        per_h = {}
        for tf, unit in units.items():
            cost = 2 * spread + abs(worst_swap) * NIGHTS[tf]
            bound = cost / unit
            per_h[tf] = dict(range_unit=unit, nights=NIGHTS[tf],
                             cost_per_R=round(bound, 4),
                             spread_share=round(2 * spread / unit, 4),
                             swap_share=round(abs(worst_swap) * NIGHTS[tf] / unit, 4),
                             admitted=bool(bound <= BOUND_LIMIT))
        rows[sym] = dict(
            range_source=f"{store}/{fsym}", design_span=[str(d1.index.min())[:10],
                                                         str(d1.index.max())[:10]],
            bars=dict(H4=int(len(h4)), D1=int(len(d1))),
            spread_table=spread, spread_fresh_export=fresh,
            fresh_over_table=(round(fresh / spread, 2) if fresh and spread else None),
            fresh_flagged=bool(fresh and spread and fresh > 2 * spread),
            swap_long_price=swap_price["swap_long"], swap_short_price=swap_price["swap_short"],
            horizons=per_h)
        adm = [tf for tf, h in per_h.items() if h["admitted"]]
        print(f"{sym:7s} span {rows[sym]['design_span'][0]}..{rows[sym]['design_span'][1]}  "
              f"spread {spread:.5g}" + (f" (fresh {fresh:.5g})" if fresh else "") +
              f"  costR H4/D1/W1 = {per_h['H4']['cost_per_R']:.3f}/"
              f"{per_h['D1']['cost_per_R']:.3f}/{per_h['W1']['cost_per_R']:.3f}"
              f"  -> {','.join(adm) if adm else 'OUT everywhere'}")
    (OUT / "cost_scan.json").write_text(json.dumps(
        dict(written="2026-12-02", end_exclusive=END, bound_limit=BOUND_LIMIT,
             nights=NIGHTS, rows=rows), indent=1))
    n = sum(h["admitted"] for r in rows.values() for h in r["horizons"].values())
    print(f"\nadmitted (symbol, horizon) pairs: {n} of {3 * len(rows)}  "
          f"-> outputs/cost_scan.json")


if __name__ == "__main__":
    main()
