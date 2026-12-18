# Local HTTP / Locust smoke test

A short same-environment smoke test was executed on December 18, 2026 with
Python 3.12.16, FastAPI 0.141.1, Uvicorn 0.52.1 and Locust 2.48.0:
one Uvicorn worker, warmed original and V2 endpoints, 10 users, spawn 10/s,
8 seconds, default 1–3 second wait, 3:1:1 JSON/chart/health request mix.

All six endpoint checks returned HTTP 200.
V1: 46 requests, 0 failures; V2: 47 requests, 0 failures.
This verifies basic concurrency and routing only. The tiny sample, wait
interval, and same-host setup do not establish throughput capacity.
