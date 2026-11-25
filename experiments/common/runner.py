"""Run loop shared by E6-E8: for each run, check CPU, shuffle points, run each point for every variant."""

import argparse
import random
import time
import traceback

from experiments.common import net
from experiments.common.orchestrate import append_row, user_python
from experiments.common.util import base_meta, check_cpu_fixed, new_results_dir, write_json


def common_args(desc):
    ap = argparse.ArgumentParser(description=desc)
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--no-cpu-check", action="store_true", help="development only; results are marked")
    ap.add_argument("--only", default="", help="comma-separated point-name prefixes to run")
    return ap


def tokenset(kind, n):
    """Generate/reuse a token set as the normal user; returns its path."""
    import json
    return json.loads(user_python(["experiments.common.tokens", kind, str(n)], timeout=3600))["path"]


def minter(kind):
    import json
    d = json.loads(user_python(["experiments.common.tokens", "--minter", kind], timeout=600))
    return d["minter"], d["verifyset"]


def run_experiment(exp, args, points, run_point_fn, extra_meta=None, setup_fn=None):
    """points: list of dicts with key 'name'; run_point_fn(point, run_dir) -> list of rows."""
    if args.only:
        pre = tuple(args.only.split(","))
        points = [p for p in points if p["name"].startswith(pre)]
    root = new_results_dir(exp, "pilot" if args.pilot else "")
    print(f"[{exp}] results: {root}  points: {len(points)}  runs: {args.runs}", flush=True)
    for k in range(1, args.runs + 1):
        ok, st = check_cpu_fixed(abort=not args.no_cpu_check)
        run_dir = root / f"run_{k}"
        order = points[:]
        random.Random(1000 + k).shuffle(order)
        meta = base_meta(exp, {"run": k, "pilot": args.pilot, "cpu_fixed": ok, "is_root": net.is_root(),
                               "point_order": [p["name"] for p in order], "points": points})
        if extra_meta:
            meta.update(extra_meta)
        write_json(run_dir / "meta.json", meta)
        if setup_fn:
            setup_fn(run_dir)
        t_run = time.time()
        for i, p in enumerate(order):
            if not args.no_cpu_check:
                check_cpu_fixed(abort=True)
            t = time.time()
            try:
                rows = run_point_fn(p, run_dir)
            except Exception as e:  # keep going, record the failure
                rows = [{"point": p["name"], "failed": repr(e), "trace": traceback.format_exc()[-3000:]}]
            for r in rows:
                r.update({"run": k, **{f"f_{a}": b for a, b in p.items() if a != "name"}})
                append_row(run_dir / "points.jsonl", r)
            brief = " ".join(f"{r.get('variant', '?')}:{r.get('p50_us', float('nan')):.0f}us/{r.get('errors', '?')}err"
                             for r in rows if "failed" not in r) or rows[0].get("failed")
            print(f"[{exp} run {k}] {i + 1}/{len(order)} {p['name']} ({time.time() - t:.0f}s) {brief}", flush=True)
        meta["wall_seconds"] = round(time.time() - t_run, 1)
        meta["cpu_state_end"] = check_cpu_fixed(abort=False)[1]
        write_json(run_dir / "meta.json", meta)
    return root
