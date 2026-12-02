#!/bin/zsh
# Round-1 controls, both families, sequential. Detach with:
#   nohup ./run_controls_all.sh > outputs/controls_all.log 2>&1 &
cd "$(dirname "$0")"
export PYTHONPATH=/Users/the1finix/Documents/GitHub/finance-research-experiments/harness2026
PY=/Users/the1finix/Documents/GitHub/finance-research-experiments/.venv/bin/python
"$PY" run_round1.py controls S1 2>&1 | tee outputs/controls_S1.log
"$PY" run_round1.py controls S2 2>&1 | tee outputs/controls_S2.log
echo ALL_CONTROLS_DONE
