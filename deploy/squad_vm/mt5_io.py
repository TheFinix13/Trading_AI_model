"""The only squad_vm module that touches MetaTrader5, and only through whitelists.

* ``Mt5Reader`` wraps the module with a READ-ONLY whitelist (rates, ticks, symbol and account information, book and history reads).
  It cannot send an order: ``order_send`` is not on its list, so a call raises ``ForbiddenMt5Call`` before it reaches the library.
* Orders go only through the platform ``MT5Port`` (sealed, guarded, demo-checked).
* ``connect_port`` is the single call of ``connect()``: it attaches to the terminal that is ALREADY running at the pinned path. This
  package never starts a terminal, never passes a login, a password or a server, and never calls ``initialize`` itself.

Adapted from agent_explore/deploy/explore_vm/mt5_io.py (its own copy by design, 03 section 4)."""
from __future__ import annotations

import numpy as np

from .platform_root import ensure_plat26

ensure_plat26()

from plat26.models import Bar  # noqa: E402
from plat26.mt5_guards import ForbiddenMt5Call, Mt5Unavailable, WhitelistedMt5  # noqa: E402,F401  (re-exported for callers and tests)

READ_ATTRS = frozenset({"copy_rates_from_pos", "symbol_info", "symbol_info_tick", "account_info", "terminal_info", "last_error",
                        "TIMEFRAME_H1", "TIMEFRAME_H4", "TIMEFRAME_D1",
                        # reads of the book (the preflight and the runner refuse to send orders into a terminal that already holds foreign positions)
                        "positions_get", "orders_get",
                        # the deal history, to PROVE a position closed before a record is retired
                        "history_deals_get", "DEAL_ENTRY_OUT", "DEAL_ENTRY_INOUT"})
# order_check is deliberately NOT on this list: the platform port calls it inside its own pre-send hook, on the exact request that is sent.
TF_ATTR = {"H1": "TIMEFRAME_H1", "H4": "TIMEFRAME_H4", "D1": "TIMEFRAME_D1"}


def open_raw():
    """The MetaTrader5 module (Windows only). Imported lazily so the Mac tests and the preflight's static checks never need it."""
    try:
        import MetaTrader5 as raw  # type: ignore
    except ImportError as exc:
        raise Mt5Unavailable("the MetaTrader5 package is not importable here (it is installed in the PC venv only)") from exc
    return raw


class Mt5Reader:
    def __init__(self, raw):
        self._m = WhitelistedMt5(raw, READ_ATTRS)

    def closed_bars(self, symbol: str, tf: str, n: int) -> list[Bar]:
        """The last ``n`` CLOSED bars, oldest first: position 1 skips the bar still forming. Times are the server clock read as UTC
        (Exness servers run GMT+0: an assumption the preflight's time-sync check bears on)."""
        m = self._m
        arr = m.copy_rates_from_pos(symbol, getattr(m, TF_ATTR[tf]), 1, int(n))
        if arr is None or len(arr) == 0:
            return []
        t = np.asarray(arr["time"], dtype=np.int64)
        return [Bar(i, int(t[i]), float(arr["open"][i]), float(arr["high"][i]), float(arr["low"][i]), float(arr["close"][i]),
                    float(arr["tick_volume"][i]) if "tick_volume" in arr.dtype.names else 0.0) for i in range(len(t))]

    def tick(self, symbol: str):
        return self._m.symbol_info_tick(symbol)

    def symbol_info(self, symbol: str):
        return self._m.symbol_info(symbol)

    def account_info(self):
        return self._m.account_info()

    def terminal_info(self):
        return self._m.terminal_info()

    def last_error(self):
        return self._m.last_error()

    def positions_raw(self):
        """The terminal's own answer: a list (an EMPTY list is a real empty book) or ``None`` when the call FAILED. Never turned into
        an empty list: a failed read must not look like 'nothing is open'."""
        r = self._m.positions_get()
        return None if r is None else list(r)

    def orders_raw(self):
        r = self._m.orders_get()
        return None if r is None else list(r)


def walk_inner(port):
    """port, port.inner, port.inner.inner ... down to the object that has no ``inner``."""
    p = port
    while True:
        yield p
        nxt = getattr(p, "inner", None)
        if nxt is None:
            return
        p = nxt


def find_attr(port, name: str):
    for p in walk_inner(port):
        if hasattr(p, name):
            return p
    return None


def connect_port(port) -> None:
    """THE single ``connect()``: attach the platform MT5Port to the terminal already running at the pinned path."""
    target = find_attr(port, "connect")
    if target is None:
        raise RuntimeError("no MT5Port inside this port chain")
    target.connect()


def disconnect_port(port) -> None:
    target = find_attr(port, "disconnect")
    if target is not None:
        target.disconnect()
