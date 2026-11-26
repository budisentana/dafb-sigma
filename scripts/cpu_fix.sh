#!/usr/bin/env bash
# Fix the CPU frequency (governor performance, turbo off, scaling_min = scaling_max = CPU_KHZ) or restore
# (powersave, turbo on, full min/max range). Wraps the vendored cpu_setup.sh (JISA definition) unchanged and
# additionally pins min = max, because this machine overheats at 3.3 GHz (heat_test 2026-11-26:
# 3.3 GHz -> 100 C, 10k throttle events; 2.0 GHz -> 81 C, 0 events). See DESIGN.md §7.
#   sudo bash scripts/cpu_fix.sh                # fix at CPU_KHZ (default 2000000 = 2.0 GHz)
#   sudo bash scripts/cpu_fix.sh fix 1600000    # fix at another frequency (kHz)
#   sudo bash scripts/cpu_fix.sh restore
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
mode="${1:-fix}"
khz="${2:-${CPU_KHZ:-2000000}}"
bash "$REPO/vendor/experiments_common/cpu_setup.sh" "$mode"
for f in /sys/devices/system/cpu/cpu[0-9]*/cpufreq; do
  if [[ "$mode" == "restore" ]]; then
    cat $f/cpuinfo_min_freq > $f/scaling_min_freq; cat $f/cpuinfo_max_freq > $f/scaling_max_freq
  else
    # order matters: lower min first so max can go below the old min, then raise min to max
    cat $f/cpuinfo_min_freq > $f/scaling_min_freq; echo "$khz" > $f/scaling_max_freq; echo "$khz" > $f/scaling_min_freq
  fi
done
echo "scaling_min/max kHz: $(sort -u /sys/devices/system/cpu/cpu*/cpufreq/scaling_min_freq | tr '\n' ' ')/ $(sort -u /sys/devices/system/cpu/cpu*/cpufreq/scaling_max_freq | tr '\n' ' ')"
echo "max_perf_pct: $(cat /sys/devices/system/cpu/intel_pstate/max_perf_pct 2>/dev/null || echo n/a)"
