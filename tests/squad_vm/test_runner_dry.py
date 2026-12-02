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
    cfg = dataclasses.replace(cfg, alerts_path=os.path.join(cfg.run_dir, "alerts.jsonl"))
    env[C.ENV_ALLOW_ORDERS] = C.ALLOW_ORDERS_VALUE                # armed, but no typed attestation
    with pytest.raises(StartRefused, match="attestation"):
        run(cfg, env, send_orders=True, mt5_module=fake, terminal_running=lambda p: True, max_cycles=1)


def test_bar_cursor_persisted_and_outage_replayed(tmp_path, cfg, env, calendars):
    """A restart replays the closed bars it missed (the Sol review: skipping to the latest bar silently loses paper exits)."""
    cfg, env, fake = setup(tmp_path, cfg, env, calendars)
    code = run(cfg, env, send_orders=False, mt5_module=fake, terminal_running=lambda p: True,
               sleep_fn=lambda s: fake.advance(FakeMT5.TIMEFRAME_H4), max_cycles=2)
    assert code == 0
    cur = json.loads(Path(cfg.run_dir, "bar_cursor.json").read_text())
    t_before = cur["EURUSD"]
    for _ in range(5):                                            # five H4 bars close while the runner is down
        fake.advance(FakeMT5.TIMEFRAME_H4)
    code = run(cfg, env, send_orders=False, mt5_module=fake, terminal_running=lambda p: True,
               sleep_fn=lambda s: None, max_cycles=1)
    assert code == 0
    lines = [json.loads(x) for x in Path(cfg.heartbeat_path).read_text().splitlines()]
    last_cycle = [x for x in lines if x["note"] == "cycle"][-1]
    assert last_cycle["bars_fed"] == 5, "every missed bar was replayed, oldest first"
    assert json.loads(Path(cfg.run_dir, "bar_cursor.json").read_text())["EURUSD"] == t_before + 5 * H4


def test_kill_flatten_failure_reports_and_exits_nonzero(tmp_path, cfg, env, calendars, monkeypatch):
    """If a KILL-triggered close cannot empty the book, the runner must say so (exit 4, critical alert), never 'closed N'."""
    import deploy.squad_vm.runner as R
    cfg, env, fake = setup(tmp_path, cfg, env, calendars)
    open(cfg.kill_file, "w").write("stop")                        # KILL present from the first cycle
    monkeypatch.setattr(R, "flatten_squad", lambda w, attempts=3: ([(42, False, "mocked close failure")],
                                                                   [__import__("types").SimpleNamespace(ticket=42)], True))
    # the KILL check runs before start refuses on an existing kill file, so bypass the start check by removing it there only
    real_exists = os.path.exists
    calls = {"n": 0}

    def exists(p):
        if p == cfg.kill_file:
            calls["n"] += 1
            return calls["n"] > 1                                 # absent for the start check, present for the loop
        return real_exists(p)

    monkeypatch.setattr(os.path, "exists", exists)
    code = run(cfg, env, send_orders=False, mt5_module=fake, terminal_running=lambda p: True,
               sleep_fn=lambda s: None, max_cycles=3)
    assert code == 4
    notes = [json.loads(x)["note"] for x in Path(cfg.heartbeat_path).read_text().splitlines()]
    assert "kill_exit_failed" in notes


def test_kill_with_unreadable_book_never_reports_verified_empty(tmp_path, cfg, env, calendars, monkeypatch):
    """The adapter converts a FAILED positions_get (None) into an empty list, so the KILL verification must use the RAW read:
    an unreadable book exits 4 (unverified), never 0 ('verified empty') — Sol review, second pass."""
    cfg, env, fake = setup(tmp_path, cfg, env, calendars)
    open(cfg.kill_file, "w").write("stop")
    real_exists = os.path.exists
    calls = {"n": 0}

    def exists(p):
        if p == cfg.kill_file:
            calls["n"] += 1
            return calls["n"] > 1
        return real_exists(p)

    monkeypatch.setattr(os.path, "exists", exists)
    fake.positions_none = True                                    # every positions_get fails from the start of the loop
    code = run(cfg, env, send_orders=False, mt5_module=fake, terminal_running=lambda p: True,
               sleep_fn=lambda s: None, max_cycles=3)
    assert code == 4
    lines = [json.loads(x) for x in Path(cfg.heartbeat_path).read_text().splitlines()]
    failed = [x for x in lines if x["note"] == "kill_exit_failed"]
    assert failed and failed[0]["verified"] is False


def test_corrupt_bar_cursor_refuses_start(tmp_path, cfg, env, calendars):
    cfg, env, fake = setup(tmp_path, cfg, env, calendars)
    os.makedirs(cfg.run_dir, exist_ok=True)
    Path(cfg.run_dir, "bar_cursor.json").write_text("{not json")
    with pytest.raises(StartRefused, match="cursor"):
        run(cfg, env, send_orders=False, mt5_module=fake, terminal_running=lambda p: True,
            sleep_fn=lambda s: None, max_cycles=1)


def test_stale_calendar_refuses_start(tmp_path, cfg, env):
    stale = tmp_path / "stale_cal"
    stale.mkdir()
    (stale / "cpi_release_dates.csv").write_text("release_utc\n2020-01-14T13:30:00+00:00\n")
    (stale / "nfp_release_dates.csv").write_text("release_utc\n2020-01-10T13:30:00+00:00\n")
    (stale / "fomc_meetings.csv").write_text("kind,statement_utc\nscheduled,2020-01-29T19:00:00+00:00\n")
    cfg, env, fake = setup(tmp_path, cfg, env, str(stale))
    with pytest.raises(StartRefused):
        run(cfg, env, send_orders=False, mt5_module=fake, terminal_running=lambda p: True, max_cycles=1)
