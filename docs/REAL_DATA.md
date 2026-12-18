# Public real traffic validation

Data source: Cloud and Distributed Systems Laboratory (CDSL),
[website-access-logs-public](https://github.com/cdsl-research/website-access-logs-public).
The dataset README documents anonymized IP addresses and Nginx combined access
logs. The selected service is the academic paper search service, Doktor.

Pinned commit: `0a6b6a3bf8500e0735b73be6b023b5e8072bfe7e`.

Eight daily backup files under `202601/log-backup-*/access.doktor.log.1`
were selected in chronological order (January 1–8 backup dates). The first six
files train V1 and V2; the last two are held out. The exact paths are listed
in `scripts/fetch_real_logs.py`. The actual time boundaries are included in
`reports/evaluation.json`. Local context timezone: Asia/Tokyo. All timestamps
are stored in UTC. Only configured route prefixes and aggregate counts appear
in project outputs: no raw logs are included.

Run:

```powershell
python scripts/fetch_real_logs.py
python generate_logs.py
python evaluate_v2.py --real-reference ../log-anomaly-real-input/reference.log --real-target ../log-anomaly-real-input/target.log --timezone Asia/Tokyo
```

Reference: 9,034 parsed requests; 70 skipped lines.
Held-out: 4,162 parsed requests; 23 skipped lines.
Total: 13,196 parsed of 13,289 input lines (99.30%).

V1 produced 74 alert minutes; V2 produced 1 alert minute (two scope alerts).
The data is unlabelled and mostly low-volume. V2 applied its configured
minimum-requests gate to 2,582 of the 2,670 endpoint/global evaluation rows.
Fewer alerts do not necessarily mean more accuracy: some incidents in
low-traffic routes may be missed, and no real-world precision or recall
can be estimated from this dataset without incident labels.
