"""The Squad's deploy gate: the LAST stop before the platform adapter, for entries only.

Everything an entry must pass here, in order, each with its own refusal code (the platform engine journals the code):

1. the KILL file is absent;
2. the terminal still reports the Squad demo (full login, demo trial server, hedging, pinned path) — the four-login refuse list;
3. the account is sane: balance within the hard cap (a too-big account is the WRONG account) and above the minimum;
4. a signed, unexpired approval clears the ``squad`` sleeve (public-key verify on every read);
5. an orders run was armed in the environment (``SQUAD_ALLOW_ORDERS``); the default is a dry run;
6. a daily-cap slot is reserved (append-only ledger under a file lock), committed on success and released on a refusal.

Exits and protective modifies pass the identity check only: closing a position or tightening a stop is never blocked by the cap, the
approval or the kill file (the kill file ASKS for exits).

Below this gate the platform adapter re-checks identity before and after ``order_send``, writes the order-in-doubt marker, and runs
``order_check`` on the exact final request inside its pre-send hook. This gate adds the Squad's own rules; it replaces nothing.
"""
from __future__ import annotations

import uuid
from typing import Callable

from .platform_root import ensure_plat26

ensure_plat26()

from plat26.models import OrderRequest, OrderResult  # noqa: E402
from plat26.port import BrokerPort  # noqa: E402

from .approvals import SignedApprovals  # noqa: E402
from .book import snapshot, squad_of  # noqa: E402
from .caps import CapLedger  # noqa: E402
from .config import ALLOW_ORDERS_VALUE, ENV_ALLOW_ORDERS, SquadConfig  # noqa: E402
from .identity import identity_problem  # noqa: E402

SLEEVE_ID = "squad"

# Result codes from the platform adapter after which an order MAY exist even though ok is False: "position_unidentified" is an
# ACCEPTED order whose position could not be pinned (the adapter stops and writes the order-in-doubt marker), and "retcode_?" is
# order_send returning None (the terminal may have sent before dying). Their cap slots are committed, never released.
AMBIGUOUS_SEND_CODES = frozenset({"position_unidentified", "retcode_?"})


class SquadGatePort(BrokerPort):
    is_demo = True

    def __init__(self, inner: BrokerPort, reader, *, cfg: SquadConfig, env: dict,
                 expected_login: int, refuse_logins: tuple[int, int, int],
                 approvals: SignedApprovals, cap: CapLedger, alerts, clock,
                 kill_exists: Callable[[], bool], send_orders: bool):
        self.inner, self.reader, self.cfg, self.env = inner, reader, cfg, dict(env)
        self.expected_login, self.refuse_logins = int(expected_login), tuple(int(x) for x in refuse_logins)
        self.approvals, self.cap, self.alerts, self.clock = approvals, cap, alerts, clock
        self.kill_exists, self.send_orders = kill_exists, bool(send_orders)
        self.refusals: list[tuple[str, str]] = []          # (code, client_id), for the runner's cycle report
        self.entries_blocked: str | None = None            # set by the runner (e.g. an unprotected position was found): entries refuse, exits pass

    # ------------------------------------------------------------------ helpers
    def _identity(self) -> str | None:
        return identity_problem(self.reader, self.expected_login, self.refuse_logins, self.cfg.terminal_path)

    def _refuse(self, req: OrderRequest, code: str, message: str) -> OrderResult:
        self.refusals.append((code, req.client_id))
        return OrderResult(False, code, message, client_id=req.client_id)

    # ------------------------------------------------------------------ orders
    def place(self, req: OrderRequest) -> OrderResult:
        if req.sleeve_id != SLEEVE_ID:
            return self._refuse(req, "gate_unknown_sleeve", f"this gate clears only the '{SLEEVE_ID}' sleeve")
        if self.kill_exists():
            return self._refuse(req, "gate_kill_file", "the kill file is present: no new entries")
        if self.entries_blocked:
            return self._refuse(req, "gate_entries_blocked", self.entries_blocked)
        bad = self._identity()
        if bad:
            self.alerts.alert("critical", f"gate_{bad}", "entry refused: the terminal is not the Squad demo")
            return self._refuse(req, f"gate_{bad}", "account, server, trade mode or terminal is not the Squad demo")
        # the gate's OWN exposure check, independent of the platform engine's sizing reads (Sol review, final pass): the platform
        # engine's internal positions() calls inherit the adapter's failed-read-becomes-empty conversion, so an engine that sized
        # an entry against a falsely empty book must be caught HERE, from one verified snapshot. A failed read refuses; a Squad
        # position already on the symbol refuses (one position per sleeve and symbol is both engines' rule); more open Squad
        # positions than traded symbols refuses outright.
        book = snapshot(self.reader)
        try:
            orders_ok = self.reader.orders_raw() is not None
        except Exception:                                               # noqa: BLE001
            orders_ok = False
        if book is None or not orders_ok:
            self.alerts.alert("critical", "gate_book_unreadable", "positions or pending orders could not be read: entry refused")
            return self._refuse(req, "gate_book_unreadable", "the position book could not be read; exposure is unknown")
        mine = squad_of(book)
        if any(p.symbol == req.symbol for p in mine):
            self.alerts.alert("critical", "gate_position_exists",
                              f"an entry on {req.symbol} was asked for while a Squad position is already open on it")
            return self._refuse(req, "gate_position_exists", "one position per symbol: the Squad already holds this symbol")
        if len(mine) >= len(self.cfg.symbols):
            self.alerts.alert("critical", "gate_max_open",
                              f"{len(mine)} Squad positions are open, the maximum for {len(self.cfg.symbols)} traded symbols")
            return self._refuse(req, "gate_max_open", "the Squad already holds its maximum number of positions")
        try:
            acct = self.inner.account()
        except Exception as exc:                                        # noqa: BLE001 — a failed read refuses the entry, never guesses
            return self._refuse(req, "gate_account_unreadable", f"{type(exc).__name__}: {exc}")
        if acct.balance > self.cfg.balance_cap_usd + 1e-9:
            self.alerts.alert("critical", "gate_balance_above_cap",
                              f"balance {acct.balance:.2f} USD is above the {self.cfg.balance_cap_usd:.0f} cap: wrong account?")
            return self._refuse(req, "gate_balance_above_cap", "the account is larger than the Squad demo is allowed to be")
        if acct.balance < self.cfg.min_balance_usd:
            return self._refuse(req, "gate_balance_too_small", "the balance is below the configured minimum")
        why = self.approvals.tainted()
        if why:
            self.alerts.alert("critical", "gate_approval_tainted", why)
            return self._refuse(req, "gate_approval_tainted", why)
        if not self.approvals.cleared(SLEEVE_ID):
            return self._refuse(req, "gate_not_approved", "no valid signed approval clears the squad sleeve")
        if self.send_orders and self.env.get(ENV_ALLOW_ORDERS) != ALLOW_ORDERS_VALUE:
            return self._refuse(req, "gate_orders_not_armed", f"{ENV_ALLOW_ORDERS} is not set to its confirmation value")
        rid = f"{req.client_id}-{uuid.uuid4().hex[:8]}"
        if not self.cap.reserve(rid):
            self.alerts.alert("warn", "gate_daily_cap", f"daily order cap {self.cap.cap} reached; entry refused")
            return self._refuse(req, "gate_daily_cap", "the day's order cap is reached")
        try:
            res = self.inner.place(req)
        except Exception as exc:                            # noqa: BLE001 — an exception AFTER order_send (the adapter's post-send
            # identity check can raise) means the order MAY exist: the slot stays spent. A reservation is never released on doubt.
            self.alerts.alert("critical", "gate_send_ambiguous",
                              f"place raised {type(exc).__name__}: the order may exist; the cap slot stays spent")
            raise
        if res.ok or res.code in AMBIGUOUS_SEND_CODES:
            # ok: the order exists. Ambiguous: the broker accepted (or may have accepted) an order the adapter could not pin to a
            # position — it counts against the cap exactly like a sent order, never freeing a slot a real order is using.
            self.cap.commit(rid)
            if not res.ok:
                self.alerts.alert("critical", "gate_send_ambiguous", f"{res.code}: {res.message[:150]}")
        else:
            self.cap.release(rid)                           # a definite pre-send veto or an explicit broker rejection: nothing was sent
        return res

    # exits and protective modifies: identity only, never the cap or the approval
    def close(self, ticket: int) -> OrderResult:
        bad = self._identity()
        if bad:
            return OrderResult(False, f"gate_{bad}", "refusing to touch a terminal that is not the Squad demo", ticket=ticket)
        return self.inner.close(ticket)

    def modify(self, ticket: int, stop=None, target=None) -> OrderResult:
        bad = self._identity()
        if bad:
            return OrderResult(False, f"gate_{bad}", "refusing to touch a terminal that is not the Squad demo", ticket=ticket)
        return self.inner.modify(ticket, stop, target)

    # ------------------------------------------------------------------ reads pass through
    def positions(self):
        return self.inner.positions()

    def quote(self, symbol: str):
        return self.inner.quote(symbol)

    def account(self):
        return self.inner.account()

    def poll_events(self):
        return self.inner.poll_events()

    def balance_operations(self):
        return self.inner.balance_operations()

    def closed_deals(self, since_ts: float):
        return self.inner.closed_deals(since_ts)

    def cancel_pending(self) -> int:
        return self.inner.cancel_pending()

    def calc_margin(self, symbol: str, side: int, lots: float, price: float):
        inner = getattr(self.inner, "calc_margin", None)
        return inner(symbol, side, lots, price) if callable(inner) else None

    @property
    def magic(self):
        return getattr(self.inner, "magic", None)

    @property
    def history_error(self):
        return getattr(self.inner, "history_error", None)


class DryRunPort(BrokerPort):
    """Stands between the gate and the platform port in a dry run: ``place``, ``close`` and ``modify`` record what WOULD be sent and
    send nothing; reads go through. The platform port's own ``place`` is additionally disabled on the instance by the runner, so no
    code path can reach ``order_send`` in this mode."""
    is_demo = True

    def __init__(self, real: BrokerPort, journal, clock):
        self.inner, self.journal, self.clock = real, journal, clock
        self.would_send: list[OrderRequest] = []
        self.would_close: list[int] = []

    def place(self, req: OrderRequest) -> OrderResult:
        self.would_send.append(req)
        self.journal.append("order_intent", {"sleeve_id": req.sleeve_id, "symbol": req.symbol, "side": req.side,
                                             "lot": float(req.lots), "risk_usd": float(req.risk_usd), "bid": 0.0, "ask": 0.0,
                                             "stop": 0.0, "approved": False, "reason_code": "dry_run:would_send",
                                             "message": f"stop {req.stop_distance:.6g} comment {req.comment}"[:200]},
                            self.clock().timestamp())
        return OrderResult(True, "dry_run", "nothing sent", ticket=None, client_id=req.client_id)

    def close(self, ticket: int) -> OrderResult:
        self.would_close.append(ticket)
        return OrderResult(True, "dry_run", "nothing sent", ticket=ticket)

    def modify(self, ticket: int, stop=None, target=None) -> OrderResult:
        return OrderResult(True, "dry_run", "nothing sent", ticket=ticket)

    def positions(self):
        return self.inner.positions()

    def quote(self, symbol: str):
        return self.inner.quote(symbol)

    def account(self):
        return self.inner.account()

    def poll_events(self):
        return self.inner.poll_events()

    def balance_operations(self):
        return self.inner.balance_operations()

    def closed_deals(self, since_ts: float):
        return self.inner.closed_deals(since_ts)

    def calc_margin(self, symbol: str, side: int, lots: float, price: float):
        inner = getattr(self.inner, "calc_margin", None)
        return inner(symbol, side, lots, price) if callable(inner) else None

    @property
    def history_error(self):
        return getattr(self.inner, "history_error", None)
