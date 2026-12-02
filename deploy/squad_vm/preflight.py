"""Read-only preflight: every check the first orders run needs, one PASS/FAIL line each, NO order path touched.

Run it on the PC after typing the four logins, placing the signed approval and the public key, and clicking Algo Trading ON:

    python -m deploy.squad_vm.preflight --config C:\\MT5-SQUAD\\squad_run\\squad.json

It builds the full wiring in DRY mode, attaches to the running terminal, proves the identity, reads the account, verifies the
broker's specs, counts the warm-up bars, checks the news calendar's horizon and the signed approval, then disconnects. Exit code 0
only when every check passes."""
from __future__ import annotations

import argparse
import os
import sys
from datetime import timedelta

from .config import ATTEST_DEDICATED_VALUE, ENV_ATTEST_DEDICATED, SquadConfig
from .identity import identity_problem
from .mt5_io import connect_port, disconnect_port
from .wiring import StartRefused, build, rates_from_ticks, refresh_specs


def checks(cfg: SquadConfig, env: dict) -> list[tuple[str, bool, str]]:
    out: list[tuple[str, bool, str]] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        out.append((name, ok, detail))

    try:
        w = build(cfg, env, send_orders=False)
    except StartRefused as exc:
        add("start_conditions", False, str(exc))
        return out
    add("start_conditions", True, "config, four logins, lock, run folder, kill file")
    why = w.approvals.tainted()
    cleared = w.approvals.cleared("squad")
    add("signed_approval", cleared and not why, why or ("squad cleared, " + str(w.approvals.diagnostics()["valid_until"])))
    cal_left = w.governor.news.loaded_until - w.clock().timestamp() if w.governor.news else -1.0
    add("news_calendar", cal_left > 0, f"horizon in {timedelta(seconds=max(cal_left, 0))} "
        "(a stale calendar makes the governor refuse every entry: refresh the three CSVs)")
    add("attestation", env.get(ENV_ATTEST_DEDICATED) == ATTEST_DEDICATED_VALUE,
        f"{ENV_ATTEST_DEDICATED} typed (needed for an orders run; a dry run works without it)")
    try:
        connect_port(w.mt5port)
    except Exception as exc:                                           # noqa: BLE001
        add("terminal_attach", False, f"{type(exc).__name__}: {exc}")
        return out
    try:
        add("terminal_attach", True, cfg.terminal_path)
        bad = identity_problem(w.reader, w.expected_login, w.refuse_logins, cfg.terminal_path)
        add("identity", bad is None, bad or "squad demo login, trial server, hedging, pinned path")
        acct = w.mt5port.account()
        add("balance", cfg.min_balance_usd <= acct.balance <= cfg.balance_cap_usd,
            f"{acct.balance:.2f} {acct.currency} (must be within [{cfg.min_balance_usd:g}, {cfg.balance_cap_usd:g}])")
        add("algo_trading", bool(getattr(w.reader.terminal_info(), "trade_allowed", False)),
            "the terminal's Algo Trading button (click it ON by hand)")
        rates = rates_from_ticks(w)
        spec_bad = refresh_specs(w, rates)
        add("broker_specs", not spec_bad, "; ".join(f"{k}: {v}" for k, v in spec_bad.items()) or
            f"{len(cfg.symbols)} symbols verified against symbol_info")
        for b in cfg.symbols:
            bars = w.reader.closed_bars(cfg.broker_symbol(b), "H4", int(cfg.warmup_bars.get("H4", 1000)))
            add(f"warmup_{b}", len(bars) >= 250, f"{len(bars)} closed H4 bars")
        pending = w.reader.orders_raw()
        add("no_pending_orders", pending is not None and not pending,
            "unreadable" if pending is None else "pending orders this runner did not place")
        from .runner import foreign_of, snapshot_book
        book = snapshot_book(w)
        foreign = foreign_of(book) if book is not None else []
        add("no_foreign_positions", book is not None and not foreign,
            "the position book is unreadable" if book is None else
            (f"{len(foreign)} found" if foreign else "the terminal is the Squad's alone"))
    finally:
        disconnect_port(w.mt5port)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Squad VM read-only preflight")
    ap.add_argument("--config", required=True, help="path to squad.json")
    args = ap.parse_args(argv)
    cfg = SquadConfig.from_json(args.config)
    results = checks(cfg, dict(os.environ))
    worst = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name:<22} {detail}")
        worst = worst or (0 if ok else 1)
    print(f"\n{'ALL CHECKS PASSED' if worst == 0 else 'PREFLIGHT FAILED: fix the FAIL lines, then run again'}")
    return worst


if __name__ == "__main__":
    sys.exit(main())
