"""The daily-order-cap ledger: an append-only JSONL file shared by every process that can send an order for this terminal.

A slot is RESERVED under an exclusive file lock (count and append are one critical section), then marked ``sent`` or ``released``
(a failed send gives the slot back). A crash between reserve and commit leaves ``reserved``, which counts: the cap errs on the safe
side. The cap is ``min(configured, HARD_MAX_DAILY_ORDERS)`` whatever the caller passes.

Adapted from agent_explore/deploy/explore_vm/sendguard.py's CapLedger (its own copy by design, 03 section 4)."""
from __future__ import annotations

import json
import os
from datetime import timezone
from pathlib import Path

from .config import HARD_MAX_DAILY_ORDERS
from .locks import FileLock, open_retry


class CapLedgerError(RuntimeError):
    pass


class CapLedger:
    def __init__(self, path: str, lock_path: str, cap: int, clock):
        self.path, self.lock_path, self.clock = Path(path), lock_path, clock
        self.cap = max(0, min(int(cap), HARD_MAX_DAILY_ORDERS))

    def _day(self) -> str:
        return self.clock().astimezone(timezone.utc).date().isoformat()

    def _states(self, day: str) -> dict:
        out: dict[str, str] = {}
        try:
            lines = self.path.read_text().splitlines()
        except FileNotFoundError:
            return out
        for ln in lines:
            if not ln.strip():
                continue
            try:
                d = json.loads(ln)
                if d["day"] == day:
                    out[d["id"]] = d["state"]
            except Exception as exc:
                raise CapLedgerError(f"cap ledger unreadable: {exc.__class__.__name__}") from exc
        return out

    def _append(self, rid: str, state: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open_retry(self.path, "a") as fh:                 # only the open is retried; the write and the fsync never are
            fh.write(json.dumps({"day": self._day(), "id": rid, "state": state, "ts": self.clock().timestamp(), "pid": os.getpid()}, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def count(self) -> int:
        return sum(1 for s in self._states(self._day()).values() if s in ("reserved", "sent"))

    def reserve(self, rid: str) -> bool:
        """True and the slot is taken; False when the day's cap is already reached. Raises ``CapLedgerError``/``LockBusy`` rather than guess."""
        with FileLock(self.lock_path, timeout=10.0):
            st = self._states(self._day())
            if rid in st and st[rid] in ("reserved", "sent"):
                return False                                              # the same order id is never reserved twice
            if sum(1 for s in st.values() if s in ("reserved", "sent")) >= self.cap:
                return False
            self._append(rid, "reserved")
            return True

    def commit(self, rid: str) -> None:
        with FileLock(self.lock_path, timeout=10.0):
            self._append(rid, "sent")

    def release(self, rid: str) -> None:
        with FileLock(self.lock_path, timeout=10.0):
            self._append(rid, "released")
