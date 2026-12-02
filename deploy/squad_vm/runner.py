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

from .book import foreign_of, snapshot, squad_of  # noqa: E402
from .config import ATTEST_DEDICATED_VALUE, ENV_ATTEST_DEDICATED, SquadConfig  # noqa: E402
from .identity import identity_problem  # noqa: E402
from .locks import InstanceLock, LockBusy  # noqa: E402
from .mt5_io import connect_port, disconnect_port  # noqa: E402
from .wiring import SQUAD_MAGIC, StartRefused, Wiring, build, rates_from_ticks, refresh_specs  # noqa: E402

SLEEVE_ID = "squad"
IDENTITY_FAILURES_TO_STOP = 3
CATCHUP_BARS = 64                                 # closed H4 bars fetched per cycle: ~10 days of catch-up after an outage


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


def snapshot_book(w: Wiring) -> list | None:
    """The cycle's one book snapshot (see deploy/squad_vm/book.py for the discipline)."""
    return snapshot(w.reader)


def flatten_squad(w: Wiring, *, attempts: int = 3) -> tuple[list[tuple[int, bool, str]], list, bool]:
    """Close every position that is the Squad's and VERIFY the book is empty, retrying up to ``attempts`` times. Returns
    (per-attempt results, positions still open at the last readable snapshot, verified). ``verified`` is True only when the FINAL
    snapshot both answered and was empty of Squad positions; each loop iteration closes from the SAME snapshot it checked."""
    out: list[tuple[int, bool, str]] = []
    for _ in range(max(1, attempts)):
        book = snapshot_book(w)
        if book is None:
            return out, [], False
        open_now = squad_of(book)
        if not open_now:
            return out, [], True
        for p in open_now:
            try:
                r = w.port.close(p.ticket)
                out.append((p.ticket, r.ok, r.code))
            except Exception as exc:                                   # noqa: BLE001 — keep closing the rest, then report
                out.append((p.ticket, False, f"{type(exc).__name__}: {exc}"))
    book = snapshot_book(w)
    if book is None:
        return out, [], False
    return out, squad_of(book), True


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
    if pending is None:                                                # a FAILED read is not an empty book
        return "the pending-order book could not be read (orders_get returned None)"
    if pending:
        return f"the terminal holds {len(pending)} pending order(s) this runner did not place"
    book = snapshot_book(w)
    if book is None:
        return "the position book could not be read (positions_get returned None)"
    foreign = foreign_of(book)
    if foreign:
        return f"the terminal holds {len(foreign)} position(s) that are not the Squad's (first: ticket {foreign[0].ticket})"
    return None


def guard_stops(w: Wiring, squad_engine, book: list | None) -> str | None:
    """EVERY Squad position must carry a broker-side stop on the loss side. ``book`` is THE cycle's one snapshot (None = the read
    failed, which can never count as protected). A position without a stop (removed by hand, rejected by the broker, lost in a
    partial state) gets ONE restore attempt, DISTANCE-anchored to the real fill: the paper book gives the approved stop DISTANCE
    (|paper entry - paper stop|) and the restored stop is that distance from the REAL entry, so a fill at a different price never
    widens the approved risk. The restore is verified by a FRESH snapshot, where an unreadable re-read counts as NOT restored.
    While any position stays unprotected, new entries are blocked and a critical alert stands. Returns the reason or None."""
    if book is None:
        why = "the position book could not be read: stop protection cannot be verified"
        w.alerts.alert("critical", "unprotected_position", why)
        return why
    bad = []
    for p in squad_of(book):
        stop_ok = p.stop is not None and p.stop > 0 and (p.stop - p.entry) * p.side < 0
        if stop_ok:
            continue
        base = p.symbol[:-len(w.cfg.suffix)] if w.cfg.suffix and p.symbol.endswith(w.cfg.suffix) else p.symbol
        ot = squad_engine.open_trades.get(base) if squad_engine is not None else None
        restored = False
        if ot is not None:
            dist = abs(float(ot.trade.entry_price) - float(ot.trade.stop_price))
            desired = p.entry - p.side * dist                          # the approved distance from the REAL fill, loss side
            if dist > 0:
                try:
                    r = w.port.modify(p.ticket, desired, p.target)
                    if r.ok:                                           # verify by re-reading, never by trusting the call
                        again = snapshot_book(w)
                        now = None if again is None else next((x for x in squad_of(again) if x.ticket == p.ticket), None)
                        restored = now is not None and now.stop is not None and now.stop > 0 \
                            and (now.stop - now.entry) * now.side < 0
                except Exception:                                      # noqa: BLE001 — fall through to the block below
                    pass
        if not restored:
            bad.append(p.ticket)
    if bad:
        why = f"unprotected position(s) {bad}: no broker-side stop and it could not be restored"
        w.alerts.alert("critical", "unprotected_position", why)
        return why
    return None


def _cursor_path(w: Wiring) -> str:
    return os.path.join(w.cfg.run_dir, "bar_cursor.json")


def load_cursors(w: Wiring) -> dict[str, int]:
    """Missing file: a first run, start from the latest closed bar. CORRUPT or unreadable file: refuse to start — silently
    starting from the latest bar would skip the very outage the cursor exists to replay (Sol review, second pass); the operator
    deletes the file deliberately when a skip is what they want."""
    try:
        with open(_cursor_path(w)) as fh:
            d = json.load(fh)
        return {k: int(v) for k, v in d.items()}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise StartRefused(f"the bar cursor file ({_cursor_path(w)}) is unreadable or corrupt ({type(exc).__name__}); "
                           "repair it, or delete it yourself to deliberately resume from the latest closed bar") from exc


def save_cursors(w: Wiring, last_bar: dict[str, int]) -> None:
    tmp = _cursor_path(w) + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(last_bar, fh, sort_keys=True)
    os.replace(tmp, _cursor_path(w))


def write_recon(w: Wiring, engine_paper_keys: list[str], book: list | None) -> dict:
    """A reconciliation snapshot each cycle, from THE cycle's one snapshot: the broker's Squad positions against the paper ledger.
    The two books are allowed to differ (a governed refusal leaves a paper trade with no real twin — that is the design), so the
    snapshot RECORDS rather than halts; only a position from NOWHERE (not ours at all) alerts. ``book`` None means the read
    failed: the counts are empty AND flagged unverified, never silently zero."""
    mine = squad_of(book) if book is not None else []
    foreign = foreign_of(book) if book is not None else []
    snap = {"ts": w.clock().isoformat(),
            "book_readable": book is not None,                        # False means the zero counts below are UNVERIFIED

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

    from .newsguard import NewsSizeDown

    acct = w.mt5port.account()
    # the same roster the Mac shadow runner builds (build_live_roster, parity off, Sae off), constructed directly so the PC
    # never imports the script's notifier and dotenv machinery
    roster = build_roster(symbols=tuple(w.cfg.symbols), barou_v12=False, barou_v13=True)
    squad = SquadEngine(roster, Path(w.cfg.engine_dir), aggregator_arm=w.cfg.aggregator_arm,
                        source_label="squad_vm_demo", equity=float(acct.equity), risk_derived_sizing=False)
    # E034 size-down (card reviews/v2-newsguard-2026-12/CARD.md): entries decided within 30 minutes of a scheduled US release are
    # emitted at target_risk_R 0.5. The catalog is the broker-refreshed one, the calendar the same non-stale one the governor holds.
    bridge = SquadSleeve(squad, tuple(w.cfg.symbols),
                         on_note=lambda code, detail: heartbeat(w, code, dict(detail)),
                         newsguard=NewsSizeDown(w.news, w.catalog, w.clock))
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
    # bar cursors: persisted so a restart replays every closed bar it missed (up to CATCHUP_BARS) instead of skipping to the latest
    saved = load_cursors(w)
    last_bar: dict[str, int] = {}
    for b in cfg.symbols:
        if b in saved:
            last_bar[b] = saved[b]
        else:
            bars = w.reader.closed_bars(cfg.broker_symbol(b), "H4", 1)
            last_bar[b] = int(bars[-1].time) if bars else 0
    cycles = 0
    identity_failures = 0
    while True:
        cycles += 1
        try:
            # 1. KILL: flatten the Squad's own positions, VERIFY the book is empty via a RAW read, and leave
            if os.path.exists(cfg.kill_file):
                closed, left, verified = flatten_squad(w)
                if left or not verified:
                    why = (f"{len(left)} Squad position(s) could NOT be closed (tickets {[p.ticket for p in left]})" if left
                           else "the position book could not be READ, so an empty book cannot be verified")
                    w.alerts.alert("critical", "kill_flatten_failed",
                                   f"KILL: {why}; any open position keeps its broker-side stop; check the terminal by hand")
                    heartbeat(w, "kill_exit_failed", {"closed": closed, "left": [p.ticket for p in left], "verified": verified})
                    return 4
                w.alerts.alert("critical", "kill_file", f"KILL file found: the Squad book is verified empty ({len(closed)} close attempt(s)); exiting")
                heartbeat(w, "kill_exit", {"closed": closed})
                return 0
            # 2. identity: a changed account mid-run stops the loop (fail closed, never adapt)
            bad = identity_problem(w.reader, w.expected_login, w.refuse_logins, cfg.terminal_path)
            if bad:
                identity_failures += 1
                w.alerts.alert("critical", f"cycle_{bad}", f"identity failed mid-run ({identity_failures}): {bad}")
                heartbeat(w, "identity_failed", {"code": bad, "count": identity_failures})
                if identity_failures >= IDENTITY_FAILURES_TO_STOP:
                    # record what was known before dying, so a human (paged via alerts_path) sees the exposure that is now unattended
                    try:
                        snap = write_recon(w, list(squad.open_trades.keys()), snapshot_book(w))
                        heartbeat(w, "identity_exit", {"open": len(snap["broker_positions"]),
                                                       "book_readable": snap["book_readable"], "recon": w.cfg.recon_path})
                    except Exception:                                  # noqa: BLE001 — the identity is broken; the exit code still says so
                        heartbeat(w, "identity_exit", {"open": "unreadable"})
                    return 2
                sleep_fn(cfg.poll_seconds)
                continue
            identity_failures = 0
            # 3. ONE book snapshot for this cycle's safety decisions (an unreadable book blocks entries and skips the bar feed)
            book = snapshot_book(w)
            w.port.entries_blocked = guard_stops(w, squad, book)
            if book is None:
                heartbeat(w, "book_unreadable", {"cycle": cycles})
                sleep_fn(cfg.poll_seconds)
                continue
            # 4. fresh cross rates for sizing and caps
            engine.rates = rates_from_ticks(w)
            # 5. new closed H4 bars, oldest first across symbols (CATCHUP_BARS deep: an outage is replayed, not skipped)
            due: list[tuple[int, str, object]] = []
            gap_alert = []
            for b in cfg.symbols:
                bars = w.reader.closed_bars(cfg.broker_symbol(b), "H4", CATCHUP_BARS)
                fresh = [bar for bar in bars if int(bar.time) > last_bar.get(b, 0)]
                if len(fresh) == len(bars) and bars and last_bar.get(b, 0) > 0:
                    gap_alert.append(b)                                # the whole window is unseen: the outage outran the window
                due.extend((int(bar.time), b, bar) for bar in fresh)
            if gap_alert:
                w.alerts.alert("warn", "bar_gap", f"{gap_alert}: more than {CATCHUP_BARS} H4 bars were missed; "
                               "the paper book resumes from the available window and may diverge")
            for t, b, bar in sorted(due, key=lambda x: (x[0], x[1])):
                engine.on_bar_close(cfg.broker_symbol(b), "H4", bar)
                last_bar[b] = t
            if due:
                save_cursors(w, last_bar)
            # 6. reconcile snapshot + heartbeat (a fresh snapshot: the bar feed above may have opened or closed positions)
            snap = write_recon(w, list(squad.open_trades.keys()), snapshot_book(w))
            acct = w.mt5port.account()
            heartbeat(w, "cycle", {"cycle": cycles, "equity": acct.equity, "bars_fed": len(due),
                                   "open": len(snap["broker_positions"]), "paper_open": len(snap["paper_open_keys"]),
                                   "entries_blocked": w.port.entries_blocked,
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
