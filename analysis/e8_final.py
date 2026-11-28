"""E8 final analysis: real tokens, extended crossover model on the LHS points, indicative surrogate Sobol.

    venv/bin/python analysis/e8_final.py results/e8_sensitivity/<lhs dir> results/e8_sensitivity/<real dir>

Decision (user, 2026-11-28): the main E8 result is the crossover model, validated on the LHS and real-token
points; the sensitivity ranking comes from Morris (e8_screening.py). Sobol indices from a GP surrogate are
reported only as indicative (supplement), because no surrogate reached LOO R^2 >= 0.9 (best 0.67).

Crossover model (JISA: dt = 8*dB/R - delta, cited), extended here:
    dt = m * 8 * (L - 62) / R * (1 - 1/k) - delta,   m = C if the link is saturated (util >= 0.9), else 1
dt = mean(cache) - mean(DAFB) in us, L = token chars, R = Mbit/s, k = calls per token,
62 B = DAFB's reference header replacing the token, (1 - 1/k) = calls that use the handle.
util = request-direction link utilisation of the cache variant = rps * (L + payload + 200) * 8 / R.
Outputs: analysis/out/e8_real.csv, e8_lhs_model.csv, e8_sobol_indicative.csv, e8_final.txt (stdout).
"""

import glob
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from SALib.analyze import sobol
from SALib.sample import sobol as sobol_sample

sys.path.insert(0, str(Path(__file__).parent))
from gp import GP  # noqa: E402

OUT = Path(__file__).parent / "out"
SAT = 0.9
HEADER = 62
INLINE_MAX = 3584 - 68        # adaptive policy: token + key + 32 B HPACK overhead must exceed the budget
FACTORS = ["token_bytes", "bw_mbit", "payload", "rtt_ms", "calls_per_token"]
LO, HI = np.array([10, 1, 7, 0, 0]), np.array([16, 3, 20, 100, 3])   # transformed bounds (e8_run.FACTORS)


def load(d):
    rows = []
    for f in sorted(glob.glob(f"{d}/run_*/points.jsonl")):
        rows += [json.loads(line) for line in open(f)]
    return pd.DataFrame(rows)


def ci(x):
    x = np.asarray(x, float)
    return x.mean(), stats.t.ppf(0.975, len(x) - 1) * x.std(ddof=1) / np.sqrt(len(x))


def per_point(df):
    p = df.pivot_table(index=["point", "run"], columns="variant", values="mean_us")
    r = pd.DataFrame({"lBc": np.log(p.cache / p.dafb), "lBn": np.log(p.nomit / p.dafb), "dt": p.cache - p.dafb})
    g = r.groupby("point").agg(["mean", "std"])
    g.columns = ["_".join(c) for c in g.columns]
    f = df[df.variant == "dafb"].groupby("point")[[f"f_{k}" for k in FACTORS] + ["f_C"]].first()
    c = df[df.variant == "cache"].groupby("point").rps.mean()
    t = f.join(g).join(c.rename("cache_rps"))
    t["util"] = t.cache_rps * (t.f_token_bytes + t.f_payload + 200) * 8 / (t.f_bw_mbit * 1e6)
    t["inline"] = t.f_token_bytes <= INLINE_MAX
    t["m"] = np.where(t.util >= SAT, t.f_C, 1)
    t["pred0"] = 8 * (t.f_token_bytes - HEADER) / t.f_bw_mbit * (1 - 1 / t.f_calls_per_token)
    return t


def fit(s, x):
    X = np.c_[x, np.ones(len(s))]
    co, *_ = np.linalg.lstsq(X, s.dt_mean, rcond=None)
    r2 = 1 - ((s.dt_mean - X @ co) ** 2).sum() / ((s.dt_mean - s.dt_mean.mean()) ** 2).sum()
    return co[0], -co[1], r2


def unit(t):
    return np.c_[(np.log2(t.f_token_bytes) - 10) / 6, (np.log10(t.f_bw_mbit) - 1) / 2,
                 (np.log2(t.f_payload) - 7) / 13, t.f_rtt_ms / 100, np.log10(t.f_calls_per_token) / 3]


def feats(L, R, P, rtt, k):
    return np.c_[(np.log10(8 * L / R) + 0.5) / 4.5, (np.log10(8 * P / R) + 1.5) / 7, rtt / 100,
                 np.log10(k) / 3, (L <= INLINE_MAX).astype(float)]


def main():
    OUT.mkdir(exist_ok=True)
    pd.set_option("display.width", 220)
    lhs, real = load(sys.argv[1]), load(sys.argv[2])

    # --- real tokens at BASE
    print("## Real tokens at BASE (100 Mbit/s, RTT 10 ms, payload 1 KiB, C = 4, 100 calls/conn), 5 runs")
    t = per_point(real)
    t["token_len"] = real.groupby("point").token_len.first().apply(lambda x: x[1])
    out = []
    for pt, g in real.groupby("point"):
        p = g.pivot(index="run", columns="variant", values="mean_us")
        row = {"point": pt, "token_len": t.loc[pt, "token_len"], "calls_per_token": t.loc[pt, "f_calls_per_token"]}
        for v in ("nomit", "cache", "dafb"):
            row[f"{v}_ms"], row[f"{v}_ci"] = [x / 1000 for x in ci(p[v])]
        row["B_cache"], row["B_cache_ci"] = ci(p.cache / p.dafb)
        row["B_none"], row["B_none_ci"] = ci(p.nomit / p.dafb)
        row["dt_us"], row["pred0_us"], row["util"] = t.loc[pt, "dt_mean"], t.loc[pt, "pred0"], t.loc[pt, "util"]
        out.append(row)
    rt = pd.DataFrame(out).sort_values("token_len")
    rt.to_csv(OUT / "e8_real.csv", index=False)
    print(rt.round(3).to_string(index=False))

    # --- crossover model on LHS
    t = per_point(lhs)
    t.to_csv(OUT / "e8_lhs_model.csv")
    s = t[~t.inline]                                    # all reference-path points, no exclusions
    print(f"\n## Crossover model on LHS reference-path points (n = {len(s)}; inline n = {t.inline.sum()})")
    for lab, sel, use_m in (("JISA form, m = 1, all", s.index == s.index, False),
                            ("extended, m = C if saturated, all", s.index == s.index, True),
                            ("extended, unsaturated", s.util < SAT, True),
                            ("extended, saturated", s.util >= SAT, True)):
        q = s[sel]
        a, d, r2 = fit(q, q.pred0 * (q.m if use_m else 1))
        print(f"{lab:36} n={len(q):2}  slope {a:.3f}  delta {d:7.0f} us  R2 {r2:.4f}")
    u = s[s.util < SAT]
    print("unsaturated, slope fixed at 1: delta median %.0f us, IQR %s" %
          (np.median(u.pred0 - u.dt_mean), np.percentile(u.pred0 - u.dt_mean, [25, 75]).round(0)))
    ci95 = stats.t.ppf(0.975, 4) * t.dt_std / np.sqrt(5)
    big = t[(t.f_payload > 150_000) & (t.f_rtt_ms >= 40)]
    print("payload > 150 KB and RTT >= 40 ms (n = %d): 95%% CI half-width of dt median %.0f us, max %.0f us "
          "(TCP noise; median predicted token effect there %.0f us)" % (len(big), ci95[big.index].median(), ci95[big.index].max(),
                                                         big.pred0.median()))
    il = t[t.inline]
    print("inline points (token <= %d B, DAFB verifies every call): dt median %.0f us, B_cache median %.3f" %
          (INLINE_MAX, il.dt_mean.median(), np.exp(il.lBc_mean).median()))

    # --- surrogate (indicative only)
    print("\n## GP surrogate (indicative only; decision 2026-11-28)")
    prob = {"num_vars": 5, "names": FACTORS, "bounds": [[0, 1]] * 5}
    S = sobol_sample.sample(prob, 2 ** 13, calc_second_order=True, seed=8)
    v = LO + S * (HI - LO)
    XS = feats(2 ** v[:, 0], 10 ** v[:, 1], 2 ** v[:, 2], v[:, 3], 10 ** v[:, 4])
    rows = []
    for resp in ("lBc_mean", "lBn_mean"):
        y = t[resp].values
        for name, X, Xs in (("plain", unit(t), S), ("physics features",
                            feats(t.f_token_bytes.values, t.f_bw_mbit.values, t.f_payload.values,
                                  t.f_rtt_ms.values, t.f_calls_per_token.values), XS)):
            g = GP(restarts=16).fit(X, y)
            loo = g.loo()
            r2 = 1 - ((y - loo) ** 2).sum() / ((y - y.mean()) ** 2).sum()
            print(f"{resp} {name:17} LOO R2 = {r2:.3f}")
            if name == "physics features":
                Si = sobol.analyze(prob, g.predict(Xs), calc_second_order=True, seed=8)
                for i, f in enumerate(FACTORS):
                    rows.append({"response": resp, "factor": f, "S1": Si["S1"][i], "S1_ci": Si["S1_conf"][i],
                                 "ST": Si["ST"][i], "ST_ci": Si["ST_conf"][i], "loo_r2": r2})
    so = pd.DataFrame(rows)
    so.to_csv(OUT / "e8_sobol_indicative.csv", index=False)
    print(so.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
