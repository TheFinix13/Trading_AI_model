# Squad VM runner (`deploy/squad_vm/`)

The v2 Squad's demo order path on the PC (`the3rdfinix`), against the ONE pinned terminal `C:\MT5-SQUAD\terminal64.exe` on the
Exness demo trial account. Label (03): **exploratory demo — no player has demonstrated an edge**. Base risk 0.5 % per trade of a
$1,000-capped account; the evidence allocator may only size DOWN from there in month one.

## The chain

```
SquadEngine (paper, the decision authority — unchanged)
  └─ agent/squad/order_bridge.py  SquadSleeve: paper opens/closes -> enter/exit Signals
       └─ plat26.Engine           allocator (0.5 % base) + risk governor (drawdown halts, news blackout, kill switch)
            └─ gate.py            SquadGatePort: identity, signed approval, balance cap, daily cap, arm-to-send
                 └─ plat26.MT5Port  whitelisted module, exact-request order_check, same-account assertion, order-in-doubt marker
                      └─ C:\MT5-SQUAD\terminal64.exe (already running; this code never launches or logs into a terminal)
```

Nothing here imports `agent/live/*` (v1) or `agent_explore/*` (the explorer). The pinned-path modules are the Squad's OWN copies
(03 section 4): a static test fails if `MT5-EXPLORE` appears in this package or `MT5-SQUAD` in the explorer's.

## Deploying on the PC

1. Clone/pull this repo (branch `product`) and the platform: either set `SQUAD_PLATFORM_ROOT` to a `platform2026` checkout, or
   place one at `deploy/platform2026`. `pip install MetaTrader5 numpy pynacl`.
2. Copy `squad.example.json` to `C:\MT5-SQUAD\squad_run\squad.json`; put the owner key id in `approver_key_id`.
3. On the Mac: create the Squad owner key and sign the first approval with the Squad's OWN tool,
   `deploy/squad_owner/owner_sign.py` (`keygen`, then `pack`): it signs the squad payload (purpose `SQUAD-DEMO approval`,
   terminal `C:\MT5-SQUAD\terminal64.exe`, ≤31 days, a written reason) and verifies the two files exactly as the PC will.
   Copy `approver_public_key.hex` and `squad_approvals.json` into the run folder. The private key never leaves the Mac.
4. Open the squad terminal by hand, log in once (the terminal keeps ONE saved login), click **Algo Trading ON**.
5. Start with `powershell -ExecutionPolicy Bypass -File deploy\squad_vm\start_squad.ps1` — it asks for the four full logins and
   the key id at the keyboard (typed each run, never stored), runs the preflight, and starts the runner only on an all-PASS.
   `-Once` runs a single cycle (the G3 connect check); the default is a dry run (G4); `-SendOrders` (G5, only after the Sol review
   and a green dry run) also asks for the arm phrase and the dedicated-terminal attestation.

The full gate-by-gate walk, with the owner's Mac steps, is `GO_LIVE_CHECKLIST.md` next to this file.

## Stopping

Create the file `C:\MT5-SQUAD\squad_run\KILL` (any content). The runner closes the Squad's own positions, writes a heartbeat line,
and exits. It refuses to START while the file exists — remove it yourself when you mean to run.

## What lands where

- `journal\journal_squad.jsonl` — the hash-chained platform journal (signals, intents, fills, closes, halts, alerts, dry-run
  would-sends). The weekly scoreboard reads this.
- `heartbeat.jsonl` — one line per cycle (uptime evidence for the scoreboard).
- `recon_state.json` — latest broker-vs-paper snapshot; foreign positions alert.
- `journal\daily_orders.jsonl` / `daily_orders_dryrun.jsonl` — the cap ledgers (separate, so a dry run never spends the real cap).
- `engine\` — the Squad engine's own paper ledger and thought stream (unchanged format).

## Known limits (stated, not hidden)

- News calendar covers US CPI/NFP/FOMC only and goes stale (currently **2026-12-10**); a stale calendar makes the governor refuse
  every entry. See `data/README.md`.
- The paper ledger is a close-anchored shadow reference; real fills differ by spread and slippage. The scoreboard scores the REAL
  fills; the paper book is the decision record, not the result.
- One position per symbol (the bridge refuses a multi-position engine arm).
