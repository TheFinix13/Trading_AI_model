"""The weekly process scoreboard judges each of its six lines from synthetic run-folder artefacts whose verdicts are known."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone

import pytest

from deploy.squad_vm import scoreboard as sb
from deploy.squad_vm.platform_root import ensure_plat26

ensure_plat26()

from plat26 import journal as J  # noqa: E402

MONDAY = date(2026, 11, 23)                                 # a Monday; the scored week is Nov 23 00:00 to Nov 30 00:00 UTC
T0 = datetime(2026, 11, 24, 10, 0, tzinfo=timezone.utc).timestamp()      # Tuesday 10:00, inside market hours


def run_dir(tmp_path):
    d = tmp_path / "squad_run_copy"
    (d / "journal").mkdir(parents=True)
    return str(d)


def journal_at(rd):
    return J.Journal(os.path.join(rd, "journal", "journal_squad.jsonl"))


def add_round_trip(j, *, ticket=101, cid="e1", lot=0.01, risk=5.0, net=4.0, swap=0.0, commission=0.0,
                   spread_price=0.0, slippage_price=0.0, sizing_basis=1000.0, intent_lot=None, t=T0):
    """One approved intent, its fill and its close, with harmless costs unless told otherwise."""
    price, stop = 1.1000, 1.0950                                           # 50 pips: USD per price unit = risk / 0.005
    j.append(J.ORDER_INTENT, dict(sleeve_id="squad", symbol="EURUSD", side=1, lot=intent_lot if intent_lot is not None else lot,
                                  risk_usd=risk, bid=price, ask=price, stop=stop, approved=True, reason_code="approved",
                                  client_id=cid, sizing_basis=sizing_basis), t)
    j.append(J.FILL, dict(ticket=ticket, sleeve_id="squad", symbol="EURUSD", side=1, lot=lot, price=price,
                          bid=price - 0.00004, ask=price + 0.00004, risk_usd=risk, stop=stop, reason_code="filled",
                          client_id=cid, spread_price=spread_price, slippage_price=slippage_price), t + 60)
    j.append(J.CLOSE, dict(ticket=ticket, sleeve_id="squad", symbol="EURUSD", side=1, lot=lot, entry=price,
                           price=price + 0.004, bid=price + 0.004, ask=price + 0.004, gross_usd=net - swap - commission,
                           spread_usd=0.0, slippage_usd=0.0, swap_usd=swap, commission_usd=commission, net_usd=net,
                           risk_usd=risk, reason_code="target"), t + 3600)


def dense_heartbeats(rd, *, step=6 * 3600):
    """Beats across the whole week; with poll_seconds large in the call, each beat covers hours, so coverage is total."""
    start, end = sb.week_bounds(MONDAY)
    with open(os.path.join(rd, "heartbeat.jsonl"), "a") as fh:
        t = start
        while t < end:
            fh.write(json.dumps({"ts": datetime.fromtimestamp(t, tz=timezone.utc).isoformat(), "note": "cycle"}) + "\n")
            t += step
    return start, end


def build(rd, **kw):
    kw.setdefault("poll_seconds", 3 * 3600)                                # allowance 9 h per beat: dense_heartbeats covers the week
    return sb.build_scoreboard(rd, MONDAY, **kw)


# --------------------------------------------------------------------------- the happy path and the streak
def test_green_week(tmp_path):
    rd = run_dir(tmp_path)
    add_round_trip(journal_at(rd))
    dense_heartbeats(rd)
    board = build(rd)
    assert board["green"], board["lines"]
    assert {l["name"]: l["verdict"] for l in board["lines"]} == {
        "cost": "pass", "worst_loss": "pass", "sizing": "pass", "breaches": "pass", "recon": "pass", "uptime": "pass"}
    md, js = sb.write_report(board)
    assert "GREEN" in open(md).read()
    assert json.load(open(js))["green_streak"] == 1


def test_no_trades_week_is_green_on_process_alone(tmp_path):
    rd = run_dir(tmp_path)
    dense_heartbeats(rd)
    board = build(rd)
    assert board["green"]
    verdicts = {l["name"]: l["verdict"] for l in board["lines"]}
    assert verdicts["cost"] == verdicts["worst_loss"] == verdicts["sizing"] == "no_trades"


def test_streak_counts_consecutive_greens_and_resets():
    hist = [{"week": "2026-11-09", "green": True}, {"week": "2026-11-16", "green": False},
            {"week": "2026-11-23", "green": True}, {"week": "2026-11-30", "green": True}]
    assert sb.streak(hist, "2026-11-30") == 2                              # the Nov 16 red week broke the earlier green
    assert sb.streak(hist, "2026-11-16") == 0


# --------------------------------------------------------------------------- line 1: cost
def test_cost_fails_above_1_2x_model(tmp_path):
    rd = run_dir(tmp_path)
    add_round_trip(journal_at(rd), spread_price=0.0100)                    # 100 pips of entry spread: far over any model
    dense_heartbeats(rd)
    line = next(l for l in build(rd)["lines"] if l["name"] == "cost")
    assert line["verdict"] == "fail"


def test_cost_counts_swap_and_commission_charges(tmp_path):
    rd = run_dir(tmp_path)
    add_round_trip(journal_at(rd), swap=-80.0, commission=-20.0)           # 100 USD of realised carry on a 5 USD-risk trade
    dense_heartbeats(rd)
    line = next(l for l in build(rd)["lines"] if l["name"] == "cost")
    assert line["verdict"] == "fail"
    assert "realised 100.00 USD" in line["value"]


def test_cost_fails_when_a_close_has_no_fill(tmp_path):
    rd = run_dir(tmp_path)
    j = journal_at(rd)
    j.append(J.CLOSE, dict(ticket=999, sleeve_id="squad", symbol="EURUSD", side=1, lot=0.01, entry=1.1, price=1.1,
                           bid=1.1, ask=1.1, gross_usd=0.0, spread_usd=0.0, slippage_usd=0.0, swap_usd=0.0,
                           commission_usd=0.0, net_usd=0.0, risk_usd=5.0, reason_code="close_order"), T0)
    dense_heartbeats(rd)
    board = build(rd)
    assert next(l for l in board["lines"] if l["name"] == "cost")["verdict"] == "fail"
    assert next(l for l in board["lines"] if l["name"] == "recon")["verdict"] == "fail"


# --------------------------------------------------------------------------- line 2: worst loss
def test_worst_loss_fails_beyond_1_1R(tmp_path):
    rd = run_dir(tmp_path)
    add_round_trip(journal_at(rd), net=-7.0)                               # -1.4 R on a 5 USD risk
    dense_heartbeats(rd)
    line = next(l for l in build(rd)["lines"] if l["name"] == "worst_loss")
    assert line["verdict"] == "fail" and "-1.40 R" in line["value"]


def test_a_loss_inside_the_bound_passes(tmp_path):
    rd = run_dir(tmp_path)
    add_round_trip(journal_at(rd), net=-5.2)                               # -1.04 R: inside 1.1 R
    dense_heartbeats(rd)
    assert next(l for l in build(rd)["lines"] if l["name"] == "worst_loss")["verdict"] == "pass"


# --------------------------------------------------------------------------- line 3: sizing
def test_sizing_fails_on_lot_mismatch(tmp_path):
    rd = run_dir(tmp_path)
    add_round_trip(journal_at(rd), lot=0.02, intent_lot=0.01)
    dense_heartbeats(rd)
    line = next(l for l in build(rd)["lines"] if l["name"] == "sizing")
    assert line["verdict"] == "fail" and "filled 0.02" in line["detail"][0]


def test_sizing_fails_when_risk_exceeds_the_fraction_of_basis(tmp_path):
    rd = run_dir(tmp_path)
    add_round_trip(journal_at(rd), risk=9.0, sizing_basis=1000.0)          # 0.9 per cent against a 0.5 per cent base
    dense_heartbeats(rd)
    assert next(l for l in build(rd)["lines"] if l["name"] == "sizing")["verdict"] == "fail"


# --------------------------------------------------------------------------- line 4: breaches
def test_a_critical_breach_alert_fails_the_week(tmp_path):
    rd = run_dir(tmp_path)
    j = journal_at(rd)
    add_round_trip(j)
    j.append(J.ALERT, dict(level="critical", message="x", reason_code="unprotected_position"), T0 + 7200)
    dense_heartbeats(rd)
    board = build(rd)
    assert next(l for l in board["lines"] if l["name"] == "breaches")["verdict"] == "fail"
    assert not board["green"]


def test_a_governor_halt_is_context_not_a_breach(tmp_path):
    rd = run_dir(tmp_path)
    j = journal_at(rd)
    add_round_trip(j)
    j.append(J.HALT, dict(rule="daily_dd", equity=970.0, reason_code="daily_dd"), T0 + 7200)
    dense_heartbeats(rd)
    line = next(l for l in build(rd)["lines"] if l["name"] == "breaches")
    assert line["verdict"] == "pass" and "halt" in line["value"]


def test_a_day_over_the_hard_cap_is_a_breach(tmp_path):
    rd = run_dir(tmp_path)
    add_round_trip(journal_at(rd))
    day = (MONDAY + timedelta(days=1)).isoformat()
    with open(os.path.join(rd, "journal", "daily_orders.jsonl"), "w") as fh:
        for i in range(11):                                                # over HARD_MAX_DAILY_ORDERS = 10
            fh.write(json.dumps({"day": day, "id": f"r{i}", "state": "sent", "ts": T0, "pid": 1}) + "\n")
    dense_heartbeats(rd)
    line = next(l for l in build(rd)["lines"] if l["name"] == "breaches")
    assert line["verdict"] == "fail" and any(h.get("code") == "cap_over_hard_limit" for h in line["detail"] if isinstance(h, dict))


# --------------------------------------------------------------------------- line 5: reconciliation
def test_an_open_fill_needs_the_recon_snapshot_to_show_it_standing(tmp_path):
    rd = run_dir(tmp_path)
    j = journal_at(rd)
    j.append(J.ORDER_INTENT, dict(sleeve_id="squad", symbol="EURUSD", side=1, lot=0.01, risk_usd=5.0, bid=1.1, ask=1.1,
                                  stop=1.095, approved=True, reason_code="approved", client_id="e1", sizing_basis=1000.0), T0)
    j.append(J.FILL, dict(ticket=55, sleeve_id="squad", symbol="EURUSD", side=1, lot=0.01, price=1.1, bid=1.1, ask=1.1,
                          risk_usd=5.0, stop=1.095, reason_code="filled", client_id="e1"), T0 + 60)
    dense_heartbeats(rd)
    assert next(l for l in build(rd)["lines"] if l["name"] == "recon")["verdict"] == "fail"
    with open(os.path.join(rd, "recon_state.json"), "w") as fh:
        json.dump({"book_readable": True, "broker_positions": [{"ticket": 55}]}, fh)
    assert next(l for l in build(rd)["lines"] if l["name"] == "recon")["verdict"] == "pass"


def test_a_foreign_position_alert_fails_reconciliation(tmp_path):
    rd = run_dir(tmp_path)
    j = journal_at(rd)
    add_round_trip(j)
    j.append(J.ALERT, dict(level="critical", message="x", reason_code="foreign_position"), T0 + 10)
    dense_heartbeats(rd)
    board = build(rd)
    assert next(l for l in board["lines"] if l["name"] == "recon")["verdict"] == "fail"
    assert next(l for l in board["lines"] if l["name"] == "breaches")["verdict"] == "fail"


# --------------------------------------------------------------------------- line 6: uptime and market hours
def test_market_week_is_120_hours():
    start, end = sb.week_bounds(MONDAY)
    total = sum(b - a for a, b in sb.market_intervals(start, end))
    assert total == pytest.approx(120 * 3600)                              # Mon 00:00-Fri 22:00 plus Sun 22:00-Mon 00:00


def test_sparse_heartbeats_fail_uptime(tmp_path):
    rd = run_dir(tmp_path)
    add_round_trip(journal_at(rd))
    with open(os.path.join(rd, "heartbeat.jsonl"), "w") as fh:
        fh.write(json.dumps({"ts": datetime.fromtimestamp(T0, tz=timezone.utc).isoformat(), "note": "cycle"}) + "\n")
    board = sb.build_scoreboard(rd, MONDAY, poll_seconds=30.0)             # one beat covers 180 s of a 120-hour week
    line = next(l for l in board["lines"] if l["name"] == "uptime")
    assert line["verdict"] == "fail"
    assert not board["green"]


def test_weekend_gap_does_not_count_against_uptime(tmp_path):
    rd = run_dir(tmp_path)
    start, end = sb.week_bounds(MONDAY)
    fri_close = start + 4 * 86400 + 22 * 3600
    sun_open = start + 6 * 86400 + 22 * 3600
    with open(os.path.join(rd, "heartbeat.jsonl"), "w") as fh:             # beats only while the market is open
        t = start
        while t < end:
            if sb._open_at(t):
                fh.write(json.dumps({"ts": datetime.fromtimestamp(t, tz=timezone.utc).isoformat(), "note": "cycle"}) + "\n")
            t += 1800
    board = sb.build_scoreboard(rd, MONDAY, poll_seconds=600.0)            # allowance 1800 s: beats chain exactly
    line = next(l for l in board["lines"] if l["name"] == "uptime")
    assert line["verdict"] == "pass", (line, fri_close, sun_open)


# --------------------------------------------------------------------------- the journal's own integrity
def test_a_tampered_journal_refuses_to_be_scored(tmp_path):
    rd = run_dir(tmp_path)
    add_round_trip(journal_at(rd))
    p = os.path.join(rd, "journal", "journal_squad.jsonl")
    raw = open(p).read()
    assert '"net_usd":4.0' in raw
    open(p, "w").write(raw.replace('"net_usd":4.0', '"net_usd":9.0'))      # a flattering edit breaks the hash chain
    with pytest.raises(J.JournalCorrupt):
        sb.build_scoreboard(rd, MONDAY)


def test_week_bounds_rejects_a_non_monday():
    with pytest.raises(ValueError):
        sb.week_bounds(date(2026, 11, 24))
