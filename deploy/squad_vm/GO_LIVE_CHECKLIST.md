# Squad demo go-live checklist (G1–G6, compressed per Fiyin's 2 Dec yes)

Demo account only, $1,000 cap, 0.5 % base risk, label: **exploratory — no player has demonstrated an edge**. The code refuses to
start until every owner step below is done; that is the design, not an inconvenience. The Sol (non-Claude) order-path review
passed on 2026-12-02 after five passes: "fit to send the first minimum-lot demo order once every listed human go-live gate passes"
(`.agent-reviews/2026-12-02_squad-order-path.md`, kept local).

## G1 — owner key and signed approval (Fiyin, on the Mac, ~5 minutes)

```bash
cd ~/Documents/GitHub/multi-pair-trading-agent-product
python3 deploy/squad_owner/owner_sign.py keygen --private ~/.squad_approver.key --public /tmp/ignore.hex
python3 deploy/squad_owner/owner_sign.py pack --private ~/.squad_approver.key --days 31 \
    --note "first demo month: squad players run as cost probes at minimum risk" --outdir ~/Desktop/squad_signoff
```

- `keygen` prints the **key id** (16 hex). It goes in two places on the PC: `squad.json` (`approver_key_id`) and typed again at
  every start (`start_squad.ps1` asks).
- `pack` writes `approver_public_key.hex` and `squad_approvals.json` and verifies them exactly as the PC will. Copy BOTH into
  `C:\MT5-SQUAD\squad_run\` (USB or any transfer; neither file is secret).
- `~/.squad_approver.key` never leaves the Mac. The PC cannot sign — a test pins that the package has no signing code.

## G2 — PC preparation (Fiyin, on the PC, ~5 minutes)

1. Pull the repo (branch `product`) and the platform checkout (`SQUAD_PLATFORM_ROOT` or `deploy/platform2026`).
   `pip install MetaTrader5 numpy pynacl`.
2. Copy `deploy/squad_vm/squad.example.json` to `C:\MT5-SQUAD\squad_run\squad.json`; set `approver_key_id` to the key id from G1.
3. Open `C:\MT5-SQUAD\terminal64.exe` by hand, log in to the Squad demo ONCE (the terminal keeps one saved login), click
   **Algo Trading ON** in the toolbar. This terminal is the Squad's alone: no other saved login, no manual trades, ever.

## G3 — read-only connect check (same day)

```powershell
powershell -ExecutionPolicy Bypass -File deploy\squad_vm\start_squad.ps1 -Once
```

The script asks for the four full logins and the key id, runs the preflight, and (only on all-PASS) one dry cycle. Every preflight
line must PASS: identity, dedicated terminal, approval, calendar horizon, broker specs, warm-up depth, Algo Trading, no pending
orders, no foreign positions. A FAIL names its reason; fix it, run again. Nothing is sent in this mode — the platform adapter's
send is disabled on the instance.

## G4 — same-day dry run

Run the loop dry for a few hours (same command without `-Once`). Then check, in `C:\MT5-SQUAD\squad_run\`:

- `heartbeat.jsonl` — a `cycle` line every poll with `entries_blocked: null` and no `cycle_error`;
- `recon_state.json` — `book_readable: true`, no foreign positions;
- `journal\journal_squad.jsonl` — would-send intents appear as approved `order_intent` events when a signal fires (there may be
  none the first day; the squad trades H4 and sparsely).

Stop it with the KILL file; it must exit 0 with a `kill_exit` heartbeat. Remove the KILL file.

## G5 — first minimum-lot demo order (Fiyin starts it)

```powershell
powershell -ExecutionPolicy Bypass -File deploy\squad_vm\start_squad.ps1 -SendOrders
```

Two extra typed confirmations (the arm phrase and the dedicated-terminal attestation). The first order will be 0.01 lots
(~$5 risk on the $1k demo — the allocator's exact arithmetic, re-derived in the Sol review). After the first fill, check in the
terminal: comment `p26:squad:<id>`, magic 27182926, a broker-side stop present, lots 0.01.

## G6 — ongoing demo and the weekly scoreboard

- The runner loops; KILL stops it (flatten + verify + exit). Restart replays missed H4 bars (up to 64) from the bar cursor.
- Every Monday, on the Mac against a copy of the run folder (or on the PC directly):

```bash
python3 -m deploy.squad_vm.scoreboard --run-dir <run folder or copy>
```

  Six lines, each pass/fail: cost ≤ 1.2× model, worst loss ≤ 1.1 R, exact sizing, zero breaches, 100 % reconciliation, ≥ 99 %
  uptime. **Eight consecutive green weeks is the goal-B target.** The realised-cost table in the report replaces placeholder
  costs in every future preregistration card.
- The news calendar bundle goes stale **2026-12-10** (the runner then refuses to START). Refresh the three CSVs in
  `deploy/squad_vm/data/calendars/` before that date (see `data/README.md` for provenance).
- The approval expires at most 31 days after signing; re-sign on the Mac (G1's `approve` command) and copy the new
  `squad_approvals.json` over.

## Standing rules (never relaxed)

- Demo only. The real terminal (`C:\Program Files\MetaTrader 5 EXNESS`) is never automated; its login is in the refuse list.
- The four full logins are typed each run, never stored, printed or echoed.
- One position per symbol, three symbols, hard caps: 10 orders/day, $1,000 balance, 0.5 % base risk (constants in code; a config
  file may only go lower).
