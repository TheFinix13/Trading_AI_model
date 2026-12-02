"""The Squad deployment configuration and its hard rules. The pinned terminal is a CONSTANT in code, not a setting: a configuration
that names any other terminal is refused, so a typo or a copied file cannot point the runner at v1, the explorer or the real terminal.

Adapted from agent_explore/deploy/explore_vm/config.py (its own copy by design, 03 section 4: a shared package is one change away
from a shared terminal). The path machinery (component comparison, reserved device names, reparse-point checks) is kept line for
line; the constants, names and the four-login rule are the Squad's own.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path

PINNED_TERMINAL = r"C:\MT5-SQUAD\terminal64.exe"
PINNED_FOLDER = PINNED_TERMINAL.rsplit("\\", 1)[0]               # C:\MT5-SQUAD
DEFAULT_RUN_DIR = PINNED_FOLDER + "\\squad_run"                  # the ONLY run folder: KILL file, signed approvals, governor state, daily-cap ledger
RUN_DIR_PIN = DEFAULT_RUN_DIR                                    # read at call time; a test may set it to None to use a temporary folder, production code never does
LOCK_DIR = PINNED_FOLDER                                         # terminal-wide lock and state files live in the TERMINAL'S OWN folder (tests replace it)
V1_TERMINAL = r"C:\MT5-V2\terminal64.exe"                        # v1, the live zones agent ("V2" in that folder name means v1: the step-1 naming trap)
EXPLORE_TERMINAL = r"C:\MT5-EXPLORE\terminal64.exe"              # v3, the explorer
REAL_TERMINAL = r"C:\Program Files\MetaTrader 5 EXNESS\terminal64.exe"   # Fiyin's real account. Never automated.
FORBIDDEN_MARKERS = ("mt5-v2", "mt5-explore", "metatrader 5 exness", "program files")   # nothing of v1, the explorer or the real terminal may appear in a path this runner is given

# The four FULL logins come from the environment, never a file (03 section 3): the Squad's own,
# and the three it must refuse. None is ever stored, printed or echoed.
ENV_LOGIN = "SQUAD_EXPECTED_LOGIN"
ENV_V1 = "SQUAD_V1_LOGIN"
ENV_EXPLORE = "SQUAD_EXPLORE_LOGIN"
ENV_REAL = "SQUAD_REAL_LOGIN"
ENV_ALLOW_ORDERS = "SQUAD_ALLOW_ORDERS"
ALLOW_ORDERS_VALUE = "I_AM_SURE_SEND_SQUAD_DEMO_ORDERS"
ENV_APPROVER_KEY_ID = "SQUAD_APPROVER_KEY_ID"                    # the owner key id again, typed at the start of each run: a file edit alone cannot swap the verifier
ENV_ATTEST_DEDICATED = "SQUAD_ATTEST_DEDICATED_TERMINAL"         # typed by the owner for an orders run: this terminal folder is the Squad demo's alone
ATTEST_DEDICATED_VALUE = "ONE_SAVED_LOGIN_NO_MANUAL_POSITIONS"

HARD_MAX_DAILY_ORDERS = 10                                       # constants in code: a file may only go lower
HARD_MAX_BALANCE_CAP = 1000.0
BASE_RISK_FRAC = 0.005                                           # 0.5 per cent per trade for the first month (03 section 3), below the manifest's 1 per cent
MAX_RISK_FRAC = 0.01                                             # evidence can never push risk above 1 per cent
SUPPORTED_TFS = ("H1", "H4", "D1")
DEFAULT_WARMUP = {"H4": 1000}                                    # the squad engine's 200-bar warm-up gate plus history for the players' indices

LABEL = "v2 Squad: exploratory demo, no player has demonstrated an edge"


class ConfigRefused(RuntimeError):
    pass


def norm(p: str) -> str:
    return re.sub(r"[\\/]+", "/", (p or "").strip()).rstrip("/").lower()


def terminal_lock_path(kind: str, terminal_path: str) -> str:
    """A lock file that belongs to the TERMINAL, named by a hash of its normalised path and kept in ``LOCK_DIR`` (the terminal's own
    folder), so every runner, preflight or script that touches this terminal contends for the same lock whatever ``run_dir`` it got."""
    h = hashlib.sha256(norm(terminal_path).encode()).hexdigest()[:16]
    return os.path.join(LOCK_DIR, f"squad_{kind}_{h}.lock")


def terminal_state_path(kind: str, ext: str, terminal_path: str) -> str:
    """The agent's own durable state about THIS TERMINAL (the ownership record, the order-in-doubt marker): one file per terminal,
    named by a hash of its normalised path and kept in ``LOCK_DIR`` next to the lock files, NEVER in a configurable run folder."""
    h = hashlib.sha256(norm(terminal_path).encode()).hexdigest()[:16]
    return os.path.join(LOCK_DIR, f"squad_{kind}_{h}.{ext}")


_DRIVE_ABS = re.compile(r"^([A-Za-z]):[\\/](.*)$", re.S)
_BAD_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')


def _components(p) -> tuple | None:
    """A Windows absolute drive path as (drive, component, ...) in comparison form, or None when it is not one this code is willing
    to compare. Refused (None): anything that is not ``X:\\...`` or ``X:/...`` (drive-relative ``C:foo``, rooted-only ``\\foo``,
    relative, UNC ``\\\\server``, the ``\\\\?\\`` prefix), any component with a character Windows forbids (so also an alternate data
    stream ``name:stream``) or that ends in a dot or a space (Windows silently drops those; this also rejects ``..``, which is never
    resolved). ``.`` and empty components are dropped; case is folded and both slash kinds are accepted."""
    if not isinstance(p, str) or p != p.strip():                          # no strip: a path with a leading or trailing space is refused, not repaired
        return None
    m = _DRIVE_ABS.match(p)
    if not m:
        return None
    parts = [c for c in re.split(r"[\\/]+", m.group(2)) if c not in ("", ".")]
    for c in parts:
        if _BAD_CHARS.search(c) or c.endswith((".", " ")) or c.startswith(" ") or _is_device_name(c):          # a trailing dot also rejects ".."
            return None
    return (m.group(1).casefold(),) + tuple(c.casefold() for c in parts)


_DEVICE_STEMS = frozenset({"con", "prn", "aux", "nul", "conin$", "conout$", "clock$"} | {f"{k}{i}" for k in ("com", "lpt") for i in "0123456789\u00b9\u00b2\u00b3"})


def _is_device_name(component: str) -> bool:
    """Windows reserved device names are reserved WITH any extension (``CON``, ``nul.txt``, ``COM1.log``) and ``COM`` / ``LPT``
    followed by a superscript digit too."""
    stem = component.split(".", 1)[0].rstrip(" ").casefold()
    return stem in _DEVICE_STEMS


def win_path_inside(child, parent) -> bool:        # text only; see ``dedicated_folder_problem`` for the check that also looks at the disk
    """True only when ``child`` is ``parent`` itself or a folder below it, compared COMPONENT BY COMPONENT after normalisation (never
    by string prefix, so ``C:\\MT5-SQUAD-OTHER`` is not inside ``C:\\MT5-SQUAD``). Anything it cannot read as a plain absolute drive
    path is False. It does not look at the disk (so it cannot see a symbolic link or a junction): ``dedicated_folder_problem`` adds that."""
    c, p = _components(child), _components(parent)
    if c is None or p is None:
        return False
    return len(c) >= len(p) and c[:len(p)] == p


# ----------------------------------------------------------------------------- the dedicated folder, checked against the disk as well as the text
_REPARSE = 0x400                                       # FILE_ATTRIBUTE_REPARSE_POINT: a junction, a symbolic link, a mount point, a cloud placeholder


class OsFs:
    """The real file system. On Windows ``os.path.realpath`` resolves junctions and links to the final path and
    ``st_file_attributes`` carries the reparse flag; on the Mac this class is never used for the pinned folder (the tests use a fake)."""

    def realpath(self, p: str) -> str:
        return os.path.realpath(p)

    def lstat(self, p: str):
        return os.lstat(p)


DEFAULT_FS = OsFs()                                    # tests replace this (tests/squad_vm/conftest.py); production never does


def _strip_long_prefix(p: str) -> str | None:
    if p.startswith("\\\\?\\UNC\\") or p.startswith("\\\\.\\"):
        return None
    return p[4:] if p.startswith("\\\\?\\") else p


def dedicated_folder_problem(data_path, fs=None, folder: str | None = None) -> str | None:
    """None when ``data_path`` IS the pinned terminal folder and nothing on the way to it is redirected; else a short reason.
    Four independent tests:
    (1) the text names exactly the pinned folder (component by component; a portable terminal's data folder is its own folder, not one below it);
    (2) the real path of it, as the operating system resolves it, is the same folder (a junction or a symbolic link that leads elsewhere changes it);
    (3) no component from the drive to the folder is itself a reparse point or a link, and each is a directory;
    (4) ``terminal64.exe`` is a plain file inside it.
    What this cannot show: that the terminal REPORTED the true data path (it is the terminal's own statement), or what is saved inside the folder."""
    fs = fs or DEFAULT_FS
    folder = folder or PINNED_FOLDER
    want = _components(folder)
    got = _components(data_path)
    if want is None or got is None:
        return "the data path is not a plain absolute drive path"
    if got != want:
        return f"the data path is not {folder}" + (" (a folder below it is not a portable terminal's data folder)" if win_path_inside(data_path, folder) else "")
    try:
        real = _strip_long_prefix(fs.realpath(data_path))
    except Exception as exc:
        return f"the real path cannot be resolved ({exc.__class__.__name__})"
    if real is None or _components(real) != want:
        return "the folder resolves to a different place (a junction or a link)"
    parts = [c for c in re.split(r"[\\/]+", data_path)[1:] if c not in ("", ".")]
    chain = [data_path[:2] + "\\"]                    # C:\ , C:\MT5-SQUAD
    for c in parts:
        chain.append(chain[-1].rstrip("\\") + "\\" + c)
    import stat as _stat
    for path in chain:
        try:
            st = fs.lstat(path)
        except Exception as exc:
            return f"{path} cannot be read ({exc.__class__.__name__})"
        if getattr(st, "st_file_attributes", 0) & _REPARSE or _stat.S_ISLNK(st.st_mode):
            return f"{path} is a reparse point or a link"
        if not _stat.S_ISDIR(st.st_mode):
            return f"{path} is not a folder"
    try:
        st = fs.lstat(folder.rstrip("\\") + "\\terminal64.exe")
    except Exception as exc:
        return f"terminal64.exe cannot be read in the folder ({exc.__class__.__name__})"
    if getattr(st, "st_file_attributes", 0) & _REPARSE or not _stat.S_ISREG(st.st_mode):
        return "terminal64.exe is not a plain file"
    return None


def run_folder_fs_problem(run_dir: str, fs=None) -> str | None:
    """None when the run folder (and its ``journal`` folder) is not redirected; else a short reason. The PINNED text alone does not
    stop a junction or a link at ``squad_run`` (or at ``journal``) from sending the cap ledger, the KILL file and the governor state
    somewhere else, where a fresh cap would appear. Every component from the drive down must be a plain folder (no reparse point, no
    link), and where the folder exists the operating system must resolve it to itself. A folder that does not exist yet is fine (the
    first run creates it); one that cannot be read is not."""
    fs = fs or DEFAULT_FS
    import stat as _stat
    for target in (run_dir, run_dir.rstrip("\\/") + "\\journal"):
        want = _components(target)
        if want is None:
            return f"{target} is not a plain absolute drive path"
        parts = [c for c in re.split(r"[\\/]+", target)[1:] if c not in ("", ".")]
        chain = [target[:2] + "\\"]
        for c in parts:
            chain.append(chain[-1].rstrip("\\") + "\\" + c)
        for path in chain:
            try:
                st = fs.lstat(path)
            except FileNotFoundError:
                return None                                          # not created yet: nothing below it exists either
            except Exception as exc:
                return f"{path} cannot be read ({exc.__class__.__name__})"
            if getattr(st, "st_file_attributes", 0) & _REPARSE or _stat.S_ISLNK(st.st_mode):
                return f"{path} is a reparse point or a link: the run folder must be a plain folder"
            if not _stat.S_ISDIR(st.st_mode):
                return f"{path} is not a folder"
        try:
            real = _strip_long_prefix(fs.realpath(target))
        except Exception as exc:
            return f"the real path of {target} cannot be resolved ({exc.__class__.__name__})"
        if real is None or _components(real) != want:
            return f"{target} resolves to a different place (a junction or a link)"
    return None


@dataclass(frozen=True)
class SquadConfig:
    symbols: tuple = ()                                   # base symbols to trade, e.g. ("EURUSD", "GBPUSD", "USDCAD"); required
    run_dir: str = DEFAULT_RUN_DIR                        # journal, KILL file, governor state, approvals, cap ledger; MUST be exactly DEFAULT_RUN_DIR
    terminal_path: str = PINNED_TERMINAL                  # must equal PINNED_TERMINAL
    suffix: str = "m"                                     # Exness Standard account suffix
    daily_order_cap: int = HARD_MAX_DAILY_ORDERS          # at most the constant 10; a file may only go lower
    balance_cap_usd: float = HARD_MAX_BALANCE_CAP         # at most the constant 1,000 USD; a file may only go lower
    approver_key_id: str = ""                             # first 16 hex of SHA-256 of the owner's PUBLIC key (not a secret); mandatory
    poll_seconds: float = 30.0
    warmup_bars: dict = field(default_factory=lambda: dict(DEFAULT_WARMUP))
    alerts_path: str = ""                                 # optional file the alert policy reads; nothing is sent over a network from here
    daily_dd_frac: float = 0.03
    monthly_dd_frac: float = 0.06
    peak_dd_frac: float = 0.10
    min_balance_usd: float = 10.0                         # below this the account is treated as unusable (a typo in the balance)
    real_money_file: str = ""                             # default: <run_dir>/real_money_approval.json; read ONLY to refuse
    news_calendar_dir: str = ""                           # folder with cpi_release_dates.csv, nfp_release_dates.csv, fomc_meetings.csv; default: the bundled copy
    aggregator_arm: str = "phi41"                         # the sealed default; arm4 (multi-position) is refused by the bridge
    base_risk_frac: float = BASE_RISK_FRAC                # at most the constant 0.5 per cent; a file may only go lower

    # ---- derived paths
    @property
    def kill_file(self) -> str:
        return os.path.join(self.run_dir, "KILL")

    @property
    def journal_dir(self) -> str:
        return os.path.join(self.run_dir, "journal")

    @property
    def journal_path(self) -> str:
        return os.path.join(self.journal_dir, "journal_squad.jsonl")

    @property
    def state_path(self) -> str:
        return os.path.join(self.run_dir, "governor_state.json")

    @property
    def engine_dir(self) -> str:
        """The squad engine's own JSONL and state folder (proposals, paper trades, workspace)."""
        return os.path.join(self.run_dir, "engine")

    @property
    def heartbeat_path(self) -> str:
        return os.path.join(self.run_dir, "heartbeat.jsonl")

    @property
    def recon_path(self) -> str:
        return os.path.join(self.run_dir, "recon_state.json")

    @property
    def approvals_path(self) -> str:
        return os.path.join(self.run_dir, "squad_approvals.json")

    @property
    def approver_key_path(self) -> str:
        return os.path.join(self.run_dir, "approver_public_key.hex")

    def cap_ledger_path(self, send_orders: bool) -> str:
        """Dry runs and real sends keep SEPARATE ledgers so a dry run never uses up the day's real cap."""
        return os.path.join(self.journal_dir, "daily_orders.jsonl" if send_orders else "daily_orders_dryrun.jsonl")

    @property
    def cap_lock_path(self) -> str:
        return os.path.join(self.run_dir, "cap.lock")

    @property
    def instance_lock_path(self) -> str:
        return terminal_lock_path("instance", self.terminal_path)           # terminal-wide: two run folders for one terminal contend for the SAME lock

    @property
    def unmanaged_path(self) -> str:
        return terminal_state_path("unmanaged", "json", self.terminal_path)  # the platform adapter's order-in-doubt marker: terminal-wide, next to the locks

    @property
    def lock_path(self) -> str:
        return self.real_money_file or os.path.join(self.run_dir, "real_money_approval.json")

    def broker_symbol(self, base: str) -> str:
        return base + self.suffix

    def run_dir_problem(self) -> str | None:
        """None when ``run_dir`` is exactly the pinned run folder (compared after the same normalisation as the terminal path); else a
        clear reason. A second run folder would carry a fresh daily-cap ledger, its own KILL file, governor state and approvals, so it
        is refused."""
        if RUN_DIR_PIN is not None and norm(self.run_dir) != norm(RUN_DIR_PIN):
            return (f"run_dir must be exactly {RUN_DIR_PIN} (it is '{self.run_dir}'): the daily-order-cap ledger, the KILL file, the "
                    "governor state and the signed approvals live in the run folder, so a second run folder would start with a fresh "
                    "cap; remove run_dir from the configuration to use the pinned one")
        return None

    def run_dir_fs_problem(self) -> str | None:
        """The disk side of the pin: only checked when the pin is on (the tests use temporary folders on any operating system)."""
        return run_folder_fs_problem(self.run_dir) if RUN_DIR_PIN is not None else None

    def problems(self) -> list[str]:
        out = []
        pin = self.run_dir_problem()
        if pin:
            out.append(pin)
        if norm(self.terminal_path) != norm(PINNED_TERMINAL):
            out.append(f"terminal_path must be exactly {PINNED_TERMINAL}")
        for n in ("terminal_path", "run_dir", "alerts_path", "real_money_file", "news_calendar_dir"):
            v = norm(str(getattr(self, n)))
            if any(m in v for m in FORBIDDEN_MARKERS):
                out.append(f"{n} names the v1, explorer or real terminal")
        if "squad" not in norm(self.run_dir):
            out.append("run_dir must be in its own folder whose name says squad")
        if not self.symbols:
            out.append("symbols is empty")
        if not re.fullmatch(r"[A-Za-z0-9]{0,4}", self.suffix):
            out.append("suffix must be at most four letters or digits")
        if not (1 <= int(self.daily_order_cap) <= HARD_MAX_DAILY_ORDERS):
            out.append(f"daily_order_cap must be in [1, {HARD_MAX_DAILY_ORDERS}] (a constant in code: a file may only go lower)")
        if not (0 < float(self.balance_cap_usd) <= HARD_MAX_BALANCE_CAP):
            out.append(f"balance_cap_usd must be in (0, {HARD_MAX_BALANCE_CAP:g}] (a constant in code: a file may only go lower)")
        if not re.fullmatch(r"[0-9a-f]{16}", str(self.approver_key_id).strip().lower()):
            out.append("approver_key_id must be the 16-hex id of the owner's PUBLIC key")
        if not (5.0 <= float(self.poll_seconds) <= 600.0):
            out.append("poll_seconds must be in [5, 600]")
        for tf in self.warmup_bars:
            if tf not in SUPPORTED_TFS:
                out.append(f"warmup_bars names unsupported timeframe {tf}")
        for n, hi in (("daily_dd_frac", 0.03), ("monthly_dd_frac", 0.06), ("peak_dd_frac", 0.10)):
            v = float(getattr(self, n))
            if not (0 < v <= hi):
                out.append(f"{n} must be in (0, {hi}]: the halts may be tightened here, never loosened")
        if self.aggregator_arm not in ("phi41", "arm3"):
            out.append("aggregator_arm is phi41 or arm3 (arm4 multi-position has no bridge)")
        if not (0 < float(self.base_risk_frac) <= BASE_RISK_FRAC):
            out.append(f"base_risk_frac must be in (0, {BASE_RISK_FRAC:g}] (a constant in code: a file may only go lower)")
        return out

    def validate(self) -> "SquadConfig":
        p = self.problems()
        if p:
            raise ConfigRefused("configuration refused: " + "; ".join(p))
        return self

    @classmethod
    def from_json(cls, path: str | Path) -> "SquadConfig":
        d = json.loads(Path(path).read_text())
        d = {k: v for k, v in d.items() if not k.startswith("_")}
        unknown = sorted(set(d) - {f.name for f in fields(cls)})
        if unknown:
            raise ConfigRefused(f"configuration refused: unknown setting(s) {unknown}")
        d["symbols"] = tuple(d.get("symbols", ()))
        return cls(**d).validate()


# ----------------------------------------------------------------------------- the four full logins, from the environment only
def logins(env: dict | None = None) -> tuple[int, int, int, int]:
    """(squad login, v1 login, explorer login, real login) from the environment: all four mandatory, numeric and pairwise distinct.
    Values are never echoed in a message (03 section 3: the three others are the refuse list)."""
    env = dict(os.environ if env is None else env)
    names = (ENV_LOGIN, ENV_V1, ENV_EXPLORE, ENV_REAL)
    out: list[int] = []
    for name in names:
        raw = str(env.get(name, "") or "").strip()
        if not raw:
            raise ConfigRefused(f"environment {name} is not set: all four full logins are typed each run, never stored in a file")
        if not raw.isdigit():
            raise ConfigRefused(f"environment {name} is not a plain account number")
        out.append(int(raw))
    if len(set(out)) != 4:
        raise ConfigRefused("the four logins must be four DIFFERENT accounts; two of them are equal")
    return out[0], out[1], out[2], out[3]
