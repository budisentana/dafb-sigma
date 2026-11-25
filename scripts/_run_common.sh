# Sourced by run_*.sh. Root steps: CPU fix, netns, tc. Benchmark processes run as $SUDO_USER (setpriv).
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo: sudo bash $0"; exit 1; }
: "${SUDO_USER:?run via sudo from your user account}"
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PY="$REPO/venv/bin/python"
export PYTHONPATH="$REPO:$REPO/vendor" PYTHONWARNINGS=ignore
LOG="$REPO/results/run_$(date +%Y%m%d-%H%M)_$(basename "$0" .sh).log"
mkdir -p "$REPO/results"
cleanup() {
  bash "$REPO/scripts/netns_teardown.sh" || true
  bash "$REPO/vendor/experiments_common/netem_profile.sh" off >/dev/null 2>&1 || true
  [[ "${KEEP_CPU:-0}" == 1 ]] || bash "$REPO/scripts/cpu_fix.sh" restore || true
  chown -R "$SUDO_USER": "$REPO/results" "$REPO/keys" 2>/dev/null || true
}
trap cleanup EXIT
bash "$REPO/scripts/cpu_fix.sh" fix
bash "$REPO/scripts/netns_setup.sh"
cd "$REPO"
orch() { taskset -c 6,7 "$PY" -m "$@" 2>&1 | tee -a "$LOG"; }
