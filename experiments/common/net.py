"""Network conditions for E7/E8 (needs root; called only from the orchestrator started by scripts/run_*.sh).

Topology (scripts/netns_setup.sh): namespaces dsrv (server, 10.77.0.1, dev vs) and dcli (clients, 10.77.0.2,
dev vc) joined by one veth pair, MTU 1500, TSO/GSO/GRO off. netem sits on the egress of BOTH veth ends:
  delay = RTT/2 per direction, rate = bandwidth per direction, loss = given % per direction.
`lo` anchor: the JISA method (vendored netem_profile.sh, prio + netem filtered on one port), profile N100.
"""

import os
import subprocess

from experiments.common.util import ROOT, VENDOR

NS_SRV, NS_CLI = "dsrv", "dcli"
DEV = {NS_SRV: "vs", NS_CLI: "vc"}
SRV_IP, CLI_IP = "10.77.0.1", "10.77.0.2"
NETEM_LIMIT = 100000


def is_root():
    return os.geteuid() == 0


def _run(cmd, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed: {r.stderr.strip()}")
    return r.stdout


def netns_exists():
    return all(ns in _run(["ip", "netns", "list"], check=False) for ns in (NS_SRV, NS_CLI))


def netem_args(rate_mbit, rtt_ms, loss_pct):
    args = ["limit", str(NETEM_LIMIT), "delay", f"{rtt_ms / 2:.3f}ms"]
    if rate_mbit:
        args += ["rate", f"{rate_mbit}mbit"]
    if loss_pct:
        args += ["loss", f"{loss_pct}%"]
    return args


def set_link(rate_mbit, rtt_ms, loss_pct):
    """Apply the condition to both veth ends; returns the qdisc lines as applied."""
    if not is_root():
        raise RuntimeError("set_link needs root (run via scripts/run_*.sh)")
    out = {}
    for ns, dev in DEV.items():
        _run(["ip", "netns", "exec", ns, "tc", "qdisc", "replace", "dev", dev, "root", "netem"]
             + netem_args(rate_mbit, rtt_ms, loss_pct))
        out[ns] = _run(["ip", "netns", "exec", ns, "tc", "qdisc", "show", "dev", dev]).strip()
    return out


def netem_counters():
    """{ns: {'sent_pkts', 'dropped', 'overlimits'}} from tc -s."""
    import re
    out = {}
    for ns, dev in DEV.items():
        txt = _run(["ip", "netns", "exec", ns, "tc", "-s", "qdisc", "show", "dev", dev], check=False)
        m = re.search(r"Sent (\d+) bytes (\d+) pkt \(dropped (\d+), overlimits (\d+)", txt)
        out[ns] = dict(zip(("sent_bytes", "sent_pkts", "dropped", "overlimits"), map(int, m.groups()))) if m else {}
    return out


def lo_anchor(on, port):
    """JISA method on lo: vendored netem_profile.sh N100 <port> (100 Mbit/s, no delay)."""
    script = VENDOR / "experiments_common" / "netem_profile.sh"
    return _run(["bash", str(script), "on" if on else "off"] + (["N100", str(port)] if on else []))


def established(ns, port):
    """Number of established TCP connections to `port`, seen from namespace `ns` (None = current)."""
    cmd = ["ss", "-Htn", "state", "established", f"( dport = :{port} )"]
    if ns:
        cmd = ["ip", "netns", "exec", ns] + cmd
    return len([l for l in _run(cmd, check=False).splitlines() if l.strip()])


def time_wait(ns):
    """Number of TCP sockets in TIME_WAIT in namespace `ns` (None = current)."""
    cmd = ["ss", "-Htn", "state", "time-wait"]
    if ns:
        cmd = ["ip", "netns", "exec", ns] + cmd
    return len([l for l in _run(cmd, check=False).splitlines() if l.strip()])


def drain_time_wait(ns, max_sockets=2000, timeout_s=75):
    """Wait until TIME_WAIT sockets in `ns` drop below max_sockets (they expire after 60 s).
    A variant that opens ~24k connections leaves the next variant with few free ephemeral ports
    (default range 32768-60999), which inflated its client CPU and latency (E8 Morris point morris_047).
    Returns (seconds waited, TIME_WAIT count at start)."""
    import time
    t0, n0 = time.time(), time_wait(ns)
    n = n0
    while n >= max_sockets and time.time() - t0 < timeout_s:
        time.sleep(2)
        n = time_wait(ns)
    return round(time.time() - t0, 1), n0
