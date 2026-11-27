#!/usr/bin/env bash
# Phase 2, E8 (sensitivity), one stage per call. Order (DESIGN.md §5):
#   feasibility -> morris -> [choose LHS factors from Morris, confirm with the user] -> lhs -> real
#   sudo systemd-inhibit --what=sleep:idle --why="dafb e8" bash scripts/run_e8.sh feasibility
#   sudo systemd-inhibit --what=sleep:idle --why="dafb e8" bash scripts/run_e8.sh morris
#   sudo systemd-inhibit --what=sleep:idle --why="dafb e8" bash scripts/run_e8.sh lhs token_bytes,rtt_ms,bw_mbit,calls_per_token
#   sudo systemd-inhibit --what=sleep:idle --why="dafb e8" bash scripts/run_e8.sh real
# morris: 1 run (trajectories give repetition); feasibility, lhs and real: 5 runs.
STAGE="${1:-}"; FACTORS="${2:-}"
case "$STAGE" in
  feasibility|morris|real) ;;
  lhs) [[ -n "$FACTORS" ]] || { echo "usage: run_e8.sh lhs <factor1,factor2,...>"; exit 1; } ;;
  *) echo "usage: run_e8.sh feasibility|morris|lhs <factors>|real"; exit 1 ;;
esac
source "$(dirname "$0")/_run_common.sh"
if [[ "$STAGE" == lhs ]]; then
  orch experiments.e8_sensitivity.e8_run --design lhs --factors "$FACTORS" --runs 5
else
  orch experiments.e8_sensitivity.e8_run --design "$STAGE" --runs 5
fi
echo "e8 $STAGE done; log: $LOG"
