# Staged independent-machine benchmark — 18 December 2026

## Executive result

**12 completed Locust trials, 45,780 recorded requests, zero recorded failures.**
Separating the load generator and server and adding host telemetry made the
experiment more informative than the original co-located test. Under the
chosen 2,000 ms P95 guardrail, V1 reached **100 simulated users in both
repetitions**, and V2 reached **50 in both repetitions**. The first V2
100-user trial and V1 200-user trial exceeded the latency guardrail. The
remaining repetitions and higher loads were intentionally skipped.

This is a **measured end-to-end operating envelope for this specific
experiment**, not an isolated server capacity ceiling or production SLO.
The higher-information V2 responses were slower at higher concurrency.
The measurements point toward a constrained/variable delivery path or
request queueing rather than sustained Azure CPU or RAM exhaustion, but
cannot establish one exact bottleneck.

## Method

- Azure Standard_D2as_v4 VM, India South Central, Ubuntu Server 24.04,
  2 vCPUs, 8 GiB RAM, one Uvicorn worker running both endpoint versions.
- Separate Windows laptop (18 logical CPUs, 15,800.64 MiB reported usable
  RAM), Locust 2.48.0, existing mobile-hotspot connection and one SSH
  local-forward transport. No new cloud resources or public API port.
- Cached, warmed API GET responses for a generated 14,417-request synthetic
  input; same task weights (3 anomaly JSON : 1 chart PNG : 1 health).
  The actual randomized mixes were not identical. V1 computes across the
  complete log; V2 evaluates the final 180 minutes after reference calibration.
- No think time; planned levels 20, 50, 100, 200, 500 users, two repetitions,
  reversed V1/V2 order on repetition two. Spawn rate 25 users/sec;
  requested duration estimated ramp + 45 seconds, stats reset after users
  spawn, eight-second cool-down. Post-run thresholds: failure rate >= 1%
  or P95 >= 2,000 ms; no further runs for that version once violated.
  Thus the failing stages have only one observed trial, and 500 was not run.
- Collected one-second Windows and Linux CPU, memory and network samples.
  For approximate steady-state comparison, select timestamps from client
  process start + estimated ramp + 2 seconds through end - 2 seconds.
  Host clocks were not independently synchronized; telemetry is sampled
  and trimmed, not a causal distributed trace. Locust final aggregate
  statistics below retain its own post-reset measurement window.

## Results

Means are arithmetic means of **individual-run RPS**. The parenthesized
range is the min–max of actual runs; P95 ranges are run-level P95s, not
pooled percentiles or confidence intervals.

| Users | V1 RPS mean (range) | V1 P95 ms | V2 RPS mean (range) | V2 P95 ms |
|---:|---:|---:|---:|---:|
| 20 | 97.03 (87.49–106.57) | 350–470 | 81.55 (80.60–82.49) | 430–480 |
| 50 | 80.86 (73.90–87.82) | 960–1,700 | 49.98 (36.73–63.24) | 1,300–1,800 |
| 100 | 100.75 (97.72–103.79) | 1,700–1,800 | 53.98 (one run) | 3,400 — stopped |
| 200 | 112.92 (one run) | 3,100 — stopped | Not run | — |
| 500 | Not run | — | Not run | — |

All completed runs reached the requested number of users in the Locust
history. Request counts were checked against endpoint-row sums and the
manifest. All 12 failures and 12 exceptions CSVs contained only headers.
Across this staged test and the earlier four 20-user tests, the project
records **50,346 requests across 16 trials with zero recorded request
failures**. They are different workloads; do not treat them as one test,
compare their aggregate throughput directly, or infer a future failure
probability from a zero count.

### Individual runs

| Run | Requests | RPS | P95 (ms) | Mean (ms) | Result |
|---|---:|---:|---:|---:|---|
| V1 20 r1 | 4,010 | 87.49 | 470 | 226.19 | Pass |
| V2 20 r1 | 3,789 | 82.49 | 430 | 240.15 | Pass |
| V2 20 r2 | 3,677 | 80.60 | 480 | 246.34 | Pass |
| V1 20 r2 | 4,877 | 106.57 | 350 | 184.72 | Pass |
| V1 50 r1 | 4,027 | 87.82 | 960 | 565.38 | Pass |
| V2 50 r1 | 2,967 | 63.24 | 1,300 | 780.40 | Pass |
| V2 50 r2 | 1,733 | 36.73 | 1,800 | 1,342.39 | Pass |
| V1 50 r2 | 3,418 | 73.90 | 1,700 | 670.70 | Pass |
| V1 100 r1 | 4,503 | 97.72 | 1,800 | 1,022.69 | Pass |
| V2 100 r1 | 2,546 | 53.98 | 3,400 | 1,852.88 | Guardrail |
| V1 100 r2 | 4,847 | 103.79 | 1,700 | 958.27 | Pass |
| V1 200 r1 | 5,386 | 112.92 | 3,100 | 1,758.15 | Guardrail |

## What telemetry tells us

The following is computed from the trimmed steady-state samples.
CPU figures are means with sample maxima in parentheses. The Uvicorn
process metric is a percentage of **one logical CPU**, not the whole VM.

| Metric | V2 at 100 users | V1 at 200 users |
|---|---:|---:|
| P95 latency | 3,400 ms | 3,100 ms |
| VM total CPU | 10.7% (19.7%) | 15.3% (25.4%) |
| VM busiest sampled core | 11.4% (20.2%) | 16.1% (26.3%) |
| Uvicorn CPU (one core) | 18.1% (34.8%) | 23.3% (39.8%) |
| Linux SSH server CPU (one core) | 2.4% (5.0%) | 6.2% (9.9%) |
| VM RAM available, minimum | 7,167.7 MiB | 7,149.5 MiB |
| VM swap used, max | 0 MiB | 0 MiB |
| Windows total CPU | 5.2% (8.8%) | 5.4% (7.9%) |
| Windows busiest sampled core | 35.5% (58.2%) | 36.5% (59.2%) |
| Laptop NIC receive, mean | 10.1 Mbit/s | 14.0 Mbit/s |
| App response data rate | 9.74 Mbit/s | 13.60 Mbit/s |

Across all 12 trimmed windows, VM total CPU never exceeded 26.9%, the
maximum per-core sample was 28.28%, Uvicorn never exceeded 49.57% of
one core, no sampled CPU steal or swap was observed, and available VM
RAM never fell below 7,149 MiB. This is evidence **against sustained VM CPU or
memory saturation** at the measured load levels. One-second samples can
miss brief spikes; application serialization, I/O and queueing may still
contribute without using the CPU fully.

### Likely limiting factors, not established causal attribution

1. **Variable network or shared SSH delivery path:** client aggregate
   receive varied substantially, and the 50-user V2 repetitions measured
   63.24 and 36.73 RPS with almost the same response mix and sizes.
   Useful application response data rate fell from 10.87 to 6.43 Mbit/s
   while mean Uvicorn CPU fell from 21.4% to 12.0% of one core. This
   pattern is consistent with backpressure or a variable delivery path,
   rather than a saturated VM CPU. No RTT, retransmit/packet loss data,
   path capacity measurement or controlled alternate network was captured;
   it is not proof that the mobile hotspot or SSH specifically caused it.
2. **Response size:** the prior independent test measured V2 anomalies
   JSON at 8,946 bytes vs V1's 1,295 bytes (about 6.9x). Across these
   staged runs V2 aggregate mean payloads were about 21–23 KB/request
   versus V1 about 14–16 KB/request, for a similar endpoint mix. More
   bytes per request plausibly increase serialization/delivery costs.
   Aggregate payload differs, and this is not an identical-response microbenchmark.
3. **Client/process measurement limitation:** Windows total CPU and memory
   show headroom, but the sampled Locust PID consistently reported 0%
   CPU and roughly 4.2 MiB RSS. This likely sampled the Windows virtual
   environment launcher, not the actual child. It cannot rule out a
   single-threaded load-generator bottleneck. A follow-up should sample
   the full process tree and inspect per-core CPU.
4. **Network-counter limitation:** Linux collector sums all non-loopback
   interfaces; synthetic and accelerated-network virtual interfaces may
   double count the same traffic. Do not interpret the recorded VM NIC
   counters as physical bandwidth or compare directly to client NIC speed.
   Application response rate is approximate goodput (mean content
   bytes x completed requests/s x 8), not encrypted wire throughput.

The V2 endpoint exposes richer contextual results, but its observed
end-to-end throughput is lower at higher loads. The appropriate next
optimization is to measure controlled identical-size response scenarios
on a private, low-latency independent host, isolate the transport path,
capture actual process-tree resources and RTT/packet loss, and then
profile serialization and server concurrency. That is a future experiment,
not needed to report this measured envelope honestly. Do not assert a
definitive maximum FastAPI RPS from these trials.

## Reproduction and provenance

The original user-provided archive SHA-256:
`ba21a19edb35cbe94f3a5b63fb4f31a688da90492e0e6a06282baf5e528a42de`.

All 62 data files (including the manifest, 693 Linux telemetry rows and
per-run stats/history/failure/exception/client samples) are retained in
`reports/staged_load_raw/`. There are no keys, public server addresses,
credentials or raw Nginx logs in these staged evidence files.

Reproduce verification, summary JSON and chart without generating traffic:

```bash
python scripts/analyze_staged_load.py
```

To reproduce the actual live experiment using an already-authorized VM
and that user's existing SSH key, follow `scripts/run_staged_benchmark.py
--help`. Keep the API available on the VM port 8000, SSH locked to the
authorized source, and use only your own infrastructure.
