#!/usr/bin/env bash
set -uo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo."; exit 1; }
ip netns del dsrv 2>/dev/null; ip netns del dcli 2>/dev/null
echo "netns removed: $(ip netns list | grep -cE '^(dsrv|dcli)' || true) left"
