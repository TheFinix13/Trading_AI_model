"""A fake file system for the dedicated-folder check, so the tests behave the same on the Mac and on the PC (where C:\\MT5-SQUAD
need not exist). Entries are Windows-style paths; ``reparse`` marks junctions and links; ``redirect`` makes ``realpath`` answer
another path (what a junction does). Copied from the explorer's test fake (its own copy by design)."""
from __future__ import annotations

import re
import stat
from types import SimpleNamespace

REPARSE = 0x400


def key(p: str) -> str:
    return re.sub(r"[\\/]+", lambda m: "\\", p).rstrip("\\").casefold() or "\\"


class FakeFs:
    def __init__(self, dirs=(r"C:", r"C:\MT5-SQUAD"), files=(r"C:\MT5-SQUAD\terminal64.exe",), reparse=(), redirect=None, unreadable=()):
        self.dirs = {key(d) for d in dirs}
        self.files = {key(f) for f in files}
        self.reparse = {key(r) for r in reparse}
        self.redirect = {key(k): v for k, v in (redirect or {}).items()}
        self.unreadable = {key(u) for u in unreadable}

    def realpath(self, p):
        return self.redirect.get(key(p), p)

    def lstat(self, p):
        k = key(p.rstrip("\\") if len(p) > 3 else p)
        if k in self.unreadable:
            raise PermissionError(13, "denied")
        attrs = REPARSE if k in self.reparse else 0
        if k in self.dirs:
            return SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_file_attributes=attrs)
        if k in self.files:
            return SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_file_attributes=attrs)
        raise FileNotFoundError(2, "no such file", p)
