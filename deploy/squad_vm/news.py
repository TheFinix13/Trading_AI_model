"""A news calendar for the platform governor from the three US release calendars the data session keeps (CPI, NFP, FOMC statements),
UTC, high impact, currency USD. It makes the governor refuse an entry on a symbol with a USD leg within 15 minutes of a release.

WHAT IT DOES NOT COVER (stated, not hidden): the other currencies' events (ECB, BoE, BoJ, RBA, SNB decisions, euro-area and UK data),
US data other than CPI, NFP and the FOMC statement, unscheduled events, and anything after the calendar's last date: the governor
treats a calendar whose ``loaded_until`` is before now as STALE and refuses every entry (fail closed), so the files must be
refreshed. ``loaded_until`` is the earliest of the three files' last event.

Copied from agent_explore/deploy/explore_vm/news.py (its own copy by design, 03 section 4)."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path

from .platform_root import ensure_plat26

ensure_plat26()

from plat26.risk import NewsCalendar, NewsEvent  # noqa: E402

FILES = {"cpi": "cpi_release_dates.csv", "nfp": "nfp_release_dates.csv", "fomc": "fomc_meetings.csv"}


class NewsCalendarError(RuntimeError):
    pass


def _epoch(s: str) -> float:
    d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def load_us_calendar(folder: str | Path) -> NewsCalendar:
    folder = Path(folder)
    events: list[NewsEvent] = []
    last: list[float] = []
    for kind, name in FILES.items():
        p = folder / name
        try:
            rows = list(csv.DictReader(open(p, newline="")))
        except OSError as exc:
            raise NewsCalendarError(f"news calendar file missing or unreadable: {name}") from exc
        ts = []
        for r in rows:
            try:
                if kind == "fomc":
                    if r.get("kind") != "scheduled" or not (r.get("statement_utc") or "").strip():
                        continue
                    t = _epoch(r["statement_utc"])
                else:
                    t = _epoch(r["release_utc"])
            except (KeyError, ValueError) as exc:
                raise NewsCalendarError(f"{name}: unreadable row {r}") from exc
            ts.append(t)
            events.append(NewsEvent(t, frozenset({"USD"}), "high", kind.upper()))
        if not ts:
            raise NewsCalendarError(f"{name} holds no usable event")
        last.append(max(ts))
    return NewsCalendar(tuple(sorted(events, key=lambda e: e.time)), min(last))
