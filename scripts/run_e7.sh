#!/usr/bin/env bash
# Phase 2, E7 (network conditions): full grid, 5 runs (~8.5 h at 2.0 GHz). Restores the CPU governor at the end.
#   sudo systemd-inhibit --what=sleep:idle --why="dafb e7" bash scripts/run_e7.sh
source "$(dirname "$0")/_run_common.sh"
orch experiments.e7_network.e7_run --runs 5
echo "e7 done; log: $LOG"
