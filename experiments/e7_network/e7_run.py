"""E7 — network conditions (RQ2). Needs root (network namespaces); start via scripts/run_e7.sh or run_pilot.sh.

Cells: bandwidth {1000, 100, 10} Mbit/s x RTT {0, 10, 50, 150} ms x loss {0, 0.5, 2} % on veth (MTU 1500,
netns dsrv/dcli, netem on both directions), plus the E5 anchor on lo (JISA method, 100 Mbit/s, port-filtered).
Patterns per cell:
  cold  N fresh connections, first + second call. Variants nomit, cache, dafb (new client: register),
        dafb_reconnect (client already holds a handle: reference on the new connection).
  warm  one connection, warm-up calls then M sequential calls. Variants nomit, cache, dafb.
  c16   16 clients, one connection each, closed loop, time-boxed. Variants nomit, cache, dafb.
ML-DSA-65 tokens. Server restarted per point and variant.
"""

from experiments.common import net
from experiments.common.orchestrate import PORT, run_point
from experiments.common.runner import common_args, run_experiment, tokenset

BWS, RTTS, LOSSES = (1000, 100, 10), (0, 10, 50, 150), (0, 0.5, 2)
JISA_WARM = {(1000, 0, 0), (100, 10, 0), (100, 10, 0.5)}   # JISA E4 L1-L3 (warm only)


def grid(pilot):
    if pilot:
        cells = [(100, 0, 0), (100, 10, 0), (1000, 50, 0.5), (10, 150, 2)]
    else:
        cells = [(b, r, l) for b in BWS for r in RTTS for l in LOSSES]
    pts = []
    for (b, r, l) in cells:
        for pat in ("cold", "warm", "c16"):
            pts.append({"name": f"veth_bw{b}_rtt{r}_loss{l}_{pat}", "link": "veth", "bw": b, "rtt": r, "loss": l,
                        "pattern": pat, "anchor": pat == "warm" and (b, r, l) in JISA_WARM})
    for pat in ("cold", "warm", "c16"):
        pts.append({"name": f"lo_N100_{pat}", "link": "lo", "bw": 100, "rtt": 0, "loss": 0, "pattern": pat,
                    "anchor": True})
    return pts


def main():
    ap = common_args(__doc__)
    a = ap.parse_args()
    if a.pilot and a.runs == 5:
        a.runs = 1
    if not net.is_root() or not net.netns_exists():
        raise SystemExit("E7 needs root and the namespaces: sudo bash scripts/run_e7.sh (or run_pilot.sh)")
    n_cold, warm_calls, calls = (10, 10, 100) if a.pilot else (30, 20, 200)
    c16_warm, c16_meas = (2, 10) if a.pilot else (5, 20)
    ts = tokenset("ML-DSA-65", 128)

    def run_one(p, run_dir):
        rows = []
        if p["link"] == "veth":
            applied = net.set_link(p["bw"], p["rtt"], p["loss"])
            ns_srv, ns_cli = net.NS_SRV, net.NS_CLI
        else:
            net.set_link(None, 0, 0)
            applied = {"lo": net.lo_anchor(True, PORT)}
            ns_srv = ns_cli = None
        try:
            if p["pattern"] == "cold":
                for v in ("nomit", "cache", "dafb", "dafb_reconnect"):
                    rows.append(run_point(run_dir, p["name"], v, "cold", ["--n", n_cold], ts, ns_srv, ns_cli))
            elif p["pattern"] == "warm":
                for v in ("nomit", "cache", "dafb"):
                    rows.append(run_point(run_dir, p["name"], v, "seq", ["--warmup-calls", warm_calls, "--calls", calls],
                                          ts, ns_srv, ns_cli))
            else:
                for v in ("nomit", "cache", "dafb"):
                    rows.append(run_point(run_dir, p["name"], v, "closed",
                                          ["--clients", 16, "--channel", "per-client", "--procs", 4,
                                           "--warmup", c16_warm, "--measure", c16_meas],
                                          ts, ns_srv, ns_cli, timed=(c16_warm, c16_meas)))
        finally:
            if p["link"] == "lo":
                net.lo_anchor(False, PORT)
        for r in rows:
            r["netem_applied"] = applied
        return rows

    run_experiment("e7_network", a, grid(a.pilot), run_one,
                   extra_meta={"topology": "netns dsrv(10.77.0.1,vs) <-> dcli(10.77.0.2,vc), veth MTU 1500, "
                                           "TSO/GSO/GRO off; netem both egress: delay=RTT/2, rate, loss per direction",
                               "lo_anchor": "vendored netem_profile.sh N100 on port 50200",
                               "n_cold": n_cold, "warm_calls": warm_calls, "calls": calls,
                               "c16": [c16_warm, c16_meas], "tokenset": ts})


if __name__ == "__main__":
    main()
