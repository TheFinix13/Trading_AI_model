"""TEST-ONLY signer: signs Squad approval documents with a seed that is PUBLIC (it is in the test files) and so worth nothing.
The owner's real tool is ``agent_explore/deploy/owner/owner_ed25519.py`` (Mac only). ``test_approvals.py`` pins that nothing in the
squad_vm package can sign."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nacl.signing import SigningKey

from deploy.squad_vm.approvals import PURPOSE, canonical
from deploy.squad_vm.config import PINNED_TERMINAL

SEED = bytes(range(32))                                 # public, worthless


def public_key() -> bytes:
    return bytes(SigningKey(SEED).verify_key)


def sign(msg: bytes) -> bytes:
    return SigningKey(SEED).sign(msg).signature


def approve(sleeves: list[str], days: int, note: str, out: Path, now: datetime | None = None,
            terminal: str | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    payload = {"version": 1, "purpose": PURPOSE, "sleeves": sorted(sleeves), "terminal": terminal or PINNED_TERMINAL,
               "note": note, "issued_at": now.isoformat(timespec="seconds"),
               "valid_until": (now + timedelta(days=days)).isoformat(timespec="seconds")}
    doc = {"payload": payload, "signature": sign(canonical(payload)).hex()}
    out.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    return doc
