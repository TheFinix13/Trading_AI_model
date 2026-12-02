"""The whole order path end to end against the REAL platform adapter with a fake MetaTrader5 module: an approved entry becomes a
real order with the squad's comment and magic; every gate refusal refuses for its stated reason; a dry run sends nothing."""
from __future__ import annotations

import dataclasses
import os
from datetime import datetime, timezone

import pytest

nacl = pytest.importorskip("nacl")

import signing  # noqa: E402
from fake_mt5 import FakeMT5, rates_array  # noqa: E402

from plat26.allocator import Allocator, AllocatorConfig  # noqa: E402
from plat26.clock import ManualClock  # noqa: E402
from plat26.engine import Engine  # noqa: E402
from plat26.sleeves import Signal, Sleeve  # noqa: E402

import deploy.squad_vm.config as C  # noqa: E402
from deploy.squad_vm.ed25519 import key_id  # noqa: E402
from deploy.squad_vm.mt5_io import connect_port  # noqa: E402
from deploy.squad_vm.wiring import SQUAD_MAGIC, StartRefused, build, rates_from_ticks, refresh_specs  # noqa: E402

T0 = 1_700_000_000
H4 = 14_400
WARM = 40


class OneShot(Sleeve):
    """Enters long once with a 50-pip stop and a 100-pip target; exits on request."""
    sleeve_id = "squad"
    timeframe = "H4"

    def __init__(self, symbols, exit_at: int | None = None):
        self.symbols, self.fired, self.exit_at, self.i = tuple(symbols), False, exit_at, 0

    def on_bar(self, symbol, bar, ctx):
        self.i += 1
        if self.exit_at is not None and self.i >= self.exit_at and ctx.position is not None:
            return [Signal("squad", symbol, "exit", reason_code="squad_test_exit")]
        if self.fired or ctx.position is not None:
            return []
        self.fired = True
        return [Signal("squad", symbol, "enter", side=1, stop_distance=0.0050, target_distance=0.0100,
                       target_risk_R=1.0, tag="isagi", reason_code="squad_entry")]


def setup(tmp_path, cfg, env, calendars, *, send_orders=True, approve_days=14, with_approval=True, balance=1000.0,
          login=7412345002, cap=None):
    kid = key_id(signing.public_key())
    cfg = dataclasses.replace(cfg, approver_key_id=kid, news_calendar_dir=calendars,
                              alerts_path=os.path.join(cfg.run_dir, "alerts.jsonl"),
                              **({"daily_order_cap": cap} if cap else {}))
    env = dict(env, **{C.ENV_APPROVER_KEY_ID: kid})
    if send_orders:
        env[C.ENV_ALLOW_ORDERS] = C.ALLOW_ORDERS_VALUE
    os.makedirs(cfg.run_dir, exist_ok=True)
    now = datetime.fromtimestamp(T0 + WARM * H4, tz=timezone.utc)
    if with_approval:
        from pathlib import Path
        signing.approve(["squad"], approve_days, "order-path test window, test seed only",
                        Path(cfg.approvals_path), now=now)
        Path(cfg.approver_key_path).write_text(signing.public_key().hex())
    closes = [1.10 + 0.0002 * i for i in range(WARM + 10)]
    fake = FakeMT5({("EURUSDm", FakeMT5.TIMEFRAME_H4): rates_array(T0, closes, H4)}, balance=balance, login=login)
    fake.set_cursor(FakeMT5.TIMEFRAME_H4, WARM)
    w = build(cfg, env, send_orders=send_orders, mt5_module=fake, terminal_running=lambda p: True,
              clock=lambda: datetime.fromtimestamp(T0 + WARM * H4, tz=timezone.utc))
    connect_port(w.mt5port)
    rates = rates_from_ticks(w)
    bad = refresh_specs(w, rates)
    assert not bad, bad
    return w, fake, rates


def engine_for(w, rates, sleeve):
    clock = ManualClock(T0 + WARM * H4)
    alloc = Allocator(AllocatorConfig(sleeve_ids=("squad",), base_risk_frac=w.cfg.base_risk_frac,
                                      max_risk_frac=w.cfg.base_risk_frac, vol_target_frac=None, min_lot_overshoot=1.0),
                      w.catalog)
    return Engine(catalog=w.catalog, broker=w.port, governor=w.governor, allocator=alloc, journal=w.journal,
                  clock=clock, costs=w.costs, rates=rates, sleeves=[sleeve], live=True)


def feed(w, fake, engine, n=1):
    for _ in range(n):
        fake.advance(FakeMT5.TIMEFRAME_H4)
        bars = w.reader.closed_bars("EURUSDm", "H4", 1)
        engine.on_bar_close("EURUSDm", "H4", bars[-1])


def test_approved_entry_reaches_the_fake_terminal(tmp_path, cfg, env, calendars):
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    engine = engine_for(w, rates, OneShot(("EURUSD",)))
    feed(w, fake, engine)
    assert fake.n_orders == 1, [r for r in w.port.refusals]
    req = fake.sent[0]
    assert req["comment"].startswith("p26:squad:")
    assert req["magic"] == SQUAD_MAGIC
    assert req["symbol"] == "EURUSDm"
    assert req["volume"] == pytest.approx(0.01)                   # 0.5 % of $1,000 = $5 at a 50-pip stop = the minimum lot
    assert req["sl"] > 0, "a broker-side stop goes with the order: a dead runner leaves no unprotected position"
    assert fake.checks, "order_check ran on the exact request before order_send"
    assert w.cap.count() == 1


def test_exit_closes_the_real_position(tmp_path, cfg, env, calendars):
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    engine = engine_for(w, rates, OneShot(("EURUSD",), exit_at=3))
    feed(w, fake, engine, n=3)
    assert fake.positions == [], "the exit signal closed the broker position"
    assert any("position" in r for r in fake.sent), "a closing order_send went out"


def test_no_approval_refuses(tmp_path, cfg, env, calendars):
    w, fake, rates = setup(tmp_path, cfg, env, calendars, with_approval=False)
    engine = engine_for(w, rates, OneShot(("EURUSD",)))
    feed(w, fake, engine)
    assert fake.n_orders == 0
    assert [c for c, _ in w.port.refusals] == ["gate_not_approved"]


def test_tampered_approval_refuses(tmp_path, cfg, env, calendars):
    import json
    from pathlib import Path
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    doc = json.loads(Path(w.cfg.approvals_path).read_text())
    doc["payload"]["note"] = "edited after signing"
    Path(w.cfg.approvals_path).write_text(json.dumps(doc, sort_keys=True))
    engine = engine_for(w, rates, OneShot(("EURUSD",)))
    feed(w, fake, engine)
    assert fake.n_orders == 0
    assert [c for c, _ in w.port.refusals] == ["gate_approval_tainted"]


def test_wrong_account_refuses_with_named_code(tmp_path, cfg, env, calendars):
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    engine = engine_for(w, rates, OneShot(("EURUSD",)))
    fake.account["login"] = int(env[C.ENV_V1])                    # the terminal now shows v1's account
    feed(w, fake, engine)
    assert fake.n_orders == 0
    assert [c for c, _ in w.port.refusals] == ["gate_login_is_v1"]


def test_balance_above_cap_refuses(tmp_path, cfg, env, calendars):
    w, fake, rates = setup(tmp_path, cfg, env, calendars, balance=5000.0)
    engine = engine_for(w, rates, OneShot(("EURUSD",)))
    feed(w, fake, engine)
    assert fake.n_orders == 0
    assert [c for c, _ in w.port.refusals] == ["gate_balance_above_cap"]


def test_daily_cap_blocks_the_second_entry(tmp_path, cfg, env, calendars):
    w, fake, rates = setup(tmp_path, cfg, env, calendars, cap=1)

    class TwoShots(OneShot):
        def on_bar(self, symbol, bar, ctx):
            if ctx.position is not None:
                return []
            return [Signal("squad", symbol, "enter", side=1, stop_distance=0.0050, target_risk_R=1.0)]

    engine = engine_for(w, rates, TwoShots(("EURUSD",)))
    feed(w, fake, engine)                                         # first entry goes out
    assert fake.n_orders == 1
    fake.stop_out(fake.positions[0].ticket, 1.10)                 # the stop takes it out; the book is empty again
    feed(w, fake, engine)                                         # second entry hits the cap
    assert fake.n_orders == 1
    assert "gate_daily_cap" in [c for c, _ in w.port.refusals]


def test_kill_file_blocks_entries(tmp_path, cfg, env, calendars):
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    open(w.cfg.kill_file, "w").write("stop")
    engine = engine_for(w, rates, OneShot(("EURUSD",)))
    feed(w, fake, engine)
    assert fake.n_orders == 0
    # the governor (kill_switch_path) normally refuses first; if the intent ever reaches the gate, the gate refuses too
    codes = [c for c, _ in w.port.refusals]
    assert codes in ([], ["gate_kill_file"])


def test_dry_run_sends_nothing_and_records_everything(tmp_path, cfg, env, calendars):
    w, fake, rates = setup(tmp_path, cfg, env, calendars, send_orders=False)
    engine = engine_for(w, rates, OneShot(("EURUSD",)))
    feed(w, fake, engine)
    assert fake.n_orders == 0, "a dry run reaches order_send never"
    assert len(w.dry.would_send) == 1
    assert w.dry.would_send[0].sleeve_id == "squad"
    with pytest.raises(RuntimeError):
        w.mt5port.place(w.dry.would_send[0])                      # the adapter's own place() is disabled on the instance


def test_sending_orders_without_the_env_value_refuses_at_start(tmp_path, cfg, env, calendars):
    kid = key_id(signing.public_key())
    cfg = dataclasses.replace(cfg, approver_key_id=kid, news_calendar_dir=calendars,
                              alerts_path=os.path.join(cfg.run_dir, "alerts.jsonl"))
    env = dict(env, **{C.ENV_APPROVER_KEY_ID: kid})               # no SQUAD_ALLOW_ORDERS
    with pytest.raises(StartRefused):
        build(cfg, env, send_orders=True, mt5_module=FakeMT5({}), terminal_running=lambda p: True)


def test_orders_run_without_external_alert_sink_refuses_at_start(tmp_path, cfg, env, calendars):
    kid = key_id(signing.public_key())
    cfg = dataclasses.replace(cfg, approver_key_id=kid, news_calendar_dir=calendars)   # alerts_path left empty
    env = dict(env, **{C.ENV_APPROVER_KEY_ID: kid, C.ENV_ALLOW_ORDERS: C.ALLOW_ORDERS_VALUE})
    with pytest.raises(StartRefused, match="alerts_path"):
        build(cfg, env, send_orders=True, mt5_module=FakeMT5({}), terminal_running=lambda p: True)


# ------------------------------------------------------------------ the Sol-review fixes (2026-12-02)
def test_ambiguous_send_keeps_the_cap_slot(tmp_path, cfg, env, calendars):
    """An order the broker ACCEPTED but whose position cannot be identified (the adapter returns position_unidentified and stops)
    must spend its cap slot, never free it: a freed slot plus a live unidentified order would allow an eleventh daily order."""
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    fake.identifier_offset = 777                                  # the position id no longer matches: identification fails
    engine = engine_for(w, rates, OneShot(("EURUSD",)))
    feed(w, fake, engine)
    assert fake.n_orders == 1, "the order WAS sent"
    assert w.cap.count() == 1, "the slot stays spent for the ambiguous send"


def test_unreadable_position_book_refuses_entries(tmp_path, cfg, env, calendars):
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    fake.positions_none = True                                    # positions_get returns None: a FAILED read, not an empty book
    engine = engine_for(w, rates, OneShot(("EURUSD",)))
    feed(w, fake, engine)
    assert fake.n_orders == 0
    assert "gate_book_unreadable" in [c for c, _ in w.port.refusals]


def test_entries_blocked_flag_refuses_entries_but_not_exits(tmp_path, cfg, env, calendars):
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    engine = engine_for(w, rates, OneShot(("EURUSD",)))
    feed(w, fake, engine)
    assert fake.n_orders == 1 and len(fake.positions) == 1
    w.port.entries_blocked = "unprotected position found (test)"
    ticket = fake.positions[0].ticket
    assert w.port.close(ticket).ok, "an exit is never blocked by the entries-blocked flag"


def test_tighter_drawdown_limits_reach_the_governor(tmp_path, cfg, env, calendars):
    cfg = dataclasses.replace(cfg, daily_dd_frac=0.02, monthly_dd_frac=0.04, peak_dd_frac=0.08)
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    assert (w.governor.limits.daily_dd_frac, w.governor.limits.monthly_dd_frac, w.governor.limits.peak_dd_frac) == (0.02, 0.04, 0.08)


def test_unprotected_position_restored_or_entries_blocked(tmp_path, cfg, env, calendars):
    """Every Squad position must carry a broker-side stop. One stripped by hand is restored DISTANCE-anchored to the real fill
    (the paper book's absolute level could widen the approved risk when the fill differed — Sol review, second pass); when no
    paper reference exists, entries stay blocked and the critical alert stands."""
    from types import SimpleNamespace
    from deploy.squad_vm.runner import guard_stops, snapshot_book
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    engine = engine_for(w, rates, OneShot(("EURUSD",)))
    feed(w, fake, engine)
    assert len(fake.positions) == 1 and fake.positions[0].sl > 0
    real_entry = float(fake.positions[0].price_open)
    fake.positions[0].sl = 0.0                                    # someone removed the stop in the terminal
    paper = SimpleNamespace(open_trades={"EURUSD": SimpleNamespace(
        trade=SimpleNamespace(entry_price=1.1000, stop_price=1.0950))})    # approved DISTANCE: 50 pips
    assert guard_stops(w, paper, snapshot_book(w)) is None, "the stop was restored"
    assert fake.positions[0].sl == pytest.approx(real_entry - 0.0050), \
        "the restored stop is the approved distance from the REAL fill, not the paper's absolute level"
    fake.positions[0].sl = 0.0
    why = guard_stops(w, SimpleNamespace(open_trades={}), snapshot_book(w))   # no paper reference: nothing to restore from
    assert why and "unprotected" in why
    assert any(a["code"] == "unprotected_position" for a in w.alerts.sent)
    fake.positions[0].sl = real_entry - 0.0050
    assert "could not be read" in (guard_stops(w, paper, None) or ""), "a None snapshot can never count as protected"


def test_gate_rejects_second_position_on_same_symbol_independently(tmp_path, cfg, env, calendars):
    """The gate's own snapshot catches an entry the platform engine approved against a falsely empty book (Sol review, final
    pass): one position per symbol, checked at the LAST stop before the adapter, from a verified read."""
    from plat26.models import OrderRequest
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    engine = engine_for(w, rates, OneShot(("EURUSD",)))
    feed(w, fake, engine)
    assert len(fake.positions) == 1
    req = OrderRequest(client_id="dup1", symbol="EURUSDm", side=1, lots=0.01, stop_distance=0.0050,
                       target_distance=None, sleeve_id="squad", risk_usd=5.0)
    res = w.port.place(req)                                       # straight at the gate, as a confused engine would
    assert not res.ok and res.code == "gate_position_exists"
    assert fake.n_orders == 1, "nothing further reached the terminal"


def test_gate_rejects_more_open_positions_than_symbols(tmp_path, cfg, env, calendars):
    from types import SimpleNamespace
    from plat26.models import OrderRequest
    w, fake, rates = setup(tmp_path, cfg, env, calendars)        # cfg trades ONE symbol: one open position is the maximum
    fake.positions.append(SimpleNamespace(ticket=900, symbol="GBPUSDm", type=0, volume=0.01, price_open=1.25,
                                          sl=1.245, tp=0.0, time=1_700_000_000, swap=0.0,
                                          comment="p26:squad:x1", identifier=900, magic=SQUAD_MAGIC))
    req = OrderRequest(client_id="over1", symbol="EURUSDm", side=1, lots=0.01, stop_distance=0.0050,
                       target_distance=None, sleeve_id="squad", risk_usd=5.0)
    res = w.port.place(req)
    assert not res.ok and res.code == "gate_max_open"
    assert fake.n_orders == 0


def test_target_distance_comes_from_the_production_tp_field(tmp_path, cfg, env, calendars):
    """The production Trade's field is tp_price (the Sol review found the bridge reading a name that does not exist, so every
    target was silently dropped). Pin the translation against the REAL dataclass, not a lookalike."""
    from datetime import datetime, timezone as _tz
    from agent.squad.order_bridge import _trade_levels
    from agent.squad.paper_broker import OpenPaperTrade
    from agent.types import Direction, Setup, Trade
    setup_ = Setup.__new__(Setup)                                 # the levels do not read the Setup; only the prices matter here
    t = Trade(setup=setup_, direction=Direction.LONG, entry_time=datetime(2026, 1, 1, tzinfo=_tz.utc),
              entry_price=1.1000, stop_price=1.0950, tp_price=1.1100, lot_size=0.01)
    ot = OpenPaperTrade(trade=t, agent_id="isagi", symbol="EURUSD", source_conviction=0.5, source_regime_fit=0.5,
                        source_sl_pips=50.0, source_atr_pips=None, source_h1_swing_pips=None, source_tick_id=1,
                        target_hold_hours=24.0)
    entry, stop, tp = _trade_levels(ot)
    assert (entry, stop, tp) == (1.1000, 1.0950, 1.1100)
