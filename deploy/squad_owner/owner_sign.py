#!/usr/bin/env python3
"""OWNER TOOL — Mac only. Creates the Squad owner key pair and signs the Squad demo approval.

The PRIVATE key stays on the owner's Mac in a file only the owner can read (created 0600, never overwritten, never typed into a
command line, never committed). The PC gets two files only: the PUBLIC key (hex) and the signed approvals document; it can verify
but not sign (deploy/squad_vm carries no signing code, and a test pins that). This tool signs the SQUAD payload — purpose
"SQUAD-DEMO approval", terminal C:\\MT5-SQUAD\\terminal64.exe — which the explorer's owner tool cannot produce.

  python deploy/squad_owner/owner_sign.py keygen  --private ~/.squad_approver.key --public approver_public_key.hex
  python deploy/squad_owner/owner_sign.py approve --private ~/.squad_approver.key --days 31 \
         --note "first demo month: squad players as cost probes" --out squad_approvals.json
  python deploy/squad_owner/owner_sign.py pack    --private ~/.squad_approver.key --days 31 --note "why" --outdir signoff_pack
  python deploy/squad_owner/owner_sign.py verify  --public approver_public_key.hex --approvals squad_approvals.json --key-id <16 hex>

``pack`` is the one-step path: it signs, writes both files into ``--outdir``, verifies them EXACTLY as the PC will (the same
``SignedApprovals`` code), and prints what to copy where.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from deploy.squad_vm.approvals import MAX_DAYS, PURPOSE, SignedApprovals, canonical  # noqa: E402
from deploy.squad_vm.config import PINNED_TERMINAL  # noqa: E402
from deploy.squad_vm.ed25519 import key_id  # noqa: E402

try:                                # the owner's Mac needs PyNaCl (the same vetted library the PC verifies with)
    from nacl.signing import SigningKey
except ImportError as exc:          # pragma: no cover
    raise SystemExit("PyNaCl is required on the owner's Mac: pip install PyNaCl (this tool is never run on the PC)") from exc


def _secret(private: Path) -> bytes:
    return bytes.fromhex(private.expanduser().read_text().strip())


def keygen(private: Path, public: Path) -> str:
    private = private.expanduser()
    if private.exists():
        raise SystemExit(f"{private} exists; refusing to overwrite a private key")
    secret = secrets.token_bytes(32)
    fd = os.open(private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(secret.hex() + "\n")
    pub = bytes(SigningKey(secret).verify_key)
    public.write_text(pub.hex() + "\n")
    return key_id(pub)


def approve(private: Path, sleeves: list[str], days: int, note: str, out: Path, now: datetime | None = None) -> dict:
    if not (1 <= days <= MAX_DAYS):
        raise SystemExit(f"an approval lasts between 1 and {MAX_DAYS} days (the PC refuses anything longer)")
    if len(note.strip()) < 10:
        raise SystemExit("the note is the written reason; give it at least 10 characters")
    secret = _secret(private)
    now = now or datetime.now(timezone.utc)
    payload = {"version": 1, "purpose": PURPOSE, "sleeves": sorted(sleeves), "terminal": PINNED_TERMINAL,
               "note": note, "issued_at": now.isoformat(timespec="seconds"),
               "valid_until": (now + timedelta(days=days)).isoformat(timespec="seconds")}
    doc = {"payload": payload, "signature": SigningKey(secret).sign(canonical(payload)).signature.hex()}
    out.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    return doc


def verify_as_the_pc_will(public: Path, approvals: Path, pinned_key_id: str, now: datetime | None = None) -> tuple[bool, str]:
    clock = (lambda: now) if now else (lambda: datetime.now(timezone.utc))
    r = SignedApprovals(str(approvals), str(public), pinned_key_id, clock)
    why = r.tainted()
    if why:
        return False, why
    d = json.loads(approvals.read_text())
    missing = [s for s in d["payload"]["sleeves"] if not r.cleared(s)]
    if missing:
        return False, f"sleeves {missing} are not cleared"
    return True, (f"verified: sleeves {d['payload']['sleeves']} until {d['payload']['valid_until']} "
                  f"(key id {key_id(bytes.fromhex(public.read_text().strip()))})")


def pack(private: Path, outdir: Path, sleeves: list[str], days: int, note: str) -> str:
    outdir.mkdir(parents=True, exist_ok=True)
    pub_path, app_path = outdir / "approver_public_key.hex", outdir / "squad_approvals.json"
    pub = bytes(SigningKey(_secret(private)).verify_key)
    pub_path.write_text(pub.hex() + "\n")
    approve(private, sleeves, days, note, app_path)
    ok, msg = verify_as_the_pc_will(pub_path, app_path, key_id(pub))
    if not ok:
        raise SystemExit(f"the pack does NOT verify as the PC will see it: {msg}")
    return "\n".join([
        msg,
        f"1. Copy BOTH files from {outdir}/ into C:\\MT5-SQUAD\\squad_run\\ on the PC.",
        f"2. Put the key id {key_id(pub)} in squad.json as approver_key_id, and type it again as",
        "   SQUAD_APPROVER_KEY_ID when the runner starts (start_squad.ps1 asks for it).",
        "3. The private key stays on this Mac. Nothing on the PC can sign.",
    ])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--private", required=True)
    k.add_argument("--public", required=True)
    a = sub.add_parser("approve")
    a.add_argument("--private", required=True)
    a.add_argument("--sleeves", nargs="+", default=["squad"])
    a.add_argument("--days", type=int, default=MAX_DAYS)
    a.add_argument("--note", required=True)
    a.add_argument("--out", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--public", required=True)
    v.add_argument("--approvals", required=True)
    v.add_argument("--key-id", required=True)
    p = sub.add_parser("pack")
    p.add_argument("--private", required=True)
    p.add_argument("--sleeves", nargs="+", default=["squad"])
    p.add_argument("--days", type=int, default=MAX_DAYS)
    p.add_argument("--note", required=True)
    p.add_argument("--outdir", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "keygen":
        print(f"key id {keygen(Path(args.private), Path(args.public))} (this goes in squad.json as approver_key_id)")
    elif args.cmd == "approve":
        doc = approve(Path(args.private), args.sleeves, args.days, args.note, Path(args.out))
        print(f"signed: sleeves {doc['payload']['sleeves']} until {doc['payload']['valid_until']}")
    elif args.cmd == "verify":
        ok, msg = verify_as_the_pc_will(Path(args.public), Path(args.approvals), args.key_id)
        print(msg)
        return 0 if ok else 1
    else:
        print(pack(Path(args.private), Path(args.outdir), args.sleeves, args.days, args.note))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
