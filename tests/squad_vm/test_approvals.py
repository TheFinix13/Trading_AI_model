"""Signed approvals: verify-only on the PC, fail closed on everything. Includes the mutation test: a single flipped byte in the
approvals file, or a swapped public key, must taint the whole mechanism."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

nacl = pytest.importorskip("nacl", reason="PyNaCl (or the explorer's .test_libs copy) is needed to SIGN test approvals")

import signing  # noqa: E402  (tests/squad_vm/signing.py)
from deploy.squad_vm.approvals import SignedApprovals  # noqa: E402
from deploy.squad_vm.ed25519 import key_id  # noqa: E402

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def mk(tmp_path, *, sleeves=("squad",), days=14, note="first demo window for the squad sleeve", now=NOW, terminal=None,
       write_key=True, clock_now=NOW):
    ap = tmp_path / "squad_approvals.json"
    kp = tmp_path / "approver_public_key.hex"
    signing.approve(list(sleeves), days, note, ap, now=now, terminal=terminal)
    if write_key:
        kp.write_text(signing.public_key().hex())
    return SignedApprovals(str(ap), str(kp), key_id(signing.public_key()), clock=lambda: clock_now), ap, kp


def test_valid_approval_clears_squad_only(tmp_path):
    reg, *_ = mk(tmp_path)
    assert reg.tainted() is None
    assert reg.cleared("squad")
    assert not reg.cleared("explore_h1_breakout")


def test_no_file_nothing_cleared(tmp_path):
    kp = tmp_path / "k.hex"
    kp.write_text(signing.public_key().hex())
    reg = SignedApprovals(str(tmp_path / "none.json"), str(kp), key_id(signing.public_key()), clock=lambda: NOW)
    assert reg.tainted() is None                                  # absent is not an error…
    assert not reg.cleared("squad")                               # …but nothing is cleared either


def test_expired_taints(tmp_path):
    reg, *_ = mk(tmp_path, days=5, clock_now=NOW + timedelta(days=6))
    assert reg.tainted() == "the approval has expired"
    assert not reg.cleared("squad")


def test_not_yet_valid_taints(tmp_path):
    reg, *_ = mk(tmp_path, now=NOW + timedelta(days=1), clock_now=NOW)
    assert reg.tainted() == "the approval is not valid yet"


def test_over_31_days_refused(tmp_path):
    reg, *_ = mk(tmp_path, days=32)
    assert "31 days" in (reg.tainted() or "")


def test_wrong_terminal_refused(tmp_path):
    reg, *_ = mk(tmp_path, terminal=r"C:\MT5-EXPLORE\terminal64.exe")
    assert reg.tainted() is not None
    assert not reg.cleared("squad")


def test_short_note_refused(tmp_path):
    reg, *_ = mk(tmp_path, note="ok")
    assert reg.tainted() is not None


def test_mutation_single_byte_flip_taints(tmp_path):
    reg, ap, _ = mk(tmp_path)
    assert reg.cleared("squad")
    doc = json.loads(ap.read_text())
    doc["payload"]["sleeves"] = ["squad", "anything_else"]        # tamper with the payload, keep the old signature
    ap.write_text(json.dumps(doc, sort_keys=True))
    assert reg.tainted() == "the signature does not verify"
    assert not reg.cleared("squad")
    assert not reg.cleared("anything_else")


def test_wrong_public_key_taints(tmp_path):
    from nacl.signing import SigningKey
    reg, _, kp = mk(tmp_path)
    other = bytes(SigningKey(b"\x07" * 32).verify_key)
    kp.write_text(other.hex())                                    # swap the key file; the pinned key id no longer matches
    assert "not the one pinned" in (reg.tainted() or "")
    assert not reg.cleared("squad")


def test_package_cannot_sign():
    """The PC-side package must hold VERIFY-only code: no signing import anywhere under deploy/squad_vm."""
    pkg = Path(__file__).resolve().parents[2] / "deploy" / "squad_vm"
    for p in pkg.rglob("*.py"):
        src = p.read_text()
        assert "SigningKey(" not in src and "import SigningKey" not in src and ".sign(" not in src, \
            f"{p.name} can sign: the PC must never hold that capability (verify-only: VerifyKey is the one allowed import)"
