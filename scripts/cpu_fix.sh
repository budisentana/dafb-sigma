#!/usr/bin/env bash
# Fix the CPU frequency (governor performance, turbo off) or restore (powersave, turbo on).
# Same definition as the JISA runs (wraps the vendored cpu_setup.sh unchanged).
#   sudo bash scripts/cpu_fix.sh            # fix
#   sudo bash scripts/cpu_fix.sh restore
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
bash "$REPO/vendor/experiments_common/cpu_setup.sh" "${1:-fix}"
