# Two-machine performance benchmark — extended test procedure

A short independent Azure/laptop benchmark has been executed; see
[actual results](INDEPENDENT_LOAD_BENCHMARK.md). The longer monitored
steps below are a future capacity and bottleneck-isolation experiment.

The published V1 test used one laptop for Locust and Uvicorn. It provides a
same-machine throughput measurement, not an API ceiling. This procedure
keeps the load generator off the API host. The local smoke test is not this test.

## 1. API host (machine A)

Use a machine you control, ideally on a private LAN with the second machine.
Do not run this load against the public free-tier demo or any shared or
third-party service without explicit authorization and provider permission.
Use only non-sensitive synthetic logs, because these demo endpoints are
unauthenticated.

From the project directory (PowerShell or Bash):

```text
python -m pip install -r requirements.txt
python generate_logs.py
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1
```

Find the private LAN IP using `ipconfig` (Windows) or `ip addr` (Linux).
Restrict the firewall to machine B, port 8000; do not open the port publicly.
Record CPU model, RAM, OS, versions, worker count, and whether containers
or VMs share physical hardware.

## 2. Load generator (machine B)

Use a physically distinct host; download this branch or extract the same
version of the project. Set the server's **private** LAN IP and verify access.
PowerShell:

```powershell
python -m pip install -r requirements-dev.txt
$server = "http://192.168.1.100:8000" # replace with machine A private IP
Invoke-RestMethod "$server/"
Invoke-RestMethod "$server/anomalies"
Invoke-WebRequest "$server/chart" -OutFile warm-v1.png
Invoke-RestMethod "$server/v2/anomalies"
Invoke-WebRequest "$server/v2/chart" -OutFile warm-v2.png
New-Item -ItemType Directory -Force benchmark | Out-Null
$env:LOCUST_WAIT = "0"
$env:DETECTOR_VERSION = "v1"
python -m locust -f locustfile.py --headless -u 20 -r 5 -t 1m --host $server --csv benchmark/v1-20 --html benchmark/v1-20.html
```

Start conservatively; only increase when failures, latency, and host resource
usage are acceptable. Repeat 50, 100, 200, then at most 500 users with the same
duration and spawn settings for V1 and V2. Repeat each run at least three times
and allow cooldown. The workloads have a 3:1:1 JSON/chart/health request mix,
so V2's larger response may legitimately change its throughput. Record
RPS, p50/p95/p99, error fraction, response size, CPU/RAM on BOTH hosts,
network details and whether Locust reports generator saturation.

Example, only after validating 20 users:

```powershell
$env:DETECTOR_VERSION = "v2"
python -m locust -f locustfile.py --headless -u 50 -r 10 -t 1m --host $server --csv benchmark/v2-50 --html benchmark/v2-50.html
```

Stop if failures or latency become unacceptable or either host is saturated.
Report the observed bottleneck and do not equate peak RPS with business capacity.
Locust on a second CPU does not rule out a network bottleneck. These are
warm cached snapshot API tests, not continuous parsing or model inference.
For a truly matched 500-user comparison with the earlier post, use no wait
and disclose the differences in machine, network, data, and API version.

## 3. What to return

- Locust CSV/HTML files from both versions, hardware/OS/worker details.
- CPU and memory observations/screenshots from both hosts.
- V1 and V2 response sizes; network and test duration.
- Note any failures, warnings, and exact testing commands.

Publish qualified measured RPS from completed runs; do not claim capacity or
a definitive bottleneck until the corresponding monitoring and stepped tests are complete.
