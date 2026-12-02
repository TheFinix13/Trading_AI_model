"""Start the Squad VM runner on the PC (the C:\\MT5-SQUAD terminal).

The DEFAULT is a dry run: the full loop, the full gate, nothing sent. Orders need BOTH the flag and the typed environment value:

    # dry run (G4):
    python scripts/run_squad_vm.py --config C:\\MT5-SQUAD\\squad_run\\squad.json

    # one cycle then exit (the same-day check):
    python scripts/run_squad_vm.py --config C:\\MT5-SQUAD\\squad_run\\squad.json --once

    # orders (G5 onward), after the preflight passes:
    #   set SQUAD_ALLOW_ORDERS=I_AM_SURE_SEND_SQUAD_DEMO_ORDERS
    #   set SQUAD_ATTEST_DEDICATED_TERMINAL=ONE_SAVED_LOGIN_NO_MANUAL_POSITIONS
    python scripts/run_squad_vm.py --config C:\\MT5-SQUAD\\squad_run\\squad.json --send-orders

The four full logins (SQUAD_EXPECTED_LOGIN, SQUAD_V1_LOGIN, SQUAD_EXPLORE_LOGIN, SQUAD_REAL_LOGIN) and SQUAD_APPROVER_KEY_ID are
typed into the environment each run, never stored in a file. Stop the loop at any time by creating the KILL file in the run folder:
the runner closes the Squad's own positions and exits."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deploy.squad_vm.config import SquadConfig  # noqa: E402
from deploy.squad_vm.runner import run  # noqa: E402
from deploy.squad_vm.wiring import StartRefused  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Squad VM demo runner (dry run by default)")
    ap.add_argument("--config", required=True, help="path to squad.json")
    ap.add_argument("--send-orders", action="store_true",
                    help="send real demo orders; also needs SQUAD_ALLOW_ORDERS typed to its confirmation value")
    ap.add_argument("--once", action="store_true", help="run a single cycle and exit")
    args = ap.parse_args(argv)
    cfg = SquadConfig.from_json(args.config)
    try:
        return run(cfg, send_orders=args.send_orders, once=args.once)
    except StartRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
