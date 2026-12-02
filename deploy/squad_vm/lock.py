"""REAL_MONEY_LOCK (stub). The runner reads ``real_money_approval.json`` ONLY to refuse. Real mode is not implemented: no code path in this
package sends an order to an account that is not a demo, whatever the file says (03 section 3: the Squad has no real-money mode by construction).

Copied from agent_explore/deploy/explore_vm/lock.py (its own copy by design, 03 section 4)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LockResult:
    ok: bool                 # True: the runner may proceed (as a DEMO runner)
    code: str
    message: str = ""


def check_real_money_lock(path: str | Path) -> LockResult:
    """Absent file: demo run allowed. Present file: the runner refuses to start, whatever it contains, because someone has begun the real
    path and this build does not implement it (and a malformed file is refused too: fail closed)."""
    p = Path(path)
    if not p.exists():
        return LockResult(True, "no_approval_file", "demo only")
    try:
        d = json.loads(p.read_text())
    except Exception as exc:
        return LockResult(False, "approval_file_unreadable", f"{p}: {exc.__class__.__name__}")
    claimed = bool(d.get("approved")) if isinstance(d, dict) else True
    return LockResult(False, "real_mode_not_implemented",
                      f"{p} exists ({'it claims approval' if claimed else 'it does not claim approval'}); this build has no real mode and refuses to run beside it")
