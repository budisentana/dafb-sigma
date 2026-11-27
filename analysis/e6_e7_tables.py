"""Aggregate E6 and E7 Phase-2 results over the 5 runs: mean and 95 % CI (Student t) of per-run values.

    venv/bin/python analysis/e6_e7_tables.py results/e6_concurrency/<dir> results/e7_network/<dir>

Writes analysis/out/e6_closed.csv, e6_open.csv, e7.csv and prints Markdown summaries.
Per-run statistic first (each run's p50/p99/rps for a point-variant), then mean ± CI across runs, so the CI
reflects run-to-run variation (the unit of replication), not within-run call variation.
"""

import glob
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

OUT = Path(__file__).parent / "out"


def load(d):
    rows = []
    for f in sorted(glob.glob(f"{d}/run_*/points.jsonl")):
        rows += [json.loads(line) for line in open(f)]
    df = pd.DataFrame(rows)
    assert "failed" not in df or df["failed"].isna().all(), "failed points present"
    return df


def ci(x):
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    n = len(x)
    if n < 2:
        return pd.Series({"mean": x.mean() if n else np.nan, "ci95": np.nan, "n": n})
    h = stats.t.ppf(0.975, n - 1) * x.std(ddof=1) / np.sqrt(n)
    return pd.Series({"mean": x.mean(), "ci95": h, "n": n})


def agg(df, keys, metrics):
    parts = []
    for m in metrics:
        a = df.groupby(keys)[m].apply(ci).unstack()
        a.columns = [f"{m}_{c}" for c in a.columns]
        parts.append(a)
    return pd.concat(parts, axis=1).reset_index()


def e6(d):
    df = load(d)
    closed = df[df.f_kind == "closed"]
    c = agg(closed, ["f_scheme", "f_channel", "f_C", "variant"],
            ["rps", "p50_us", "p99_us", "srv_cpu_us_per_call", "cli_cpu_max_proc_util", "srv_rss_kb"])
    c.to_csv(OUT / "e6_closed.csv", index=False)

    op = df[df.f_kind == "open"].copy()
    op["achieved"] = op.rps / op.f_rate
    op["slo_ok"] = (op.p99_us <= 10_000) & (op.achieved >= 0.99)
    o = agg(op, ["f_scheme", "f_rate", "variant"], ["p50_us", "p99_us", "achieved", "srv_cpu_us_per_call"])
    o = o.merge(op.groupby(["f_scheme", "f_rate", "variant"]).slo_ok.sum().rename("slo_ok_runs").reset_index())
    o.to_csv(OUT / "e6_open.csv", index=False)

    # max sustainable rate per run (highest rate with SLO held), then mean ± CI across runs
    msr = []
    for (run, v), g in op.groupby(["run", "variant"]):
        ok = g[g.slo_ok].f_rate
        msr.append({"run": run, "variant": v, "max_rate": ok.max() if len(ok) else 0})
    msr = pd.DataFrame(msr)
    return c, o, msr


def e7(d):
    df = load(d)
    # cold rows: p50_us/mean_us mix first and second calls; use first_* (the cold call) and second_* separately
    keys = ["f_link", "f_bw", "f_rtt", "f_loss", "f_pattern", "variant"]
    a = agg(df, keys, ["p50_us", "mean_us", "p99_us", "rps", "retrans",
                       "first_p50_us", "first_mean_us", "second_p50_us"])
    a.to_csv(OUT / "e7.csv", index=False)
    return df, a


def main():
    OUT.mkdir(exist_ok=True)
    pd.set_option("display.width", 250, "display.max_rows", 500, "display.max_columns", 30)
    c, o, msr = e6(sys.argv[1])
    print("## E6 closed loop: rps and p50 (mean ± 95 % CI over runs)")
    t = c.assign(rps=c.rps_mean.round(0).astype(int).astype(str) + "±" + c.rps_ci95.round(0).astype(int).astype(str),
                 p50=(c.p50_us_mean / 1000).round(2).astype(str) + "±" + (c.p50_us_ci95 / 1000).round(2).astype(str),
                 cli=c.cli_cpu_max_proc_util_mean.round(2), srv_us=c.srv_cpu_us_per_call_mean.round(0))
    print(t.pivot_table(index=["f_scheme", "f_channel", "f_C"], columns="variant", values=["rps", "p50"],
                        aggfunc="first").to_string())
    print("\nmax client proc util:", c.cli_cpu_max_proc_util_mean.max().round(2))
    print(t.pivot_table(index=["f_scheme", "f_channel", "f_C"], columns="variant", values=["srv_us", "cli"],
                        aggfunc="first").to_string())
    print("\n## E6 open loop (ML-DSA-65): p99 ms, achieved fraction, runs meeting SLO (of 5)")
    o2 = o.assign(p99=(o.p99_us_mean / 1000).round(1), ach=o.achieved_mean.round(3))
    print(o2.pivot_table(index="f_rate", columns="variant", values=["p99", "ach", "slo_ok_runs"], aggfunc="first").to_string())
    print("\nmax sustainable rate per run:\n", msr.pivot(index="run", columns="variant", values="max_rate").to_string())

    df, a = e7(sys.argv[2])
    print("\n## E7 warm p50 (ms), cold FIRST-call p50 (ms) ± 95 % CI, C=16 rps; mean over runs")
    cold = a.f_pattern == "cold"
    a["val"] = np.where(a.f_pattern == "c16", a.rps_mean.round(0),
                        (np.where(cold, a.first_p50_us_mean, a.p50_us_mean) / 1000).round(2))
    a["ci"] = np.where(a.f_pattern == "c16", a.rps_ci95.round(0),
                       (np.where(cold, a.first_p50_us_ci95, a.p50_us_ci95) / 1000).round(2))
    a["val"] = np.where(cold, a.val.astype(str) + "±" + a.ci.astype(str), a.val.astype(str))
    for pat in ("warm", "cold", "c16"):
        s = a[a.f_pattern == pat]
        print(f"\n### {pat}")
        print(s.pivot_table(index=["f_link", "f_bw", "f_rtt", "f_loss"], columns="variant", values="val",
                            aggfunc="first").to_string())


if __name__ == "__main__":
    main()
