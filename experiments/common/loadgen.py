"""Load generator for E6-E8. Sync gRPC, threads inside pinned worker processes (JISA E5 model),
the vendored DAFBClientInterceptor unchanged.

Modes
  closed  C logical clients in a closed loop, time-boxed (warm-up + measurement window from --t0).
          --channel shared: ONE process, ONE channel (one HTTP/2 connection), all clients multiplexed.
          --channel per-client: clients spread over P processes, one channel (TCP connection) each.
  open    fixed offered rate split over P processes, one shared channel per process; latency is measured
          from the *scheduled* send time (no coordinated omission); pool of W threads per process.
  seq     one client, one connection: --warmup-calls then --calls sequential calls (E7 warm).
  cold    --n fresh connections, first (and second) call on each (E7 cold). Variant `dafb_reconnect`:
          DAFB client that already holds a handle, so the first call on the new connection is a reference.
  mixed   E8 workload: C clients, each reconnects every --calls-per-conn calls and switches to a new token
          every --calls-per-token calls; time-boxed.

Client-side variants: nomit and cache send the bearer token in `authorization` on every call; dafb (and
dafb_reconnect) send it through DAFBClientInterceptor(policy=adaptive), one interceptor per logical client.
Every channel uses a local subchannel pool, so two channels never share a TCP connection.

Writes <out>.npz (per-call arrays) and <out>.json (summary). The parent process does not import grpc.
"""

import argparse
import json
import multiprocessing as mp
import os
import sys
import threading
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HEADER_NAME = "authorization"
CALL_TIMEOUT = 30.0


# ---------------------------------------------------------------- helpers (worker side)

def _tcp_counters():
    """TCP counters of this process's network namespace."""
    try:
        lines = [l.split() for l in open("/proc/net/snmp") if l.startswith("Tcp:")]
        return {k: int(v) for k, v in zip(lines[0][1:], lines[1][1:]) if k in ("RetransSegs", "OutSegs", "ActiveOpens")}
    except (OSError, IndexError):
        return {}


class Recorder:
    """Per-thread append-only lists, merged at the end (no lock on the hot path)."""

    def __init__(self):
        self.parts = []

    def new(self):
        part = {"start": [], "lat": [], "code": [], "client": [], "flag": []}
        self.parts.append(part)
        return part

    def arrays(self):
        import numpy as np
        out = {}
        for k, dt in (("start", np.int64), ("lat", np.int64), ("code", np.int16), ("client", np.int32), ("flag", np.int8)):
            out[k] = np.array([x for p in self.parts for x in p[k]], dtype=dt)
        return out


def _setup(cfg):
    from experiments.common.util import add_vendor_path
    add_vendor_path()
    import grpc
    from experiments.common.gen import bench_pb2, bench_pb2_grpc
    from interceptors.dafb_engine import DAFBClientInterceptor
    from experiments.common.server import metadata_options
    mm = int(cfg["max_message_mib"] * 1024 * 1024)
    opts = metadata_options(cfg["max_metadata_kib"]) + [
        ("grpc.use_local_subchannel_pool", 1), ("grpc.max_receive_message_length", mm),
        ("grpc.max_send_message_length", mm)]
    req = bench_pb2.EchoRequest(payload=b"p" * cfg["payload"], response_size=cfg["resp"])
    return grpc, bench_pb2_grpc, DAFBClientInterceptor, opts, req


class Env:
    def __init__(self, cfg):
        (self.grpc, self.pb_grpc, self.DAFB, self.opts, self.req) = _setup(cfg)
        self.cfg = cfg
        self.target = cfg["target"]
        self.dafb = cfg["variant"] in ("dafb", "dafb_reconnect")

    def interceptor(self):
        return self.DAFB(metadata_auth_key=HEADER_NAME, policy="adaptive") if self.dafb else None

    def channel(self):
        return self.grpc.insecure_channel(self.target, options=self.opts)

    def stub(self, channel, interceptor):
        ch = self.grpc.intercept_channel(channel, interceptor) if interceptor is not None else channel
        return self.pb_grpc.BenchStub(ch)

    def call(self, stub, token):
        """(latency ns, status code int) for one unary call."""
        s = time.perf_counter_ns()
        try:
            stub.Echo(self.req, metadata=((HEADER_NAME, token),), timeout=CALL_TIMEOUT)
            code = 0
        except self.grpc.RpcError as e:
            code = e.code().value[0]
        return s, time.perf_counter_ns() - s, code


def _mono_from_wall(t_wall):
    """Convert a wall-clock time (shared across processes) to this process's perf_counter_ns."""
    return time.perf_counter_ns() + int((t_wall - time.time()) * 1e9)


def _sleep_until_ns(t_ns):
    while True:
        d = t_ns - time.perf_counter_ns()
        if d <= 0:
            return
        time.sleep(min(d / 1e9, 0.05) if d > 2_000_000 else d / 2e9)


def _window_cpu(ws_ns, we_ns, box):
    _sleep_until_ns(ws_ns)
    box["t_ws"], box["tcp_ws"] = os.times(), _tcp_counters()
    _sleep_until_ns(we_ns)
    box["t_we"], box["tcp_we"] = os.times(), _tcp_counters()


def _summary_common(env, interceptors, box, extra):
    s = dict(extra)
    if "t_ws" in box and "t_we" in box:
        a, b = box["t_ws"], box["t_we"]
        s["cpu_window_s"] = (b.user - a.user) + (b.system - a.system)
        s["tcp_window"] = {k: box["tcp_we"].get(k, 0) - box["tcp_ws"].get(k, 0) for k in box["tcp_ws"]}
    interceptors = [ic for ic in interceptors if ic is not None]
    if interceptors:
        agg = {}
        for ic in interceptors:
            for k, v in ic.stats.items():
                agg[k] = agg.get(k, 0) + v
        s["dafb_client_stats"] = agg
    return s


# ---------------------------------------------------------------- workers

def worker_closed(k, cfg, tokens, client_ids, out):
    os.sched_setaffinity(0, {cfg["cpus"][k % len(cfg["cpus"])]})
    env = Env(cfg)
    rec = Recorder()
    t0 = _mono_from_wall(cfg["t0"])
    ws, we = t0 + int(cfg["warmup"] * 1e9), t0 + int((cfg["warmup"] + cfg["measure"]) * 1e9)
    shared = env.channel() if cfg["channel"] == "shared" else None
    ics, stubs = [], []
    for _ in client_ids:
        ic = env.interceptor()
        ics.append(ic)
        stubs.append(env.stub(shared if shared is not None else env.channel(), ic))
    box = {}
    timer = threading.Thread(target=_window_cpu, args=(ws, we, box), daemon=True)

    def loop(i):
        part, stub, tok, cid = rec.new(), stubs[i], tokens[i], client_ids[i]
        _sleep_until_ns(t0)
        while True:
            s, lat, code = env.call(stub, tok)
            if s >= we:
                break
            if s >= ws:
                part["start"].append(s - ws); part["lat"].append(lat); part["code"].append(code)
                part["client"].append(cid); part["flag"].append(0)
    ths = [threading.Thread(target=loop, args=(i,)) for i in range(len(client_ids))]
    timer.start()
    [t.start() for t in ths]
    [t.join() for t in ths]
    timer.join()
    _finish(out, rec, _summary_common(env, ics, box, {"proc": k, "clients": len(client_ids)}))


def worker_open(k, cfg, tokens, rate, out):
    from concurrent.futures import ThreadPoolExecutor
    os.sched_setaffinity(0, {cfg["cpus"][k % len(cfg["cpus"])]})
    env = Env(cfg)
    rec = Recorder()
    t0 = _mono_from_wall(cfg["t0"])
    ws, we = t0 + int(cfg["warmup"] * 1e9), t0 + int((cfg["warmup"] + cfg["measure"]) * 1e9)
    ch = env.channel()
    ics = [env.interceptor() for _ in tokens]
    stubs = [env.stub(ch, ic) for ic in ics]
    interval = int(1e9 / rate)
    phase = int(interval * (k + 0.5) / max(1, cfg["procs"]))
    pool = ThreadPoolExecutor(max_workers=cfg["pool"])
    lock = threading.Lock()
    part = rec.new()
    late = [0]

    def job(t_sched, i):
        _, lat_raw, code = env.call(stubs[i], tokens[i])
        done = time.perf_counter_ns()
        if ws <= t_sched < we:
            with lock:
                part["start"].append(t_sched - ws); part["lat"].append(done - t_sched); part["code"].append(code)
                part["client"].append(i); part["flag"].append(0)
    box = {}
    timer = threading.Thread(target=_window_cpu, args=(ws, we, box), daemon=True)
    timer.start()
    n = 0
    while True:
        t_sched = t0 + phase + n * interval
        if t_sched >= we:
            break
        if time.perf_counter_ns() - t_sched > 1_000_000:
            late[0] += 1
        _sleep_until_ns(t_sched)
        pool.submit(job, t_sched, n % len(tokens))
        n += 1
    pool.shutdown(wait=True)
    timer.join()
    _finish(out, rec, _summary_common(env, ics, box, {"proc": k, "offered_rate": rate, "scheduled": n,
                                                      "dispatch_late_gt_1ms": late[0]}))


def worker_seq(k, cfg, tokens, out):
    os.sched_setaffinity(0, {cfg["cpus"][0]})
    env = Env(cfg)
    rec = Recorder()
    part = rec.new()
    ic = env.interceptor()
    stub = env.stub(env.channel(), ic)
    tcp0 = _tcp_counters()
    _, first, code0 = env.call(stub, tokens[0])          # connect + first call (register for DAFB)
    for _ in range(cfg["warmup_calls"]):
        env.call(stub, tokens[0])
    tcp1 = _tcp_counters()
    for _ in range(cfg["calls"]):
        s, lat, code = env.call(stub, tokens[0])
        part["start"].append(s); part["lat"].append(lat); part["code"].append(code)
        part["client"].append(0); part["flag"].append(0)
    tcp2 = _tcp_counters()
    _finish(out, rec, _summary_common(env, [ic] if ic else [], {}, {
        "first_call_ns": first, "first_call_code": code0,
        "tcp_measure": {x: tcp2.get(x, 0) - tcp1.get(x, 0) for x in tcp1},
        "tcp_total": {x: tcp2.get(x, 0) - tcp0.get(x, 0) for x in tcp0}}))


def worker_cold(k, cfg, tokens, out):
    os.sched_setaffinity(0, {cfg["cpus"][0]})
    env = Env(cfg)
    rec = Recorder()
    part = rec.new()
    shared_ic = None
    if cfg["variant"] == "dafb_reconnect":
        shared_ic = env.interceptor()
        prime = env.channel()
        env.call(env.stub(prime, shared_ic), tokens[0])   # obtain a handle on another connection
        prime.close()
    tcp0 = _tcp_counters()
    for i in range(cfg["n"]):
        ch = env.channel()
        ic = shared_ic if shared_ic is not None else env.interceptor()
        stub = env.stub(ch, ic)
        s, lat1, code1 = env.call(stub, tokens[0])
        _, lat2, code2 = env.call(stub, tokens[0])
        ch.close()
        for flag, lat, code in ((1, lat1, code1), (2, lat2, code2)):
            part["start"].append(s); part["lat"].append(lat); part["code"].append(code)
            part["client"].append(i); part["flag"].append(flag)
        time.sleep(cfg["cold_gap"])
    tcp1 = _tcp_counters()
    _finish(out, rec, {"tcp_total": {x: tcp1.get(x, 0) - tcp0.get(x, 0) for x in tcp0},
                       "dafb_client_stats": dict(shared_ic.stats) if shared_ic else None})


def worker_mixed(k, cfg, tokens_per_client, client_ids, out):
    os.sched_setaffinity(0, {cfg["cpus"][k % len(cfg["cpus"])]})
    env = Env(cfg)
    rec = Recorder()
    t0 = _mono_from_wall(cfg["t0"])
    ws, we = t0 + int(cfg["warmup"] * 1e9), t0 + int((cfg["warmup"] + cfg["measure"]) * 1e9)
    cpc, cpt = cfg["calls_per_conn"], cfg["calls_per_token"]
    ics = [env.interceptor() for _ in client_ids]
    exhausted = [0]

    minter = None
    if cfg.get("minter"):
        from experiments.common.tokens import Minter
        minter = Minter(cfg["minter"])

    def loop(i):
        part, ic, toks, cid = rec.new(), ics[i], tokens_per_client[i], client_ids[i]
        cur = {}

        def token(j):                       # j-th token of this client (minted outside the timed call)
            if minter is None:
                return toks[j]
            if j not in cur:
                cur.clear()
                cur[j] = minter.mint(cid * 10**7 + j)
            return cur[j]
        _sleep_until_ns(t0)
        n, ch, stub = 0, None, None
        while True:
            if minter is None and n // cpt >= len(toks):
                exhausted[0] += 1
                break
            if n % cpc == 0:
                if ch is not None:
                    ch.close()
                ch = env.channel()
                stub = env.stub(ch, ic)
            flag = (1 if n % cpc == 0 else 0) | (2 if n % cpt == 0 else 0)
            tok = token(n // cpt)
            s, lat, code = env.call(stub, tok)
            n += 1
            if s >= we:
                break
            if s >= ws:
                part["start"].append(s - ws); part["lat"].append(lat); part["code"].append(code)
                part["client"].append(cid); part["flag"].append(flag)
        if ch is not None:
            ch.close()
    box = {}
    timer = threading.Thread(target=_window_cpu, args=(ws, we, box), daemon=True)
    ths = [threading.Thread(target=loop, args=(i,)) for i in range(len(client_ids))]
    timer.start()
    [t.start() for t in ths]
    [t.join() for t in ths]
    timer.join()
    _finish(out, rec, _summary_common(env, ics, box, {"proc": k, "clients": len(client_ids),
                                                      "clients_out_of_tokens": exhausted[0]}))


def _finish(out, rec, summary):
    import numpy as np
    arr = rec.arrays()
    np.savez(out + ".npz", **arr)
    Path(out + ".json").write_text(json.dumps(summary, default=str))


# ---------------------------------------------------------------- parent

def _split(items, parts):
    return [items[i::parts] for i in range(parts)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("closed", "open", "seq", "cold", "mixed"))
    ap.add_argument("--variant", choices=("nomit", "cache", "dafb", "dafb_reconnect"), required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--tokenset", required=True)
    ap.add_argument("--out", required=True, help="output prefix (no extension)")
    ap.add_argument("--cpus", default="0,1,2,3")
    ap.add_argument("--procs", type=int, default=4)
    ap.add_argument("--clients", type=int, default=1)
    ap.add_argument("--channel", choices=("shared", "per-client"), default="per-client")
    ap.add_argument("--rate", type=float, default=1000)
    ap.add_argument("--pool", type=int, default=64)
    ap.add_argument("--t0", type=float, default=0, help="wall-clock start; default now+2 s")
    ap.add_argument("--warmup", type=float, default=5)
    ap.add_argument("--measure", type=float, default=30)
    ap.add_argument("--warmup-calls", type=int, default=20)
    ap.add_argument("--calls", type=int, default=200)
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--cold-gap", type=float, default=0.05)
    ap.add_argument("--calls-per-conn", type=int, default=1000000)
    ap.add_argument("--calls-per-token", type=int, default=1000000)
    ap.add_argument("--minter", default="", help="mixed mode: mint fresh tokens (tokens.Minter file)")
    ap.add_argument("--payload", type=int, default=128)
    ap.add_argument("--resp", type=int, default=64)
    ap.add_argument("--max-metadata-kib", type=float, default=0)
    ap.add_argument("--max-message-mib", type=float, default=8)
    a = ap.parse_args()

    from experiments.common import tokens as tk
    toks = tk.load(a.tokenset)["tokens"]
    cfg = {k: v for k, v in vars(a).items()}
    cfg["cpus"] = [int(c) for c in a.cpus.split(",")]
    cfg["t0"] = a.t0 or time.time() + 2.0
    ctx = mp.get_context("spawn")
    jobs = []
    if a.mode == "closed":
        if a.clients > len(toks):
            sys.exit(f"token set has {len(toks)} tokens, need {a.clients}")
        procs = 1 if a.channel == "shared" else min(a.procs, a.clients)
        cfg["procs"] = procs
        ids = _split(list(range(a.clients)), procs)
        jobs = [(worker_closed, (k, cfg, [toks[i] for i in ids[k]], ids[k])) for k in range(procs)]
    elif a.mode == "open":
        cfg["procs"] = a.procs
        pool_toks = _split(toks[:max(a.procs, min(len(toks), 64))], a.procs)
        jobs = [(worker_open, (k, cfg, pool_toks[k], a.rate / a.procs)) for k in range(a.procs)]
    elif a.mode == "seq":
        jobs = [(worker_seq, (0, cfg, toks[:1]))]
    elif a.mode == "cold":
        jobs = [(worker_cold, (0, cfg, toks[:1]))]
    elif a.mode == "mixed":
        procs = min(a.procs, a.clients)
        cfg["procs"] = procs
        per_client = _split(toks, a.clients)           # disjoint token slices, never reused within a point
        ids = _split(list(range(a.clients)), procs)
        jobs = [(worker_mixed, (k, cfg, [per_client[i] for i in ids[k]], ids[k])) for k in range(procs)]

    outs = [f"{a.out}_p{k}" for k in range(len(jobs))]
    ps = [ctx.Process(target=fn, args=args + (outs[k],)) for k, (fn, args) in enumerate(jobs)]
    [p.start() for p in ps]
    [p.join() for p in ps]
    bad = [p.exitcode for p in ps if p.exitcode != 0]

    import numpy as np
    merged, summaries = {}, []
    for k, o in enumerate(outs):
        if not os.path.exists(o + ".npz"):
            continue
        d = np.load(o + ".npz")
        for key in d.files:
            merged.setdefault(key, []).append(d[key])
        merged.setdefault("proc", []).append(np.full(len(d["lat"]), k, dtype=np.int8))
        summaries.append(json.loads(Path(o + ".json").read_text()))
        os.remove(o + ".npz"); os.remove(o + ".json")
    arrays = {k: np.concatenate(v) for k, v in merged.items()}
    np.savez_compressed(a.out + ".npz", **arrays)
    summary = {"mode": a.mode, "config": {k: v for k, v in cfg.items()}, "workers": summaries,
               "worker_exitcodes_nonzero": bad, "calls": int(len(arrays.get("lat", []))),
               "errors": int((arrays["code"] != 0).sum()) if "code" in arrays else 0}
    Path(a.out + ".json").write_text(json.dumps(summary, indent=1, default=str))
    print(json.dumps({"calls": summary["calls"], "errors": summary["errors"], "bad_workers": bad}))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
