"""Benchmark server for E6-E8: one variant per process, restarted for every grid point.

  python -m experiments.common.server --variant dafb --tokenset keys/tokensets/ML-DSA-65_128.json \
      --bind 127.0.0.1:50200 --stats /path/stats.json

Variants (server side; the client side differs as well, see loadgen.py):
  nomit  DAFBServerInterceptor + plain verifier: bearer token verified on every call (JISA `e3_verify`)
  cache  DAFBServerInterceptor + VerifiedTokenCache: full token sent, verification skipped on a hit
  dafb   DAFBServerInterceptor + plain verifier; clients use DAFBClientInterceptor (register/reference)
All three share the same interceptor, as in JISA E4/E5, so the only difference is the verification path.

Prints "READY <port>" when serving. On SIGTERM/SIGINT writes --stats JSON and exits.
"""

import argparse
import json
import os
import signal
import sys
import threading
import time
from concurrent import futures
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from experiments.common.util import add_vendor_path

add_vendor_path()
import grpc  # noqa: E402

from experiments.common import tokens as tk  # noqa: E402
from experiments.common.gen import bench_pb2, bench_pb2_grpc  # noqa: E402
from interceptors.dafb_engine import DAFBServerInterceptor  # noqa: E402
from interceptors.token_cache import VerifiedTokenCache  # noqa: E402

HEADER_NAME = "authorization"   # as JISA


class Bench(bench_pb2_grpc.BenchServicer):
    def __init__(self):
        self._resp = {}

    def Echo(self, request, context):
        n = request.response_size
        body = self._resp.get(n)
        if body is None:
            body = self._resp.setdefault(n, b"r" * n)
        return bench_pb2.EchoResponse(payload=body)


def metadata_options(kib):
    if not kib:
        return []
    b = int(kib * 1024)
    return [("grpc.max_metadata_size", b), ("grpc.absolute_max_metadata_size", b)]


def rss_kb():
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=("nomit", "cache", "dafb"), required=True)
    ap.add_argument("--tokenset", required=True)
    ap.add_argument("--bind", default="127.0.0.1:50200")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--max-metadata-kib", type=float, default=0, help="0 = grpcio default")
    ap.add_argument("--max-message-mib", type=float, default=8)
    ap.add_argument("--stats", required=True)
    a = ap.parse_args()

    ts = tk.load(a.tokenset)
    verifier = tk.ExtVerifier(ts["pubkeys"])
    cache = VerifiedTokenCache(verifier) if a.variant == "cache" else None
    interceptor = DAFBServerInterceptor(metadata_auth_key=HEADER_NAME, token_verifier=cache or verifier)

    mm = int(a.max_message_mib * 1024 * 1024)
    options = metadata_options(a.max_metadata_kib) + [("grpc.max_receive_message_length", mm),
                                                      ("grpc.max_send_message_length", mm),
                                                      ("grpc.so_reuseport", 0)]
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=a.workers), interceptors=[interceptor],
                         options=options)
    bench_pb2_grpc.add_BenchServicer_to_server(Bench(), server)
    port = server.add_insecure_port(a.bind)
    if port == 0:
        sys.exit(f"cannot bind {a.bind}")
    server.start()

    done = threading.Event()

    def stop(signum, frame):
        done.set()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"READY {port}", flush=True)
    while not done.is_set():
        done.wait(0.5)
    t = os.times()
    stats = {"variant": a.variant, "pid": os.getpid(), "rss_kb": rss_kb(), "cpu_user_s": t.user,
             "cpu_sys_s": t.system, "interceptor": dict(interceptor.stats),
             "handles": len(interceptor.validation_cache),
             "cache": dict(cache.stats) if cache else None, "cache_entries": len(cache.entries) if cache else None,
             "options": options, "time": time.time()}
    Path(a.stats).write_text(json.dumps(stats, indent=1))
    server.stop(grace=0.5).wait()


if __name__ == "__main__":
    main()
