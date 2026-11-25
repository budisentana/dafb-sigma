"""E6 — concurrency and scalability (RQ1), loopback, plaintext h2c.

Closed loop: ML-DSA-65 at C in {1,2,4,8,16,32,64,128} x channel {shared, per-client};
ML-DSA-44/87 at C in {1,16,64} x both channel modes. Open loop: ML-DSA-65, offered rate sweep,
one shared channel per load-generator process (4 processes).
Variants: nomit, cache, dafb. Server restarted per point and variant.

JISA E5 anchor cells (per-client, ML-DSA-65, C in {1,4,16,64}, loopback) are re-run and tagged anchor=True.

  python -m experiments.e6_concurrency.e6_run --pilot --runs 1
  python -m experiments.e6_concurrency.e6_run            # full, 5 runs
"""

from experiments.common.orchestrate import run_point
from experiments.common.runner import common_args, run_experiment, tokenset

VARIANTS = ("nomit", "cache", "dafb")
SLO_P99_US = 10_000


def grid(pilot):
    pts = []
    cs = (1, 16, 128) if pilot else (1, 2, 4, 8, 16, 32, 64, 128)
    schemes = {"ML-DSA-65": cs}
    if not pilot:
        schemes.update({"ML-DSA-44": (1, 16, 64), "ML-DSA-87": (1, 16, 64)})
    for scheme, clist in schemes.items():
        for c in clist:
            for ch in ("shared", "per-client"):
                anchor = scheme == "ML-DSA-65" and ch == "per-client" and c in (1, 4, 16, 64)
                pts.append({"name": f"closed_{scheme}_C{c}_{ch}", "kind": "closed", "scheme": scheme, "C": c,
                            "channel": ch, "anchor": anchor})
    rates = (1000, 3000, 5000) if pilot else (1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000)
    for r in rates:
        pts.append({"name": f"open_ML-DSA-65_R{r}", "kind": "open", "scheme": "ML-DSA-65", "rate": r, "anchor": False})
    return pts


def main():
    ap = common_args(__doc__)
    ap.add_argument("--warmup", type=float, default=None)
    ap.add_argument("--measure", type=float, default=None)
    a = ap.parse_args()
    if a.pilot and a.runs == 5:
        a.runs = 1
    warm = a.warmup if a.warmup is not None else (2 if a.pilot else 5)
    meas = a.measure if a.measure is not None else (10 if a.pilot else 30)
    tsets = {s: tokenset(s, 128) for s in ("ML-DSA-44", "ML-DSA-65", "ML-DSA-87")}

    def run_one(p, run_dir):
        rows = []
        for v in VARIANTS:
            if p["kind"] == "closed":
                lg = ["--clients", p["C"], "--channel", p["channel"], "--procs", 4,
                      "--warmup", warm, "--measure", meas]
                mode = "closed"
            else:
                lg = ["--rate", p["rate"], "--procs", 4, "--pool", 64, "--warmup", warm, "--measure", meas]
                mode = "open"
            r = run_point(run_dir, p["name"], v, mode, lg, tsets[p["scheme"]], timed=(warm, meas))
            if mode == "open":
                r["slo_p99_us"] = SLO_P99_US
                r["slo_ok"] = bool(r.get("p99_us", 1e18) <= SLO_P99_US and r.get("rps", 0) >= 0.99 * p["rate"])
            rows.append(r)
        return rows

    run_experiment("e6_concurrency", a, grid(a.pilot), run_one,
                   extra_meta={"link": "loopback (no netem)", "warmup_s": warm, "measure_s": meas,
                               "slo_p99_us": SLO_P99_US, "server_workers": 16, "load_procs": 4,
                               "tokensets": tsets})


if __name__ == "__main__":
    main()
