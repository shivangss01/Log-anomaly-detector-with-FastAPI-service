# Log Anomaly Detector
![Tests](https://github.com/shivangss01/Log-anomaly-detector-with-FastAPI-service/actions/workflows/tests.yml/badge.svg)

An Isolation Forest-based anomaly detector for nginx access logs. It groups requests into one-minute windows, counts requests and 5xx errors per window, flags unusual minutes, and serves the results through a FastAPI service.

The project includes synthetic log generation with injected error spikes, so you can check that the detector catches them.

**Live demo:** https://log-anomaly-detector-with-fastapi-service.onrender.com/anomalies (also `/chart`)


## Version 2 — historical and contextual anomaly detection

The original V1 API remains available. V2 is a separate, backward-compatible
implementation with:

- Per-endpoint and all-service 5xx statistics, using explicit route prefixes
  rather than leaking arbitrary paths and query strings.
- Hour-of-day baselines from earlier traffic, with endpoint-wide fallback if
  there are fewer than 20 historical observed minutes for that hour.
- A minimum of 10 requests and 3 5xx errors per scope/minute; alerts require
  at least a five percentage-point increase over baseline and a standardized
  excess of at least four. A contextual Isolation Forest flags outliers,
  with a severe deviation override at six. These are configurable modeling
  assumptions, not calibrated production guarantees.
- Historical reference and scoring windows cannot overlap. No model training
  uses the held-out scoring rows. Global and endpoint alert rows are
  deduplicated for minute-level evaluation.
- Common, combined and combined-plus-XFF access log input; timezone-aware
  bucketing and local hour context.
- New FastAPI endpoints: `/v2/anomalies`, `/v2/summary`, `/v2/chart`.

### Quick start (Windows PowerShell)

```powershell
python -m pip install -r requirements-dev.txt
python generate_logs.py
python -m uvicorn main:app --reload
```

Browse http://127.0.0.1:8000/v2/anomalies or
http://127.0.0.1:8000/v2/chart. The default demo calibrates on the first 25%
of observed minutes (60) and scores the remaining 180. It assumes that
calibration interval is representative and mostly normal. For real traffic,
use a separate historical file with sufficient coverage:

```powershell
$env:V2_REFERENCE_LOG = "C:\logs\reference.log"
$env:V2_LOG_PATH = "C:\logs\target.log"
$env:V2_TIMEZONE = "Asia/Kolkata"
$env:V2_ROUTES = "/,/login,/api/users,/api/orders,/static,/api"
$env:V2_MIN_REQUESTS = "10"
python -m uvicorn main:app --reload
```

Prefix rules use the longest matching route; unmatched paths group as
`__other__`. The all-service scope is `__all__`. Missing minutes are not
silently treated as normal. Under-supported scopes result in no alert.
The service is a cached, batch snapshot; restart after changing input data
or environment variables. It is not streaming monitoring or a complete
production deployment. Only serve anonymized synthetic output publicly;
protect real-log deployments behind network/application authentication.

### Verified results (V2 branch)

Run `python generate_logs.py`, `python evaluate_v2.py`, then
`python -m pytest -q` to reproduce.

| Scenario | Metrics | V1 | V2 |
|---|---|---:|---:|
| Original published evaluation (V1 fits evaluation data) | Detected / false alarms | 8/8, 4 | — |
| Original 240-minute log, both trained on independent prior synthetic reference | Detected / false alarms | 8/8, 8 | 8/8, 0 |
| New day/night benchmark (3 days reference; 1 day test) | Detected / false alarms | 8/8, 63 | 8/8, 3 |
| Night subset of day/night benchmark | Detected / false alarms | 4/4, 27 | 4/4, 0 |

Matched day/night precision improved from 11.3% to 72.7%, and recall remained
100% on the eight injected minutes. Results are fixed-seed synthetic
benchmarks, not a guarantee of real-world performance. The original V1 post
and chronological V1 measurements are deliberately distinguished.

![Comparison of held-out synthetic results](reports/comparison.png)

The V2 parser also processed 13,196 requests from publicly available
anonymized real Nginx logs (99.30% of input lines). Real alert counts are
74 V1 versus 1 V2; no ground-truth incident labels are available and
low-traffic rows often cannot be scored. See [real-data provenance and
reproduction](docs/REAL_DATA.md) and [machine-readable metrics](reports/evaluation.json).

### Independent-machine load test (18 Dec 2026)

FastAPI ran on an Azure Standard_D2as_v4 VM (2 vCPU, 8 GiB) with one
Uvicorn worker; Locust ran on a separate Windows laptop through a mobile
hotspot and SSH tunnel. Four 30-second runs with 20 users completed
**4,566 requests with zero recorded failures**.

| Workload | V1 RPS | V2 RPS | V1 mean (ms) | V2 mean (ms) |
|---|---:|---:|---:|---:|
| Paced | 8.96 | 9.24 | 158.2 | 160.1 |
| No wait | 72.70 | 63.41 | 258.1 | 296.4 |

The richer V2 anomalies JSON was about 6.9× larger than V1's. These are
short, warmed end-to-end measurements with different response payloads, not
a saturation test or a capacity ceiling. The old same-laptop 690 RPS result
used a different setup and 500 users; no apples-to-apples comparison is
claimed. Host/network utilization was not recorded during these four
initial runs; the subsequent staged experiment records it.

![Independent load test](reports/independent_load_comparison.png)

See [the measured load-test report](docs/INDEPENDENT_LOAD_BENCHMARK.md),
[raw CSV results](reports/independent_load_raw/), and
[the two-machine procedure for future monitoring and stepped tests](docs/TWO_MACHINE_LOAD_TEST.md).


### Staged independent load test and telemetry (18 Dec 2026)

A follow-up experiment completed **45,780 requests across 12 trials with
zero recorded request failures**. The no-wait load was stepped through
20, 50, 100 and 200 users, with two repetitions per passing level and a
2-second P95 guardrail. A 500-user stage was planned but not attempted
after both versions exceeded the threshold.

| Concurrent users | V1 mean RPS | V1 P95 range | V2 mean RPS | V2 P95 range |
|---:|---:|---:|---:|---:|
| 20 | 97.03 | 350–470 ms | 81.55 | 430–480 ms |
| 50 | 80.86 | 960–1,700 ms | 49.98 | 1,300–1,800 ms |
| 100 | 100.75 | 1,700–1,800 ms | 53.98 (one run) | 3,400 ms — stopped |
| 200 | 112.92 (one run) | 3,100 ms — stopped | Not run | — |
| 500 | Not run | — | Not run | — |

V1 passed the chosen guardrail at 100 users in both repetitions; V2
passed at 50 users in both repetitions. These are measured results for
the tested mobile hotspot + SSH path, not an isolated server SLO or
capacity ceiling.

![Staged load and resource comparison](reports/staged_load_comparison.png)

At the guardrail violations, mean VM CPU was only 10.7% (V2 at 100 users)
and 15.3% (V1 at 200 users), with over 6.9 GiB available RAM and no swap.
This argues against sustained VM compute exhaustion. Variable delivery
through the network/tunnel and larger V2 payloads are plausible contributors,
but no causal bottleneck is claimed. The Windows Locust per-process sampler
likely observed the launcher instead of its child, so load-generator
saturation cannot be conclusively excluded.

See [the staged report](docs/STAGED_LOAD_BENCHMARK.md),
[raw CSVs and manifest](reports/staged_load_raw/),
[verified machine-readable analysis](reports/staged_load_summary.json),
and reproduce with `python scripts/analyze_staged_load.py`.
The runner is `scripts/run_staged_benchmark.py` and only runs against an
already-authorized VM.


## Note on first load

The live demo runs on Render's free tier, which sleeps after a period of inactivity. The first request may take 30 to 60 seconds while the service starts. Later requests respond quickly.

## How it works

1. **Parse:** `parser.py` reads each nginx access log line into timestamp, method, path, status, and size.
2. **Aggregate:** `features.py` counts total requests, 5xx errors, and the error rate for each minute.
3. **Detect:** `detect.py` trains an Isolation Forest on those per-minute features and flags the outliers.
4. **Serve:** `main.py` exposes the results through a FastAPI service. `plot.py` draws the error-rate chart with anomalies marked.

## Project structure

```
log-anomaly-detector/
├── generate_logs.py   # creates a synthetic nginx log with known error spikes
├── parser.py          # parses log lines into structured records
├── features.py        # per-minute request and 5xx counts
├── detect.py          # Isolation Forest anomaly detection
├── plot.py            # saves the error-rate chart
├── main.py            # FastAPI app
├── test_project.py    # pytest test suite
├── locustfile.py      # Locust load test
├── pytest.ini         # pytest configuration
├── requirements.txt
├── Dockerfile
└── .gitignore
```

## Run locally

```bash
pip install -r requirements.txt
python generate_logs.py
uvicorn main:app --reload
```

Then open:
- `http://127.0.0.1:8000/anomalies` for flagged minutes as JSON
- `http://127.0.0.1:8000/chart` for the error-rate chart

## Run with Docker

```bash
docker build -t log-anomaly-detector .
docker run -p 8000:8000 log-anomaly-detector
```

The Dockerfile generates the synthetic log during the build, so the image runs without any extra files.

## API

| Endpoint | Description |
| --- | --- |
| `GET /` | Health check and list of endpoints |
| `GET /anomalies` | Flagged minutes as JSON, sorted by anomaly score |
| `GET /chart` | Error-rate chart with anomalies marked, as PNG |

Example response from `/anomalies`:

```json
{
  "total_minutes": 240,
  "flagged_count": 12,
  "anomalies": [
    {
      "minute": "2026-11-04T11:01:00+00:00",
      "requests": 50,
      "errors_5xx": 39,
      "error_rate": 0.78,
      "score": -0.1289
    }
  ]
}
```

## Results on synthetic data

The generator injects two spikes: 11:00 to 11:04 at a 60% 5xx rate, and 12:30 to 12:32 at 80%. The detector flags all 8 spike minutes, with 4 false alarms on normal traffic.

## Testing

### Unit and API tests (pytest)

16 tests cover the parser, feature counting, detectors, historical context, traffic thresholds and API endpoints. All pass.

```bash
pip install pytest httpx
python -m pytest -v
```

### Load tests (Locust)

Run against the local server (`uvicorn main:app`), using the same laptop for the server and the load generator. Each row is one 1-minute run.

| Users | Wait between requests | Requests | Failures | Median | 95th % | Throughput |
|---|---|---|---|---|---|---|
| 50 | 1 to 3 s | 1,412 | 0 | 9 ms | 25 ms | ~24 req/s |
| 200 | 1 to 3 s | 5,563 | 0 | 8 ms | 27 ms | ~93 req/s |
| 500 | none | 41,196 | 0 | 450 ms | 1,800 ms | ~690 req/s |

The 50 and 200 user runs are client-limited: the wait time caps throughput, so they don't show the server's limit. The 500-user run has no wait time and measured around 690 req/s on the original co-located setup. It is not an isolated server saturation measurement; Locust shares the laptop CPU. See the separate-machine benchmarks above.

```bash
# default (1 to 3 second wait)
python -m locust -f locustfile.py --headless -u 200 -r 20 -t 1m --host http://127.0.0.1:8000

# no wait, to find the ceiling (PowerShell)
$env:LOCUST_WAIT="0"
python -m locust -f locustfile.py --headless -u 500 -r 50 -t 1m --host http://127.0.0.1:8000
```

## Tech stack

Python, pandas, scikit-learn, matplotlib, FastAPI, Uvicorn, Docker, pytest, Locust.
