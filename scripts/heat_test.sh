#!/usr/bin/env bash
# Thermal check: for each fixed frequency, load CPUs 0-5 (like E6: server 4-5, clients 0-3) for 45 s and
# report peak temperature, intel_pstate cap and hardware throttle events. Restores powersave/turbo at exit.
#   sudo bash scripts/heat_test.sh                 # 2.0, 2.6, 3.3 GHz
#   sudo bash scripts/heat_test.sh 1800000 2400000 # custom kHz values
set -uo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo."; exit 1; }
FREQS=("${@:-2000000 2600000 3300000}"); FREQS=(${FREQS[@]})
CPUS=/sys/devices/system/cpu
PPD=0; systemctl is-active --quiet power-profiles-daemon && { PPD=1; systemctl stop power-profiles-daemon; }
restore() {
  for f in $CPUS/cpu[0-9]*/cpufreq; do
    cat $f/cpuinfo_min_freq > $f/scaling_min_freq; cat $f/cpuinfo_max_freq > $f/scaling_max_freq
    echo powersave > $f/scaling_governor
  done
  echo 0 > $CPUS/intel_pstate/no_turbo
  [[ $PPD == 1 ]] && systemctl start power-profiles-daemon
  echo "restored: powersave, turbo on"
}
trap restore EXIT
temp() { echo $(( $(cat /sys/class/thermal/thermal_zone*/temp | sort -n | tail -1) / 1000 )); }
thr()  { cat $CPUS/cpu*/thermal_throttle/core_throttle_count | paste -sd+ | bc; }
echo 1 > $CPUS/intel_pstate/no_turbo
for khz in "${FREQS[@]}"; do
  for f in $CPUS/cpu[0-9]*/cpufreq; do
    echo performance > $f/scaling_governor
    echo "$khz" > $f/scaling_max_freq; echo "$khz" > $f/scaling_min_freq
  done
  echo -n "cooling down before $((khz/1000)) MHz ..."; while (( $(temp) >= 66 )); do sleep 5; done; echo " $(temp) C"
  t0=$(thr); peak=0; minperf=100
  for c in 0 1 2 3 4 5; do taskset -c $c timeout 45 sh -c 'while :; do :; done' & done
  for i in $(seq 1 45); do
    sleep 1; t=$(temp); (( t > peak )) && peak=$t
    p=$(cat $CPUS/intel_pstate/max_perf_pct); (( p < minperf )) && minperf=$p
    (( i == 40 )) && mhz=$(awk '/MHz/{s+=$4;n++} END{printf "%.0f", s/n}' /proc/cpuinfo)
  done
  wait
  verdict=OK; (( $(thr) - t0 > 0 || minperf < 100 || peak >= 90 )) && verdict=FAIL
  printf "%5d MHz (measured %s): peak %3d C  min max_perf_pct %3d %%  throttle events %6d  -> %s\n" \
    $((khz/1000)) "$mhz" $peak $minperf $(( $(thr) - t0 )) $verdict
done
