# dafb-sigma

Code, raw measurements and analysis for the paper

> **When Does By-Reference Delivery of Post-Quantum Bearer Tokens Pay Off? A Load, Network and Sensitivity Study in gRPC**
> I Wayan Budi Sentana, Ni Ketut Pradani Gayatri Sarja, Ni Putu Eka Apriyanthi, Nguyen Minh Tuan, Yusuke Takahashi.
> Submitted to *Sigma Journal of Engineering and Natural Sciences*.

The paper compares three ways of sending a post-quantum (ML-DSA, SLH-DSA) JWT bearer token with every gRPC call:

| Variant | What travels on each call |
|---|---|
| **NoMit** (no mitigation) | the full token; the server verifies the signature every time |
| **Cache** (verified-token cache) | the full token; the server skips verification of tokens it has seen |
| **DAFB** (by-reference delivery) | the full token once, then a 41-character handle (98 B of headers instead of 4,766 B for ML-DSA-65) |

Three experiments:

| | Question | Folder |
|---|---|---|
| **E6** | Concurrency: 1–128 clients, shared vs per-client connections, closed and open loop (loopback) | `experiments/e6_concurrency/` |
| **E7** | Network: 36 conditions: bandwidth {10, 100, 1000} Mbit/s × RTT {0, 10, 50, 150} ms × loss {0, 0.5, 2} %, veth + netem, MTU 1,500 B | `experiments/e7_network/` |
| **E8** | Sensitivity: gRPC metadata-limit feasibility, Morris screening (7 factors), 60-point Latin hypercube, real PQ tokens | `experiments/e8_sensitivity/` |

DAFB is used unchanged from
[dafb-grpc-interceptor](https://github.com/budisentana/dafb-grpc-interceptor) at commit
`b7a0e6b16bb5a165dac4d07d1bb74ef82b6e59a8`, copied byte-for-byte into `vendor/`.

## Repository layout

```
experiments/common/   shared harness: gRPC server, load generator, token generation, netns/netem control, metadata capture
experiments/e6_*/ e7_*/ e8_*/   experiment grids and drivers
scripts/              shell wrappers for the steps that need root (CPU frequency, network namespaces, full runs)
vendor/               DAFB interceptors and the original CPU/netem helpers (unchanged copies)
results/<exp>/<YYYYMMDD-HHMM>_<code commit>/run_<k>/   raw outputs: per-point JSON + NumPy latency arrays, meta.json
analysis/             aggregation scripts, analysis/out/ (CSV/text tables used in the paper), SUMMARY.md
DESIGN.md             full experiment design, parameter grids and decisions taken during the study
```

Every run directory holds a `meta.json` with the git commit, DAFB commit, timestamp, kernel, CPU model and fixed
frequency, core pinning, Python/grpcio versions, netem parameters, variant and grid point.

## Results used in the paper

| Experiment | Result folder | Analysis |
|---|---|---|
| E6 | `results/e6_concurrency/20261126-1650_c7af6aff/` | `analysis/e6_e7_tables.py` |
| E7 | `results/e7_network/20261126-2306_c7af6aff/` | `analysis/e6_e7_tables.py` |
| E8 feasibility | `results/e8_sensitivity/20261128-0113_a283beb8/` | `analysis/e8_screening.py` |
| E8 Morris | `results/e8_sensitivity/20261128-0123_a283beb8/` | `analysis/e8_screening.py` |
| E8 Latin hypercube | `results/e8_sensitivity/20261128-0653_48c0c06c/` | `analysis/e8_final.py` |
| E8 real tokens | `results/e8_sensitivity/20261128-1312_48c0c06c/` | `analysis/e8_final.py` |

Folders ending in `_pilot` are the short pilot runs made before the main runs; they are not used in the paper.
Each configuration was run five times (Morris once; its trajectories provide the repetition).

## Reproducing the analysis (no root needed)

```bash
python3.14 -m venv venv
venv/bin/pip install -r requirements.lock
export PYTHONPATH=.:vendor

venv/bin/python analysis/e6_e7_tables.py results/e6_concurrency/20261126-1650_c7af6aff results/e7_network/20261126-2306_c7af6aff
venv/bin/python analysis/e8_screening.py results/e8_sensitivity/20261128-0113_a283beb8 results/e8_sensitivity/20261128-0123_a283beb8
venv/bin/python analysis/e8_final.py     results/e8_sensitivity/20261128-0653_48c0c06c results/e8_sensitivity/20261128-1312_48c0c06c
```

The scripts write the tables to `analysis/out/`; `analysis/SUMMARY.md` lists the key numbers.
`liboqs-python` needs the liboqs C library (0.16.0) installed on the system.

## Re-running the experiments (Linux, root needed)

Tested on Ubuntu with Python 3.14.4, grpcio 1.84.1 and liboqs 0.16.0. The run scripts fix the CPU frequency
(2.0 GHz by default, `CPU_KHZ` in kHz to change it), set up the network namespaces and netem, run the benchmark
processes as your normal user, and restore the CPU governor at the end.

```bash
sudo bash scripts/cpu_fix.sh                 # optional check: fix the CPU at 2.0 GHz
sudo bash scripts/netns_setup.sh             # E7/E8 only: two namespaces joined by a veth pair

sudo systemd-inhibit --what=sleep:idle --why="dafb e6" bash scripts/run_e6.sh     # ~6 h
sudo systemd-inhibit --what=sleep:idle --why="dafb e7" bash scripts/run_e7.sh     # ~8.5 h
sudo systemd-inhibit --what=sleep:idle --why="dafb e8" bash scripts/run_e8.sh feasibility
sudo systemd-inhibit --what=sleep:idle --why="dafb e8" bash scripts/run_e8.sh morris
sudo systemd-inhibit --what=sleep:idle --why="dafb e8" bash scripts/run_e8.sh lhs token_bytes,bw_mbit,payload,rtt_ms,calls_per_token
sudo systemd-inhibit --what=sleep:idle --why="dafb e8" bash scripts/run_e8.sh real

sudo bash scripts/netns_teardown.sh
sudo bash scripts/cpu_fix.sh restore
```

Absolute latencies depend on the machine and clock; the comparisons in the paper are always between variants
measured in the same run at the same fixed frequency.

## Citation

If you use this code or data, please cite the paper above (full reference to be added on publication).
