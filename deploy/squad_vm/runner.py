"""The Squad VM runner: one process, one pinned terminal, one loop.

Order of operations, every start: take the terminal-wide instance lock -> build the wiring (every start condition checked;
``StartRefused`` otherwise) -> attach to the ALREADY RUNNING terminal at C:\\MT5-SQUAD\\terminal64.exe (this runner never launches,
logs into, or switches a terminal) -> prove the identity (full login, demo trial server, hedging, pinned path; the v1, explorer and
real logins each refuse with their own code) -> for an orders run, prove the terminal is DEDICATED (owner's typed attestation, no
pending orders, no positions that are not the Squad's) -> replace the CSV specs with the broker's own and verify tick values ->
build the Squad engine (paper, the decision authority) and the platform engine (the real-order loop) -> warm up from the terminal's
own closed H4 bars -> poll.

Each cycle: heartbeat line (JSONL, append-only); KILL file -> flatten the Squad's own positions and exit; account identity re-check
(a changed login mid-run stops the loop); new closed H4 bars -> ``Engine.on_bar_close`` in time order; cross rates refreshed from
ticks; a reconciliation snapshot (broker positions vs the paper ledger) written and foreign positions alerted.

The DEFAULT is a dry run: the platform adapter's ``place`` is disabled on the instance and a ``DryRunPort`` records what WOULD have
been sent. Orders need --send-orders AND the environment confirmation AND a valid signed approval AND the owner's dedicated-terminal
attestation."""
from __future__ import annotations

import json
import os
import time
import traceback
from datetime import datetime, timezone
from typing import Callable, Mapping

from .platform_root import ensure_plat26

ensure_plat26()

from plat26.allocator import Allocator, AllocatorConfig  # noqa: E402
from plat26.clock import SystemClock  # noqa: E402
from plat26.engine import Engine  # noqa: E402

from .config import ATTEST_DEDICATED_VALUE, ENV_ATTEST_DEDICATED, SquadConfig  # noqa: E402
from .identity import identity_problem  # noqa: E402
from .locks import InstanceLock, LockBusy  # noqa: E402
from .mt5_io import connect_port, disconnect_port  # noqa: E402
from .wiring import SQUAD_MAGIC, StartRefused, Wiring, build, rates_from_ticks, refresh_specs  # noqa: E402

SLEEVE_ID = "squad"
IDENTITY_FAILURES_TO_STOP = 3


# --------------------------------------------------------------------------- helpers
def _mkdirs(path: str) -> None:
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)


def heartbeat(w: Wiring, note: str, extra: dict | None = None) -> None:
    rec = {"ts": w.clock().isoformat(), "note": note, "pid": os.getpid()}
    if extra:
        rec.update(extra)
    _mkdirs(w.cfg.heartbeat_path)
    with open(w.cfg.heartbeat_path, "a") as fh:
        fh.write(json.dumps(rec, sort_keys=True, default=str) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def squad_positions(w: Wiring) -> list:
    return [p for p in w.mt5port.positions() if p.sleeve_id == SLEEVE_ID]


def foreign_positions(w: Wiring) -> list:
    return [p for p in w.mt5port.positions() if p.sleeve_id != SLEEVE_ID]


def flatten_squad(w: Wiring) -> list[tuple[int, bool, str]]:
    """Close every position that is the Squad's. Returns (ticket, ok, code) per attempt; never raises on a single failure."""
    out = []
    for p in squad_positions(w):
        try:
            r = w.port.close(p.ticket)
            out.append((p.ticket, r.ok, r.code))
        except Exception as exc:                                       # noqa: BLE001 — keep closing the rest, then report
            out.append((p.ticket, False, f"{type(exc).__name__}: {exc}"))
    return out


def dedicated_terminal_problem(w: Wiring) -> str | None:
    """For an orders run only: the terminal must be the Squad demo's ALONE. The owner attests it in the environment (one saved
    login, no manual positions), and the terminal must show no pending orders and no position that is not the Squad's."""
    if w.env.get(ENV_ATTEST_DEDICATED) != ATTEST_DEDICATED_VALUE:
        return (f"orders need the owner's typed attestation: set {ENV_ATTEST_DEDICATED} to its confirmation value "
                "(this terminal keeps ONE saved login and nobody trades it by hand)")
    try:
        pending = w.reader.orders_raw()
    except Exception as exc:                                           # noqa: BLE001
        return f"pending orders unreadable: {type(exc).__name__}"
    if pending:
        return f"the terminal holds {len(pending)} pending order(s) this runner did not place"
    foreign = foreign_positions(w)
    if foreign:
        return f"the terminal holds {len(foreign)} position(s) that are not the Squad's (first: ticket {foreign[0].ticket})"
    return None


def write_recon(w: Wiring, engine_paper_keys: list[str]) -> dict:
    """A reconciliation snapshot each cycle: the broker's Squad positions against the paper ledger. The two books are allowed to
    differ (a governed refusal leaves a paper trade with no real twin — that is the design), so the snapshot RECORDS rather than
    halts; only a position from NOWHERE (not ours at all) alerts."""
    mine = squad_positions(w)
    foreign = foreign_positions(w)
    snap = {"ts": w.clock().isoformat(),
            "broker_positions": [{"ticket": p.ticket, "symbol": p.symbol, "side": p.side, "lots": p.lots,
                                  "entry": p.entry, "stop": p.stop} for p in mine],
            "paper_open_keys": sorted(engine_paper_keys),
            "foreign_positions": [p.ticket for p in foreign],
            "cap_used_today": w.cap.count(), "cap": w.cap.cap}
    _mkdirs(w.cfg.recon_path)
    tmp = w.cfg.recon_path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(snap, fh, indent=1, sort_keys=True)
    os.replace(tmp, w.cfg.recon_path)
    if foreign:
        w.alerts.alert("critical", "foreign_position",
                       f"{len(foreign)} position(s) on the Squad terminal are not the Squad's (first ticket {foreign[0].ticket})")
    return snap


# --------------------------------------------------------------------------- engine construction (post-connect)
def build_engines(w: Wiring):
    """Build the Squad decision engine, the bridge and the platform engine. Must run AFTER ``connect()``: the platform proves the
    account is a demo from the port itself and refuses to be built blind."""
    from pathlib import Path

    from agent.squad.engine import SquadEngine
    from agent.squad.order_bridge import SquadSleeve
    from agent.squad.roster import build_roster

    acct = w.mt5port.account()
    # the same roster the Mac shadow runner builds (build_live_roster, parity off, Sae off), constructed directly so the PC
    # never imports the script's notifier and dotenv machinery
    roster = build_roster(symbols=tuple(w.cfg.symbols), barou_v12=False, barou_v13=True)
    squad = SquadEngine(roster, Path(w.cfg.engine_dir), aggregator_arm=w.cfg.aggregator_arm,
                        source_label="squad_vm_demo", equity=float(acct.equity), risk_derived_sizing=False)
    bridge = SquadSleeve(squad, tuple(w.cfg.symbols),
                         on_note=lambda code, detail: heartbeat(w, code, dict(detail)))
    alloc = Allocator(AllocatorConfig(sleeve_ids=(SLEEVE_ID,), base_risk_frac=w.cfg.base_risk_frac,
                                      max_risk_frac=w.cfg.base_risk_frac,   # month one: evidence may not raise risk above base
                                      vol_target_frac=None, min_lot_overshoot=1.0), w.catalog)
    rates = rates_from_ticks(w)
    engine = Engine(catalog=w.catalog, broker=w.port, governor=w.governor, allocator=alloc, journal=w.journal,
                    clock=SystemClock(), costs=w.costs, rates=rates, sleeves=[bridge], live=True)
    return squad, bridge, engine


def warmup(w: Wiring, bridge) -> dict[str, int]:
    """Seed the Squad engine from the terminal's OWN closed H4 bars (read-only). Returns bars fed per symbol."""
    n = int(w.cfg.warmup_bars.get("H4", 1000))
    bars_by_symbol = {}
    fed = {}
    for b in w.cfg.symbols:
        bars = w.reader.closed_bars(w.cfg.broker_symbol(b), "H4", n)
        if len(bars) < 250:                                            # the squad engine's 200-bar gate plus a margin
            raise StartRefused(f"{b}: only {len(bars)} closed H4 bars available from the terminal; warm-up needs at least 250")
        bars_by_symbol[b] = bars
        fed[b] = len(bars)
    bridge.prepare(bars_by_symbol)
    return fed


# --------------------------------------------------------------------------- the loop
def run(cfg: SquadConfig, env: Mapping | None = None, *, send_orders: bool = False, once: bool = False,
        mt5_module=None, terminal_running: Callable[[str], bool] | None = None,
        clock: Callable[[], datetime] | None = None, sleep_fn: Callable[[float], None] = time.sleep,
        max_cycles: int | None = None) -> int:
    """Returns a process exit code. ``once`` runs a single cycle (the G4 dry-run check); ``max_cycles`` bounds a test."""
    w = build(cfg, env, send_orders=send_orders, mt5_module=mt5_module, terminal_running=terminal_running, clock=clock)
    try:
        lock = InstanceLock(cfg.instance_lock_path)
        lock.acquire()
    except LockBusy as exc:
        raise StartRefused(f"another runner already holds this terminal's instance lock: {exc}") from exc
    try:
        connect_port(w.mt5port)
        try:
            return _run_connected(w, send_orders=send_orders, once=once, sleep_fn=sleep_fn, max_cycles=max_cycles)
        finally:
            disconnect_port(w.mt5port)
    finally:
        lock.release()


def _run_connected(w: Wiring, *, send_orders: bool, once: bool, sleep_fn, max_cycles: int | None) -> int:
    cfg = w.cfg
    bad = identity_problem(w.reader, w.expected_login, w.refuse_logins, cfg.terminal_path)
    if bad:
        raise StartRefused(f"identity check failed: {bad}")
    if send_orders:
        dedic = dedicated_terminal_problem(w)
        if dedic:
            raise StartRefused(dedic)
    rates = rates_from_ticks(w)
    spec_bad = refresh_specs(w, rates)
    if spec_bad:
        raise StartRefused("broker specs refused: " + "; ".join(f"{k}: {v}" for k, v in spec_bad.items()))
    squad, bridge, engine = build_engines(w)
    fed = warmup(w, bridge)
    heartbeat(w, "started", {"mode": "orders" if send_orders else "dry_run", "symbols": list(cfg.symbols),
                             "warmup": fed, "balance": w.mt5port.account().balance})
    last_bar: dict[str, int] = {}
    for b in cfg.symbols:
        bars = w.reader.closed_bars(cfg.broker_symbol(b), "H4", 1)
        last_bar[b] = int(bars[-1].time) if bars else 0
    cycles = 0
    identity_failures = 0
    while True:
        cycles += 1
        try:
            # 1. KILL: flatten the Squad's own positions and leave
            if os.path.exists(cfg.kill_file):
                closed = flatten_squad(w)
                w.alerts.alert("critical", "kill_file", f"KILL file found: closed {len(closed)} Squad position(s), exiting")
                heartbeat(w, "kill_exit", {"closed": closed})
                return 0
            # 2. identity: a changed account mid-run stops the loop (fail closed, never adapt)
            bad = identity_problem(w.reader, w.expected_login, w.refuse_logins, cfg.terminal_path)
            if bad:
                identity_failures += 1
                w.alerts.alert("critical", f"cycle_{bad}", f"identity failed mid-run ({identity_failures}): {bad}")
                heartbeat(w, "identity_failed", {"code": bad, "count": identity_failures})
                if identity_failures >= IDENTITY_FAILURES_TO_STOP:
                    return 2
                sleep_fn(cfg.poll_seconds)
                continue
            identity_failures = 0
            # 3. fresh cross rates for sizing and caps
            engine.rates = rates_from_ticks(w)
            # 4. new closed H4 bars, oldest first across symbols
            due: list[tuple[int, str, object]] = []
            for b in cfg.symbols:
                bars = w.reader.closed_bars(cfg.broker_symbol(b), "H4", 3)
                for bar in bars:
                    if int(bar.time) > last_bar.get(b, 0):
                        due.append((int(bar.time), b, bar))
            for t, b, bar in sorted(due, key=lambda x: (x[0], x[1])):
                engine.on_bar_close(cfg.broker_symbol(b), "H4", bar)
                last_bar[b] = t
            # 5. reconcile snapshot + heartbeat
            snap = write_recon(w, list(squad.open_trades.keys()))
            acct = w.mt5port.account()
            heartbeat(w, "cycle", {"cycle": cycles, "equity": acct.equity, "bars_fed": len(due),
                                   "open": len(snap["broker_positions"]), "paper_open": len(snap["paper_open_keys"]),
                                   "refusals": w.port.refusals[-5:],
                                   "would_send": len(w.dry.would_send) if w.dry else None})
            w.port.refusals.clear()
        except Exception as exc:                                       # noqa: BLE001 — journal it, alert once, keep the loop alive
            w.alerts.alert("critical", "cycle_error", f"{type(exc).__name__}: {exc}")
            heartbeat(w, "cycle_error", {"error": f"{type(exc).__name__}: {exc}",
                                         "trace": traceback.format_exc()[-1500:]})
        if once or (max_cycles is not None and cycles >= max_cycles):
            return 0
        sleep_fn(cfg.poll_seconds)
