"""E8 — sensitivity and break-even (RQ3). Needs root (netns); start via scripts/run_e8.sh or run_pilot.sh.

Designs (--design):
  feasibility  token size vs gRPC metadata limit: seq calls on loopback for SYN 4-64 KB and SLH-DSA tokens,
               default grpcio limits and 128 KiB; records which variants fail (no netem).
  morris       elementary-effects screening (SALib), r trajectories x (k+1) points, 1 replicate.
  lhs          Latin hypercube over --factors (others at BASE), 5 runs.
  real         real tokens (ML-DSA-44/65/87, hybrid, SLH-DSA-128s/f) at BASE.
  pilot        feasibility + 4 spread points + 1 real point, 1 run.

Workload per point: `mixed` mode (C clients, reconnect every calls_per_conn calls, new token every
calls_per_token calls, minted outside the timed call), netem on veth: rate=bw, delay=RTT/2, no loss.
Max metadata size 128 KiB on client and server so every token up to 64 KB is feasible; the limit itself is
studied in `feasibility`. Variants nomit, cache, dafb (adaptive: tokens under the HPACK budget stay inline).
"""

import json
import math

import numpy as np

from experiments.common import net
from experiments.common.orchestrate import run_point
from experiments.common.runner import common_args, minter, run_experiment, tokenset

# name: (low, high, transform) in transformed space; value = transform(x)
FACTORS = {
    "token_bytes": (10, 16, lambda x: int(round(2 ** x / 256.0)) * 256),
    "payload": (7, 20, lambda x: int(round(2 ** x))),
    "calls_per_conn": (0, 3, lambda x: max(1, int(round(10 ** x)))),
    "calls_per_token": (0, 3, lambda x: max(1, int(round(10 ** x)))),
    "rtt_ms": (0, 100, lambda x: round(float(x), 1)),
    "bw_mbit": (1, 3, lambda x: int(round(10 ** x))),
    "C": (0, 6, lambda x: int(round(2 ** x))),
}
BASE = {"token_bytes": 8192, "payload": 1024, "calls_per_conn": 100, "calls_per_token": 100, "rtt_ms": 10,
        "bw_mbit": 100, "C": 4}
MAX_META_KIB = 128
VARIANTS = ("nomit", "cache", "dafb")
REAL = ("ML-DSA-44", "ML-DSA-65", "ML-DSA-87", "HYB-65", "SLH-128f", "SLH-128s")


def morris_points(r, seed):
    from SALib.sample import morris
    names = list(FACTORS)
    problem = {"num_vars": len(names), "names": names, "bounds": [[FACTORS[n][0], FACTORS[n][1]] for n in names]}
    X = morris.sample(problem, N=r, num_levels=4, seed=seed)
    pts = []
    for i, row in enumerate(X):
        p = {n: FACTORS[n][2](v) for n, v in zip(names, row)}
        p.update({"name": f"morris_{i:03d}", "design": "morris", "traj": i // (len(names) + 1),
                  "x": [float(v) for v in row], "token": f"SYN-{p['token_bytes']}"})
        pts.append(p)
    return pts, problem


def lhs_points(n, factors, seed):
    from scipy.stats import qmc
    U = qmc.LatinHypercube(d=len(factors), seed=seed).random(n)
    pts = []
    for i, u in enumerate(U):
        p = dict(BASE)
        for f, ui in zip(factors, u):
            lo, hi, tf = FACTORS[f]
            p[f] = tf(lo + ui * (hi - lo))
        p.update({"name": f"lhs_{i:03d}", "design": "lhs", "token": f"SYN-{p['token_bytes']}"})
        pts.append(p)
    return pts


def real_points():
    # token_bytes is set to the real token's length in run_one (BASE's 8192 would mislabel these points).
    return [dict(BASE, name=f"real_{k}", design="real", token=k, token_bytes=None,
                 calls_per_token=1000 if k in ("HYB-65", "SLH-128f", "SLH-128s") else BASE["calls_per_token"])
            for k in REAL]


def feasibility_points():
    kinds = [f"SYN-{b}" for b in (4096, 8192, 12288, 16384, 24576, 32768, 65536)] + ["SLH-128s", "SLH-128f"]
    return [{"name": f"feas_{k}_meta{m}", "design": "feasibility", "token": k, "max_meta_kib": m}
            for k in kinds for m in (0, MAX_META_KIB)]


def pilot_points():
    spread = [dict(token_bytes=8192, payload=1024, calls_per_conn=1000, calls_per_token=1000, rtt_ms=0, bw_mbit=1000, C=4),
              dict(token_bytes=32768, payload=128, calls_per_conn=10, calls_per_token=10, rtt_ms=20, bw_mbit=100, C=16),
              dict(token_bytes=2048, payload=262144, calls_per_conn=1, calls_per_token=1, rtt_ms=50, bw_mbit=10, C=1),
              dict(token_bytes=65536, payload=128, calls_per_conn=100, calls_per_token=1000, rtt_ms=100, bw_mbit=10, C=64)]
    pts = [dict(p, name=f"pilot_{i}", design="pilot", token=f"SYN-{p['token_bytes']}") for i, p in enumerate(spread)]
    pts.append(dict(BASE, name="pilot_real_ML-DSA-65", design="real", token="ML-DSA-65", token_bytes=None))
    return pts


def main():
    ap = common_args(__doc__)
    ap.add_argument("--design", choices=("pilot", "feasibility", "morris", "lhs", "real"), default="pilot")
    ap.add_argument("--r", type=int, default=10, help="Morris trajectories")
    ap.add_argument("--n", type=int, default=60, help="LHS points")
    ap.add_argument("--factors", default="", help="LHS factors, comma-separated")
    ap.add_argument("--warmup", type=float, default=None)
    ap.add_argument("--measure", type=float, default=None)
    a = ap.parse_args()
    if a.design == "pilot":
        a.pilot = True
    if a.design in ("pilot", "morris") and a.runs == 5:   # feasibility: 5 runs (cheap; failure-rate CIs)
        a.runs = 1
    if not net.is_root() or not net.netns_exists():
        raise SystemExit("E8 needs root and the namespaces: sudo bash scripts/run_e8.sh (or run_pilot.sh)")
    warm = a.warmup if a.warmup is not None else 2
    meas = a.measure if a.measure is not None else (10 if a.pilot else 20)

    extra = {"design": a.design, "warmup_s": warm, "measure_s": meas, "max_metadata_kib": MAX_META_KIB,
             "base": BASE, "factor_bounds": {k: v[:2] for k, v in FACTORS.items()}}
    if a.design == "pilot":
        points = feasibility_points() + pilot_points()
    elif a.design == "feasibility":
        points = feasibility_points()
    elif a.design == "morris":
        points, problem = morris_points(a.r, seed=8)
        extra["morris_problem"] = problem
    elif a.design == "lhs":
        facs = [f for f in a.factors.split(",") if f]
        if not facs:
            raise SystemExit("--factors required for lhs")
        points = lhs_points(a.n, facs, seed=88)
        extra["lhs_factors"] = facs
    else:
        points = real_points()

    token_cache = {}

    def token_len(ts):
        """Actual token length in chars, [min, max], from the token/verify set written by tokens.py."""
        with open(ts) as f:
            return json.load(f)["token_len"]

    def token_files(kind, need_pool):
        if kind not in token_cache:
            if kind.startswith("SYN-") or kind.startswith("ML-DSA"):
                token_cache[kind] = minter(kind)                          # (minter, verifyset)
            else:
                token_cache[kind] = (None, tokenset(kind, need_pool))
        return token_cache[kind]

    def run_one(p, run_dir):
        rows = []
        if p["design"] == "feasibility":
            net.set_link(None, 0, 0)
            ts = token_files(p["token"], 4)[1]
            meta = ["--max-metadata-kib", p["max_meta_kib"]]
            tl = token_len(ts)
            for v in VARIANTS:
                rows.append(run_point(run_dir, p["name"], v, "seq", ["--warmup-calls", 0, "--calls", 20] + meta, ts,
                                      server_args=meta))
            for r in rows:
                r["token_len"] = tl
            return rows
        C = p["C"]
        pool = max(64, C * 8)
        mfile, ts = token_files(p["token"], pool)
        tl = token_len(ts)
        if p["design"] == "real":
            p["token_bytes"] = tl[1]        # recorded as f_token_bytes by the runner
        net.set_link(p["bw_mbit"], p["rtt_ms"], 0)
        meta = ["--max-metadata-kib", MAX_META_KIB]
        lg = ["--clients", C, "--procs", min(4, C), "--calls-per-conn", p["calls_per_conn"],
              "--calls-per-token", p["calls_per_token"], "--payload", p["payload"], "--resp", 64,
              "--warmup", warm, "--measure", meas] + meta + (["--minter", mfile] if mfile else [])
        tw = {}
        for v in VARIANTS:
            tw[v] = net.drain_time_wait(net.NS_CLI)    # previous variant's closed connections (morris_047)
            rows.append(run_point(run_dir, p["name"], v, "mixed", lg, ts, net.NS_SRV, net.NS_CLI,
                                  server_args=meta, timed=(warm, meas)))
        for r in rows:
            r["token_len"] = tl
            r["time_wait_drain_s"], r["time_wait_at_start"] = tw[r["variant"]]
        return rows

    run_experiment("e8_sensitivity", a, points, run_one, extra_meta=extra)


if __name__ == "__main__":
    main()
