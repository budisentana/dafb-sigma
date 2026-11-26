"""Shared helpers: paths, CPU-frequency check, run metadata, results directories.

Safe to import as root: does not import grpc, oqs or the vendored DAFB code.
"""

import datetime as _dt
import glob
import json
import os
import platform
import pwd
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / "vendor"
PYTHON = ROOT / "venv" / "bin" / "python"
KEYS_DIR = ROOT / "keys"
DAFB_COMMIT = "b7a0e6b16bb5a165dac4d07d1bb74ef82b6e59a8"

# Core pinning (SMT pairs on the i3-12100: 0-1, 2-3, 4-5, 6-7)
SERVER_CPUS = "4,5"            # physical core 2
CLIENT_CPUS = [0, 1, 2, 3]     # physical cores 0-1, one load-generator process per CPU
ORCH_CPUS = "6,7"              # orchestrator, sampling, tc


def add_vendor_path():
    for p in (str(VENDOR), str(ROOT)):
        if p not in sys.path:
            sys.path.insert(0, p)


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def cpu_state():
    govs = sorted({read(p) for p in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_governor")})
    mins = sorted({read(p) for p in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_min_freq")})
    maxs = sorted({read(p) for p in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_max_freq")})
    curs = [int(read(p, "0")) for p in sorted(glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq"))]
    return {"governor": govs, "scaling_min_khz": mins, "scaling_max_khz": maxs,
            "no_turbo": read("/sys/devices/system/cpu/intel_pstate/no_turbo", "n/a"),
            "cur_khz": curs}


def thermal_state():
    """Package temperature, intel_pstate perf limits and cumulative hardware throttle counters."""
    temps = {}
    for z in glob.glob("/sys/class/thermal/thermal_zone*"):
        temps[read(f"{z}/type")] = int(read(f"{z}/temp", "0")) / 1000
    thr = {}
    for c in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/thermal_throttle"):
        cpu = c.split("/")[-2]
        thr[cpu] = {k: int(read(f"{c}/{k}", "0")) for k in
                    ("core_throttle_count", "package_throttle_count", "core_throttle_total_time_ms",
                     "package_throttle_total_time_ms")}
    return {"pkg_temp_c": temps.get("x86_pkg_temp"), "zones_c": temps,
            "max_perf_pct": read("/sys/devices/system/cpu/intel_pstate/max_perf_pct", "n/a"),
            "min_perf_pct": read("/sys/devices/system/cpu/intel_pstate/min_perf_pct", "n/a"),
            "throttle": thr}


def throttle_delta(a, b):
    """Throttle events between two thermal_state() snapshots (core events summed over CPUs, package max)."""
    core = sum(b["throttle"][c]["core_throttle_count"] - a["throttle"][c]["core_throttle_count"] for c in b["throttle"])
    pkg = max((b["throttle"][c]["package_throttle_count"] - a["throttle"][c]["package_throttle_count"]
               for c in b["throttle"]), default=0)
    return {"core_events": core, "package_events": pkg}


def cool_down(max_temp_c=75.0, timeout_s=300):
    """Wait until the package is below max_temp_c. Returns (seconds waited, final temp)."""
    import time
    t0 = time.time()
    while True:
        t = thermal_state()["pkg_temp_c"]
        if t is None or t < max_temp_c or time.time() - t0 > timeout_s:
            return round(time.time() - t0, 1), t
        time.sleep(2)


def target_khz():
    """Fixed CPU frequency for this repo's runs (kHz). Default 2.0 GHz: the machine overheats at JISA's
    3.3 GHz (DESIGN.md §7). Overridable via CPU_KHZ, which scripts/_run_common.sh exports."""
    return int(os.environ.get("CPU_KHZ", "2000000"))


def check_cpu_fixed(abort=True):
    """Fixed = governor 'performance' on every CPU, turbo off (JISA definition), no thermald perf cap
    (intel_pstate max_perf_pct = 100), and scaling_min = scaling_max = target_khz() on every CPU."""
    st = cpu_state()
    st["max_perf_pct"] = read("/sys/devices/system/cpu/intel_pstate/max_perf_pct", "n/a")
    st["target_khz"] = target_khz()
    ok = (st["governor"] == ["performance"] and st["no_turbo"] == "1" and st["max_perf_pct"] in ("100", "n/a")
          and st["scaling_min_khz"] == [str(st["target_khz"])] and st["scaling_max_khz"] == [str(st["target_khz"])])
    if not ok and abort:
        sys.exit(f"ABORT: CPU frequency not fixed: {st}. Run: sudo bash scripts/cpu_fix.sh")
    return ok, st


def git_commit(short=False):
    try:
        out = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True).stdout.strip()
    except OSError:
        return "unknown"
    c = out[:8] if short else out
    return c + ("-dirty" if dirty else "")


def versions():
    out = {"python": platform.python_version()}
    try:
        r = subprocess.run([str(PYTHON), "-c", "import grpc; print(grpc.__version__)"], capture_output=True, text=True)
        out["grpcio"] = r.stdout.strip()
    except OSError:
        pass
    return out


def cpu_model():
    for line in read("/proc/cpuinfo").splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()
    return platform.processor()


def base_meta(experiment, extra=None):
    meta = {
        "experiment": experiment,
        "git_commit": git_commit(),
        "dafb_commit": DAFB_COMMIT,
        "timestamp": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "kernel": platform.release(),
        "cpu_model": cpu_model(),
        "cpu_state": cpu_state(),
        "cpu_target_khz": target_khz(),
        "pinning": {"server": SERVER_CPUS, "clients": CLIENT_CPUS, "orchestrator": ORCH_CPUS},
        "versions": versions(),
    }
    if extra:
        meta.update(extra)
    return meta


def new_results_dir(experiment, tag=""):
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M")
    name = f"{stamp}_{git_commit(short=True)}" + (f"_{tag}" if tag else "")
    d = ROOT / "results" / experiment / name
    d.mkdir(parents=True, exist_ok=False)
    return d


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=2, default=str)


def target_user():
    """The unprivileged user workloads run as (SUDO_USER when run with sudo)."""
    name = os.environ.get("SUDO_USER") or pwd.getpwuid(os.getuid()).pw_name
    pw = pwd.getpwnam(name)
    return pw.pw_name, pw.pw_uid, pw.pw_gid, pw.pw_dir
