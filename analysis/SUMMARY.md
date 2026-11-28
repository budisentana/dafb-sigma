# SUMMARY — Sigma experiments E6–E8

All numbers: fixed 2.0 GHz (DESIGN.md §7.10), 5 independent runs, mean ± 95 % CI (Student t) of per-run
statistics. Tables: `analysis/out/` (regenerate with `analysis/e6_e7_tables.py`). ML-DSA-65 unless stated.
Variants: NoMit (verify every call), cache (verified-token cache, best fair baseline), DAFB (adaptive).

## Run integrity (E6, E7)

| | code | wall | points | errors | throttle events | peak temp |
|---|---|---|---|---|---|---|
| E6 | c7af6af | 5 × 1.25 h (16:50–23:06, 26 Nov) | 38 × 3 variants × 5 | 0 | 0 | 78 °C |
| E7 | c7af6af | 5 × 1.69 h (23:06–07:32) | 111 × 3–4 variants × 5 | 0 | 0 | 69 °C |

CPU fixed at 2.0 GHz at start and end of every run; no retries. Remote desktop was in use (pinned to CPUs 6-7,
disconnected during runs); run-to-run CIs are ≤ 1 % of the mean in E6, so no sign of interference.

## E6 — concurrency (loopback)

- **Closed loop, saturation.** The server (2 logical CPUs) saturates from C = 4; beyond that latency grows
  linearly with C at constant throughput. Plateau throughput (C ≥ 4): NoMit ≈ 2,470–2,590 rps, cache ≈ 3,690–3,940,
  **DAFB ≈ 4,100–4,300 rps (+10–11 % vs cache, +60–65 % vs NoMit)**. p50 at C = 128: 51.8 / 34.8 / 31.3 ms.
- **C = 1:** cache 2,982 ± 14 rps, DAFB 2,893 ± 15 (−3 %; interceptor overhead visible when unloaded),
  NoMit 1,915 ± 9. Consistent with JISA "DAFB on par with cache" at C = 1.
- **Shared channel vs one channel per client:** no material difference (≤ 3 %) at any C. The single client
  process is not the bottleneck (max per-process CPU 0.82 at C = 128, DAFB).
- **Token size (ML-DSA-44/65/87):** NoMit throughput falls with size (C = 16: 2,652 / 2,548 / 2,381 rps);
  cache and DAFB are flat. Server CPU per call at C = 16: NoMit 621 / 658 / 723 µs, cache ≈ 430–450, DAFB ≈ 390–405.
- **Open loop (SLO p99 ≤ 10 ms and ≥ 99 % achieved), max sustainable rate, identical in all 5 runs:**
  **NoMit 2,500, cache 3,500, DAFB 4,000 rps** (grid step 500 rps). DAFB at 4,000: p99 0.9 ms; cache at 4,000:
  p99 2.8 s, 91 % achieved.

## E7 — network conditions (veth, MTU 1500, netem)

- **Warm sequential calls:** DAFB's gain is the token's transmission time, so it only matters where bandwidth is
  tight. 10 Mbit/s: **−3.5 to −4.2 ms per call at every RTT** (RTT 0: 0.82 vs 4.99 ms cache). 100 Mbit/s:
  −0.4 ms at RTT 0, ≤ 0.3 ms at RTT ≥ 10 ms. 1 Gbit/s: on par (≤ 0.3 ms either way).
- **C = 16 throughput:** at 10 Mbit/s NoMit and cache are link-bound at 240 rps; **DAFB 3,700 rps at RTT 0
  (15×), 1,444 at 10 ms (6×), 313 at 50 ms (1.3×)**; at 150 ms all are RTT-bound (~105 rps). At 100 Mbit/s
  RTT 0: 2,402 vs 4,139 rps (link-bound vs server-bound).
- **Finding — DAFB under packet loss (new, robust in 5/5 runs):** at 2 % loss with ≥ 100 Mbit/s, DAFB's
  C = 16 throughput is **5–20 % lower than cache** (1 Gbit/s RTT 0: 2,023 vs 2,546 rps; 100 Mbit/s RTT 10:
  868 vs 948), although its median is far lower (497 vs 785 µs) and it has fewer drops per call. Cause in the
  data: **3.2–3.3 % of DAFB calls stall > 150 ms vs 2.3 % for cache/NoMit**, and those stalls account for 42–86 % of DAFB's
  total latency (vs 25–77 % for cache). Hypothesis: a DAFB request fits in one TCP segment, so a lost request cannot be repaired by
  fast retransmit (no later segments to trigger duplicate ACKs) and waits for a loss probe / RTO (≥ 200 ms);
  a 4.7 KB token spans ~4 segments, so most of its losses are fast-retransmitted. **Not yet confirmed**: needs
  TCP counters (TCPLossProbes, TCPTimeouts) or a capture. At 0.5 % loss the effect is smaller and DAFB still wins.
- **Cold first call** (new connection; latency ≈ 3 RTT for every variant): DAFB's register call is
  0.33–0.4 ms slower than cache (verify + handle issue). **DAFB reconnect** (handle already held) saves the
  token's transmission: 10 Mbit/s −4.4 ms (RTT 0: 2.78 vs 7.14 ms, −61 %); ≥ 100 Mbit/s −0.4 to −0.8 ms at
  RTT 0, ≤ 0.5 ms otherwise. Loss did not change first-call medians (CIs ≤ 0.1 ms).
- **Method check:** 100 Mbit/s / 0 / 0 on `lo` (JISA method) and on veth agree (warm 0.40 vs 0.39 ms DAFB,
  C = 16 2,402 rps NoMit/cache on both).

## Corrections to earlier (pilot) statements

- The pilot report's cold-call numbers mixed first and second calls (loadgen summary `p50_us`); the stored
  `first_*` / `second_*` fields are correct and are used above. Corrected: DAFB reconnect is 25 % faster on
  `lo` N100 (2.08 vs 2.78 ms) and 61 % at 10 Mbit/s, not "≈ 35 %".

## E8 — feasibility (5 runs × 20 sequential calls, loopback)

Code a283beb, 28 Nov 01:13–01:23; 0 throttling. Failure = RESOURCE_EXHAUSTED (grpc status 8).

| token (chars) | default limits: NoMit / cache / DAFB failed | 128 KiB |
|---|---|---|
| SYN 4,095 | 0 / 0 / 0 % | 0 |
| SYN 8,191 | 8 / 6 / 0 % | 0 |
| SLH-DSA-128s 10,803 | 36 / 35 / 0 % | 0 |
| SYN 12,287 | 56 / 63 / 7 % | 0 |
| ≥ 16,383 (SYN 16–64 KB, SLH-DSA-128f 23,112) | 100 / 100 / 100 % | 0 |

- Between gRPC's soft (8 KiB) and hard (16 KiB) limits a call is rejected with a probability that rises with
  size: NoMit/cache fail ≈ (size − 8 KiB) / 8 KiB of calls. **DAFB keeps working in this zone** because only
  its register call carries the full token (0 % up to 10.8 KB, 7 % at 12.3 KB when that one call is rejected).
  Caveat: with a fresh token per call (calls_per_token = 1) DAFB would register every call and fail like the
  others; the 20 calls here share one token.
- **Above 16 KiB nothing works without raising the limit**, DAFB included. With 128 KiB every size works;
  then DAFB's latency is flat (≈ 375–385 µs) while NoMit grows with size (674 → 1,354 µs) and cache grows
  slowly (369 → 660 µs).

## E8 — Morris screening (r = 10 trajectories × 8 = 80 points, 1 replicate)

Code a283beb, 28 Nov 01:23–03:05; 0 errors, 0 throttling, peak 74 °C. Response = log(mean latency ratio).

| factor | μ* log B_cache | μ* log B_none | note |
|---|---|---|---|
| bandwidth | **0.74** | **0.53** | μ < 0: gain shrinks with bandwidth |
| token size | **0.54** | **0.55** | μ > 0 |
| payload | **0.35** | **0.42** | μ < 0: large payloads dilute the gain |
| RTT | 0.12 | 0.20 | |
| C | 0.11 | 0.10 | |
| calls per connection | 0.10 | 0.11 | |
| calls per token | 0.07 | 0.09 | μ > 0 in every response |

- σ > μ* for every factor: effects are strongly interactive (DAFB only helps when the token is large *and*
  bandwidth is limited *and* the payload is small), as expected. CIs are wide (r = 10); the top three are
  clearly separated from the rest, the bottom four are not separable from each other.
- B_cache over the 80 points: median 1.00, 90th percentile 1.83, max 18.3; DAFB is slower than cache at
  34 points, by at most 3 % (interceptor overhead).
- DAFB's client does ≈ 150 µs more CPU per call than the bearer-token client in reconnect-heavy points
  (morris_036–038); server CPU per call is lower than cache's.
- **Artifact (harness, fixed for LHS):** morris_047 (calls_per_conn = 1, single-use 4 KB tokens, RTT 0) shows
  cache and DAFB 60–70 % slower than NoMit. The cause is not DAFB/cache work (server CPU per call equal) but the
  client: NoMit, which runs first, opened ≈ 24k connections, whose TIME_WAIT sockets left the next variants
  few free ephemeral ports (range 32768–60999), so their client CPU per call rose 1.6–1.7×. Only this point
  exceeded ~9k connections; points with ≤ 9k show no effect. Ranking without its trajectory is unchanged
  (bandwidth 0.81, token 0.48, payload 0.38, RTT 0.13). Fix: `net.drain_time_wait` before every E8 variant
  (rows record `time_wait_drain_s`, `time_wait_at_start`).

## E8 — LHS (60 points × 5 runs) and real tokens (6 × 5 runs)

Code 48c0c06, 28 Nov 06:53–14:00; 0 errors, 0 throttling, CPU fixed. LHS factors (user-confirmed):
token size, bandwidth, payload, RTT, calls per token; C = 4 and 100 calls/connection fixed.
Analysis: `analysis/e8_final.py` → `analysis/out/e8_final.txt`. **Method decision (user, 28 Nov):** the main E8
result is the crossover model below plus the Morris ranking; GP-surrogate Sobol indices only as indicative
(supplement), because no surrogate reached LOO R² ≥ 0.9 (best 0.67 for B_cache, 0.42 for B_none).

**Real tokens at BASE** (100 Mbit/s, RTT 10 ms, 1 KiB payload, C = 4): DAFB latency is flat
(11.07–11.09 ms) for every token; cache and NoMit grow with size.

| token | chars | B_cache | B_none |
|---|---|---|---|
| ML-DSA-44 | 3,545 | 1.002 ± 0.001 | 1.021 ± 0.001 |
| ML-DSA-65 | 4,730 | 1.013 ± 0.003 | 1.035 ± 0.003 |
| ML-DSA-65 + Ed25519 | 4,826 | 1.013 ± 0.002 | 1.050 ± 0.002 |
| ML-DSA-87 | 6,488 | 1.025 ± 0.001 | 1.049 ± 0.001 |
| SLH-DSA-128s | 10,803 | 1.058 ± 0.002 | 1.153 ± 0.005 |
| SLH-DSA-128f | 23,112 | 1.166 ± 0.002 | 1.423 ± 0.007 |

**Crossover model.** JISA's model dt = 8·dB/R − δ (cited, not re-claimed), extended here with the share of
calls that use the handle and a **queueing factor**:

  dt = m · 8 · (L − 62) / R · (1 − 1/k) − δ,  m = C if the link is saturated, else 1

(dt = mean cache − mean DAFB in µs, L = token chars, R = Mbit/s, k = calls per token; saturated = cache
variant's request-direction utilisation ≥ 0.9). On the 43 LHS points that use DAFB's reference path:

| fit | n | slope | δ | R² |
|---|---|---|---|---|
| JISA form (m = 1) | 43 | 4.01 | 3.6 ms | 0.965 |
| **extended (m = C when saturated)** | 43 | **1.02** | 0.45 ms | **0.997** |
| extended, unsaturated only | 32 | 1.01 | 0.12 ms (median 47 µs, IQR −100…261) | 0.940 |
| extended, saturated only | 11 | 1.03 | 2.0 ms (≈ 1–10 % of those gains) | 0.997 |

- **New: under link saturation the gain multiplies by the number of concurrent clients** (measured ratio
  ≈ 4.0–4.2 = C at utilisation ≥ 0.95; ≈ 1 below 0.9; 1.9–3.0 in between). Each call queues behind the other
  clients' requests, so DAFB saves C tokens' transmission per call. Only C = 4 was varied here (C fixed in the
  LHS); the C-scaling is consistent with E7 (C = 16, 10 Mbit/s: 15× throughput) but not tested directly.
- **Break-even vs cache** (unsaturated): DAFB wins when 8·(L − 62)/R·(1 − 1/k) > δ ≈ 0.05–0.25 ms.
  E.g. ML-DSA-65 (4.7 KB) breaks even at ≈ 150–750 Mbit/s; at 1 Gbit/s only SLH-DSA-size tokens gain unless
  the link is saturated. At BASE the model over-predicts small PQ tokens by ~0.1–0.25 ms (δ at BASE ≈ 0.23 ms;
  ML-DSA-65: predicted 370 µs, measured 145 µs) and is exact for SLH-DSA-128f (1,842 vs 1,842 µs).
- **Tokens ≤ 3,516 B stay inline** (adaptive policy): DAFB then verifies every call like NoMit, so cache is
  faster by the verification cost (median 312 µs; B_cache median 0.995, min 0.946).
- **Noise region:** payload > 150 KB with RTT ≥ 40 ms has run-to-run 95 % CIs of 1.5–9 ms (TCP dynamics),
  far above the token effect there (median 0.17 ms); e.g. lhs_042 (−2.3 ± 5.5 ms), lhs_055 (−4.0 ± 3.8 ms).
- **Indicative Sobol** (GP with physics features, LOO R² 0.67, log B_cache): total-order ST token 0.47,
  bandwidth 0.47, payload 0.45, RTT 0.29, calls per token 0.09; ST ≫ S1 for all (interactions), consistent
  with Morris. Not to be reported as a main result.
