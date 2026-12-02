"""Static pins (03 section 4): the squad package and the explorer package are separate copies with separate pinned paths, and the
squad's order path imports nothing from v1's live code, the explorer, or the research tree."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PKG = REPO / "deploy" / "squad_vm"
BRIDGE = REPO / "agent" / "squad" / "order_bridge.py"
FRE_EXPLORE = Path.home() / "Documents/GitHub/finance-research-experiments/agent_explore/deploy/explore_vm"


def sources(folder: Path):
    return sorted(folder.rglob("*.py"))


def test_squad_pin_is_squad_and_forbidden_markers_cover_the_other_three():
    import deploy.squad_vm.config as C
    assert C.PINNED_TERMINAL == r"C:\MT5-SQUAD\terminal64.exe"
    assert "mt5-v2" in C.FORBIDDEN_MARKERS and "mt5-explore" in C.FORBIDDEN_MARKERS
    assert "metatrader 5 exness" in C.FORBIDDEN_MARKERS and "program files" in C.FORBIDDEN_MARKERS


def test_explorer_pin_appears_only_as_a_refuse_constant():
    """`MT5-EXPLORE` may appear in squad code ONLY in config.py, as the refuse-list constant. Anywhere else means the packages are
    bleeding into each other."""
    for p in sources(PKG) + [BRIDGE]:
        if p.name == "config.py" and p.parent == PKG:
            continue
        src = p.read_text()
        assert "MT5-EXPLORE" not in src, f"{p.relative_to(REPO)} names the explorer's terminal"
        assert "MT5-V2" not in src, f"{p.relative_to(REPO)} names v1's terminal"


@pytest.mark.skipif(not FRE_EXPLORE.is_dir(), reason="finance-research-experiments is not checked out on this machine")
def test_squad_pin_absent_from_the_explorer_package():
    for p in sources(FRE_EXPLORE):
        assert "MT5-SQUAD" not in p.read_text(), f"{p.name} in explore_vm names the squad's terminal"


def test_no_foreign_imports_in_the_order_path():
    """Nothing in the squad order path imports v1's live code (agent.live), the explorer (explore_vm / agent_explore), or the
    research tree (mtf). MetaTrader5 appears only inside mt5_io.open_raw (a function body, never at module import)."""
    forbidden = re.compile(r"^\s*(from|import)\s+(agent\.live|agent_explore|explore_vm|mtf)\b", re.M)
    for p in sources(PKG) + [BRIDGE]:
        src = p.read_text()
        m = forbidden.search(src)
        assert m is None, f"{p.relative_to(REPO)} imports {m.group(2) if m else ''}"
    top_level_mt5 = re.compile(r"^(from|import)\s+MetaTrader5\b", re.M)
    for p in sources(PKG) + [BRIDGE]:
        assert not top_level_mt5.search(p.read_text()), f"{p.relative_to(REPO)} imports MetaTrader5 at module level"


def test_bridge_cannot_place_orders():
    """The bridge returns Signals and nothing else: no broker import, no request construction, no send call (as CODE — the
    docstring may and does name these things to say they are absent)."""
    import ast
    tree = ast.parse(BRIDGE.read_text())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            mods.add(node.module or "")
    forbidden = {"MetaTrader5", "plat26.mt5_adapter", "plat26.port", "agent.live"}
    assert not (mods & forbidden), f"the bridge imports {mods & forbidden}"
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
            {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "order_send" not in names and "OrderRequest" not in names and "place" not in names


def test_hard_constants_in_code_not_config():
    """The hard caps live in config.py as module constants and the dataclass refuses values above them (tested in
    test_config_and_logins); here we pin that the CONSTANTS themselves have not been quietly edited upward."""
    import deploy.squad_vm.config as C
    assert (C.HARD_MAX_DAILY_ORDERS, C.HARD_MAX_BALANCE_CAP) == (10, 1000.0)
    assert (C.BASE_RISK_FRAC, C.MAX_RISK_FRAC) == (0.005, 0.01)
