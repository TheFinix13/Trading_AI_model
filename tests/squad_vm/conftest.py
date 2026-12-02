"""Shared fixtures for the Squad VM tests. The suite runs on the Mac (and on the PC) with NO MetaTrader5 module and no real
C:\\ paths: the dedicated-folder machinery gets a fake file system, every test gets its own run folder, and the terminal-wide lock
folder is redirected into tmp. PyNaCl comes from the shared venv when installed, else from the explorer's test-only unpacked wheels
(the deploy/.test_libs folder in finance-research-experiments)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    import nacl  # noqa: F401
except ImportError:
    _libs = Path.home() / "Documents/GitHub/finance-research-experiments/agent_explore/deploy/.test_libs"
    if _libs.is_dir():
        sys.path.append(str(_libs))

from deploy.squad_vm.platform_root import ensure_plat26  # noqa: E402

ensure_plat26()

import deploy.squad_vm.config as C  # noqa: E402


@pytest.fixture(autouse=True)
def fake_windows_folder(monkeypatch, tmp_path):
    from fakefs import FakeFs
    monkeypatch.setattr(C, "DEFAULT_FS", FakeFs())
    monkeypatch.setattr(C, "RUN_DIR_PIN", None)                           # every test uses its own temporary run folder
    monkeypatch.setattr(C, "LOCK_DIR", str(tmp_path / "_terminal_locks"))


@pytest.fixture
def cfg(tmp_path):
    return C.SquadConfig(terminal_path=C.PINNED_TERMINAL, run_dir=str(tmp_path / "squad_run"),
                         symbols=("EURUSD",), approver_key_id="0" * 16, poll_seconds=5.0,
                         warmup_bars={"H4": 300})


@pytest.fixture
def env():
    return {C.ENV_LOGIN: "7412345002", C.ENV_V1: "7412345001", C.ENV_EXPLORE: "7412345003",
            C.ENV_REAL: "60012345", C.ENV_APPROVER_KEY_ID: "0" * 16}


@pytest.fixture
def calendars(tmp_path):
    """Synthetic far-future US calendars so the governor's staleness gate never bites a test (and no real release sits near the
    fake bar times)."""
    d = tmp_path / "calendars"
    d.mkdir()
    (d / "cpi_release_dates.csv").write_text("release_utc\n2039-01-12T13:30:00+00:00\n")
    (d / "nfp_release_dates.csv").write_text("release_utc\n2039-01-08T13:30:00+00:00\n")
    (d / "fomc_meetings.csv").write_text("kind,statement_utc\nscheduled,2039-01-27T19:00:00+00:00\n")
    return str(d)


def pytest_sessionfinish(session, exitstatus):
    if not sys.platform.startswith("win") and (Path.cwd() / "C:\\MT5-SQUAD").exists():
        print("\nERROR: a test created a folder named 'C:\\\\MT5-SQUAD' in the working directory (the lock folder was not redirected)")
        session.exitstatus = 1
