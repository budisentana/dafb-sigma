#!/usr/bin/env bash
# Phase 2, E6 (concurrency): full grid, 5 runs (~6 h at 2.0 GHz). Restores the CPU governor at the end.
#   sudo systemd-inhibit --what=sleep:idle --why="dafb e6" bash scripts/run_e6.sh
source "$(dirname "$0")/_run_common.sh"
orch experiments.e6_concurrency.e6_run --runs 5
echo "e6 done; log: $LOG"
