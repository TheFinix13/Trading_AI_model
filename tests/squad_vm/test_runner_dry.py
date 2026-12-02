"""The runner end to end in DRY mode with the real squad engine, the real platform engine and the fake terminal: it warms up,
cycles, heartbeats, reconciles, sends nothing, and the KILL file stops it."""
from __future__ import annotations

import dataclasses
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

nacl = pytest.importorskip("nacl")

import numpy as np  # noqa: E402
import signing  # noqa: E402
from fake_mt5 import FakeMT5, rates_array  # noqa: E402

import deploy.squad_vm.config as C  # noqa: E402
from deploy.squad_vm.ed25519 import key_id  # noqa: E402
from deploy.squad_vm.runner import run  # noqa: E402
from deploy.squad_vm.wiring import StartRefused  # noqa: E402

T0 = 1_700_000_000
H4 = 14_400
WARM = 310


def setup(tmp_path, cfg, env, calendars, *, bars=330):
    kid = key_id(signing.public_key())
    cfg = dataclasses.replace(cfg, approver_key_id=kid, news_calendar_dir=calendars, warmup_bars={"H4": 300})
    env = dict(env, **{C.ENV_APPROVER_KEY_ID: kid})
    os.makedirs(cfg.run_dir, exist_ok=True)
    signing.approve(["squad"], 14, "runner dry-run test window, test seed only", Path(cfg.approvals_path))
    Path(cfg.approver_key_path).write_text(signing.public_key().hex())
    rng = np.random.default_rng(11)
    closes = [float(x) for x in 1.10 + np.cumsum(rng.normal(0, 0.0012, bars))]
    fake = FakeMT5({("EURUSDm", FakeMT5.TIMEFRAME_H4): rates_array(T0, closes, H4)})
    fake.set_cursor(FakeMT5.TIMEFRAME_H4, WARM)
    return cfg, env, fake


def test_dry_run_cycles_heartbeats_and_sends_nothing(tmp_path, cfg, env, calendars):
    cfg, env, fake = setup(tmp_path, cfg, env, calendars)
    advanced = []

    def sleep_fn(s):
        advanced.append(s)
        fake.advance(FakeMT5.TIMEFRAME_H4)                        # a new H4 bar closes while the runner sleeps

    code = run(cfg, env, send_orders=False, mt5_module=fake, terminal_running=lambda p: True,
               sleep_fn=sleep_fn, max_cycles=3)
    assert code == 0
    assert fake.n_orders == 0, "a dry run must never reach order_send"
    lines = [json.loads(x) for x in Path(cfg.heartbeat_path).read_text().splitlines()]
    notes = [x["note"] for x in lines]
    assert notes[0] == "started" and notes.count("cycle") == 3
    cyc = [x for x in lines if x["note"] == "cycle"]
    assert cyc[-1]["bars_fed"] >= 1, "the runner picked up the bar that closed during the sleep"
    assert "cycle_error" not in notes, [x for x in lines if x["note"] == "cycle_error"]
    recon = json.loads(Path(cfg.recon_path).read_text())
    assert recon["broker_positions"] == [] and recon["foreign_positions"] == []
    assert ("initialize",) == tuple(fake.calls[0][:1]) and fake.calls[-1] == ("shutdown",), "attach and detach both happened"


def test_kill_file_flattens_and_exits(tmp_path, cfg, env, calendars):
    cfg, env, fake = setup(tmp_path, cfg, env, calendars)

    def sleep_fn(s):
        open(cfg.kill_file, "w").write("stop")                    # the owner drops KILL while the runner sleeps

    code = run(cfg, env, send_orders=False, mt5_module=fake, terminal_running=lambda p: True,
               sleep_fn=sleep_fn, max_cycles=10)
    assert code == 0
    notes = [json.loads(x)["note"] for x in Path(cfg.heartbeat_path).read_text().splitlines()]
    assert "kill_exit" in notes


def test_second_instance_refused(tmp_path, cfg, env, calendars):
    cfg, env, fake = setup(tmp_path, cfg, env, calendars)
    from deploy.squad_vm.locks import InstanceLock
    held = InstanceLock(cfg.instance_lock_path).acquire()
    try:
        with pytest.raises(StartRefused, match="instance lock"):
            run(cfg, env, send_orders=False, mt5_module=fake, terminal_running=lambda p: True, max_cycles=1)
    finally:
        held.release()


def test_wrong_login_refused_at_start(tmp_path, cfg, env, calendars):
    cfg, env, fake = setup(tmp_path, cfg, env, calendars)
    fake.account["login"] = int(env[C.ENV_EXPLORE])               # the terminal shows the EXPLORER's account
    with pytest.raises(StartRefused, match="identity"):
        run(cfg, env, send_orders=False, mt5_module=fake, terminal_running=lambda p: True, max_cycles=1)


def test_orders_run_requires_dedicated_attestation(tmp_path, cfg, env, calendars):
    cfg, env, fake = setup(tmp_path, cfg, env, calendars)
    env[C.ENV_ALLOW_ORDERS] = C.ALLOW_ORDERS_VALUE                # armed, but no typed attestation
    with pytest.raises(StartRefused, match="attestation"):
        run(cfg, env, send_orders=True, mt5_module=fake, terminal_running=lambda p: True, max_cycles=1)


def test_stale_calendar_refuses_start(tmp_path, cfg, env):
    stale = tmp_path / "stale_cal"
    stale.mkdir()
    (stale / "cpi_release_dates.csv").write_text("release_utc\n2020-01-14T13:30:00+00:00\n")
    (stale / "nfp_release_dates.csv").write_text("release_utc\n2020-01-10T13:30:00+00:00\n")
    (stale / "fomc_meetings.csv").write_text("kind,statement_utc\nscheduled,2020-01-29T19:00:00+00:00\n")
    cfg, env, fake = setup(tmp_path, cfg, env, str(stale))
    with pytest.raises(StartRefused):
        run(cfg, env, send_orders=False, mt5_module=fake, terminal_running=lambda p: True, max_cycles=1)
