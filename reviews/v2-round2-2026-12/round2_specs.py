"""Round-2 instrument specs and cost table (card: preregistrations/v2_round2_2026-12-02.md).

Specs are built from the frozen Exness Standard symbol snapshot of 20 Nov 2026
(digits, contract size, lot minimum and step, swap points per lot per night) rather
than the harness placeholders. Swap points convert to price units via the symbol's
digits, then to USD per lot per night at the round-0 placeholder conversion rates,
stated in the card. Slippage stays a placeholder and is stated as such.

The crypto design series are Binance (BTCUSDT, ETHUSDT); their costs are the measured
Exness BTCUSD/ETHUSD spreads. ``write_spread_csv`` copies the measured table with those
two symbols renamed so the cost model keys match the design-series symbols. Feeds are
never mixed within one price series: Binance prices, Exness costs, disclosed.

Demo and research only. No broker code.
"""
from __future__ import annotations

import csv
from pathlib import Path

from h2026.instruments import HOURS_24_7, HOURS_FX, InstrumentSpec

FRE = Path("/Users/the1finix/Documents/GitHub/finance-research-experiments")
SYMBOLS_CSV = FRE / "reviews" / "exness_probe_2026-11-20" / "exness_symbols.csv"
SPREAD_CSV = FRE / "output" / "exness_spread_by_hour.csv"

# Round-0 placeholder conversion rates (same table the carry gate-2 audit stated).
RATES = {"USD": 1.0, "JPY": 1 / 130.0, "CHF": 1 / 0.95, "CAD": 1 / 1.35}

# study symbol -> (exness symbol, asset class, conversion, pip_size, slippage_pips)
MAP = {
    "EURUSD": ("EURUSD", "forex", "usd_quote", 0.0001, 0.2),
    "GBPUSD": ("GBPUSD", "forex", "usd_quote", 0.0001, 0.2),
    "AUDUSD": ("AUDUSD", "forex", "usd_quote", 0.0001, 0.2),
    "NZDUSD": ("NZDUSD", "forex", "usd_quote", 0.0001, 0.2),
    "USDJPY": ("USDJPY", "forex", "usd_base", 0.01, 0.2),
    "USDCHF": ("USDCHF", "forex", "usd_base", 0.0001, 0.2),
    "USDCAD": ("USDCAD", "forex", "usd_base", 0.0001, 0.2),
    "EURJPY": ("EURJPY", "forex", "fixed", 0.01, 0.2),
    "GBPJPY": ("GBPJPY", "forex", "fixed", 0.01, 0.2),
    "XAUUSD": ("XAUUSD", "metal", "usd_quote", 0.1, 0.5),
    "XAGUSD": ("XAGUSD", "metal", "usd_quote", 0.01, 0.5),
    "BTCUSDT": ("BTCUSD", "crypto", "usd_quote", 1.0, 10.0),
    "ETHUSDT": ("ETHUSD", "crypto", "usd_quote", 0.1, 1.0),
}
FX_METALS = tuple(s for s, m in MAP.items() if m[1] in ("forex", "metal"))
CRYPTOS = ("BTCUSDT", "ETHUSDT")


def build_specs() -> dict[str, InstrumentSpec]:
    rows = {r["name"]: r for r in csv.DictReader(open(SYMBOLS_CSV))}
    out: dict[str, InstrumentSpec] = {}
    for sym, (exn, klass, conv, pip, slip) in MAP.items():
        r = rows[exn + "m"]
        digits, contract = int(r["digits"]), float(r["contract_size"])
        quote = r["currency_profit"]
        fx = RATES[quote]
        point = 10.0 ** -digits

        def swap_usd(points: float) -> float:
            return points * point * contract * fx

        tick_value = contract * fx * point  # USD per tick (one point) per lot, 'fixed' mode
        out[sym] = InstrumentSpec(
            sym, klass, pip_size=pip, tick_size=point, tick_value_per_lot=tick_value,
            contract_size=contract, lot_min=float(r["volume_min"]),
            lot_step=float(r["volume_step"]), lot_max=200.0, conversion=conv,
            typical_spread_pips=float(r["spread_now"]) * point / pip or 1.0,
            slippage_pips=slip,
            swap_long_per_lot_night=swap_usd(float(r["swap_long"])),
            swap_short_per_lot_night=swap_usd(float(r["swap_short"])),
            swap_triple_weekday=None if klass == "crypto" else 2,
            hours=HOURS_24_7 if klass == "crypto" else HOURS_FX,
            source="exness_symbols_csv:2026-11-20 (slippage placeholder)")
    return out


def write_spread_csv(dest: Path) -> Path:
    """The measured spread table with BTCUSD/ETHUSD renamed to the design-series symbols."""
    rename = {"BTCUSD": "BTCUSDT", "ETHUSD": "ETHUSDT"}
    with open(SPREAD_CSV) as f:
        rows = list(csv.DictReader(f))
    fields = list(rows[0].keys())
    with open(dest, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            r = dict(r, symbol=rename.get(r["symbol"], r["symbol"]))
            w.writerow(r)
    return dest
