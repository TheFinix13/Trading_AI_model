"""Build the Squad's order path, refusing to start rather than starting degraded.

The chain, top to bottom (03 section 2): SquadEngine (decisions) -> SquadSleeve bridge -> plat26 Engine (allocator at 0.5 per cent
base risk, risk governor with the drawdown halts, news blackout and kill switch) -> SquadGatePort (identity, signed approval, balance
cap, daily cap, arm-to-send) -> plat26 MT5Port (whitelisted module, exact-request order_check in the pre-send hook, same-account
assertion around order_send, order-in-doubt marker) -> the ONE pinned terminal, C:\\MT5-SQUAD\\terminal64.exe.

``build`` wires everything that can exist BEFORE the terminal is attached. The platform engine itself is built by the runner AFTER
``connect()``, because an MT5Port that has not connected reports ``is_demo = None`` and the platform then demands the real-money
machinery this build does not have — the construction order is itself a safety check.

Nothing here imports ``agent.live`` (v1) or ``agent_explore`` (the explorer): this package carries its own pinned copies by design
(03 section 4)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Mapping

from .platform_root import ensure_plat26

ensure_plat26()

from plat26.costs import CostTable  # noqa: E402
from plat26.journal import Journal  # noqa: E402
from plat26.mt5_adapter import MT5Port  # noqa: E402
from plat26.risk import RiskGovernor, RiskLimits  # noqa: E402
from plat26.specs import FxRates, InstrumentCatalog, InstrumentSpec, load_catalog  # noqa: E402

from .alerts import AlertSink  # noqa: E402
from .approvals import SignedApprovals  # noqa: E402
from .caps import CapLedger  # noqa: E402
from .config import (ALLOW_ORDERS_VALUE, ENV_ALLOW_ORDERS, ENV_APPROVER_KEY_ID, ConfigRefused, SquadConfig,  # noqa: E402
                     logins)
from .gate import DryRunPort, SquadGatePort  # noqa: E402
from .lock import check_real_money_lock  # noqa: E402
from .mt5_io import Mt5Reader  # noqa: E402
from .news import NewsCalendarError, load_us_calendar  # noqa: E402

HERE = Path(__file__).resolve().parent
PROBE = HERE / "data" / "exness_symbols.csv"
UNIVERSE_CSV = HERE / "data" / "exness_universe_2026-11-20.csv"
SPREADS = HERE / "data" / "exness_spread_by_hour.csv"
CALENDARS = HERE / "data" / "calendars"
USD_PAIRS = ("EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "USDJPY", "USDCHF", "USDCAD")

# the Squad's OWN magic-number block, distinct from the platform default the explorer uses, so even a journal mix-up could not
# confuse the two agents' orders (they are also on different accounts and different terminals)
SQUAD_MAGIC = 271829_26


class StartRefused(RuntimeError):
    pass


class RefreshableCatalog(InstrumentCatalog):
    """A catalogue whose specs can be replaced in place by the broker's own, so the governor, the allocator and the port (which all
    hold this one object) see verified specs as soon as they are read from the terminal."""

    def update(self, specs):
        d, a = dict(self._d), dict(self._alias)
        for s in specs:
            d[s.symbol] = s
            a[s.base_symbol] = s.symbol
        self._d, self._alias = MappingProxyType(d), MappingProxyType(a)


@dataclass
class Wiring:
    cfg: SquadConfig
    env: Mapping
    expected_login: int
    refuse_logins: tuple[int, int, int]              # (v1, explorer, real)
    send_orders: bool
    csv_catalog: InstrumentCatalog                   # the full probe universe (for cross-rate pairs)
    catalog: RefreshableCatalog                      # the traded symbols, broker-refreshed after connect
    costs: CostTable
    approvals: SignedApprovals
    cap: CapLedger
    journal: Journal
    alerts: AlertSink
    governor: RiskGovernor
    port: SquadGatePort                              # what the platform engine trades through
    dry: DryRunPort | None                           # present on a dry run; records what WOULD have been sent
    mt5port: MT5Port                                 # the platform adapter at the bottom
    reader: Mt5Reader
    clock: Callable[[], datetime]
    news: object                                     # the loaded, non-stale US calendar (also held by the governor); the runner
                                                     # hands it to the E034 size-down overlay (newsguard.py)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def check_start_conditions(cfg: SquadConfig, env: Mapping, *, send_orders: bool) -> tuple[int, tuple[int, int, int]]:
    """Everything that must hold before a port is even built. Returns (squad login, (v1, explorer, real)). Raises ``StartRefused``."""
    try:
        cfg.validate()
        squad, v1, explore, real = logins(dict(env))
    except ConfigRefused as exc:
        raise StartRefused(str(exc)) from exc
    if str(env.get(ENV_APPROVER_KEY_ID, "")).strip().lower() != cfg.approver_key_id.strip().lower():
        raise StartRefused(f"environment {ENV_APPROVER_KEY_ID} must equal the approver_key_id in the configuration "
                           "(a public value; typed each run so a file edit alone cannot swap the verifier)")
    lock = check_real_money_lock(cfg.lock_path)
    if not lock.ok:
        raise StartRefused(f"REAL_MONEY_LOCK: {lock.code}: {lock.message}")
    if env.get("PYTEST_CURRENT_TEST") or env.get("SQUAD_NO_MT5"):
        raise StartRefused("refusing to start inside a test run or with a no-MT5 variable set")
    if send_orders and env.get(ENV_ALLOW_ORDERS) != ALLOW_ORDERS_VALUE:
        raise StartRefused(f"sending orders needs {ENV_ALLOW_ORDERS} set to its confirmation value; the default is a dry run")
    if send_orders and not cfg.alerts_path:
        raise StartRefused("an orders run needs alerts_path set in the configuration: when the loop stops with a position open, "
                           "a human must hear about it from a file the alert policy watches, not only from a local journal")
    disk = cfg.run_dir_fs_problem()
    if disk:
        raise StartRefused(f"run folder refused: {disk}")
    if os.path.exists(cfg.kill_file):
        raise StartRefused(f"the kill file exists ({cfg.kill_file}): remove it yourself when you mean to run")
    return squad, (v1, explore, real)


def build(cfg: SquadConfig, env: Mapping | None = None, *, send_orders: bool = False, mt5_module=None,
          terminal_running: Callable[[str], bool] | None = None, clock: Callable[[], datetime] | None = None) -> Wiring:
    env = dict(os.environ if env is None else env)
    expected, refuse = check_start_conditions(cfg, env, send_orders=send_orders)
    clock = clock or now_utc
    os.makedirs(cfg.journal_dir, exist_ok=True)
    os.makedirs(cfg.engine_dir, exist_ok=True)

    csv_catalog = load_catalog(PROBE, UNIVERSE_CSV)
    specs: list[InstrumentSpec] = []
    for b in cfg.symbols:
        try:
            specs.append(csv_catalog[cfg.broker_symbol(b)])
        except KeyError as exc:
            raise StartRefused(f"{cfg.broker_symbol(b)} is not in the probed Exness universe") from exc
    catalog = RefreshableCatalog(specs)
    costs = CostTable.from_spread_csv(SPREADS)
    try:                                            # a stale or missing calendar makes the governor refuse every entry (fail closed)
        news = load_us_calendar(cfg.news_calendar_dir or CALENDARS)
    except NewsCalendarError as exc:
        raise StartRefused(str(exc)) from exc
    if news.loaded_until <= clock().timestamp():   # say it NOW rather than start a runner the governor will refuse every entry of
        raise StartRefused("the news calendar is stale (horizon "
                           f"{datetime.fromtimestamp(news.loaded_until, tz=timezone.utc):%Y-%m-%d}): refresh the three CSVs "
                           "in deploy/squad_vm/data/calendars or point news_calendar_dir at a fresh folder")
    limits = RiskLimits(kill_switch_path=cfg.kill_file,
                        daily_dd_frac=cfg.daily_dd_frac, monthly_dd_frac=cfg.monthly_dd_frac, peak_dd_frac=cfg.peak_dd_frac,
                        require_broker_margin=True, require_broker_specs=True, require_news_calendar=True)
    governor = RiskGovernor(limits, catalog, news, state_path=cfg.state_path,
                            first_run=not os.path.exists(cfg.state_path))
    journal = Journal(cfg.journal_path)
    alerts = AlertSink(journal, cfg.alerts_path, clock)
    approvals = SignedApprovals(cfg.approvals_path, cfg.approver_key_path, cfg.approver_key_id, clock)
    cap = CapLedger(cfg.cap_ledger_path(send_orders), cfg.cap_lock_path, cfg.daily_order_cap, clock)

    if mt5_module is None:
        from .mt5_io import open_raw
        mt5_module = open_raw()
    reader = Mt5Reader(mt5_module)

    def pre_send(request: dict, check: Callable[[dict], object]) -> None:
        """The platform adapter requires a SUCCESSFUL order_check on the EXACT final request before the deadline; this hook performs
        it. The adapter itself verifies the checked request is byte-identical to the one it sends."""
        check(request)

    kw = {} if terminal_running is None else {"terminal_running": terminal_running}
    mt5port = MT5Port(catalog, terminal_path=cfg.terminal_path, mt5_module=mt5_module, magic=SQUAD_MAGIC,
                      pre_send=pre_send, unmanaged_path=cfg.unmanaged_path, **kw)

    dry: DryRunPort | None = None
    inner = mt5port
    if not send_orders:
        dry = DryRunPort(mt5port, journal, clock)
        inner = dry
        # belt and braces: on a dry run the adapter's own place() is disabled on the instance, so no path reaches order_send
        mt5port.place = _refuse_place                                    # type: ignore[method-assign]
    port = SquadGatePort(inner, reader, cfg=cfg, env=env, expected_login=expected, refuse_logins=refuse,
                         approvals=approvals, cap=cap, alerts=alerts, clock=clock,
                         kill_exists=lambda: os.path.exists(cfg.kill_file), send_orders=send_orders)
    return Wiring(cfg, env, expected, refuse, send_orders, csv_catalog, catalog, costs, approvals, cap,
                  journal, alerts, governor, port, dry, mt5port, reader, clock, news)


def _refuse_place(req):                                                  # replaces MT5Port.place on a dry run
    raise RuntimeError("dry run: the platform adapter's place() is disabled on this instance")


# ------------------------------------------------------------------ rates and specs from the terminal (after connect)
def rates_from_ticks(w: Wiring) -> FxRates:
    prices = {}
    for b in USD_PAIRS:
        t = w.reader.tick(b + w.cfg.suffix)
        if t is not None and float(t.bid) > 0 and float(t.ask) > 0:
            prices[b] = (float(t.bid) + float(t.ask)) / 2.0
    return FxRates.from_pair_prices(prices, w.csv_catalog.pairs(), as_of=w.clock().timestamp())


def refresh_specs(w: Wiring, rates: FxRates) -> dict[str, str]:
    """Replace each traded symbol's spec by the broker's own (``symbol_info``) and verify its tick value. Returns {symbol: problem}
    for any that cannot be traded; the runner refuses to start when the map is not empty (the Squad trades few symbols: all or
    nothing is the honest choice)."""
    bad: dict[str, str] = {}
    out: list[InstrumentSpec] = []
    for b in w.cfg.symbols:
        sym = w.cfg.broker_symbol(b)
        spec = w.mt5port.broker_spec(sym)
        if spec is None:
            bad[sym] = "symbol_info unavailable"
            continue
        t = w.reader.tick(sym)
        price = (float(t.bid) + float(t.ask)) / 2.0 if t is not None else None
        spec = spec.verify_against_broker(rates, price)
        if not spec.broker_verified or spec.problems:
            bad[sym] = "spec not verified: " + ",".join(spec.problems or ("tick value check failed",))
        out.append(spec)
    w.catalog.update(out)
    return bad
