"""squad_vm: the Squad's demo-order runner, modelled on agent_explore/deploy/explore_vm (03 section 4).

Its own copy with its own pinned constants, NEVER a parametrised share with the
explorer: a shared package is one change away from a shared terminal. A static
test fails if the explorer's pinned path appears anywhere in this package or
the squad's in the explorer's (tests/squad_vm/test_static_pins.py).

Order path (03 section 3): SquadEngine -> order bridge (agent/squad/order_bridge.py)
-> plat26 allocator -> plat26 risk governor -> plat26 MT5Port behind the guards.
Nothing here imports agent/live/* (v1's order modules) and nothing but the
platform adapter can reach ``order_send``.

The platform2026 package (plat26) is imported from the research checkout on the
Mac (tests) and from the bundled copy on the PC; ``platform_root.ensure_plat26``
is the one place that resolves it.
"""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
