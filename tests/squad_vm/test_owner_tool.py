"""The Mac-side owner tool produces exactly what the PC's verifier accepts, and nothing it refuses."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

owner = pytest.importorskip("deploy.squad_owner.owner_sign", reason="PyNaCl (signing side) is not available")

from deploy.squad_vm.approvals import SignedApprovals  # noqa: E402

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def make_keys(tmp_path):
    priv, pub = tmp_path / "owner.key", tmp_path / "approver_public_key.hex"
    kid = owner.keygen(priv, pub)
    return priv, pub, kid


def test_keygen_approve_and_verify_as_the_pc_will(tmp_path):
    priv, pub, kid = make_keys(tmp_path)
    assert len(kid) == 16
    out = tmp_path / "squad_approvals.json"
    doc = owner.approve(priv, ["squad"], 31, "first demo month: cost probes at minimum risk", out, now=NOW)
    assert doc["payload"]["purpose"] == "SQUAD-DEMO approval"
    ok, msg = owner.verify_as_the_pc_will(pub, out, kid, now=NOW + timedelta(days=1))
    assert ok, msg
    r = SignedApprovals(str(out), str(pub), kid, lambda: NOW + timedelta(days=1))
    assert r.tainted() is None and r.cleared("squad") and not r.cleared("other")


def test_keygen_refuses_to_overwrite_a_private_key(tmp_path):
    priv, pub, _ = make_keys(tmp_path)
    with pytest.raises(SystemExit):
        owner.keygen(priv, pub)


def test_approve_refuses_over_31_days_and_a_thin_note(tmp_path):
    priv, pub, kid = make_keys(tmp_path)
    with pytest.raises(SystemExit):
        owner.approve(priv, ["squad"], 32, "a perfectly fine written reason", tmp_path / "a.json", now=NOW)
    with pytest.raises(SystemExit):
        owner.approve(priv, ["squad"], 31, "too thin", tmp_path / "a.json", now=NOW)


def test_a_tampered_approval_fails_the_pc_verifier(tmp_path):
    priv, pub, kid = make_keys(tmp_path)
    out = tmp_path / "squad_approvals.json"
    owner.approve(priv, ["squad"], 31, "first demo month: cost probes at minimum risk", out, now=NOW)
    doc = json.loads(out.read_text())
    doc["payload"]["sleeves"] = ["squad", "intruder"]
    out.write_text(json.dumps(doc))
    ok, msg = owner.verify_as_the_pc_will(pub, out, kid, now=NOW + timedelta(days=1))
    assert not ok and "signature" in msg


def test_a_wrong_key_id_fails(tmp_path):
    priv, pub, kid = make_keys(tmp_path)
    out = tmp_path / "squad_approvals.json"
    owner.approve(priv, ["squad"], 31, "first demo month: cost probes at minimum risk", out, now=NOW)
    ok, msg = owner.verify_as_the_pc_will(pub, out, "0" * 16, now=NOW + timedelta(days=1))
    assert not ok and "pinned" in msg


def test_pack_writes_both_files_and_self_verifies(tmp_path):
    priv, pub, kid = make_keys(tmp_path)
    outdir = tmp_path / "signoff"
    text = owner.pack(priv, outdir, ["squad"], 31, "first demo month: cost probes at minimum risk")
    assert (outdir / "approver_public_key.hex").exists() and (outdir / "squad_approvals.json").exists()
    assert kid in text                                                       # the instructions carry the key id
    r = SignedApprovals(str(outdir / "squad_approvals.json"), str(outdir / "approver_public_key.hex"), kid,
                        lambda: datetime.now(timezone.utc))
    assert r.tainted() is None and r.cleared("squad")
