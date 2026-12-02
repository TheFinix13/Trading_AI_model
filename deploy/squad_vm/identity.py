"""Read the account and the terminal from the terminal ITSELF, and refuse everything that is not the Squad's own demo.

Adapted from agent_explore/deploy/explore_vm/identity.py (its own copy by design, 03 section 4) with the four-login refuse list:
the Squad's expected login plus the v1, explorer and real logins from the environment (03 section 3)."""
from __future__ import annotations

import os

from .platform_root import ensure_plat26

ensure_plat26()

from plat26.mt5_guards import DEMO_SERVER_PATTERNS, norm_path  # noqa: E402

ACCOUNT_MARGIN_MODE_RETAIL_HEDGING = 2                # MetaTrader5 ACCOUNT_MARGIN_MODE_RETAIL_HEDGING (0 is retail netting, 1 exchange)


def position_id(p) -> int:
    """The number this package keys a terminal position by: its immutable MT5 position IDENTIFIER (the ticket when the terminal gives
    none). The platform adapter names positions the same way."""
    v = getattr(p, "identifier", None)
    return int(v) if v else int(p.ticket)


def identity_problem(reader, expected_login: int, refuse_logins: tuple[int, ...], terminal_path: str) -> str | None:
    """Read the account and the terminal from the terminal ITSELF. None when it is the Squad demo account in the pinned terminal;
    else a code. ``refuse_logins`` is (v1, explorer, real): each gets its own code so the alert says WHICH wrong account it found."""
    try:
        a, t = reader.account_info(), reader.terminal_info()
    except Exception:
        return "identity_unreadable"
    if a is None or t is None:
        return "identity_unreadable"
    if int(getattr(a, "trade_mode", -1)) != 0:
        return "account_not_demo"
    if not any(p.match(str(getattr(a, "server", ""))) for p in DEMO_SERVER_PATTERNS):
        return "server_not_demo_trial"
    login = int(getattr(a, "login", 0) or 0)
    names = ("login_is_v1", "login_is_explorer", "login_is_real")
    for name, bad in zip(names, refuse_logins):
        if login == int(bad):
            return name
    if login != int(expected_login):
        return "login_not_expected"
    if not getattr(t, "connected", False):
        return "terminal_not_connected"
    tp = str(getattr(t, "path", "") or "")
    if norm_path(tp) != norm_path(terminal_path) and norm_path(os.path.join(tp, "terminal64.exe")) != norm_path(terminal_path):
        return "terminal_path_mismatch"
    if int(getattr(a, "margin_mode", -1)) != ACCOUNT_MARGIN_MODE_RETAIL_HEDGING:          # a netting account merges positions: ownership could not be proved
        return "account_not_hedging"
    return None
