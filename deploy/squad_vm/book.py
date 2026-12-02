"""ONE raw position read, converted ONCE: the snapshot every safety decision consumes.

The platform adapter converts a failed ``positions_get`` (None) into an empty list, so 'no positions' from it can mean 'could not
read'. Here a failed read stays None, the caller fails closed, and no decision ever mixes two reads that could disagree (Sol
review, passes two and three). Shared by the gate, the runner and the preflight."""
from __future__ import annotations

from .platform_root import ensure_plat26

ensure_plat26()

from plat26.models import Position  # noqa: E402
from plat26.mt5_adapter import parse_sleeve  # noqa: E402

SLEEVE_ID = "squad"


def snapshot(reader) -> list[Position] | None:
    """The whole position book from one raw read; None when the read failed (never an empty list for a failure)."""
    try:
        raw = reader.positions_raw()
    except Exception:                                                  # noqa: BLE001
        return None
    if raw is None:
        return None
    out = []
    for p in raw:
        out.append(Position(int(getattr(p, "identifier", None) or p.ticket), p.symbol,
                            1 if p.type == 0 else -1,                  # MT5 POSITION_TYPE_BUY == 0 (a fixed API constant)
                            float(p.volume), float(p.price_open), float(p.sl) or None, float(p.tp) or None,
                            float(p.time), parse_sleeve(p.comment), 0.0, p.comment))
    return out


def squad_of(book: list) -> list:
    return [p for p in book if p.sleeve_id == SLEEVE_ID]


def foreign_of(book: list) -> list:
    return [p for p in book if p.sleeve_id != SLEEVE_ID]
