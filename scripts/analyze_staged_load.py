"""Validate, summarize, and visualize the captured independent staged trial.

Run from the repository root:
  python scripts/analyze_staged_load.py
No requests are generated. Telemetry uses a trimmed approximate steady-state
window (start + estimated ramp + 2 sec; end - 2 sec), not a synchronized
server-side trace. RPS and p95 are Locust's final post-reset stats.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean
import math

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.lines import Line2D
import numpy as np

VM_FIELDS = (
    "cpu_total_pct", "cpu_max_core_pct", "cpu_steal_pct",
    "ram_available_mib", "swap_used_mib", "rx_mbps", "tx_mbps",
    "uvicorn_cpu_pct_one_core", "uvicorn_rss_mib",
    "uvicorn_process_count", "sshd_cpu_pct_one_core",
)
CLIENT_FIELDS = (
    "cpu_total_pct", "cpu_max_core_pct", "ram_available_mib",
    "rx_mbps", "tx_mbps", "locust_cpu_pct_one_core", "locust_rss_mib",
    "ssh_cpu_pct_one_core", "ssh_rss_mib",
)

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def summarize_samples(rows, fields, start, end):
    window = [row for row in rows if start <= float(row["epoch_utc"]) <= end]
    if not window:
        raise ValueError("No telemetry in run window")
    values = {}
    for field in fields:
        v = np.array([float(row[field]) for row in window])
        if not np.all(np.isfinite(v)):
            raise ValueError(f"Non-finite samples for {field}")
        values[field] = {"mean": float(v.mean()), "min": float(v.min()),
                         "p95": float(np.percentile(v,95)), "max": float(v.max())}
    return {"samples": len(window), "fields": values}

def load(source):
    manifest = json.loads((source/"manifest.json").read_text(encoding="utf-8-sig"))
    server = read_csv(source/"vm_telemetry.csv")
    runs = []
    for item in manifest["runs"]:
        label = item["label"]
        rows = read_csv(source/f"{label}_stats.csv")
        ag, = [r for r in rows if r["Name"] == "Aggregated"]
        endpoints = [r for r in rows if r["Name"] != "Aggregated"]
        assert int(ag["Request Count"]) == sum(int(r["Request Count"]) for r in endpoints) == item["requests"]
        assert int(ag["Failure Count"]) == sum(int(r["Failure Count"]) for r in endpoints) == item["failures"]
        for manifest_name,csv_name in (("rps","Requests/s"),("p95_ms","95%"),("mean_ms","Average Response Time")):
            assert math.isclose(item[manifest_name],float(ag[csv_name]),rel_tol=1e-9)
        hist = read_csv(source/f"{label}_stats_history.csv")
        assert max(int(r["User Count"]) for r in hist) == item["users"] == item["max_users_seen"]
        failure_log = read_csv(source/f"{label}_failures.csv")
        exceptions = read_csv(source/f"{label}_exceptions.csv")
        assert not failure_log and not exceptions and item["failures"] == 0
        start = item["start_epoch_utc"] + item["estimated_ramp_seconds"] + 2
        end = item["end_epoch_utc"] - 2
        payload = float(ag["Average Content Size"])
        run = dict(item)
        run.update(mean_response_bytes=payload, application_response_mbps=payload*item["rps"]*8/1e6,
                   endpoint_mix={r["Name"]:{"request_count":int(r["Request Count"]),
                                              "response_bytes":float(r["Average Content Size"]),
                                              "p95_ms":float(r["95%"])} for r in endpoints},
                   server=summarize_samples(server,VM_FIELDS,start,end),
                   client=summarize_samples(read_csv(source/f"{label}_client.csv"),CLIENT_FIELDS,start,end))
        expected_guard = (item["p95_ms"]>=manifest["max_p95_ms"] or
                          item["failure_pct"]>=manifest["max_failure_pct"])
        assert bool(item["stop_reason"]) == expected_guard
        runs.append(run)
    groups = defaultdict(list)
    for run in runs:
        groups[run["version"],run["users"]].append(run)
    stages=[]
    for (version,users),rs in sorted(groups.items(),key=lambda x:(x[0][1],x[0][0])):
        stage={"version":version,"users":users,"n":len(rs),
               "requests":sum(r["requests"] for r in rs),"failures":sum(r["failures"] for r in rs),
               "all_pass":all(r["stop_reason"] is None for r in rs)}
        for key in ["rps","p95_ms","mean_ms","mean_response_bytes","application_response_mbps"]:
            v=[r[key] for r in rs]
            stage[key]={"mean":mean(v),"min":min(v),"max":max(v)}
        stages.append(stage)
    return {
        "source":"staged-20261218-104909.zip",
        "source_zip_sha256":"ba21a19edb35cbe94f3a5b63fb4f31a688da90492e0e6a06282baf5e528a42de",
        "method":{key:value for key,value in manifest.items() if key not in ("runs","skipped")},
        "telemetry_window":"Approximate steady state: client process launch timestamp + estimated ramp + 2 seconds through run end - 2 seconds; host clocks not independently synchronized.",
        "limitations":[
            "Mobile WAN and a single SSH forwarding transport remain in the end-to-end path; no direct RTT, packet loss, controlled bandwidth or second low-latency network.",
            "Linux collector sums non-loopback interfaces: synthetic and accelerated/VF interfaces may double count; VM tx/rx are not physical link utilization.",
            "Windows Locust process sampler reported 0% CPU and about 4 MiB RSS; it probably observed the Windows venv launcher rather than its child. Per-process client CPU cannot exclude load-generator limits.",
            "Two repetitions at successful levels; first guardrail violation stops further runs of that version. 500 not run. Not a capacity ceiling or production SLO.",
            "V1 and V2 have distinct payloads; weighted request mix varied slightly. Cached snapshot retrieval, not live inference.",
            "One-second host samples and approximate clock alignment may miss short spikes; low CPU/RAM does not rule out application serialization, I/O or internal queueing.",
        ],
        "runs":runs,"stages":stages,"skipped":manifest["skipped"],
        "vm_telemetry_samples":len(server),
        "total_requests":sum(r["requests"] for r in runs),
        "total_failures":sum(r["failures"] for r in runs),
        "guardrail_runs":[r["label"] for r in runs if r["stop_reason"]],
        "highest_repeated_passing_users":{v:max(s["users"] for s in stages if s["version"]==v and s["n"]==manifest["repeats"] and s["all_pass"]) for v in ("v1","v2")},
        "not_attempted_stages":[u for u in manifest["stages"] if not any(r["users"]==u for r in runs)]
    }

def plot(data, dest):
    rs=data["runs"]; stages=data["stages"]
    colors={"v1":"#536D88","v2":"#007F84"}
    fig,ax=plt.subplots(2,2,figsize=(14,8.6),facecolor="#F5F7FA")
    fig.subplots_adjust(left=.09,right=.96,bottom=.15,top=.79,wspace=.30,hspace=.52)
    for a in ax.flat:
        a.set_facecolor("#F5F7FA"); a.spines[["right","top"]].set_visible(False)
        a.grid(axis="y",color="#9AAABD",alpha=.20); a.set_axisbelow(True)
        a.tick_params(labelsize=10,labelcolor="#43556B")
    xvals=[20,50,100,200,500]
    xpos={u:i for i,u in enumerate(xvals)}
    legends=[Line2D([0],[0],marker="o",linestyle="",color=colors[v],label=v.upper(),markersize=7) for v in ("v1","v2")]
    legends.append(Line2D([0],[0],marker="X",linestyle="",color="#BC4B45",label="Guardrail triggered",markersize=8))
    def stage_panel(a,k,title,units):
        for s in stages:
            v=s["version"]; x=xpos[s["users"]]+(-.11 if v=="v1" else .11)
            vals=[r[k] for r in rs if r["version"]==v and r["users"]==s["users"]]
            a.plot([x,x],[min(vals),max(vals)],color=colors[v],lw=2,alpha=.55)
            for idx,r in enumerate([r for r in rs if r["version"]==v and r["users"]==s["users"]]):
                offset=(-.024 if idx==0 else .024) if len(vals)>1 else 0
                a.scatter(x+offset,r[k],s=52 if r["stop_reason"] else 34,marker="X" if r["stop_reason"] else "o",
                          color="#BC4B45" if r["stop_reason"] else colors[v],zorder=4)
            a.scatter(x,s[k]["mean"],marker="_",s=190,color=colors[v],zorder=5)
        a.set_xticks(range(len(xvals)),[str(x) for x in xvals]); a.set_xlim(-.45,4.45)
        a.set_xlabel("Concurrent users"); a.set_ylabel(units)
        a.set_ylim(bottom=0); a.set_title(title,loc="left",fontsize=14,fontweight="bold",pad=10)
        a.text(4,.06,"Not run",transform=a.get_xaxis_transform(),ha="center",fontsize=9,color="#65778C")
    stage_panel(ax[0,0],"rps","Throughput by user load","Requests / second")
    stage_panel(ax[0,1],"p95_ms","Tail latency by user load","P95 response time (ms)")
    ax[0,1].axhline(2000,color="#BC4B45",ls="--",lw=1.25)
    ax[0,1].text(3.95,2050,"2,000 ms limit",ha="right",va="bottom",color="#BC4B45",fontsize=9)
    # Guardrail runs plus last repeated passing stages; mean and peak CPU from per-host samples.
    stops=[r for r in rs if r["stop_reason"]]
    labels=[f"{r['version'].upper()} · {r['users']} users" for r in stops]
    a=ax[1,0]; x=np.arange(len(stops)); w=.32
    for i,(k,title,color) in enumerate((("cpu_total_pct","VM total CPU","#536D88"),("uvicorn_cpu_pct_one_core","Uvicorn CPU (1 core)","#007F84"))):
        vals=[r["server"]["fields"][k]["mean"] for r in stops]
        peaks=[r["server"]["fields"][k]["max"] for r in stops]
        b=a.bar(x+(i-.5)*w,vals,w,color=color,label=title,zorder=3)
        a.errorbar(x+(i-.5)*w,vals,yerr=[np.zeros(len(vals)),np.array(peaks)-vals],fmt="none",ecolor=color,capsize=3,zorder=4)
        a.bar_label(b,labels=[f"{v:.1f}%" for v in vals],padding=3,fontsize=9,color="#162C42")
    a.set_xticks(x,labels); a.set_ylim(0,100); a.set_ylabel("CPU utilization (%)")
    a.set_title("CPU at guardrail violations",loc="left",fontsize=14,fontweight="bold",pad=10)
    a.legend(frameon=False,loc="upper left",fontsize=9)
    a.text(.98,.92,"Bars = mean; whiskers = sample max",transform=a.transAxes,ha="right",va="top",fontsize=8,color="#43556B")
    a=ax[1,1]
    for r in rs:
        a.scatter(r["application_response_mbps"],r["p95_ms"],s=75 if r["stop_reason"] else 42,
                  color="#BC4B45" if r["stop_reason"] else colors[r["version"]],
                  marker="X" if r["stop_reason"] else "o",zorder=3)
    for r in stops:
        a.annotate(f"{r['version'].upper()} {r['users']}",(r["application_response_mbps"],r["p95_ms"]),xytext=(5,7),textcoords="offset points",fontsize=9)
    a.axhline(2000,color="#BC4B45",ls="--",lw=1)
    a.set_ylim(0,3850);a.set_xlim(0,16);a.set_ylabel("P95 response time (ms)");a.set_xlabel("Mean application response data rate (Mbit/s)")
    a.set_title("Payload delivery vs. latency",loc="left",fontsize=14,fontweight="bold",pad=10)
    fig.text(.09,.94,"Staged Azure API benchmark | V1 vs. V2",fontsize=23,fontweight="bold",color="#172A40")
    fig.text(.09,.89,f"{data['total_requests']:,} recorded requests • {data['total_failures']} failures • 12 runs • 2-second P95 guardrail",fontsize=13,color="#007F84")
    fig.legend(handles=legends,loc="upper left",bbox_to_anchor=(.083,.856),ncol=3,frameon=False,fontsize=10)
    fig.text(.09,.088,"Dots = individual runs; short horizontal marks = mean across available trials. Stages stopped after the first guardrail violation.",fontsize=9,color="#43556B")
    fig.text(.09,.057,"Azure 2-vCPU VM, one Uvicorn worker; separate laptop over mobile WAN + SSH. These are end-to-end measurements, not server capacity.",fontsize=9,color="#43556B")
    fig.savefig(dest,dpi=180,facecolor=fig.get_facecolor())
    plt.close(fig)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,default=Path("reports/staged_load_raw"))
    p.add_argument("--output",type=Path,default=Path("reports"))
    a=p.parse_args(); a.output.mkdir(parents=True,exist_ok=True)
    data=load(a.source)
    (a.output/"staged_load_summary.json").write_text(json.dumps(data,indent=2)+"\n")
    plot(data,a.output/"staged_load_comparison.png")
    print(f"Validated {len(data['runs'])} runs, {data['total_requests']:,} requests, {data['total_failures']} failures.")
    print("Highest repeated passing stages:",data["highest_repeated_passing_users"])
    print("Guardrail runs:",data["guardrail_runs"])

if __name__=="__main__":
    main()
