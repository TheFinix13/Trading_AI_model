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
    cfg = dataclasses.replace(cfg, approver_key_id=kid, news_calendar_dir=calendars)
    env = dict(env, **{C.ENV_APPROVER_KEY_ID: kid})               # no SQUAD_ALLOW_ORDERS
    with pytest.raises(StartRefused):
        build(cfg, env, send_orders=True, mt5_module=FakeMT5({}), terminal_running=lambda p: True)
