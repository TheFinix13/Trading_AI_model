"""The weekly process scoreboard: six lines over REAL fills, each pass or fail, judged from the run folder's own artefacts.

The scoreboard answers one question honestly: did the Squad's live process do EXACTLY what the paper process promised, at the cost
the model assumed? It never judges whether the players have an edge (that is round 1's job). Eight consecutive green weeks is the
goal-B target (08 section "goal B"); the realised-cost table it produces replaces placeholder costs in every future card.

The six lines (08, workstream 2):

1. cost        — realised entry spread + entry slippage (both recorded on the FILL journal event from the live bid/ask at send)
                 plus realised swap and commission (summed from the broker's own deals on the CLOSE event), against the cost
                 model's spread + slippage + two commission sides at the same hour. Pass: realised <= 1.2 x modelled.
                 Known limit, stated on every report: the EXIT side's spread and slippage are not observable from the journal
                 (the close event's bid and ask are the deal price), so both sides of the comparison carry entry-side
                 spread+slippage only; swap and commission are realised in full.
2. worst_loss  — the worst single closed trade in R (net USD / risk USD). Pass: no loss worse than -1.1 R.
3. sizing      — every FILL matches its approved ORDER_INTENT exactly (paired by client id, same lot) and its realised risk is at
                 most base_risk_frac of the equity the allocator sized against (``sizing_basis``). Pass: every fill exact.
4. breaches    — zero rule breaches: no critical alert in the breach classes (unprotected position, foreign position, failed KILL
                 flatten, ambiguous send, identity refusals, unknown close risk) and no day in the cap ledger over the hard cap.
5. recon       — 100 per cent journal-to-broker reconciliation: every CLOSE has its FILL, every FILL is closed or standing in the
                 last reconciliation snapshot, and no foreign-position alert fired.
6. uptime      — heartbeats cover at least 99 per cent of FX market hours (Sunday 22:00 UTC to Friday 22:00 UTC) in the week; a
                 gap longer than three poll intervals counts as down.

A week with no closed trades leaves lines 1-2 (and 3 when there were no fills) at ``no_trades``: the week can still be green on
the process lines, and the report says plainly that no cost evidence was added. A journal whose hash chain does not verify fails
everything (``plat26.journal.Journal.read`` refuses to read it).

Read-only: this module never talks to a terminal and never imports MetaTrader5, so it runs on the Mac against a copied run folder
exactly as it runs on the PC against the live one. Output goes to ``<run_dir>/scoreboard/``: a dated markdown report, the same
numbers as JSON, and an appended history line from which the green-week streak is counted.
"""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .platform_root import ensure_plat26

ensure_plat26()

from plat26 import journal as J  # noqa: E402
from plat26.costs import CostTable, NoCostData  # noqa: E402
from plat26.specs import load_catalog  # noqa: E402

from .config import BASE_RISK_FRAC, HARD_MAX_DAILY_ORDERS  # noqa: E402
from .wiring import PROBE, SPREADS, UNIVERSE_CSV  # noqa: E402

COST_RATIO_LIMIT = 1.2
WORST_LOSS_LIMIT_R = -1.1
UPTIME_FLOOR = 0.99
GREEN_TARGET_WEEKS = 8

# a critical alert with one of these reason codes means a RULE was broken (or could not be proven kept), not merely that a
# protection fired; the governor's halts are the system working and are listed as context, never counted here
BREACH_CODES = ("unprotected_position", "foreign_position", "kill_flatten_failed", "gate_send_ambiguous", "close_risk_unknown")
BREACH_PREFIXES = ("cycle_gate_login_", "gate_login_")


@dataclass
class Line:
    name: str
    verdict: str                      # "pass" | "fail" | "no_trades"
    value: str                        # the headline number, already formatted
    detail: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.verdict != "fail"


# --------------------------------------------------------------------------- time helpers
def week_bounds(monday: date) -> tuple[float, float]:
    if monday.weekday() != 0:
        raise ValueError(f"{monday.isoformat()} is not a Monday: the scoreboard week runs Monday 00:00 UTC to Monday 00:00 UTC")
    start = datetime(monday.year, monday.month, monday.day, tzinfo=timezone.utc)
    return start.timestamp(), (start + timedelta(days=7)).timestamp()


def last_complete_week(now: datetime) -> date:
    d = now.astimezone(timezone.utc).date()
    return d - timedelta(days=d.weekday() + 7)


def _open_at(t: float) -> bool:
    dt = datetime.fromtimestamp(t, tz=timezone.utc)
    wd, h = dt.weekday(), dt.hour
    if wd == 5:                                              # Saturday
        return False
    if wd == 4 and h >= 22:                                  # Friday from 22:00
        return False
    if wd == 6 and h < 22:                                   # Sunday before 22:00
        return False
    return True


def market_intervals(start: float, end: float) -> list[tuple[float, float]]:
    """FX market-open intervals inside [start, end), walked hour by hour (open and close both fall on an exact UTC hour)."""
    first_hour = start - (start % 3600)
    out: list[tuple[float, float]] = []
    t = first_hour
    while t < end:
        seg = (max(t, start), min(t + 3600, end))
        if seg[0] < seg[1] and _open_at(t):
            if out and abs(out[-1][1] - seg[0]) < 1e-9:
                out[-1] = (out[-1][0], seg[1])
            else:
                out.append(seg)
        t += 3600
    return out


def _overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


# --------------------------------------------------------------------------- artefact readers
def read_heartbeats(path: str) -> list[dict]:
    out = []
    try:
        with open(path) as fh:
            for ln in fh:
                if not ln.strip():
                    continue
                d = json.loads(ln)
                d["_ts"] = datetime.fromisoformat(d["ts"]).timestamp()
                out.append(d)
    except FileNotFoundError:
        return []
    out.sort(key=lambda d: d["_ts"])
    return out


def read_recon(path: str) -> dict | None:
    try:
        with open(path) as fh:
            return json.load(fh)
    except (FileNotFoundError, ValueError):
        return None


def cap_day_counts(path: str) -> dict[str, int]:
    """Orders that HELD a slot per UTC day: the final state of each (day, id) wins, exactly as the ledger itself counts."""
    states: dict[tuple[str, str], str] = {}
    try:
        with open(path) as fh:
            for ln in fh:
                if ln.strip():
                    d = json.loads(ln)
                    states[(d["day"], d["id"])] = d["state"]
    except FileNotFoundError:
        return {}
    out: dict[str, int] = {}
    for (day, _), state in states.items():
        if state in ("reserved", "sent"):
            out[day] = out.get(day, 0) + 1
    return out


# --------------------------------------------------------------------------- the six lines
def line_cost(closes: list, fills_by_ticket: dict, catalog, costs: CostTable, suffix: str) -> Line:
    if not closes:
        return Line("cost", "no_trades", "no closed trades this week")
    realised = modelled = 0.0
    rows, problems = [], []
    for e in closes:
        d = e.data
        f = fills_by_ticket.get(d["ticket"])
        if f is None:
            problems.append(f"close of ticket {d['ticket']} has no fill in the journal")
            continue
        fd = f.data
        dist = abs(float(fd["price"]) - float(fd["stop"]))
        if not (float(fd["risk_usd"]) > 0 and dist > 0):
            problems.append(f"ticket {d['ticket']}: USD-per-price-unit cannot be derived (risk or stop distance is zero)")
            continue
        upp = float(fd["risk_usd"]) / dist                   # USD per price unit for this position's lots
        spread_usd = float(fd.get("spread_price", 0.0)) * upp
        slip_usd = float(fd.get("slippage_price", 0.0)) * upp
        carry_usd = -(float(d["swap_usd"]) + float(d["commission_usd"]))      # positive = a charge; a credit reduces the cost
        r = spread_usd + slip_usd + carry_usd
        try:
            spec = catalog[d["symbol"] + suffix]
            m = (costs.spread(spec, f.ts) + costs.slippage(spec, f.ts)) * upp + 2 * costs.commission_per_side(spec) * float(d["lot"])
        except (KeyError, NoCostData) as exc:
            problems.append(f"ticket {d['ticket']}: no cost model ({exc})")
            continue
        realised += r
        modelled += m
        rows.append({"ticket": d["ticket"], "symbol": d["symbol"], "realised_usd": round(r, 4), "modelled_usd": round(m, 4),
                     "spread_usd": round(spread_usd, 4), "slippage_usd": round(slip_usd, 4), "carry_usd": round(carry_usd, 4)})
    if problems:
        return Line("cost", "fail", "cost could not be measured for every trade", problems + rows)
    ratio = realised / modelled if modelled > 0 else (0.0 if realised <= 0 else float("inf"))
    verdict = "pass" if ratio <= COST_RATIO_LIMIT else "fail"
    return Line("cost", verdict, f"realised {realised:.2f} USD vs modelled {modelled:.2f} USD = {ratio:.2f}x "
                                 f"(limit {COST_RATIO_LIMIT}x, {len(rows)} trades)", rows)


def line_worst_loss(closes: list) -> Line:
    if not closes:
        return Line("worst_loss", "no_trades", "no closed trades this week")
    worst, rows, problems = 0.0, [], []
    for e in closes:
        d = e.data
        if not float(d["risk_usd"]) > 0:
            problems.append(f"ticket {d['ticket']}: close has no known risk, its R cannot be measured")
            continue
        r = float(d["net_usd"]) / float(d["risk_usd"])
        worst = min(worst, r)
        rows.append({"ticket": d["ticket"], "symbol": d["symbol"], "net_r": round(r, 3), "reason": d["reason_code"]})
    if problems:
        return Line("worst_loss", "fail", "a close with unknown risk cannot be bounded", problems + rows)
    verdict = "pass" if worst >= WORST_LOSS_LIMIT_R else "fail"
    return Line("worst_loss", verdict, f"worst single trade {worst:.2f} R (limit {WORST_LOSS_LIMIT_R} R)", rows)


def line_sizing(fills: list, intents_by_cid: dict, base_risk_frac: float) -> Line:
    if not fills:
        return Line("sizing", "no_trades", "no fills this week")
    problems = []
    for f in fills:
        d = f.data
        cid = d.get("client_id")
        it = intents_by_cid.get(cid)
        if it is None:
            problems.append(f"ticket {d['ticket']}: no approved intent with client id {cid!r}")
            continue
        if abs(float(it.data["lot"]) - float(d["lot"])) > 1e-9:
            problems.append(f"ticket {d['ticket']}: filled {d['lot']} lots against an approved {it.data['lot']}")
        basis = float(it.data.get("sizing_basis", 0.0) or 0.0)
        if basis <= 0:
            problems.append(f"ticket {d['ticket']}: the intent carries no sizing basis, the risk fraction cannot be verified")
        elif float(d["risk_usd"]) > base_risk_frac * basis * (1 + 1e-6):
            problems.append(f"ticket {d['ticket']}: risk {d['risk_usd']:.2f} USD is over {base_risk_frac:.3%} of the "
                            f"{basis:.2f} USD it was sized against")
    verdict = "fail" if problems else "pass"
    return Line("sizing", verdict, f"{len(fills)} fill(s), {len(problems)} problem(s) "
                                   f"(exact lot match and risk <= {base_risk_frac:.2%} of sizing basis)", problems)


def line_breaches(alerts: list, halts: list, cap_counts: dict[str, int], week_days: set[str]) -> Line:
    hits = []
    for e in alerts:
        code = str(e.data.get("reason_code", ""))
        if str(e.data.get("level")) != "critical":
            continue
        if code in BREACH_CODES or any(code.startswith(p) for p in BREACH_PREFIXES):
            hits.append({"ts": e.utc_date, "code": code, "message": e.data.get("message", "")})
    for day, n in sorted(cap_counts.items()):
        if day in week_days and n > HARD_MAX_DAILY_ORDERS:
            hits.append({"ts": day, "code": "cap_over_hard_limit", "message": f"{n} slots held against a hard cap of {HARD_MAX_DAILY_ORDERS}"})
    context = [{"ts": e.utc_date, "rule": e.data.get("rule"), "reason": e.data.get("reason_code")} for e in halts]
    verdict = "fail" if hits else "pass"
    value = f"{len(hits)} breach(es)" + (f"; {len(halts)} governor halt(s) fired (protection, listed not counted)" if halts else "")
    return Line("breaches", verdict, value, hits + ([{"halts": context}] if context else []))


def line_recon(fills: list, closes_all: list, fills_all: list, recon: dict | None, alerts: list, end_ts: float) -> Line:
    problems = []
    fill_tickets_all = {e.data["ticket"] for e in fills_all}
    closed_by_end = {e.data["ticket"] for e in closes_all if e.ts < end_ts}
    standing = set()
    if recon is not None:
        standing = {p["ticket"] for p in recon.get("broker_positions", [])}
        if recon.get("book_readable") is False:
            problems.append("the last reconciliation snapshot could not read the broker book")
    for e in closes_all:
        if e.ts < end_ts and e.data["ticket"] not in fill_tickets_all:
            problems.append(f"close of ticket {e.data['ticket']} has no fill in the journal")
    unresolved = [e.data["ticket"] for e in fills if e.data["ticket"] not in closed_by_end and e.data["ticket"] not in standing]
    if unresolved and recon is None:
        problems.append(f"fills {unresolved} are not closed and there is no reconciliation snapshot to show them standing")
    elif unresolved:
        problems.append(f"fills {unresolved} are neither closed in the journal nor standing at the broker")
    foreign = [e for e in alerts if e.data.get("reason_code") == "foreign_position"]
    if foreign:
        problems.append(f"{len(foreign)} foreign-position alert(s) fired during the week")
    total = len(fills) + sum(1 for e in closes_all if e.ts < end_ts)
    verdict = "fail" if problems else "pass"
    return Line("recon", verdict, f"{total} journal leg(s) reconciled, {len(problems)} problem(s)", problems)


def line_uptime(beats: list[dict], start: float, end: float, poll_seconds: float) -> Line:
    market = market_intervals(start, end)
    total = sum(b - a for a, b in market)
    if total <= 0:
        return Line("uptime", "pass", "no market hours in the window")
    allow = max(3 * poll_seconds, 180.0)
    alive: list[tuple[float, float]] = []
    ts = [b["_ts"] for b in beats]
    for i, t in enumerate(ts):
        seg_end = min(ts[i + 1] if i + 1 < len(ts) else t + allow, t + allow, end)
        if alive and alive[-1][1] >= t:
            alive[-1] = (alive[-1][0], max(alive[-1][1], seg_end))
        else:
            alive.append((t, seg_end))
    covered = sum(_overlap(m, a) for m in market for a in alive)
    frac = covered / total
    verdict = "pass" if frac >= UPTIME_FLOOR else "fail"
    return Line("uptime", verdict, f"{frac:.2%} of {total / 3600:.0f} market hours covered "
                                   f"(floor {UPTIME_FLOOR:.0%}; a gap over {allow:.0f}s counts as down)")


# --------------------------------------------------------------------------- the scoreboard
def build_scoreboard(run_dir: str, monday: date, *, suffix: str = "m", base_risk_frac: float = BASE_RISK_FRAC,
                     poll_seconds: float = 30.0) -> dict:
    start, end = week_bounds(monday)
    journal_path = os.path.join(run_dir, "journal", "journal_squad.jsonl")
    events = J.Journal.read(journal_path) if os.path.exists(journal_path) else []    # read() verifies the hash chain or raises

    fills_all = [e for e in events if e.type == J.FILL]
    closes_all = [e for e in events if e.type == J.CLOSE]
    in_week = lambda e: start <= e.ts < end                                          # noqa: E731
    fills = [e for e in fills_all if in_week(e)]
    closes = [e for e in closes_all if in_week(e)]
    alerts = [e for e in events if e.type == J.ALERT and in_week(e)]
    halts = [e for e in events if e.type == J.HALT and in_week(e)]
    intents_by_cid = {e.data["client_id"]: e for e in events
                      if e.type == J.ORDER_INTENT and e.data.get("approved") and "client_id" in e.data}
    fills_by_ticket = {e.data["ticket"]: e for e in fills_all}

    catalog = load_catalog(PROBE, UNIVERSE_CSV)
    costs = CostTable.from_spread_csv(SPREADS)
    beats = [b for b in read_heartbeats(os.path.join(run_dir, "heartbeat.jsonl")) if start <= b["_ts"] < end]
    recon = read_recon(os.path.join(run_dir, "recon_state.json"))
    caps = cap_day_counts(os.path.join(run_dir, "journal", "daily_orders.jsonl"))
    week_days = {(monday + timedelta(days=i)).isoformat() for i in range(7)}

    lines = [line_cost(closes, fills_by_ticket, catalog, costs, suffix),
             line_worst_loss(closes),
             line_sizing(fills, intents_by_cid, base_risk_frac),
             line_breaches(alerts, halts, caps, week_days),
             line_recon(fills, closes_all, fills_all, recon, alerts, end),
             line_uptime(beats, start, end, poll_seconds)]
    green = all(l.ok for l in lines)
    return {"week": monday.isoformat(), "run_dir": run_dir, "green": green,
            "trades_closed": len(closes), "fills": len(fills),
            "built_at": datetime.now(timezone.utc).isoformat(),
            "lines": [{"name": l.name, "verdict": l.verdict, "value": l.value, "detail": l.detail} for l in lines]}


def streak(history: list[dict], week: str) -> int:
    """Consecutive green weeks ending at ``week``, from the history file (the LATEST entry per week wins)."""
    latest: dict[str, bool] = {}
    for h in history:
        latest[h["week"]] = bool(h["green"])
    n, d = 0, date.fromisoformat(week)
    while latest.get(d.isoformat()) is True:
        n += 1
        d -= timedelta(days=7)
    return n


def render_markdown(board: dict, run: int) -> str:
    sym = {"pass": "PASS", "fail": "FAIL", "no_trades": "no trades"}
    out = [f"# Squad weekly process scoreboard — week of {board['week']}",
           "",
           f"Verdict: **{'GREEN' if board['green'] else 'NOT GREEN'}** — green week {run} of the {GREEN_TARGET_WEEKS} the goal-B "
           "target needs in a row." if board["green"] else
           f"Verdict: **NOT GREEN** — the streak resets; {GREEN_TARGET_WEEKS} consecutive green weeks is the goal-B target.",
           "",
           f"{board['trades_closed']} trade(s) closed, {board['fills']} fill(s). This scoreboard judges process, never edge.",
           "",
           "| line | verdict | result |",
           "|---|---|---|"]
    for l in board["lines"]:
        out.append(f"| {l['name']} | {sym[l['verdict']]} | {l['value']} |")
    out += ["", "## Detail", ""]
    for l in board["lines"]:
        if l["detail"]:
            out.append(f"### {l['name']}")
            out.append("```json")
            out.append(json.dumps(l["detail"], indent=1, sort_keys=True, default=str))
            out.append("```")
            out.append("")
    out += ["## Known limits", "",
            "- The exit side's spread and slippage are not observable from the journal (the close event's bid and ask are the deal",
            "  price), so the cost line compares entry-side spread+slippage plus full realised swap and commission against the",
            "  model's entry-side terms plus two commission sides. Swap is not modelled; a realised swap charge counts against us.",
            "- Uptime is measured from the heartbeat file; a runner that was up but could not write the file counts as down.", ""]
    return "\n".join(out)


def write_report(board: dict, out_dir: str | None = None) -> tuple[str, str]:
    out = Path(out_dir or os.path.join(board["run_dir"], "scoreboard"))
    out.mkdir(parents=True, exist_ok=True)
    hist_path = out / "history.jsonl"
    history = []
    if hist_path.exists():
        history = [json.loads(ln) for ln in hist_path.read_text().splitlines() if ln.strip()]
    history.append({"week": board["week"], "green": board["green"], "built_at": board["built_at"]})
    with open(hist_path, "a") as fh:
        fh.write(json.dumps({"week": board["week"], "green": board["green"], "built_at": board["built_at"]}, sort_keys=True) + "\n")
    run = streak(history, board["week"])
    md = out / f"scoreboard_{board['week']}.md"
    md.write_text(render_markdown(board, run))
    (out / f"scoreboard_{board['week']}.json").write_text(json.dumps({**board, "green_streak": run}, indent=1, sort_keys=True))
    return str(md), str(out / f"scoreboard_{board['week']}.json")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Weekly process scoreboard over the Squad run folder's own artefacts (read-only).")
    ap.add_argument("--run-dir", required=True, help="the run folder (or a copy of it): journal/, heartbeat.jsonl, recon_state.json")
    ap.add_argument("--week", default=None, help="the Monday of the week to score, YYYY-MM-DD; default: the last complete week")
    ap.add_argument("--suffix", default="m")
    ap.add_argument("--base-risk-frac", type=float, default=BASE_RISK_FRAC)
    ap.add_argument("--poll-seconds", type=float, default=30.0)
    ap.add_argument("--out", default=None, help="report folder; default <run-dir>/scoreboard")
    a = ap.parse_args(argv)
    monday = date.fromisoformat(a.week) if a.week else last_complete_week(datetime.now(timezone.utc))
    board = build_scoreboard(a.run_dir, monday, suffix=a.suffix, base_risk_frac=a.base_risk_frac, poll_seconds=a.poll_seconds)
    md, js = write_report(board, a.out)
    print(f"{'GREEN' if board['green'] else 'NOT GREEN'} week {board['week']}: {md}")
    for l in board["lines"]:
        print(f"  {l['name']:<11} {l['verdict']:<9} {l['value']}")
    return 0 if board["green"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
