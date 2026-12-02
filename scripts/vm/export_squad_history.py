"""READ-ONLY history export from the Squad's own pinned terminal (C:\\MT5-SQUAD\\terminal64.exe) on the PC.

Pulls H1 (full depth), H4 and D1 bars for the round-1 universe over ``copy_rates_range`` ONLY — no order function, no settings
write, no login change. The terminal path is a constant: if another terminal answers, the export aborts. Output is one CSV per
symbol and timeframe plus a manifest (counts, first/last bar, server, no login number anywhere), which the Mac-side ingest turns
into parquet and registers in the research repo's data_trust pipeline.

Run on the PC:  python export_squad_history.py --out C:\\Users\\fiyin\\squad_export
The terminal may be launched by the call if it is not already running; it logs in with its OWN saved account (the one saved login
rule) and is left open afterwards.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

PINNED_TERMINAL = r"C:\MT5-SQUAD\terminal64.exe"
PINNED_FOLDER = r"C:\MT5-SQUAD"

SYMBOLS = ("EURUSD", "GBPUSD", "USDCAD", "USDCHF", "AUDUSD", "NZDUSD", "USDJPY",
           "XAUUSD", "XAGUSD", "EURJPY", "GBPJPY")
SUFFIX = "m"
# timeframe -> (mt5 constant name, earliest year to ask for, chunk years per request)
PLAN = {"H1": ("TIMEFRAME_H1", 2008, 1), "H4": ("TIMEFRAME_H4", 2005, 2), "D1": ("TIMEFRAME_D1", 2000, 10)}


def norm(p: str) -> str:
    return (p or "").replace("/", "\\").rstrip("\\").lower()


def fetch(mt5, symbol: str, tf_const: int, start_year: int, chunk_years: int) -> list[tuple]:
    """Chunked ``copy_rates_range`` calls, oldest first, de-duplicated on the bar time."""
    now = datetime.now(timezone.utc)
    rows: dict[int, tuple] = {}
    t0 = datetime(start_year, 1, 1, tzinfo=timezone.utc)
    while t0 < now:
        t1 = min(datetime(t0.year + chunk_years, 1, 1, tzinfo=timezone.utc), now + timedelta(days=2))
        rates = mt5.copy_rates_range(symbol, tf_const, t0, t1)
        if rates is not None:
            for r in rates:
                t = int(r["time"])
                rows[t] = (t, float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
                           int(r["tick_volume"]), int(r["spread"]), int(r["real_volume"]))
        t0 = datetime(t0.year + chunk_years, 1, 1, tzinfo=timezone.utc)
        time.sleep(0.05)
    return [rows[t] for t in sorted(rows)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--symbols", nargs="+", default=list(SYMBOLS))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    import MetaTrader5 as mt5
    if not mt5.initialize(path=PINNED_TERMINAL, timeout=90_000):
        print(f"ABORT: cannot attach to {PINNED_TERMINAL}: {mt5.last_error()}")
        return 2
    try:
        ti = mt5.terminal_info()
        if ti is None or norm(ti.path) != norm(PINNED_FOLDER):
            print(f"ABORT: the terminal that answered is at '{getattr(ti, 'path', None)}', not {PINNED_FOLDER}; nothing exported")
            return 2
        acct = mt5.account_info()
        if acct is None:
            print("ABORT: the terminal has no logged-in account (log in once by hand, then rerun)")
            return 2
        if acct.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
            print("ABORT: the account is not a demo account; this export only ever runs against the Squad demo")
            return 2
        manifest = {"exported_at": datetime.now(timezone.utc).isoformat(), "terminal_path": ti.path,
                    "server": acct.server, "company": acct.company, "currency": acct.currency,
                    "demo": True, "suffix": SUFFIX, "files": {}}
        for base in a.symbols:
            sym = base + SUFFIX
            if not mt5.symbol_select(sym, True):
                manifest["files"][sym] = {"error": f"symbol_select failed: {mt5.last_error()}"}
                print(f"{sym}: NOT AVAILABLE ({mt5.last_error()})")
                continue
            for tf, (const_name, year, chunk) in PLAN.items():
                rows = fetch(mt5, sym, getattr(mt5, const_name), year, chunk)
                name = f"{base}_{tf}.csv"
                with open(os.path.join(a.out, name), "w", newline="") as fh:
                    w = csv.writer(fh)
                    w.writerow(["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"])
                    w.writerows(rows)
                info = {"rows": len(rows),
                        "first_utc": datetime.fromtimestamp(rows[0][0], tz=timezone.utc).isoformat() if rows else None,
                        "last_utc": datetime.fromtimestamp(rows[-1][0], tz=timezone.utc).isoformat() if rows else None}
                manifest["files"][name] = info
                print(f"{sym} {tf}: {info['rows']} bars  {info['first_utc']} .. {info['last_utc']}")
        with open(os.path.join(a.out, "manifest.json"), "w") as fh:
            json.dump(manifest, fh, indent=1, sort_keys=True)
        print(f"manifest: {os.path.join(a.out, 'manifest.json')}")
        return 0
    finally:
        mt5.shutdown()                                  # detaches this script; the terminal itself stays open


if __name__ == "__main__":
    sys.exit(main())
