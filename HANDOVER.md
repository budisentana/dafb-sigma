# Handover — dafb-sigma (as of 2026-11-26 06:45 WITA)

For the next Claude Code session. Read this, then `CLAUDE.md` (rules) and `DESIGN.md` (design + decisions).
The original brief (phases 0–3) was pasted by the user in the first session; its content is reflected in DESIGN.md.

## Where we are

- **Phase 0: done.** Repo `~/projects/dafb-sigma`, private GitHub `budisentana/dafb-sigma` (gh authenticated).
  DAFB vendored unchanged from `dafb-grpc-interceptor @ b7a0e6b` into `vendor/` (no package available).
  New venv `./venv`, versions in `requirements.lock`.
- **Phase 1: harness built and pushed; pilot NOT completed.** Two pilot attempts aborted (see "Blocker").
  Their partial data is in `results/_aborted/` (git-ignored); do not use it.
- Phases 2–3 not started.

## Update 2026-11-28 (final): experiments finished, pushed

User declared the experiments finished. No further runs are planned; the open items below were NOT done
(the DAFB-under-loss mechanism stays a stated hypothesis; the C-scaling of the saturation factor is untested
beyond C = 4). Next phase (when the user asks): figures and paper text from `analysis/SUMMARY.md`.

## Update 2026-11-28 (evening): all Phase 2 measurements done

- E8 LHS (60 × 5, factors token_bytes, bw_mbit, payload, rtt_ms, calls_per_token) and real tokens (6 × 5),
  code 48c0c06, clean. Results committed (e13510b). Analysis: `analysis/e8_final.py`, SUMMARY.md, DESIGN §7.11.
- User decided: E8 main result = extended crossover model (R² 0.997) + Morris; Sobol only indicative.
- **Open items for the user:** (1) confirm the DAFB-under-loss hypothesis with TCP counters (small follow-up
  run, not done); (2) figures for the paper (`figures/`, none yet); (3) push to GitHub (≈ 0.6 GB of raw data);
  (4) before going public: purge commit 719ee1c's aborted data from history (force push)?
  (5) direct test of the C-scaling of the saturation factor (not varied in the LHS).

## Update 2026-11-28: E8 feasibility + Morris done

- Feasibility (5 runs) and Morris (80 points) ran 01:13–03:05, code a283beb, clean. Analysis:
  `analysis/e8_screening.py`, findings in `analysis/SUMMARY.md`.
- Morris ranking: bandwidth > token size > payload >> RTT ≈ C ≈ calls/conn ≈ calls/token.
- TIME_WAIT artifact at morris_047 found and fixed (drain before each E8 variant).
- **Next:** user confirms LHS factors (proposed: token_bytes, bw_mbit, payload, rtt_ms, calls_per_token;
  calls_per_conn = 100 and C = 4 fixed at BASE), then `run_e8.sh lhs <factors>` and `run_e8.sh real`.

## Update 2026-11-27: E6 and E7 done (Phase 2)

- E6 + E7 ran back-to-back 26 Nov 16:50 → 27 Nov 07:32, code c7af6af, 5 runs each, 0 errors, 0 throttling.
  Results: `results/e6_concurrency/20261126-1650_c7af6aff/`, `results/e7_network/20261126-2306_c7af6aff/`.
- Analysis: `analysis/e6_e7_tables.py` → `analysis/out/`, findings in `analysis/SUMMARY.md`.
- Key new finding: DAFB throughput 5–20 % below cache at 2 % loss (more >150 ms stalls; hypothesis:
  single-segment requests can't use fast retransmit). Unconfirmed; a small TCP-counter follow-up was proposed.
- Cold rows: use `first_*`/`second_*`; `p50_us`/`mean_us` mix both calls (pilot report was corrected).
- E8 feasibility now runs 5 times (was 1). **Next:** `run_e8.sh feasibility` then `morris` (can be chained),
  then analyse Morris and propose LHS factors to the user.

## Update 2026-11-26 (later): pilot done, Phase 2 approved

- Pilot ran 14:26–14:46 at 2.0 GHz, code 104a125: 0 throttle events, peak 70 °C, no retries, no cool-down waits;
  netns/netem (E7/E8) worked on first run. Data: `results/*/2026112*_104a125c_pilot/`.
- JISA consistency (E5 loopback C = 1 p50, JISA → here): NoMit 335 → 526, cache 226 → 338, DAFB 230 → 347 µs
  (≈ 1.5×, clock ratio 1.65×); same ordering. N100 slows less (1.2–1.6×), as expected.
- Fixed after the pilot: E8 real-token points recorded token_bytes = 8192 (BASE); now the real length, and every
  E8 row has `token_len`. DESIGN §7.7 refined (DAFB widens the 8–12 KB soft-limit zone).
- Phase 2 scripts written: `scripts/run_e6.sh`, `run_e7.sh`, `run_e8.sh <stage>`. Estimate ≈ 22–23 h total.
- Phase 2 runs with remote desktop in use (user has no alternative). Mitigation: gnome-shell /
  gnome-remote-desktop / Xwayland pinned to CPUs 6-7 (`taskset -a -p -c 6,7`), run started inside `screen`,
  RDP disconnected during the run. Check run-to-run variance for RDP interference in the analysis.
- **Next:** user runs E6 → commit results → E7 → commit → E8 feasibility → morris → (analyse Morris, propose
  LHS factors, confirm with user) → lhs → real → commit. Analyse each experiment before the next.

## Update 2026-11-26: running at a fixed 2.0 GHz (blocker worked around)

User ran heat_test: 3.3 GHz FAIL (100 °C, 10k throttle events); 1.6 OK (70 °C), **2.0 OK (81 °C)**, 2.4 FAIL (90 °C).
User decided: run everything at 2.0 GHz; anchors are reported as consistency checks, not replications
(DESIGN.md §0, §7.10). `cpu_fix.sh` / `_run_common.sh` / `util.check_cpu_fixed` now pin min = max = CPU_KHZ
(default 2000000). The 3.3 GHz heat test in "Next steps" below is superseded: go straight to the pilot.

## Blocker (historical): the machine overheats (hardware)

- Idle ≈ 60 °C; under a 6-CPU load the package hits **99–100 °C within 5 s**; thermald then caps
  `intel_pstate/max_perf_pct` at 30–90 % and toggles turbo back on (`no_turbo` 1 → 0). That is what aborted
  both pilots (the per-point CPU check caught it). Hardware throttle counters confirmed thousands of events.
- `power-profiles-daemon` was a second, smaller cause (it re-enables turbo); run scripts now stop it.
- User was advised to shut down and have a technician check the CPU cooler (fan, dust, seating, paste).
- **Before any new pilot:** `sudo bash scripts/heat_test.sh 3300000` must print `OK`.
  If cooling can't be fixed: `sudo bash scripts/heat_test.sh` (tests 2.0/2.6/3.3 GHz). A lower fixed
  frequency is an acceptable fallback, but it needs a `cpu_fix.sh` option that sets scaling_min=max=<kHz>
  (not written yet), a check in `util.check_cpu_fixed`, and a note in DESIGN.md / the paper (absolute
  numbers then differ from JISA's 3.3 GHz runs; anchors are re-run here, so comparisons stay valid).
- Caution passed to the user: the JISA runs (23–24 Nov) didn't record temperature/throttling, so it is
  unknown whether they were affected. Do not touch that repo.

## Next steps once the machine is fixed

1. ~~User runs `sudo bash scripts/heat_test.sh 3300000`~~ — superseded: 2.0 GHz passes (see update above).
2. User runs (in a real terminal; `!` has no tty for sudo):
   `cd ~/projects/dafb-sigma && sudo systemd-inhibit --what=sleep:idle --why="dafb pilot" bash scripts/run_pilot.sh`
   (~30 min + cool-downs). Log: `results/run_*_run_pilot.log`. Ask them not to use remote desktop during runs
   (gnome-shell took ~50 % CPU over RDP).
3. Analyse the pilot and report to the user (then STOP — the user approves each phase):
   - plausibility; NoMit worse than cache/DAFB; E7 lo N100 anchor in line with JISA E3/E5 (ML-DSA-65
     loopback ≈ 330–360 µs, N100 ≈ 790 µs NoMit / ≈ 250 µs DAFB at C = 1 — JISA numbers at 3.3 GHz, for sanity only;
     the right C = 1 comparison is JISA E5 loopback p50 335/226/230 µs, see the pilot update above);
   - shared-channel client saturation (`cli_cpu_max_proc_util` near 1.0 at C = 128 means client-bound);
   - open-loop knee (NoMit saturated < 3000 RPS in the aborted pilot, cache/DAFB 3000–5000);
   - E7/E8 netns paths have NEVER run (no root so far) — expect first-run bugs there;
   - final runtime estimate for Phase 2 (DESIGN.md §6 says ≈ 22 h; add cool-down time).
4. Phase 2 run scripts (`scripts/run_e6.sh`, `run_e7.sh`, `run_e8.sh`) are not written yet; model them on
   `run_pilot.sh` (source `_run_common.sh`). E8 order: feasibility → morris → (choose LHS factors from Morris,
   confirm with user) → lhs → real. Commit results after each experiment.

## Decisions already made with the user (don't re-ask)

- Separate paper (not added to JISA). E8 is the core; E6/E7 extend JISA only along new axes; JISA's
  overlapping cells are re-run as **anchors** (replication, cited), never claimed as new. See DESIGN.md §0.
- Best fair baseline = verified-token cache (`token_cache`). Variants: nomit, cache, dafb (+ dafb_reconnect
  for E7 cold calls).
- Open-loop SLO: p99 ≤ 10 ms and achieved ≥ 99 % of offered.
- Harness decisions in DESIGN.md §7 (shared channel = 1 process; local subchannel pools; Ed25519-padded
  synthetic tokens; token minter for calls-per-token; bandwidth added as an E8 factor; metadata limit moved
  to a feasibility check; mean latency is the primary E8 response).

## Findings so far (pilot-grade, not results)

- grpcio 1.84.1 default metadata limits: tokens ≥ 16 KB fail (RESOURCE_EXHAUSTED) for **all** variants
  incl. DAFB (register carries the full token); ~8 KB fails sporadically. 128 KiB limit → all fine.
- Token sizes match JISA exactly (claim set copied): ML-DSA-44/65/87 = 3,545 / 4,730 / 6,488 chars;
  SLH-DSA-128s ≈ 10.8 KB, -128f ≈ 23 KB, hybrid ML-DSA-65+Ed25519 ≈ 4.8 KB.

## Practical notes

- Never run sudo; give the user the exact command. Unprivileged netns is blocked by AppArmor.
- liboqs prints a banner on stdout; parsers take the last line / skip to `READY`.
- Run harness code with `PYTHONPATH=.:vendor`. Root orchestrators never import grpc/oqs; workloads run as
  the user via `setpriv` (`experiments/common/orchestrate.py:prefix`).
- Core pinning: server CPUs 4-5, load generators 0-3, orchestrator 6-7 (SMT pairs 0-1, 2-3, 4-5, 6-7).
- RAM is tight (~2.3 GiB free observed).
- Git history: commit 719ee1c accidentally contained the aborted pilot-2 data (removed in aff7380). Before the
  repo goes public, ask the user whether to purge it from history (needs a force push).
