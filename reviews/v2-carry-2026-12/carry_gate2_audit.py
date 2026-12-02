"""Carry family gate 2: audit the actual Exness swap table before any card exists.

Reads the frozen symbol snapshot of 20 Nov 2026 (now committed on the research repo's main)
and answers one question: is there any instrument and direction where holding pays? Swap mode 1
means points of the quote currency per lot per night; conversion to USD per lot per night uses
the round-0 placeholder rates, stated in the output. Also scans every symbol in the file for a
single positive swap value. No price data is read; no strategy outcome is computed.

usage: python3 carry_gate2_audit.py
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SYMBOLS = Path("/Users/the1finix/Documents/GitHub/finance-research-experiments/reviews/"
               "exness_probe_2026-11-20/exness_symbols.csv")
RATES = {"USD": 1.0, "JPY": 1 / 130.0, "CHF": 1 / 0.95, "CAD": 1 / 1.35}
UNIVERSE = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD", "AUDUSD",
            "NZDUSD", "EURJPY", "GBPJPY", "XAUUSD", "XAGUSD"]


def main() -> None:
    rows = {r["name"]: r for r in csv.DictReader(open(SYMBOLS))}
    table, positives_universe = {}, 0
    for sym in UNIVERSE:
        r = rows[sym + "m"]
        digits, contract = int(r["digits"]), float(r["contract_size"])
        quote = r["currency_profit"]
        fx = RATES.get(quote)
        usd = {}
        for side in ("swap_long", "swap_short"):
            points = float(r[side])
            per_night_quote = points * (10.0 ** -digits) * contract
            usd[side] = round(per_night_quote * fx, 3) if fx is not None else None
        best = max(v for v in usd.values() if v is not None)
        if best > 0:
            positives_universe += 1
        table[sym] = dict(swap_long_pts=float(r["swap_long"]), swap_short_pts=float(r["swap_short"]),
                          usd_long_per_lot_night=usd["swap_long"],
                          usd_short_per_lot_night=usd["swap_short"], best_side_usd=best)

    n_pos_all = 0
    for r in rows.values():
        for side in ("swap_long", "swap_short"):
            try:
                if float(r[side]) > 0:
                    n_pos_all += 1
            except ValueError:
                pass

    out = dict(written="2026-12-02", source=str(SYMBOLS),
               conversion_rates_placeholder=RATES, universe=table,
               universe_positive_sides=positives_universe,
               all_symbols=len(rows), all_positive_swap_entries=n_pos_all,
               verdict="dead_at_gate_2" if positives_universe == 0 and n_pos_all == 0 else "proceed_to_card")
    (HERE / "carry_gate2_audit.json").write_text(json.dumps(out, indent=1))
    for s, t in table.items():
        print(f"{s}: long {t['usd_long_per_lot_night']} / short {t['usd_short_per_lot_night']} USD/lot/night")
    print(f"positive sides in universe: {positives_universe}; positive entries across all "
          f"{len(rows)} symbols: {n_pos_all}; verdict: {out['verdict']}")


if __name__ == "__main__":
    main()
