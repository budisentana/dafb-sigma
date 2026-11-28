# DESIGN — E6–E8 (Sigma paper: DAFB operating envelope)

Status: **Experiments finished 2026-11-28** (E6, E7, E8 all at 2.0 GHz; no follow-up runs). Next: figures and paper. Framing agreed 2026-11-26 (see §0).
DAFB source: dafb-grpc-interceptor @ b7a0e6b (vendored unchanged).

## 0. Overlap with the JISA paper (read this first)

The brief assumes E1–E5 are single-client, loopback/100 Mbit/s only. That is not quite what's in the JISA repo.
The JISA paper's **E4 and E5** (repo folders `e6_network/`, `e7_load/`) already measured concurrency and WAN-like links:

| JISA exp. (repo folder) | Already measured | Overlaps with |
|---|---|---|
| E4 (`e6_network`) | Links L1 1 Gbit/0/0, L2 100 Mbit + 10 ms RTT, L3 = L2 + 0.5 % loss, L4 20 Mbit + 40 ms RTT; warm sequential calls; one first-call sample per connection; TCP retransmits; arms none / token_cache / DAFB; ES256, ML-DSA-44/65/87; plus an analytic crossover model `dt = 8·dB/R − delta` | **E7** (warm calls), **E8** break-even |
| E5 (`e7_load`) | Closed loop, **C ∈ {1, 4, 16, 64}**, one channel per client, ML-DSA-65 (ES256 at 16, 64), loopback and N100; throughput, p50/p99, server CPU/call, RSS, handle-store size; handle-store scaling to 100k entries | **E6** |
| E2/E3 (`e4_dafb`, `e5_baselines`) | Break-even k* (number of calls needed to recover the registration cost), loopback and N100; HPACK-64k shown to be ineffective | **E8** calls-per-token |

Rule applied below: an overlapping cell is either **cut**, or kept as an **anchor** that is re-run here, reported as a reference cell / consistency check (not a strict replication, because the CPU frequency differs: §7.10), and *not* claimed as a new result.
Two method changes make the new cells genuinely different: (1) a real 1500-byte MTU via veth + network namespaces (JISA used `lo`, whose MTU is 64 KiB, so cold-call/initial-congestion-window effects could not appear); (2) open-loop load and shared-channel multiplexing, neither of which JISA has.
**Decision (2026-11-26): separate paper, framed as follows.**
- E8 (sensitivity, break-even surface, feasibility under gRPC metadata limits) is the core contribution.
- E6/E7 extend JISA only along new axes (shared-channel multiplexing, open loop, C = 2/8/32/128, ML-DSA-44/87 under load; real MTU, cold calls, full RTT × loss × bandwidth grid, C = 16 over WAN).
- JISA cells are re-run as anchors, reported as reference cells / consistency checks (same configuration, 2.0 GHz instead of 3.3 GHz; the qualitative ordering NoMit / cache / DAFB and where DAFB wins are compared, not absolute values), and JISA is cited (and disclosed in the cover letter to Sigma). *Changed 2026-11-26 from "reported as replication"; see §7.10.*

## 1. Facts from the inventory

- **DAFB mechanism:** client interceptor; tokens ≤ 3,584 B HPACK entry size stay inline. A larger token is sent once with `x-dafb-mode: register`; the server verifies it and returns `x-dafb-handle` (41 chars) + TTL in *initial metadata of the same call*, so there is **no extra round trip**. Later calls send only the mode + handle (98 B HEADERS for ML-DSA-65 vs 4,766 B). **State:** client keeps a dict token → (handle, expiry); server keeps an in-memory store handle → claims (TTL 3600 s capped by `exp`, 100k entries, LRU). Handles are **per token, not per connection**, so they survive reconnects; an unknown handle triggers UNAUTHENTICATED + one retry with the full token (one extra RTT on that path only).
  → "calls per token" is a valid E8 factor, separate from "calls per connection".
- **Baselines in JISA E3 (repo E5):** none (`e3_verify`), HPACK 64 KiB tables (ineffective: grpcio 1.84.1 never indexes application metadata), verified-token cache (`token_cache`), each with TLS variants. **Strongest fair baseline = verified-token cache** (ML-DSA-65 loopback 361.8 µs vs DAFB on par; it loses only once bandwidth is limited).
- **netem in JISA:** `tc prio` + `netem` on `lo`, filtered on one TCP port, both directions (delay is one-way, RTT = 2×). MTU 65,536.
- **Hardware:** i3-12100, 4 cores / 8 threads (SMT pairs 0-1, 2-3, 4-5, 6-7), 7 GiB RAM (**only ~2.3 GiB free right now**), Ubuntu 26.04.1, kernel 7.0.0-44, Python 3.14.4, grpcio 1.84.1, liboqs 0.16.0 (SLH-DSA-128s/f available). Frequency range 800–4300 MHz; **currently governor `powersave`, turbo on (not fixed)**. `tc`, `ip`, `taskset`, `ss`, `nstat`, `ghz` are available. **Unprivileged network namespaces are blocked** (AppArmor `restrict_unprivileged_userns=1`), so netns needs one sudo script per session.
- `gh` is **not installed**, so the GitHub repo has not been created.

## 2. Common method

- Variants: **NoMit** (bearer token, verified every call), **Cache** (verified-token cache, best fair baseline), **DAFB** (policy adaptive → reference for every PQ token). Plaintext h2c (as JISA E4/E5); TLS is a possible add-on (see cuts).
- **Server:** CPUs 4-5 (physical core 2), gRPC sync server, 16 workers, restarted for every grid point. **Load generators:** CPUs 0-3 (physical cores 0-1), **4 client processes** (asyncio grpc.aio, so the GIL isn't the bottleneck; checked in the pilot by confirming client CPUs stay < 90 %). CPUs 6-7: orchestration + sampling of `/proc` and psutil.
- Network: **netns `dsrv` + `dcli` joined by veth, MTU 1500, GRO/GSO/TSO off**, netem on both veth egress queues. A root runner (`scripts/run_<exp>.sh`, which you start once with sudo) sets up the namespaces, checks the CPU frequency, and runs every benchmark as your user via `ip netns exec … runuser -u budi`. Anchor cells are also run on `lo` using the JISA method.
- Per-run `meta.json` as specified in CLAUDE.md, plus `ss -ti` / `nstat` deltas per grid point.

## 3. E6 — concurrency and scalability (RQ1)

| Factor | Levels | Status |
|---|---|---|
| C (closed loop) | 1, 2, 4, 8, 16, 32, 64, 128 | 2, 8, 32, 128 new; 1, 4, 16, 64 per-channel = **anchor** |
| Channel mode | shared (1 HTTP/2 conn) / one per client | shared = **new** |
| Token | ML-DSA-65; ML-DSA-44 and -87 at C ∈ {1, 16, 64} | 44/87 under load = new |
| Link | loopback only (N100 was covered by JISA E5) | — |
| Open-loop sweep | ML-DSA-65, shared channel, rates ~~1k–8k RPS in 8 steps~~ **500–5,000 rps in 10 steps** (as run; pilot showed every knee < 5k); SLO **p99 ≤ 10 ms** (≈ 30× the unloaded p50 of ~330 µs); max sustainable RPS = highest rate where SLO holds and achieved ≥ 99 % of offered | **new** |

Per point: 5 s warm-up + 30 s measurement. Metrics as in the brief (RPS, p50/p95/p99, client and server CPU per call, server RSS, errors).
Points per run: 48 (ML-DSA-65) + 36 (44/87) + 24 (open loop) = 108 × ~40 s ≈ **72 min/run → ≈ 6.0 h for 5 runs.**

## 4. E7 — network conditions (RQ2)

Full grid: bandwidth {1 Gbit/s, 100 Mbit/s, 10 Mbit/s} × RTT {≈0, 10, 50, 150 ms} × loss {0, 0.5, 2 %} = 36 cells × 3 variants, veth, MTU 1500.
- Warm cells already in JISA (1G/0/0, 100M/10/0, 100M/10/0.5 %) → **anchor**. All others, and *all* cold and C = 16 measurements → **new**.
- 100 Mbit/s / 0 / 0 is also run on `lo` (JISA method) as the **E5 anchor**.
- Patterns per cell: **cold** = 30 fresh connections, each: new channel → first call (latency includes TCP + HTTP/2 setup; DAFB first call = register); **warm** = 20 warm-up + 200 sequential calls on one connection; **C = 16 warm**, 5 s + 20 s.
- Metrics: cold first-call latency distribution, warm p50/p95/p99, C = 16 throughput/p99, TCP retransmits (`nstat` TcpRetransSegs per cell, `ss -ti` per connection), netem drops.
- Note: delay is set as RTT/2 on each veth direction; netem loss is applied in both directions.

Per cell-variant ≈ 10 s cold + 12 s warm (averaged over RTTs) + 25 s C = 16 + 3 s setup ≈ 50 s; 108 × 50 s ≈ **90 min/run → ≈ 7.5 h for 5 runs** (+ ~10 min lo anchor).

## 5. E8 — sensitivity and break-even (RQ3)

Response: B_cache = median(Cache)/median(DAFB), B_none = median(NoMit)/median(DAFB), throughput gain; all measured per design point, so each point runs all 3 variants.

| Factor | Range | Scale |
|---|---|---|
| Token size | synthetic 1–64 KB (ML-DSA-65 signing over padded claims) + real ML-DSA-44/65/87, hybrid ML-DSA-65+Ed25519, SLH-DSA-SHA2-128s (~10.6 KB encoded) and -128f (~22.9 KB) | log |
| Request payload | 128 B – 1 MB | log |
| Calls per connection | 1 – 1000 | log |
| Calls per token | 1 – 1000 (≤ calls per connection is *not* required: handles outlive connections) | log |
| Added RTT | 0 – 100 ms | linear |
| Concurrency | 1 – 64 | log |
| gRPC max metadata size (`grpc.max_metadata_size`, default 8 KiB soft / 16 KiB hard; to be confirmed in pilot) | 8 – 128 KiB | log |

Expected: NoMit and Cache **fail** (RESOURCE_EXHAUSTED) when the token exceeds the metadata limit, while DAFB keeps working after its single register call, which still must fit. Failures are recorded as a separate outcome (feasibility region) and not as latency.
Method: (1) Morris, r = 10 trajectories × 8 = 80 points, **1 replicate** (deviation from "5 runs": screening doesn't need replicates; trajectories give repetition); (2) LHS 60 points over the important factors (probably 4–5), **5 runs**; (3) Sobol indices from SALib, computed on a **surrogate** (GP or gradient-boosted trees) fitted to the LHS data, because direct Sobol would need N·(2k+2) ≥ 600 measured points; validated by leave-one-out R². Break-even: logistic/regression boundary B = 1 on token size × RTT × calls-per-token, compared against the JISA analytic crossover model (cited, not re-claimed).
Per point: each variant is time-boxed to ≤ 20 s (as many connections × calls/conn as fit, minimum 1 connection) + setup → ~75 s/point.
Morris 80 × 75 s ≈ 1.7 h; LHS 60 × 5 × 75 s ≈ 6.3 h → **≈ 8 h.**

## 6. Runtime

| | per run | 5 runs |
|---|---|---|
| E6 | 72 min | 6.0 h |
| E7 | 90 min | 7.5 h (+ lo anchor) |
| E8 | — | 8.0 h |
| **Total** | | **≈ 22 h** (+ pilot ≈ 1.5 h) |

Under 48 h, so **no cuts are required.** Optional cuts if needed, in order: (a) E7 cold samples 30 → 20 (−1 h); (b) E6 44/87 only in per-channel mode (−1.5 h); (c) E8 LHS 60 → 40 points (−2 h). Optional **additions** that would strengthen novelty: E6 TLS for the shared-channel sweep (+3 h); a 2-replica server behind a client-side round-robin load balancer, to measure DAFB re-registration cost (+2 h). JISA lists the multi-replica case as a limitation.

## 7. Harness decisions made in Phase 1 (changes vs the draft above)

1. **Shared-channel mode = one load-generator process with one channel** (true HTTP/2 multiplexing). The per-client mode uses 4 processes. The pilot checks whether the single process becomes the bottleneck at high C (`cli_cpu_max_proc_util`).
2. **Every channel uses a local subchannel pool**, so channels never share a TCP connection by accident (verified: 16 connections at C = 16 per-client, 1 shared).
3. **Open loop:** 4 processes, one shared channel each, 64-thread pool each; latency is measured from the scheduled send time, so coordinated omission is avoided. SLO p99 ≤ 10 ms and achieved ≥ 99 % of offered.
4. **Synthetic tokens (E8) are Ed25519-signed with a `pad` claim**, so verification cost is constant and only size varies; ±1 byte (base64 granularity). Real-token points (ML-DSA, hybrid, SLH-DSA) validate the model separately. Claim set is byte-identical in layout to JISA (200 B), so ML-DSA-44/65/87 token lengths match JISA (3,545 / 4,730 / 6,488).
5. **Calls per token:** clients mint a fresh token (outside the timed call) every `calls_per_token` calls; pools of pre-signed tokens would need GBs for 64 KB tokens. SLH-DSA/hybrid have no minter: pre-generated pools, calls_per_token = 1000.
6. **E8 adds a bandwidth factor** (10–1000 Mbit/s, log). The brief's list had none, but bandwidth was JISA's dominant driver; without it RTT is the only network factor.
7. **Max metadata size is removed from the Morris/LHS factors and studied as a separate feasibility check.** Smoke test (loopback, grpcio 1.84.1 defaults): tokens ≥ 16 KB fail with RESOURCE_EXHAUSTED for **all** variants **including DAFB**, because the register call carries the full token. At 8 KB single calls fail at random (soft-limit zone). With the limit raised to 128 KiB everything works. So DAFB does not move the **hard** limit (≥ 16 KB fails for every variant). *Pilot 2026-11-26 refines this:* in the **soft-limit zone** (8–12 KB) DAFB does widen what works in practice: SYN-12288 with default limits failed 9/20 (NoMit) and 12/20 (cache) calls but 0/20 for DAFB, because only the register call carries the full token. The feasibility stage (5 runs of 20 calls are cheap; report failure rates with CIs) quantifies this. Sensitivity runs use 128 KiB on both sides.
8. **E8 response:** both median and mean latency ratios are reported. The mean is the primary response, because amortization of connection setup and registration (calls_per_conn, calls_per_token) only shows in the mean; the median hides it when the amortized calls are < 50 %.
9. **Root model:** E6 runs at user level (loopback). E7/E8 orchestrators run as root (netns + tc) but start every benchmark process via `setpriv` as your user; nothing that imports grpc/oqs runs as root.
11. **E8 analysis method changed (user decision 2026-11-28).** The planned Sobol-on-surrogate step failed its own validation: GP surrogates (plain inputs; physics features t_token = 8L/R, t_payload, inline flag) reached LOO R² 0.67 (log B_cache) and 0.42 (log B_none), below the 0.9 bar; modelling each variant's latency and taking the ratio was worse. The response is ≈ 1 at most points with a few sharp peaks. Main E8 result instead: JISA's crossover model extended with (1 − 1/k) and a saturation factor m = C, which fits the measured gain with R² = 0.997 (slope 1.02) on 43 LHS points and is checked on the 6 real tokens; sensitivity ranking from Morris; Sobol from the best surrogate only as indicative (supplement). Implemented in `analysis/e8_final.py`; GP in `analysis/gp.py` (numpy/scipy, because scikit-learn is not in the pinned environment).
10. **Fixed CPU frequency = 2.0 GHz (not JISA's 3.3 GHz).** Decided with the user 2026-11-26. The machine overheats: `heat_test.sh` (45 s, CPUs 0-5 busy) gave 3.3 GHz → peak 100 °C, thermald cut max_perf_pct to 20 %, measured clock 2.6 GHz, 10,112 throttle events; 2.4 GHz → 90 °C (at the limit); **2.0 GHz → 81 °C, 0 events**; 1.6 GHz → 70 °C. "Fixed" now means governor performance, turbo off, max_perf_pct = 100 **and** scaling_min = scaling_max = 2,000,000 kHz on every CPU (`scripts/cpu_fix.sh`, `util.check_cpu_fixed`; `CPU_KHZ` overrides). Every run's meta.json records `cpu_target_khz`. Consequences: absolute latencies/throughput are not comparable to JISA (crypto ≈ 1.65× slower; network/kernel parts scale less, so ratios may shift); all variants and baselines run at 2.0 GHz, so every comparison inside this paper is valid; anchors become consistency checks (§0); the E8 vs JISA crossover-model comparison uses per-call costs measured here. Paper must state the frequency and the reason. Note also that the JISA runs recorded no temperature/throttling data.

## 8. Open items

1. ~~Overlap handling~~ agreed (§0).
2. ~~GitHub repo~~ done: https://github.com/budisentana/dafb-sigma (private).
3. Free RAM (~2.3 GiB available) is fine for C ≤ 128 but tight if other workloads are running during the full runs.
