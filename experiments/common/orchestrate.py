"""Runs one grid point: start server (pinned, optionally in netns dsrv), run loadgen (pinned, optionally in
dcli), sample server CPU/RSS and the connection count during the window, stop the server, summarise.

Works as the normal user (loopback only) or as root (network namespaces); as root every workload process
is started with setpriv as the invoking user (SUDO_USER), so no benchmark code runs as root.
"""

import json
import os
import signal
import subprocess
import time
from pathlib import Path

import numpy as np
import psutil

from experiments.common import net
from experiments.common.util import CLIENT_CPUS, PYTHON, ROOT, SERVER_CPUS, VENDOR, target_user

PORT = 50200


def prefix(ns, cpus):
    cmd = []
    if net.is_root():
        user, uid, gid, home = target_user()
        if ns:
            cmd += ["ip", "netns", "exec", ns]
        cmd += ["setpriv", f"--reuid={uid}", f"--regid={gid}", "--init-groups",
                "env", f"HOME={home}", f"USER={user}", f"OQS_INSTALL_PATH={home}/_oqs"]
    elif ns:
        raise RuntimeError("network namespaces need root: run through scripts/run_*.sh")
    cmd += ["env", f"PYTHONPATH={ROOT}:{VENDOR}", "PYTHONWARNINGS=ignore", "taskset", "-c", cpus]
    return cmd


def user_python(args, ns=None, cpus="6,7", timeout=None):
    """Run a short python -m command as the user (e.g. token generation); returns its last stdout line."""
    r = subprocess.run(prefix(ns, cpus) + [str(PYTHON), "-m"] + args, capture_output=True, text=True,
                       timeout=timeout, cwd=ROOT)
    if r.returncode != 0:
        raise RuntimeError(f"{args} failed: {r.stderr[-2000:]}")
    return r.stdout.strip().splitlines()[-1]


def _chown(path):
    if net.is_root():
        _, uid, gid, _ = target_user()
        for p in [path] + list(Path(path).rglob("*")) if Path(path).is_dir() else [path]:
            try:
                os.chown(p, uid, gid)
            except OSError:
                pass


def _python_child(pid):
    """The python process behind a prefix chain (ip netns exec/setpriv/env/taskset all exec in place)."""
    p = psutil.Process(pid)
    for _ in range(50):
        try:
            if "experiments.common.server" in " ".join(p.cmdline()):
                return p
            kids = p.children(recursive=True)
            for k in kids:
                if "experiments.common.server" in " ".join(k.cmdline()):
                    return k
        except psutil.NoSuchProcess:
            pass
        time.sleep(0.05)
    return p


def _cpu_s(p):
    t = p.cpu_times()
    return t.user + t.system


def lat_stats(lat_ns, codes):
    ok = lat_ns[codes == 0] / 1000.0
    if len(ok) == 0:
        return {"n_ok": 0}
    q = np.percentile(ok, [50, 95, 99, 99.9])
    return {"n_ok": int(len(ok)), "mean_us": float(ok.mean()), "p50_us": float(q[0]), "p95_us": float(q[1]),
            "p99_us": float(q[2]), "p999_us": float(q[3]), "min_us": float(ok.min()), "max_us": float(ok.max())}


def run_point(outdir, name, variant, mode, lg_args, tokenset, ns_srv=None, ns_cli=None, host="127.0.0.1",
              server_args=(), timed=None, conn_sample=True):
    """timed = (warmup_s, measure_s) for time-boxed modes, else None. Returns a summary dict."""
    outdir = Path(outdir)
    (outdir / "raw").mkdir(parents=True, exist_ok=True)
    srv_variant = "dafb" if variant == "dafb_reconnect" else variant
    stats_file = outdir / "raw" / f"{name}_{variant}_server.json"
    bind = f"{net.SRV_IP if ns_srv else host}:{PORT}"
    target = bind
    srv_cmd = prefix(ns_srv, SERVER_CPUS) + [str(PYTHON), "-m", "experiments.common.server", "--variant", srv_variant,
                                             "--tokenset", str(tokenset), "--bind", bind, "--stats", str(stats_file),
                                             *map(str, server_args)]
    if net.is_root():
        _chown(outdir)
    srv = subprocess.Popen(srv_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT,
                           start_new_session=True)
    line = ""
    for _ in range(20):                      # liboqs prints a banner on stdout first
        line = srv.stdout.readline()
        if not line or line.startswith("READY"):
            break
    if not line.startswith("READY"):
        srv.kill()
        raise RuntimeError(f"server failed: {line} {srv.stderr.read()[-2000:]}")
    sp = _python_child(srv.pid)
    cpu_start = _cpu_s(sp)

    out_prefix = outdir / "raw" / f"{name}_{variant}"
    t0 = time.time() + 2.5
    lg_cmd = prefix(ns_cli, ",".join(map(str, CLIENT_CPUS))) + [
        str(PYTHON), "-m", "experiments.common.loadgen", mode, "--variant", variant, "--target", target,
        "--tokenset", str(tokenset), "--out", str(out_prefix), "--t0", f"{t0:.6f}",
        "--cpus", ",".join(map(str, CLIENT_CPUS)), *map(str, lg_args)]
    netem0 = net.netem_counters() if ns_cli and net.is_root() else None
    lg = subprocess.Popen(lg_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT)
    sample = {}
    if timed:
        warm, meas = timed
        time.sleep(max(0, t0 + warm - time.time()))
        sample["srv_cpu_ws"] = _cpu_s(sp)
        if conn_sample:
            time.sleep(min(1.0, meas / 2))
            sample["connections"] = net.established(ns_cli, PORT)
        time.sleep(max(0, t0 + warm + meas - time.time()))
        sample["srv_cpu_we"] = _cpu_s(sp)
        sample["srv_rss_kb"] = sp.memory_info().rss // 1024
        sample["srv_threads"] = sp.num_threads()
    lg_out, lg_err = lg.communicate(timeout=3600)
    netem1 = net.netem_counters() if netem0 is not None else None
    os.killpg(srv.pid, signal.SIGTERM)
    try:
        srv.wait(timeout=20)
    except subprocess.TimeoutExpired:
        os.killpg(srv.pid, signal.SIGKILL)
    if lg.returncode != 0:
        (outdir / "raw" / f"{name}_{variant}_loadgen.err").write_text(lg_err[-20000:])

    summ = json.loads(Path(str(out_prefix) + ".json").read_text())
    arr = np.load(str(out_prefix) + ".npz")
    srv_stats = json.loads(stats_file.read_text()) if stats_file.exists() else {}
    row = {"point": name, "variant": variant, "mode": mode, "loadgen_rc": lg.returncode,
           "calls": summ["calls"], "errors": summ["errors"]}
    row.update(lat_stats(arr["lat"], arr["code"]))
    if summ["errors"]:
        codes, counts = np.unique(arr["code"][arr["code"] != 0], return_counts=True)
        row["error_codes"] = {int(c): int(n) for c, n in zip(codes, counts)}
    if timed:
        meas = timed[1]
        n_ok = row.get("n_ok", 0)
        row["rps"] = n_ok / meas
        srv_cpu = sample["srv_cpu_we"] - sample["srv_cpu_ws"]
        cli_cpu = sum(w.get("cpu_window_s", 0) for w in summ["workers"])
        row.update({"srv_cpu_s": srv_cpu, "cli_cpu_s": cli_cpu,
                    "srv_cpu_us_per_call": srv_cpu / n_ok * 1e6 if n_ok else None,
                    "cli_cpu_us_per_call": cli_cpu / n_ok * 1e6 if n_ok else None,
                    "cli_cpu_max_proc_util": max((w.get("cpu_window_s", 0) / meas for w in summ["workers"]), default=0),
                    "srv_rss_kb": sample["srv_rss_kb"], "connections": sample.get("connections"),
                    "retrans": sum(w.get("tcp_window", {}).get("RetransSegs", 0) for w in summ["workers"]) if ns_cli else None})
    else:
        w = summ["workers"][0] if summ["workers"] else {}
        row["first_call_us"] = w.get("first_call_ns", 0) / 1000 if "first_call_ns" in w else None
        tcp = w.get("tcp_measure") or w.get("tcp_total") or {}
        row["retrans"] = tcp.get("RetransSegs") if ns_cli else None
    if netem1 is not None:
        row["netem_dropped"] = sum(netem1[n].get("dropped", 0) - netem0[n].get("dropped", 0) for n in netem1)
    row["server_stats"] = {k: srv_stats.get(k) for k in ("interceptor", "handles", "cache", "rss_kb")}
    agg = {}
    for w in summ["workers"]:
        for k, v in (w.get("dafb_client_stats") or {}).items():
            agg[k] = agg.get(k, 0) + v
    row["dafb_client_stats"] = agg or None
    row["out_of_tokens"] = sum(w.get("clients_out_of_tokens", 0) for w in summ["workers"])
    if mode == "open":
        # achieved throughput = calls that *complete* inside the window (scheduled time + latency)
        done = arr["start"] + arr["lat"]
        ok = (arr["code"] == 0) & (done >= 0) & (done < int(timed[1] * 1e9))
        row["rps_scheduled_in_window"] = row["rps"]
        row["rps"] = float(ok.sum()) / timed[1]
        row["offered_rps"] = sum(w.get("offered_rate", 0) for w in summ["workers"])
        row["dispatch_late"] = sum(w.get("dispatch_late_gt_1ms", 0) for w in summ["workers"])
    if mode == "cold":
        f = arr["flag"]
        row.update({f"first_{k}": v for k, v in lat_stats(arr["lat"][f == 1], arr["code"][f == 1]).items()})
        row.update({f"second_{k}": v for k, v in lat_stats(arr["lat"][f == 2], arr["code"][f == 2]).items()})
    if mode == "mixed":
        f = arr["flag"]
        row["frac_new_conn"] = float((f & 1).mean()) if len(f) else None
        row["frac_new_token"] = float(((f & 2) > 0).mean()) if len(f) else None
    if net.is_root():
        _chown(outdir)
    return row


def append_row(path, row):
    with open(path, "a") as f:
        f.write(json.dumps(row, default=str) + "\n")
    _chown(path)
