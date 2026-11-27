"""E8 feasibility (5 runs) and Morris screening (1 run, r = 10 trajectories).

    venv/bin/python analysis/e8_screening.py results/e8_sensitivity/<feasibility dir> results/e8_sensitivity/<morris dir>

Writes analysis/out/e8_feasibility.csv, e8_morris.csv and prints both.
Morris responses: log of mean-latency ratios (primary, DESIGN §7.8), median ratio and throughput gain.
Also reports the ranking without the trajectory containing morris_047 (TIME_WAIT artifact, SUMMARY.md).
"""

import glob
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from SALib.analyze import morris

OUT = Path(__file__).parent / "out"


def feasibility(d):
    rows = []
    for f in glob.glob(f"{d}/run_*/points.jsonl"):
        rows += [json.loads(line) for line in open(f)]
    df = pd.DataFrame(rows)
    df["token_len"] = df.token_len.apply(lambda x: x[1])
    g = (df.groupby(["f_token", "token_len", "f_max_meta_kib", "variant"])
         .agg(calls=("calls", "sum"), errors=("errors", "sum"), p50_us=("p50_us", "median")).reset_index())
    g["fail_pct"] = 100 * g.errors / g.calls
    g.to_csv(OUT / "e8_feasibility.csv", index=False)
    return g


def morris_tables(d):
    run = f"{d}/run_1"
    meta = json.load(open(f"{run}/meta.json"))
    prob = meta["morris_problem"]
    rows = pd.DataFrame([json.loads(line) for line in open(f"{run}/points.jsonl")])
    pts = {p["name"]: p for p in meta["points"]}
    names = sorted(pts, key=lambda n: int(n.split("_")[1]))
    bad_traj = pts["morris_047"]["traj"]

    def analyse(keep):
        X = np.array([pts[n]["x"] for n in keep])
        piv = lambda c: rows.pivot(index="point", columns="variant", values=c).loc[keep]
        mean, med, rps = piv("mean_us"), piv("p50_us"), piv("rps")
        ys = {"logB_cache_mean": np.log(mean.cache / mean.dafb), "logB_none_mean": np.log(mean.nomit / mean.dafb),
              "logB_cache_median": np.log(med.cache / med.dafb), "log_thr_gain_cache": np.log(rps.dafb / rps.cache)}
        out = []
        for k, y in ys.items():
            r = morris.analyze(prob, X, y.values, num_levels=4)
            for i, n in enumerate(prob["names"]):
                out.append({"response": k, "factor": n, "mu_star": r["mu_star"][i], "mu": r["mu"][i],
                            "sigma": r["sigma"][i], "mu_star_ci": r["mu_star_conf"][i]})
        return pd.DataFrame(out)

    allp = analyse(names).assign(subset="all")
    sub = analyse([n for n in names if pts[n]["traj"] != bad_traj]).assign(subset=f"without_traj_{bad_traj}")
    t = pd.concat([allp, sub])
    t.to_csv(OUT / "e8_morris.csv", index=False)
    return t


def main():
    OUT.mkdir(exist_ok=True)
    pd.set_option("display.width", 200)
    g = feasibility(sys.argv[1])
    print("## Feasibility: % failed calls (5 runs x 20 calls), default grpcio limits (meta 0) and 128 KiB")
    print(g.pivot_table(index=["token_len", "f_token", "f_max_meta_kib"], columns="variant",
                        values="fail_pct").round(0).to_string())
    t = morris_tables(sys.argv[2])
    for (subset, resp), s in t.groupby(["subset", "response"]):
        print(f"\n## Morris {resp} [{subset}]")
        print(s.sort_values("mu_star", ascending=False)[["factor", "mu_star", "mu", "sigma", "mu_star_ci"]]
              .round(3).to_string(index=False))


if __name__ == "__main__":
    main()
