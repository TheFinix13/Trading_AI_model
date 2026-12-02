"""The configuration refuses everything the plan says it must refuse: caps above the hard constants, risk above 0.5 per cent,
paths that touch the other three terminals, and logins that are missing, malformed or shared."""
from __future__ import annotations

import dataclasses

import pytest

import deploy.squad_vm.config as C
from deploy.squad_vm.config import ConfigRefused, SquadConfig, logins


def test_example_config_validates(cfg):
    assert cfg.problems() == []


@pytest.mark.parametrize("field,value,why", [
    ("daily_order_cap", 11, "a file may only go lower than the hard cap of 10"),
    ("daily_order_cap", 0, "zero orders is not a runnable configuration"),
    ("balance_cap_usd", 2000.0, "a file may only go lower than the 1,000 USD hard cap"),
    ("base_risk_frac", 0.006, "risk above 0.5 per cent needs a code change, not a file edit"),
    ("base_risk_frac", 0.0, "zero risk cannot size a trade"),
    ("suffix", "toolong", "suffix is at most four characters"),
    ("symbols", (), "no symbols, nothing to run"),
    ("approver_key_id", "not-hex", "the key id is 16 hex characters"),
    ("poll_seconds", 1.0, "polling faster than 5 s hammers the terminal"),
])
def test_bad_values_refused(cfg, field, value, why):
    bad = dataclasses.replace(cfg, **{field: value})
    assert bad.problems(), why
    with pytest.raises(ConfigRefused):
        bad.validate()


@pytest.mark.parametrize("field,value", [
    ("terminal_path", C.EXPLORE_TERMINAL),                       # the explorer's terminal
    ("terminal_path", C.V1_TERMINAL),                            # v1's terminal
    ("terminal_path", C.REAL_TERMINAL),                          # the REAL terminal: never automated
    ("run_dir", r"C:\MT5-EXPLORE\squad_run"),
    ("run_dir", r"C:\Program Files\somewhere"),
])
def test_foreign_terminal_paths_refused(cfg, field, value):
    bad = dataclasses.replace(cfg, **{field: value})
    assert bad.problems(), f"{field}={value} must be refused: it touches another terminal"


def test_pinned_terminal_is_the_squad(cfg):
    assert "MT5-SQUAD" in C.PINNED_TERMINAL
    assert cfg.terminal_path == C.PINNED_TERMINAL


# ------------------------------------------------------------------ the four-login rule
def test_logins_ok(env):
    squad, v1, explore, real = logins(env)
    assert (squad, v1, explore, real) == (7412345002, 7412345001, 7412345003, 60012345)


@pytest.mark.parametrize("missing", [C.ENV_LOGIN, C.ENV_V1, C.ENV_EXPLORE, C.ENV_REAL])
def test_missing_login_refused(env, missing):
    del env[missing]
    with pytest.raises(ConfigRefused):
        logins(env)


def test_duplicate_logins_refused(env):
    env[C.ENV_V1] = env[C.ENV_LOGIN]
    with pytest.raises(ConfigRefused):
        logins(env)


def test_non_numeric_login_refused(env):
    env[C.ENV_REAL] = "sixty-million"
    with pytest.raises(ConfigRefused):
        logins(env)


def test_hard_constants_hold():
    assert C.HARD_MAX_DAILY_ORDERS == 10
    assert C.HARD_MAX_BALANCE_CAP == 1000.0
    assert C.BASE_RISK_FRAC == 0.005
    assert C.MAX_RISK_FRAC == 0.01
