# dafb-sigma — conventions

Purpose: experiments E6–E8 for the Sigma Journal paper on DAFB's operating envelope.
Only E6–E8 results belong in this repo. E1–E5 belong to dafb-grpc-interceptor (JISA) — never copy their results here, never modify that repo.

DAFB source: dafb-grpc-interceptor @ b7a0e6b16bb5a165dac4d07d1bb74ef82b6e59a8  (pinned; do not upgrade without asking)

Rules
- Fixed CPU frequency for every run. Check governor and min/max freq before each run; abort if not fixed.
- 5 independent runs per configuration, with warm-up excluded from measurement.
- Never run sudo. Write scripts under scripts/ and ask the user to run them.
- Record per-run metadata JSON: git commit, DAFB commit, timestamp, kernel, CPU model + freq, core pinning, Python/grpcio versions, netem/netns parameters, variant, grid point.
- Baselines (NoMit, best fair baseline) are re-run here; no numbers reused from E4/E5.
- Commit code before running; results reference the code commit.

Layout
experiments/common/            shared harness (servers, clients, token generation, metadata capture)
experiments/e6_concurrency/
experiments/e7_network/
experiments/e8_sensitivity/
scripts/                       sudo scripts for the user (cpufreq, netem, netns)
results/<exp>/<YYYYMMDD-HHMM>_<commit>/run_<k>/   raw outputs + meta.json
analysis/                      notebooks/scripts, tables, SUMMARY.md
figures/                       final PDF/PNG figures for the paper
vendor/                        copied DAFB code (only if not installed as a package)

Repo stays private until submission to Sigma; then it is made public.

Notes specific to this repo
- vendor/ is a byte-identical copy (namespace package, no __init__.py). Run with PYTHONPATH=vendor.
  Copied: interceptors/{dafb_engine,jws_tokens,token_cache,mldsa_credentials}.py and
  experiments/common/{bench_common.py,cpu_setup.sh,netem_profile.sh} (→ vendor/experiments_common/).
- Venv: ./venv (Python 3.14.4, grpcio 1.84.1, liboqs-python 0.16.0.1); exact versions in requirements.lock.
- Experiment numbering clash: the JISA paper's E4/E5 live in that repo's folders e6_network/e7_load.
  In this repo E6/E7/E8 always mean the Sigma paper's experiments.
