"""The E034 news size-down overlay (card reviews/v2-newsguard-2026-12/CARD.md), three layers deep:

1. the window arithmetic and fail-safe directions of ``NewsSizeDown`` itself (real calendar, real specs from the bundled probe);
2. the bridge: an entry inside the shoulder is EMITTED at ``target_risk_R`` 0.5 with a journal note, exits are never asked;
3. the order path: a half-R signal becomes a HALVED lot at the fake terminal with the ORDER_INTENT journalled at the same lot
   (the scoreboard's sizing line pairs intent and fill by exact lot), and the governor's own 15-minute blackout still refuses
   first — the layering the card states."""
from __future__ import annotations

import dataclasses
import math
from datetime import datetime, timezone

import pytest

nacl = pytest.importorskip("nacl")

from test_bridge import FakeEngine, FakeOpen, FakeTrade, ctx, plat_bar  # noqa: E402
from test_order_path import T0, WARM, H4, engine_for, setup  # noqa: E402

from plat26.journal import ORDER_INTENT  # noqa: E402
from plat26.risk import NewsCalendar, NewsEvent  # noqa: E402
from plat26.sleeves import Signal, Sleeve  # noqa: E402
from plat26.specs import load_catalog  # noqa: E402

from agent.squad.order_bridge import SquadSleeve  # noqa: E402
from deploy.squad_vm.newsguard import SHOULDER_AFTER_S, SHOULDER_BEFORE_S, SHOULDER_RISK_R, NewsSizeDown  # noqa: E402
from deploy.squad_vm.wiring import PROBE, UNIVERSE_CSV  # noqa: E402

NOW = 1_700_000_000.0
CATALOG = load_catalog(PROBE, UNIVERSE_CSV)


def guard(events=((NOW + 1200.0, "NFP"),), now=NOW, news="build", loaded_until=NOW + 10 * 86400):
    if news == "build":
        evs = tuple(NewsEvent(t, frozenset({"USD"}), "high", title) for t, title in events)
        news = NewsCalendar(evs, loaded_until)
    return NewsSizeDown(news, CATALOG, lambda: datetime.fromtimestamp(now, tz=timezone.utc))


# ------------------------------------------------------------------ 1. the window arithmetic
def test_outside_the_shoulder_is_full_size():
    for now in (NOW - SHOULDER_BEFORE_S - 1, NOW + SHOULDER_AFTER_S + 1, NOW - 86400):
        r, note = guard(events=((NOW, "CPI"),), now=now).risk_R("EURUSD")
        assert (r, note) == (1.0, None)


def test_inside_the_shoulder_is_half_size_with_a_note():
    for now in (NOW - SHOULDER_BEFORE_S, NOW - 1.0, NOW, NOW + 1.0, NOW + SHOULDER_AFTER_S):
        r, note = guard(events=((NOW, "FOMC"),), now=now).risk_R("EURUSD")
        assert r == SHOULDER_RISK_R
        assert note["why"] == "news_shoulder" and note["event"] == "FOMC"
        assert note["seconds_to_event"] == pytest.approx(NOW - now)


def test_a_symbol_without_a_usd_leg_is_untouched():
    r, note = guard(now=NOW + 1200.0).risk_R("EURGBP")
    assert (r, note) == (1.0, None)


def test_usdcad_and_xauusd_carry_a_usd_leg():
    for sym in ("USDCAD", "XAUUSD"):
        r, note = guard(now=NOW + 1200.0).risk_R(sym)
        assert r == SHOULDER_RISK_R, sym


def test_doubt_never_sizes_up():
    # no calendar at all
    r, note = guard(news=None).risk_R("EURUSD")
    assert r == SHOULDER_RISK_R and note["why"] == "calendar_untrusted"
    # a calendar that cannot be trusted (non-finite horizon)
    bad = NewsCalendar((NewsEvent(NOW, frozenset({"USD"}), "high", "NFP"),), float("nan"))
    assert not bad.valid()
    r, note = guard(news=bad).risk_R("EURUSD")
    assert r == SHOULDER_RISK_R and note["why"] == "calendar_untrusted"
    # a symbol the catalog does not know
    r, note = guard().risk_R("NOSUCHPAIR")
    assert r == SHOULDER_RISK_R and note["why"] == "spec_unknown"
    assert math.isfinite(r)


def test_low_impact_events_do_not_fire():
    low = NewsCalendar((NewsEvent(NOW, frozenset({"USD"}), "low", "minor"),), NOW + 86400)
    r, note = guard(news=low, now=NOW).risk_R("EURUSD")
    assert (r, note) == (1.0, None)


# ------------------------------------------------------------------ 2. the bridge
class StubGuard:
    def __init__(self, r=SHOULDER_RISK_R, note=None):
        self.r, self.note, self.asked = r, note, []

    def risk_R(self, symbol):
        self.asked.append(symbol)
        return self.r, (dict(self.note) if self.note else None)


def test_bridge_emits_half_R_and_notes_it():
    eng = FakeEngine([("open", FakeOpen(FakeTrade(1.1000, 1.0950, "long", tp=1.1100)))])
    notes = []
    g = StubGuard(note={"why": "news_shoulder", "symbol": "EURUSD", "event": "NFP", "seconds_to_event": 1200.0})
    sl = SquadSleeve(eng, ("EURUSD",), on_note=lambda c, d: notes.append((c, d)), newsguard=g)
    sig = sl.on_bar("EURUSD", plat_bar(0, 1.1000), ctx())
    enters = [s for s in sig if s.action == "enter"]
    assert len(enters) == 1 and enters[0].target_risk_R == SHOULDER_RISK_R
    assert g.asked == ["EURUSD"]
    guard_notes = [d for c, d in notes if c == "bridge_newsguard"]
    assert guard_notes and guard_notes[0]["event"] == "NFP" and guard_notes[0]["target_risk_R"] == SHOULDER_RISK_R


def test_bridge_without_a_guard_is_unchanged_and_exits_never_ask():
    eng = FakeEngine([("open", FakeOpen(FakeTrade(1.1000, 1.0950, "long", tp=1.1100))),
                      ("close", type("C", (), {"symbol": "EURUSD", "agent_id": "isagi", "exit_reason": "stop_hit"})())])
    sl = SquadSleeve(eng, ("EURUSD",))
    sig = sl.on_bar("EURUSD", plat_bar(0, 1.1000), ctx())
    assert [s.target_risk_R for s in sig if s.action == "enter"] == [1.0]
    # a guard present for the exit bar: it must not be asked (entries only)
    g = StubGuard()
    sl2 = SquadSleeve(eng, ("EURUSD",), newsguard=g)
    pos = type("P", (), {"symbol": "EURUSDm"})()
    sig2 = sl2.on_bar("EURUSD", plat_bar(1, 1.0940), ctx(position=pos))
    assert [s.action for s in sig2] == ["exit"]
    assert g.asked == []


# ------------------------------------------------------------------ 3. the order path
class Shot(Sleeve):
    """Enters long once at the given ``target_risk_R`` and stop distance — the half-R case is exactly what the bridge emits
    inside the shoulder. On the 1,000 USD account (the gate's hard cap) a 25-pip stop makes both sizes expressible:
    full R = 5 USD = 0.02 lots, half R = 2.50 USD = 0.01 lots."""
    sleeve_id = "squad"
    timeframe = "H4"

    def __init__(self, risk_R: float, stop_distance: float = 0.0025):
        self.fired, self.risk_R, self.stop_distance = False, risk_R, stop_distance
        self.symbols = ("EURUSD",)

    def on_bar(self, symbol, bar, ctx):
        if self.fired or ctx.position is not None:
            return []
        self.fired = True
        return [Signal("squad", symbol, "enter", side=1, stop_distance=self.stop_distance,
                       target_distance=2 * self.stop_distance,
                       target_risk_R=self.risk_R, tag="isagi", reason_code="squad_entry")]


def feed_one(w, fake, engine):
    from fake_mt5 import FakeMT5
    fake.advance(FakeMT5.TIMEFRAME_H4)
    bars = w.reader.closed_bars("EURUSDm", "H4", 1)
    engine.on_bar_close("EURUSDm", "H4", bars[-1])


def near_calendars(tmp_path, offset_s: float):
    """Real calendar files with one CPI release ``offset_s`` after the moment the engine decides the fed bar's entry (the engine
    clock advances to the bar's CLOSE, ``T0 + (WARM+1)*H4``), plus far-future rows so the staleness horizon stays beyond the
    governor's look-ahead."""
    t = datetime.fromtimestamp(T0 + (WARM + 1) * H4 + offset_s, tz=timezone.utc)
    d = tmp_path / "near_calendars"
    d.mkdir()
    (d / "cpi_release_dates.csv").write_text(f"release_utc\n{t.isoformat()}\n2039-01-12T13:30:00+00:00\n")
    (d / "nfp_release_dates.csv").write_text("release_utc\n2039-01-08T13:30:00+00:00\n")
    (d / "fomc_meetings.csv").write_text("kind,statement_utc\nscheduled,2039-01-27T19:00:00+00:00\n")
    return str(d)


def test_half_R_becomes_a_halved_lot_and_the_intent_matches_the_fill(tmp_path, cfg, env, calendars):
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    engine = engine_for(w, rates, Shot(0.5))
    feed_one(w, fake, engine)
    assert fake.n_orders == 1, [r for r in w.port.refusals]
    assert fake.sent[0]["volume"] == pytest.approx(0.01)
    intents = [e for e in w.journal.events(ORDER_INTENT) if e.data["approved"]]
    assert len(intents) == 1
    assert intents[0].data["lot"] == pytest.approx(0.01), "the scoreboard pairs intent and fill by EXACT lot"
    assert intents[0].data["risk_usd"] == pytest.approx(2.5, rel=0.05)


def test_full_R_baseline_is_twice_the_halved_lot(tmp_path, cfg, env, calendars):
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    engine = engine_for(w, rates, Shot(1.0))
    feed_one(w, fake, engine)
    assert fake.n_orders == 1, [r for r in w.port.refusals]
    assert fake.sent[0]["volume"] == pytest.approx(0.02)


def test_half_R_the_minimum_lot_cannot_express_is_refused_small(tmp_path, cfg, env, calendars):
    # at a 50-pip stop, half risk is 2.50 USD but the minimum lot risks 5 USD -> the allocator's existing min-lot rule refuses
    # (the card's disclosed fail-small consequence), and nothing reaches the terminal
    w, fake, rates = setup(tmp_path, cfg, env, calendars)
    engine = engine_for(w, rates, Shot(0.5, stop_distance=0.0050))
    feed_one(w, fake, engine)
    assert fake.n_orders == 0
    refused = [e for e in w.journal.events(ORDER_INTENT) if not e.data["approved"]]
    assert refused and "lot_min" in refused[0].data["reason_code"]


def test_the_governor_blackout_still_refuses_inside_15_minutes(tmp_path, cfg, env, calendars):
    # a release 10 minutes ahead: inside the governor's own 15-minute blackout the ENTRY is refused whatever its size. (The
    # bridge's halving note fires earlier in the chain when the real bridge runs — the layers are bridge sizing, then the
    # governor's hard refusal; this test pins the refusal, not the ordering. Sol review note 1 of 2 Dec 2026.)
    w, fake, rates = setup(tmp_path, cfg, env, near_calendars(tmp_path, 600.0))
    engine = engine_for(w, rates, Shot(1.0))
    feed_one(w, fake, engine)
    assert fake.n_orders == 0
    refused = [e for e in w.journal.events(ORDER_INTENT) if not e.data["approved"]]
    assert refused and refused[0].data["reason_code"] == "news_blackout"


def test_the_shoulder_outside_the_blackout_lets_a_full_R_order_through(tmp_path, cfg, env, calendars):
    # a release 20 minutes ahead: outside the governor's 15-minute blackout. A full-R signal still trades (the overlay lives in
    # the bridge, not the governor): this pins the layering so a future governor change cannot silently widen the blackout
    w, fake, rates = setup(tmp_path, cfg, env, near_calendars(tmp_path, 1200.0))
    engine = engine_for(w, rates, Shot(1.0))
    feed_one(w, fake, engine)
    assert fake.n_orders == 1, [r for r in w.port.refusals]
    assert fake.sent[0]["volume"] == pytest.approx(0.02)


def test_wiring_hands_the_calendar_to_the_runner(tmp_path, cfg, env, calendars):
    # the Wiring object now carries the loaded calendar for the runner's NewsSizeDown; the guard built from it halves inside
    # the shoulder exactly as the unit above, against the broker-refreshed catalog. The wiring clock sits at T0 + WARM*H4,
    # one bar before the engine-decision anchor near_calendars uses, so the offset subtracts that bar
    w, fake, rates = setup(tmp_path, cfg, env, near_calendars(tmp_path, 1200.0 - H4))
    g = NewsSizeDown(w.news, w.catalog, w.clock)
    r, note = g.risk_R("EURUSD")
    assert r == SHOULDER_RISK_R and note["why"] == "news_shoulder"
    assert note["seconds_to_event"] == pytest.approx(1200.0)
