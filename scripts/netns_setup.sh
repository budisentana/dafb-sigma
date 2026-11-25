#!/usr/bin/env bash
# Two network namespaces joined by a veth pair (MTU 1500, offloads off) for E7/E8.
#   dsrv: vs 10.77.0.1/24 (server)      dcli: vc 10.77.0.2/24 (clients)
# netem is applied later on both veth ends by the experiment orchestrator.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo."; exit 1; }
for ns in dsrv dcli; do ip netns del "$ns" 2>/dev/null || true; ip netns add "$ns"; ip -n "$ns" link set lo up; done
ip link add vs netns dsrv type veth peer name vc netns dcli
ip -n dsrv addr add 10.77.0.1/24 dev vs
ip -n dcli addr add 10.77.0.2/24 dev vc
for pair in "dsrv vs" "dcli vc"; do
  set -- $pair
  ip -n "$1" link set "$2" mtu 1500 up
  ip netns exec "$1" ethtool -K "$2" tso off gso off gro off >/dev/null 2>&1 || true
  ip netns exec "$1" tc qdisc replace dev "$2" root netem limit 100000 delay 0ms
done
ip netns exec dcli ping -c 2 -W 1 10.77.0.1 >/dev/null && echo "netns up: dcli -> dsrv reachable"
ip netns exec dsrv ethtool -k vs 2>/dev/null | grep -E "^(tcp-segmentation-offload|generic-segmentation-offload|generic-receive-offload):"
