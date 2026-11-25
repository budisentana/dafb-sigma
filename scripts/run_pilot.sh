#!/usr/bin/env bash
# Phase 1 pilot: E6, E7, E8 reduced grids, 1 run each (~30 min). Restores the CPU governor at the end.
#   sudo bash scripts/run_pilot.sh
source "$(dirname "$0")/_run_common.sh"
orch experiments.e6_concurrency.e6_run --pilot
orch experiments.e7_network.e7_run --pilot
orch experiments.e8_sensitivity.e8_run --design pilot
echo "pilot done; log: $LOG"
