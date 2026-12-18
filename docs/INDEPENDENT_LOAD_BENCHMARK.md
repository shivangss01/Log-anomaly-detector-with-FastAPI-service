# Independent-machine performance test — 18 December 2026

## Executive summary

Four 30-second Locust runs completed **4,566 requests with zero recorded
failures**. The load generator ran on a Windows laptop; FastAPI ran separately
on an Azure Linux VM. At 20 users without think time, V1 served 72.70 RPS and V2
served 63.41 RPS. This is a measured end-to-end result, **not a server-capacity
ceiling**.

![Independent load test comparison](../reports/independent_load_comparison.png)

## Setup

| Item | Configuration |
|---|---|
| API host | Azure Standard_D2as_v4, India South Central |
| Resources | 2 vCPUs, 8 GiB RAM, Ubuntu Server 24.04 |
| API process | Uvicorn, one worker, both V1 and V2 endpoints on same service |
| Load generator | Separate Windows laptop, Locust 2.48.0 |
| Network | Mobile hotspot and SSH local port forwarding; direct public TCP 8000 did not connect |
| Log input | Original deterministic synthetic access log, 14,417 requests |
| Warmup | API JSON and PNG responses requested before load testing |
| Mix | Configured weighted 3:1:1 anomaly JSON / chart PNG / health |
| Workloads | 20 users, spawn 5/sec, 30-second target duration; one run per version per condition |
| Paced condition | Default 1–3 s wait between tasks |
| No-wait condition | `LOCUST_WAIT=0` |

Version 2 produces endpoint-level alert details and historical-baseline
fields, unlike V1. The default V2 demo uses the initial 60 observed minutes
for calibration and evaluates the following 180 (8 true incident minutes).
The original V1 endpoint evaluates the complete 240-minute log. The API
payloads are therefore not identical. API data and chart caches were warmed:
this measures retrieval of a static analysis snapshot, not model fitting,
continuous ingestion, or live-stream prediction speed.

## Actual results

The aggregate rows from the original Locust final stats CSVs (not intermediate
console rows) are shown below. Locust percentile values are approximations.

| Condition | V1 requests | V2 requests | V1 RPS | V2 RPS | V1 failures | V2 failures |
|---|---:|---:|---:|---:|---:|---:|
| Paced | 260 | 274 | 8.96 | 9.24 | 0 | 0 |
| No wait | 2,155 | 1,877 | 72.70 | 63.41 | 0 | 0 |

| Condition | Version | Mean (ms) | Median (ms) | P95 (ms) | P99 (ms) | Max (ms) |
|---|---|---:|---:|---:|---:|---:|
| Paced | V1 | 158.2 | 150 | 250 | 340 | 346.4 |
| Paced | V2 | 160.1 | 150 | 260 | 360 | 370.7 |
| No wait | V1 | 258.1 | 220 | 570 | 780 | 960.0 |
| No wait | V2 | 296.4 | 280 | 560 | 770 | 1,023.3 |

Both paced runs were similar. Under no-wait load the V2 measured throughput
was 12.8% lower, its mean end-to-end latency was 14.8% higher, and measured
P95 latency was 1.8% lower. Single repetitions cannot establish whether the
small tail-latency differences are systematic. The 0% observed failure
fraction is only for these requests and is not a reliability guarantee.

## Response-size trade-off

| Endpoint | V1 mean response bytes | V2 mean response bytes |
|---|---:|---:|
| Health | 93 | 93 |
| Anomalies JSON | 1,295 | 8,946 |
| Chart PNG | 71,839 | 80,739 |
| All requests, no-wait aggregate | 15,411.5 | 22,319.6 |

The anomalies JSON was about 6.9× larger in V2. The actual random request
mix varied slightly between tests; aggregate V2 mean payload was 44.8%
larger in the no-wait runs. Larger payloads are a plausible contributor
to the end-to-end performance difference. CPU, RAM, network utilization,
and SSH overhead were not recorded separately, so this is not a causal claim.

## Interpretation and limitations

- The compute hosts were separated, addressing the same-laptop test concern.
- The old 690 RPS figure came from a different local configuration with
  500 rather than 20 no-wait users. It is not a matched performance comparator.
- The mobile WAN and SSH forwarding connection introduce latency, bandwidth
  constraints, encryption overhead, and possible multiplexing effects.
- No server-saturation point or definitive CPU/network bottleneck was measured.
- One short trial per condition is insufficient for a confidence interval
  or long-running production claim.
- Run-to-run differences in dependency versions are relevant when comparing
  the older original post or the separate synthetic accuracy benchmark;
  the V1 and V2 endpoints in this Azure benchmark used the same deployed process.

A more rigorous follow-up would use a private low-latency network between
independent hosts, repeated stepped no-wait runs, controlled payload
workloads, and CPU/RAM/network telemetry on both hosts. Use the same request
mix and worker count, and stop increasing concurrency if failure or latency
thresholds become unacceptable.

## Reproduction and evidence

Raw Locust CSVs (stats, history, failures, exceptions) are in
[`reports/independent_load_raw/`](../reports/independent_load_raw/). The
original uploaded ZIP also contains HTML reports for the paced tests. No
host addresses, SSH keys, raw server logs, or cloud credentials are included
in the public-facing artifacts.

The data-analysis script reproduces the chart and machine-readable metrics:

```bash
python scripts/analyze_load_results.py
```

See [independent_load_summary.json](../reports/independent_load_summary.json).
The original input ZIP SHA-256 was:
`1b405e3958c5bcb6ab489a88dabc0c1f166dfaf6fe2dc6429e8f76e1b03a3806`.
All four failures and exceptions CSVs contained headers only (no entries).

For the Azure test, Windows PowerShell opened a local SSH forwarding port
to the API VM. The controlled benchmark command pattern was:

```powershell
# The SSH tunnel and remote Uvicorn server must already be running.
$env:DETECTOR_VERSION = "v1" # or "v2"
# Paced: remove LOCUST_WAIT / leave it unset. No-wait: set it to "0".
$env:LOCUST_WAIT = "0"
python -m locust -f locustfile.py --headless -u 20 -r 5 -t 30s --host http://127.0.0.1:18000 --csv benchmark/v1-stress-20
```

The original accuracy comparison remains in
[`reports/evaluation.json`](../reports/evaluation.json). Its held-out
synthetic results and unlabelled real-log validation are different from
these API performance tests.
