"""Locate platform2026 (plat26) without guessing. One resolver for the Mac and the PC.

Search order:
1. ``SQUAD_PLATFORM_ROOT`` environment variable (the PC bundle sets it, or the
   operator does); the folder must contain ``plat26/__init__.py``.
2. A ``platform2026`` folder bundled NEXT TO this package (``deploy/platform2026``):
   the PC bundle layout.
3. The research checkout's platform on the Mac
   (``~/Documents/GitHub/finance-research-experiments/platform2026``).

Fail closed: when none of these holds plat26, raise with every path tried, so a
mis-deployed bundle refuses to run instead of importing some other plat26.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

CANDIDATES = (
    None,                                                    # env var, read at call time
    HERE.parent / "platform2026",                            # bundled beside squad_vm
    Path.home() / "Documents" / "GitHub" / "finance-research-experiments" / "platform2026",
)


class PlatformMissing(RuntimeError):
    pass


def platform_root(env: dict | None = None) -> Path:
    env = dict(os.environ if env is None else env)
    tried: list[str] = []
    cands: list[Path] = []
    v = (env.get("SQUAD_PLATFORM_ROOT") or "").strip()
    if v:
        cands.append(Path(v))
    cands += [c for c in CANDIDATES if c is not None]
    for c in cands:
        tried.append(str(c))
        if (c / "plat26" / "__init__.py").is_file():
            return c
    raise PlatformMissing("plat26 (platform2026) was not found; tried: " + "; ".join(tried))


def ensure_plat26(env: dict | None = None) -> Path:
    """Put the platform root on ``sys.path`` (idempotent) and return it."""
    root = platform_root(env)
    s = str(root)
    if s not in sys.path:
        sys.path.insert(0, s)
    return root
