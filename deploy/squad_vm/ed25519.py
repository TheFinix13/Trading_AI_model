"""Ed25519 signature VERIFICATION through PyNaCl (libsodium), a maintained library: this package carries no signature mathematics of its own.

The VM holds only PUBLIC keys. There is no signing function in this package and none in the PC bundle's code (the owner's tool lives in
agent_explore/deploy/owner/owner_ed25519.py on the Mac; the tests sign with a published TEST seed in tests/squad_vm/signing.py). The
library is imported on first use, so the package still imports where it is absent, and then every approval fails closed with
``SignatureLibraryMissing`` (reported by ``SignedApprovals`` as a taint: nothing is cleared).

Copied from agent_explore/deploy/explore_vm/ed25519.py (its own copy by design, 03 section 4)."""
from __future__ import annotations

import hashlib


class SignatureLibraryMissing(RuntimeError):
    pass


def _lib():
    try:
        from nacl.exceptions import BadSignatureError, CryptoError
        from nacl.signing import VerifyKey
    except ImportError as exc:
        raise SignatureLibraryMissing("PyNaCl is not installed in this environment: approvals cannot be verified (nothing is cleared)") from exc
    return VerifyKey, (BadSignatureError, CryptoError, ValueError, TypeError)


def verify(public: bytes, msg: bytes, signature: bytes) -> bool:
    """True only for a valid signature of ``msg`` under the 32-byte public key. A malformed or altered input is False, never an exception.
    Raises ``SignatureLibraryMissing`` when the library is not installed (the caller must treat that as 'not verified')."""
    VerifyKey, errors = _lib()
    if not (isinstance(public, (bytes, bytearray)) and isinstance(signature, (bytes, bytearray)) and isinstance(msg, (bytes, bytearray))):
        return False
    if len(public) != 32 or len(signature) != 64:
        return False
    try:
        VerifyKey(bytes(public)).verify(bytes(msg), bytes(signature))
        return True
    except errors:
        return False


def key_id(public: bytes) -> str:
    """A short public identifier of a public key (first 16 hex of its SHA-256)."""
    return hashlib.sha256(public).hexdigest()[:16]
