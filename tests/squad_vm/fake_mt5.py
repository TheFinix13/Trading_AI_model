"""A fake MetaTrader5 module for the Mac tests: bars revealed one at a time, ticks from the last closed bar, a book that opens and
closes positions. It is handed to the REAL platform ``MT5Port`` (through its whitelist), so the order path under test is the
production code, not a stand-in. Adapted from the explorer's test fake (its own copy by design); specs come from the bundled probe
CSV so the fake's symbol_info agrees with the catalogue."""
from __future__ import annotations

import csv
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from deploy.squad_vm.config import PINNED_TERMINAL

PROBE = Path(__file__).resolve().parents[2] / "deploy" / "squad_vm" / "data" / "exness_symbols.csv"
TF_SECONDS = {5: 300, 16385: 3600, 16388: 14400, 16408: 86400}
PRICES = {"EURUSD": 1.10, "GBPUSD": 1.25, "AUDUSD": 0.65, "NZDUSD": 0.60, "USDJPY": 150.0, "USDCHF": 0.90, "USDCAD": 1.35}
_ROWS = None


def probe_row(symbol: str) -> dict:
    global _ROWS
    if _ROWS is None:
        with open(PROBE, newline="") as fh:
            _ROWS = {r["name"]: r for r in csv.DictReader(fh)}
    return _ROWS[symbol]


def rates_array(t0: int, closes, tf_s: int, noise: float = 0.0004, seed: int = 1):
    rng = np.random.default_rng(seed)
    n = len(closes)
    dt = np.dtype([("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"), ("tick_volume", "i8")])
    a = np.zeros(n, dtype=dt)
    c = np.asarray(closes, dtype=float)
    o = np.concatenate([[c[0]], c[:-1]])
    a["time"] = t0 + tf_s * np.arange(n)
    a["open"], a["close"] = o, c
    a["high"] = np.maximum(o, c) + np.abs(rng.normal(0, noise, n))
    a["low"] = np.minimum(o, c) - np.abs(rng.normal(0, noise, n))
    a["tick_volume"] = 100
    return a


class FakeMT5:
    TIMEFRAME_M5, TIMEFRAME_H1, TIMEFRAME_H4, TIMEFRAME_D1 = 5, 16385, 16388, 16408
    POSITION_TYPE_BUY, ORDER_TYPE_BUY, ORDER_TYPE_SELL = 0, 0, 1
    TRADE_ACTION_DEAL, TRADE_ACTION_SLTP, TRADE_RETCODE_DONE = 1, 2, 10009
    ORDER_TIME_GTC, ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 0, 1, 2
    DEAL_ENTRY_OUT, DEAL_REASON_SL, DEAL_REASON_TP, DEAL_REASON_SO = 1, 4, 5, 6
    DEAL_ENTRY_INOUT = 2
    DEAL_ENTRY_IN, DEAL_TYPE_BALANCE, TRADE_ACTION_REMOVE, ACCOUNT_MARGIN_MODE_RETAIL_HEDGING = 0, 2, 8, 2

    def __init__(self, series: dict, *, login=7412345002, server="Exness-MT5Trial9", trade_mode=0, balance=1000.0, path=PINNED_TERMINAL,
                 spread_points=10, tick_time_offset=0.0):
        self.series, self.cursor = series, {}
        self.account = dict(login=login, server=server, trade_mode=trade_mode, margin_mode=2, balance=balance, equity=balance,
                            margin=0.0, margin_free=balance, leverage=200, currency="USD")
        self.path, self.spread_points, self.tick_time_offset = path, spread_points, tick_time_offset
        self.data_path = path.rsplit("\\", 1)[0]
        self.pending = []
        self.positions_none = self.orders_none = False
        self.deals_none = False
        self.identifier_offset = 0
        self.calls, self.sent, self.positions, self.deals, self._next = [], [], [], [], 1000
        self.margin_calls = []
        self.checks, self.check_retcode = [], 0
        self.visible = True
        self.tick_value_scale = 1.0
        self.drift, self._ticks = 0.0, 0
        self.on_check = None
        self.check_comment = "Done"
        self.fixed_tick_time = None
        for (_, tf) in series:
            self.cursor.setdefault(tf, 0)

    # ---- time
    def set_cursor(self, tf, n):
        self.cursor[tf] = n

    def advance(self, tf, k=1):
        self.cursor[tf] += k

    # ---- lifecycle
    def initialize(self, *a, **k):
        self.calls.append(("initialize", a, k))
        return True

    def shutdown(self):
        self.calls.append(("shutdown",))

    def last_error(self):
        return (1, "ok")

    def terminal_info(self):
        return SimpleNamespace(connected=True, path=self.path, data_path=self.data_path, trade_allowed=True)

    def account_info(self):
        return SimpleNamespace(**self.account)

    # ---- market data
    def _last_close(self, symbol):
        base = symbol[:-1] if symbol.endswith("m") else symbol
        for (s, tf), a in self.series.items():
            if s == symbol and self.cursor[tf] > 0:
                return float(a["close"][self.cursor[tf] - 1]), int(a["time"][self.cursor[tf] - 1]) + TF_SECONDS[tf]
        return PRICES.get(base, 1.0), 1_700_000_000

    def copy_rates_from_pos(self, symbol, tf, pos, count):
        a = self.series.get((symbol, tf))
        if a is None:
            return None
        end = self.cursor[tf] - (pos - 1)
        lo = max(0, end - count)
        return a[lo:end].copy()

    def symbol_info_tick(self, symbol):
        px, t = self._last_close(symbol)
        self._ticks += 1
        px = px + self.drift * self._ticks
        sp = self.spread_points * 10 ** -int(float(probe_row(symbol)["digits"]))
        t = self.fixed_tick_time if self.fixed_tick_time is not None else t
        return SimpleNamespace(time=t + self.tick_time_offset, bid=px, ask=px + sp)

    def symbol_info(self, symbol):
        try:
            r = probe_row(symbol)
        except KeyError:
            return None
        digits, contract = int(float(r["digits"])), float(r["contract_size"])
        point = 10.0 ** -digits
        prof = r["currency_profit"]
        to_usd = 1.0 if prof == "USD" else (1.0 / PRICES["USD" + prof] if "USD" + prof in PRICES else 1.0)
        return SimpleNamespace(name=symbol, digits=digits, point=point, trade_tick_size=point,
                               trade_tick_value=contract * point * to_usd * self.tick_value_scale,
                               trade_contract_size=contract, volume_min=float(r["volume_min"]), volume_step=float(r["volume_step"]),
                               volume_max=100.0, swap_long=float(r["swap_long"]), swap_short=float(r["swap_short"]),
                               swap_mode=int(float(r["swap_mode"])), swap_rollover3days=3, trade_mode=4,
                               currency_base=r["currency_base"], currency_profit=prof, currency_margin=r["currency_base"],
                               trade_stops_level=0, description=r["description"], filling_mode=2, visible=self.visible)

    # ---- the book
    def orders_get(self, **k):
        if self.orders_none:
            return None
        return list(self.pending)

    def positions_get(self, **k):
        if self.positions_none:
            return None
        if "ticket" in k and k["ticket"] is not None:
            return [p for p in self.positions if p.ticket == k["ticket"]]
        return list(self.positions)

    def history_deals_get(self, **k):
        if self.deals_none:
            return None
        return [d for d in self.deals if k.get("position") in (None, d.position_id)]

    def order_calc_margin(self, action, symbol, volume, price):
        self.margin_calls.append((action, symbol, volume, price))
        r = probe_row(symbol)
        return float(volume) * float(r["contract_size"]) * float(price) / 200.0

    def order_send(self, req):
        self.sent.append(dict(req))
        if req["action"] == self.TRADE_ACTION_DEAL and "position" not in req:
            self._next += 1
            self.positions.append(SimpleNamespace(ticket=self._next, symbol=req["symbol"], type=req["type"], volume=req["volume"],
                                                  price_open=req["price"], sl=req["sl"], tp=req["tp"], time=1_700_000_000 + self._next,
                                                  swap=0.0, comment=req["comment"], identifier=self._next + self.identifier_offset,
                                                  magic=int(req.get("magic", 0))))
            self.deals.append(SimpleNamespace(position_id=self._next + self.identifier_offset, entry=self.DEAL_ENTRY_IN,
                                              magic=int(req.get("magic", 0)), reason=0, volume=req["volume"], price=req["price"],
                                              profit=0.0, swap=0.0, commission=0.0, fee=0.0, time=1_700_000_000 + self._next))
            return SimpleNamespace(retcode=self.TRADE_RETCODE_DONE, price=req["price"], order=self._next)
        if req["action"] == self.TRADE_ACTION_DEAL:
            p = next(x for x in self.positions if x.ticket == req["position"])
            self.positions.remove(p)
            self.deals.append(SimpleNamespace(position_id=p.ticket, entry=self.DEAL_ENTRY_OUT, reason=0, volume=req["volume"],
                                              price=req["price"], profit=0.0, swap=0.0, commission=0.0, fee=0.0, time=1_700_000_000))
            return SimpleNamespace(retcode=self.TRADE_RETCODE_DONE, price=req["price"], order=p.ticket)
        for p in self.positions:
            if p.ticket == req.get("position"):
                p.sl, p.tp = req["sl"], req["tp"]
        return SimpleNamespace(retcode=self.TRADE_RETCODE_DONE, price=0.0, order=0)

    def order_check(self, req):
        self.checks.append(dict(req))
        if self.on_check is not None:
            self.on_check(req)
        return SimpleNamespace(retcode=self.check_retcode, comment=self.check_comment)

    def stop_out(self, ticket, price):
        p = next(x for x in self.positions if x.ticket == ticket)
        self.positions.remove(p)
        self.deals.append(SimpleNamespace(position_id=ticket, entry=self.DEAL_ENTRY_OUT, reason=self.DEAL_REASON_SL, volume=p.volume,
                                          price=price, profit=-3.5, swap=0.0, commission=0.0, fee=0.0, time=1_700_000_100))

    @property
    def n_orders(self):
        return len(self.sent)
