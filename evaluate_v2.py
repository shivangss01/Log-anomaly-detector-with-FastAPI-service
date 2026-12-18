"""Reproducible V1 vs V2 evaluation; only aggregated data is exported.

Run after python generate_logs.py. Optional unlabelled real-log evaluation:
python evaluate_v2.py --real-reference REF.log --real-target TARGET.log --timezone Asia/Tokyo
"""
import argparse
import json
from pathlib import Path
from importlib.metadata import version

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from matplotlib import pyplot as plt
import matplotlib.dates as mdates

from detect import CONTAMINATION, FEATURE_COLUMNS, detect, ground_truth_minutes
from features import build_minute_features
from v2 import ALL, DEFAULT_ROUTES, Config, ContextDetector, endpoint_features, minute_predictions, chronological_split

OUT = Path("reports")
ROUTES = ("/", "/api/users", "/api/products", "/api/orders", "/login", "/static")


def metrics(flagged, truth, observed):
    flagged, truth, observed = set(flagged), set(truth), set(observed)
    assert flagged <= observed and truth <= observed
    tp, fp, fn = len(flagged & truth), len(flagged - truth), len(truth - flagged)
    tn = len(observed) - tp - fp - fn
    return dict(minutes=len(observed), tp=tp, fp=fp, fn=fn, tn=tn,
                precision=tp / (tp + fp) if tp + fp else None,
                recall=tp / (tp + fn) if tp + fn else None,
                f1=2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None)


def global_features(frame):
    return frame[frame.endpoint == ALL].set_index("minute").sort_index()[FEATURE_COLUMNS]


def v1_holdout(history, target):
    training, evaluation = global_features(history), global_features(target)
    forest = IsolationForest(contamination=CONTAMINATION, random_state=42)
    forest.fit(training)
    return set(evaluation.index[forest.predict(evaluation) == -1])


def synthetic_day(start, days, seed, legacy=False, inject=False):
    """Fixed-seed synthetic minute counts, separate historical and evaluation seeds.

    Legacy reference approximates V1's stationary normal generator independently.
    Context benchmark: per-route traffic, regular overnight elevation in error
    probability for login, and isolated low-volume probes.
    """
    rng = np.random.default_rng(seed)
    rows = []
    truth = set()
    start = pd.Timestamp(start)
    offsets = range(240 if legacy else 1440 * days)
    for offset in offsets:
        minute = start + pd.Timedelta(minutes=offset)
        hour = minute.hour
        night = hour < 6 or hour >= 22
        counts, errors = [], []
        total = max(1, int(rng.normal(60, 6))) if legacy else 0
        if legacy:
            route_counts = rng.multinomial(total, [1/6]*6)
        else:
            route_counts = rng.poisson(([9, 11, 12, 8, 5, 18] if night else [70, 45, 50, 38, 32, 85]))
        for i, endpoint in enumerate(ROUTES):
            n = int(route_counts[i])
            if not n:
                continue
            p = 0.01 if legacy else [0.005, 0.01, 0.01, 0.02, 0.16 if night else 0.02, 0.002][i]
            # Eight distinct held-out incident minutes; daytime and quiet-hour faults.
            # One endpoint only, so a global average may conceal the failure.
            if inject and ((135 <= offset < 139 and endpoint == "/api/products") or
                           (740 <= offset < 744 and endpoint == "/api/users")):
                n = max(n, 20)
                err = int(np.ceil(n * 0.7))
                truth.add(minute)
            else:
                err = int(rng.binomial(n, p))
            counts.append(n)
            errors.append(err)
            rows.append((minute, endpoint, n, err))
        # Low-volume route with some isolated failures: one request is not a
        # reliable error rate, even if it fails 100% of the time.
        if not legacy and offset % 17 == 0:
            n, err = 1, int(rng.random() < 0.12)
            counts.append(n)
            errors.append(err)
            rows.append((minute, "__other__", n, err))
        rows.append((minute, ALL, sum(counts), sum(errors)))
    frame = pd.DataFrame(rows, columns=["minute", "endpoint", "requests", "errors_5xx"])
    frame["hour"] = frame.minute.dt.hour
    frame["error_rate"] = frame.errors_5xx / frame.requests
    return frame, truth


def compare(history, target, truth):
    observed = set(target.minute)
    old = v1_holdout(history, target)
    result = ContextDetector().fit(history).predict(target)
    new = minute_predictions(result)
    night = {m for m in observed if m.hour < 6 or m.hour >= 22}
    return {
        "reference_minutes": int(history.minute.nunique()),
        "reference_end": history.minute.max().isoformat(),
        "evaluation_start": target.minute.min().isoformat(),
        "evaluation_end": target.minute.max().isoformat(),
        "v1_chronological": metrics(old, truth, observed),
        "v2_chronological": metrics(new, truth, observed),
        "v1_night": metrics(old & night, truth & night, night),
        "v2_night": metrics(new & night, truth & night, night),
        "v2_endpoint_alerts": int(result.is_anomaly.sum()),
        "v2_low_traffic_rows": int((result.decision == "low_traffic").sum()),
        "v2_insufficient_history_rows": int((result.decision == "insufficient_history").sum()),
        "v2_hourly_baseline_rows": int((result.baseline_source == "endpoint_hour").sum()),
    }, (old, new, result)


def plot_comparison(legacy, context, context_visual, truth, output):
    old, new, scored = context_visual
    fig, axes = plt.subplots(2, 2, figsize=(13, 8), constrained_layout=True)
    colors = ["#63738a", "#087f8c"]
    for ax, data, title in [(axes[0,0], legacy, "Original synthetic log • 240 minutes"),
                            (axes[0,1], context, "Day/night challenge • 1,440 minutes")]:
        metrics_names = ["Detected", "False alarms", "Missed"]
        vals = [[data[key][k] for k in ("tp", "fp", "fn")] for key in ("v1_chronological", "v2_chronological")]
        x = np.arange(3)
        for i, val in enumerate(vals):
            b = ax.bar(x + (i-0.5)*0.34, val, width=.34, color=colors[i], label=f"V{i+1}")
            ax.bar_label(b, padding=3, fontsize=9)
        ax.set_xticks(x, metrics_names)
        ax.set_title(title, loc="left", fontweight="bold")
        ax.set_ylabel("Minutes")
        ax.set_ylim(0, max(max(v) for v in vals)*1.25+1)
        ax.grid(axis="y", alpha=.2)
        ax.legend(frameon=False)
    ax = axes[1,0]
    login = scored[scored.endpoint == "/login"]
    ax.plot(login.minute, login.expected_error_rate*100, color="#087f8c", lw=2, label="Expected /login 5xx rate")
    ax.scatter(login.minute, login.error_rate*100, s=5, alpha=.15, color="#63738a", label="Observed /login 5xx")
    ax.set_title("Context matters: normal login errors at night", loc="left", fontweight="bold")
    ax.set_ylabel("5xx rate (%)")
    ax.legend(frameon=False, fontsize=8)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    ax.grid(alpha=.2)
    ax = axes[1,1]
    for i,(label,events,color) in enumerate([("Injected truth",truth,"#d97706"),("V1 alerts",old,colors[0]),("V2 alerts",new,colors[1])]):
        ax.scatter(sorted(events), [i]*len(events), marker="|", s=95, linewidth=1.8, color=color)
    ax.set_yticks([0,1,2], ["Injected truth", "V1 alerts", "V2 alerts"])
    ax.set_ylim(-.6,2.6)
    ax.set_xlim(scored.minute.min(), scored.minute.max())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    ax.set_title("Incident timing and false alarms", loc="left", fontweight="bold")
    ax.set_xlabel("Evaluation time (UTC)")
    ax.grid(axis="x", alpha=.2)
    fig.suptitle("Log Anomaly Detector • held-out synthetic evaluation", fontsize=18, fontweight="bold")
    fig.savefig(output,dpi=160)
    plt.close(fig)


def real_summary(reference_path, target_path, config):
    history = endpoint_features(reference_path, config)
    target = endpoint_features(target_path, config)
    result = ContextDetector(config).fit(history).predict(target)
    def file_stats(path, features):
        n = int(features.loc[features.endpoint == ALL, "requests"].sum())
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = sum(1 for _ in f)
        return {"input_lines": lines, "parsed_requests": n, "skipped_lines": lines-n,
                "observed_minutes": int(features.minute.nunique()),
                "start_utc": features.minute.min().isoformat(), "end_utc": features.minute.max().isoformat()}
    v1 = v1_holdout(history,target)
    return {"reference": file_stats(reference_path, history), "evaluation": file_stats(target_path,target),
            "timezone": config.timezone, "v1_alert_minutes": len(v1),
            "v2_alert_minutes": len(minute_predictions(result)), "v2_alert_rows": int(result.is_anomaly.sum()),
            "v2_decisions": {str(k):int(v) for k,v in result.decision.value_counts().items()},
            "v2_baseline_sources": {str(k):int(v) for k,v in result.baseline_source.value_counts().items()},
            "limitation": "Unlabelled real traffic: alert counts are not false-positive or accuracy measurements."}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--legacy-log", default="access.log")
    p.add_argument("--real-reference")
    p.add_argument("--real-target")
    p.add_argument("--timezone", default="UTC")
    p.add_argument("--output", type=Path, default=OUT / "reproduced", help="Output folder; use reports to refresh checked-in results")
    args = p.parse_args()
    if bool(args.real_reference) != bool(args.real_target):
        p.error("Provide both real-log inputs, or neither")
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    legacy = endpoint_features(args.legacy_log)
    truth = ground_truth_minutes()
    v1_result = detect(build_minute_features(args.legacy_log))
    reference, _ = synthetic_day("2026-11-03T10:00:00Z", 1, seed=109, legacy=True)
    legacy_comparison, _ = compare(reference, legacy, truth)
    legacy_comparison["v1_original_fit_on_evaluation"] = metrics(v1_result.index[v1_result.is_anomaly], truth, v1_result.index)
    history, _ = synthetic_day("2026-10-01T00:00:00Z", 3, seed=2026)
    target, context_truth = synthetic_day("2026-10-04T00:00:00Z", 1, seed=2027, inject=True)
    context, visual = compare(history,target,context_truth)
    report = {"method": "Time-ordered independent reference, same test minutes for V1 and V2. Original V1 result separately reproduced.",
              "versions": {p:version(p) for p in ["numpy","pandas","scikit-learn","matplotlib"]},
              "legacy_synthetic": legacy_comparison, "day_night_synthetic": context}
    if args.real_reference:
        report["real_logs_unlabelled"] = real_summary(args.real_reference,args.real_target,Config(timezone=args.timezone))
    (out / "evaluation.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    plot_comparison(legacy_comparison,context,visual,context_truth, out / "comparison.png")
    print(json.dumps(report,indent=2))


if __name__ == "__main__":
    main()
