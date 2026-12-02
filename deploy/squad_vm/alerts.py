"""Alerts: nothing is sent over a network from this package, ever. Every alert is journalled; if ``alerts_path`` is set it is also appended as one
JSON line to that file, which the existing alert policy (quiet hours, grouping, Telegram) may read. No Telegram, no HTTP, no tokens here.

Copied from agent_explore/deploy/explore_vm/alerts.py (its own copy by design, 03 section 4)."""
from __future__ import annotations

import json
from pathlib import Path


class AlertSink:
    def __init__(self, journal, path: str = "", clock=None):
        self.journal, self.path, self.clock = journal, path, clock
        self.sent: list[dict] = []

    def alert(self, level: str, code: str, message: str) -> None:
        ts = self.clock().timestamp() if self.clock else 0.0
        rec = {"level": level, "code": code, "message": message[:300], "ts": ts, "source": "squad_vm"}
        self.sent.append(rec)
        self.journal.append("alert", {"level": level, "message": message[:300], "reason_code": code}, ts or 1.0)
        if self.path:
            p = Path(self.path)
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a") as fh:
                fh.write(json.dumps(rec, sort_keys=True) + "\n")
