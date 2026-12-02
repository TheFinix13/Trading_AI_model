"""The daily-cap ledger: append-only, locked, errs on the safe side."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from deploy.squad_vm.caps import CapLedger
from deploy.squad_vm.config import HARD_MAX_DAILY_ORDERS

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


def ledger(tmp_path, cap=2, now=NOW):
    box = {"now": now}
    led = CapLedger(str(tmp_path / "cap.jsonl"), str(tmp_path / "cap.lock"), cap, clock=lambda: box["now"])
    return led, box


def test_cap_enforced_and_release_frees(tmp_path):
    led, _ = ledger(tmp_path, cap=2)
    assert led.reserve("a") and led.reserve("b")
    assert not led.reserve("c"), "the cap of 2 is reached"
    led.release("b")
    assert led.reserve("c"), "a released slot is free again"
    led.commit("a")
    assert led.count() == 2


def test_duplicate_id_never_reserved_twice(tmp_path):
    led, _ = ledger(tmp_path, cap=5)
    assert led.reserve("x")
    assert not led.reserve("x")


def test_crash_between_reserve_and_commit_counts(tmp_path):
    led, _ = ledger(tmp_path, cap=1)
    assert led.reserve("crashed")                                 # never committed, never released
    led2, _ = ledger(tmp_path, cap=1)                             # a new process reads the same ledger
    assert not led2.reserve("next"), "a dangling reservation still counts: the cap errs on the safe side"


def test_new_day_resets(tmp_path):
    led, box = ledger(tmp_path, cap=1)
    assert led.reserve("today")
    box["now"] = NOW + timedelta(days=1)
    assert led.reserve("tomorrow")


def test_configured_cap_clamped_to_hard_constant(tmp_path):
    led, _ = ledger(tmp_path, cap=99)
    assert led.cap == HARD_MAX_DAILY_ORDERS
