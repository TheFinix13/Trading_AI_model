"""Signed Squad approvals, verified with a PUBLIC key: the PC holds no signing secret, so nothing on the PC (a file, a PowerShell
history, an environment variable) can forge an approval.

An approval is a JSON document {"payload": {...}, "signature": <hex Ed25519>} signed on the owner's Mac (the owner tool in
agent_explore/deploy/owner/owner_ed25519.py works unchanged; only the payload differs). The payload names the sleeves allowed to
trade the Squad demo (here: ``squad``), the pinned terminal, an issue time and an expiry of at most 31 days, and a written reason.
``SignedApprovals`` re-reads and re-verifies on every call (a cache keyed by the CONTENT hash of the two files, never by time or
size) and fails closed: no file -> nothing cleared; a bad signature, another terminal, an expired or not-yet-valid or over-long
approval, or a public key whose id is not the one pinned in the configuration -> ``tainted`` (the gate then refuses every order).

Adapted from agent_explore/deploy/explore_vm/approvals.py (its own copy by design, 03 section 4), without the mtf registry
dependency: the two callers here are ``tainted()`` and ``cleared(sleeve_id)``."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from .config import PINNED_TERMINAL, norm
from .ed25519 import SignatureLibraryMissing, key_id, verify

PURPOSE = "SQUAD-DEMO approval"
MAX_DAYS = 31


def canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def _dt(s: str) -> datetime:
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


class SignedApprovals:
    def __init__(self, approvals_path: str, public_key_path: str, pinned_key_id: str, clock: Callable[[], datetime]):
        self.path, self.key_path = Path(approvals_path), Path(public_key_path)
        self.pinned, self.clock = str(pinned_key_id).strip().lower(), clock
        self._cache: tuple[str, tuple[frozenset, str | None, datetime | None, datetime | None]] | None = None

    # ---- the verified content, re-derived whenever the bytes change
    def _verified(self):
        try:
            ab = self.path.read_bytes()
        except FileNotFoundError:
            return frozenset(), None, None, None                     # no approvals: nothing is cleared, nothing is wrong
        except OSError:
            return frozenset(), "approvals file unreadable", None, None
        try:
            kb = self.key_path.read_bytes()
        except OSError:
            return frozenset(), "public key file missing or unreadable", None, None
        try:
            pub = bytes.fromhex(kb.decode().strip())
        except ValueError:
            return frozenset(), "public key file is not 64 hex characters", None, None
        if len(pub) != 32 or key_id(pub) != self.pinned:
            return frozenset(), "the public key is not the one pinned in the configuration (key id differs)", None, None
        sig_key = hashlib.sha256(kb + b"|" + ab).hexdigest()
        if self._cache and self._cache[0] == sig_key:
            return self._cache[1]
        res = self._check(pub, ab)
        self._cache = (sig_key, res)
        return res

    def _check(self, pub: bytes, ab: bytes):
        bad = lambda why: (frozenset(), why, None, None)
        try:
            doc = json.loads(ab)
            payload, sig = doc["payload"], bytes.fromhex(doc["signature"])
        except Exception:
            return bad("approvals file is not a signed approval document")
        try:
            verified = verify(pub, canonical(payload), sig)
        except SignatureLibraryMissing as exc:
            return bad(str(exc))                                   # fail closed: not verified, nothing cleared, and the reason says why
        if not verified:
            return bad("the signature does not verify")
        try:
            ok = (payload.get("version") == 1 and payload.get("purpose") == PURPOSE and isinstance(payload.get("sleeves"), list)
                  and all(isinstance(x, str) and x for x in payload["sleeves"]) and norm(payload.get("terminal", "")) == norm(PINNED_TERMINAL)
                  and len(str(payload.get("note", "")).strip()) >= 10)
            issued, until = _dt(payload["issued_at"]), _dt(payload["valid_until"])
        except Exception:
            return bad("the approval payload is malformed")
        if not ok:
            return bad("the approval payload is not for this purpose, this terminal, or lacks a written reason")
        if until <= issued or until - issued > timedelta(days=MAX_DAYS):
            return bad(f"an approval may last at most {MAX_DAYS} days")
        return frozenset(payload["sleeves"]), None, issued, until

    # ---- the two methods the gate calls
    def tainted(self) -> str | None:
        sleeves, why, issued, until = self._verified()
        if why:
            return why
        if issued is not None:
            now = self.clock()
            if now < issued:
                return "the approval is not valid yet"
            if now >= until:
                return "the approval has expired"
        return None

    def cleared(self, sleeve_id: str) -> bool:
        """True only for a sleeve a VALID approval names, with no taint. No approval file means nothing is cleared."""
        sleeves, why, issued, until = self._verified()
        if why or issued is None or self.tainted():
            return False
        return sleeve_id in sleeves

    def diagnostics(self) -> dict:
        sleeves, why, issued, until = self._verified()
        return {"tainted": self.tainted(), "sleeves": sorted(sleeves), "valid_until": None if until is None else until.isoformat()}
