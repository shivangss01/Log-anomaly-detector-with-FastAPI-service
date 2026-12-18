"""Contextual 5xx anomaly detection on chronological, disjoint reference and scoring windows.

The baseline is fitted on historical traffic supplied by the operator, not on
the observations being evaluated. Alerts are intentionally conservative:
Isolation Forest ranks contextual outliers; an evidence gate requires enough
requests, errors and deviation from the historical 5xx rate.
"""
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from datetime import timezone

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from parser import parse_file

ALL = "__all__"
OTHER = "__other__"
DEFAULT_ROUTES = ("/api/users", "/api/products", "/api/orders", "/login", "/static", "/api", "/")
MODEL_COLUMNS = ["volume_ratio", "error_z"]


@dataclass(frozen=True)
class Config:
    timezone: str = "UTC"
    routes: tuple[str, ...] = DEFAULT_ROUTES
    min_requests: int = 10
    min_errors: int = 3
    min_history_minutes: int = 20
    min_rate_increase: float = 0.05
    z_threshold: float = 4.0
    severe_z: float = 6.0

    def __post_init__(self):
        ZoneInfo(self.timezone)
        if min(self.min_requests, self.min_errors, self.min_history_minutes) < 1:
            raise ValueError("Minimum counts must be positive")
        if not 0 <= self.min_rate_increase <= 1 or not 0 < self.z_threshold <= self.severe_z:
            raise ValueError("Invalid rate/z thresholds")
        if not self.routes or any(not r.startswith("/") or "?" in r or "#" in r for r in self.routes):
            raise ValueError("Routes must be explicit path prefixes, without query or fragment")


def endpoint_for(target, routes=DEFAULT_ROUTES):
    """Group only allowlisted routes; never emit arbitrary targets/query strings."""
    try:
        path = urlsplit(target).path
    except ValueError:
        return OTHER
    for route in sorted(routes, key=len, reverse=True):
        route = route.rstrip("/") or "/"
        if path == route or (route != "/" and path.startswith(route + "/")):
            return route
    return OTHER


def endpoint_features(log_path: str | Path, config=Config()):
    """Stream log records and bucket each observed minute in UTC.

    Each request contributes to its configured endpoint and an all-service row.
    Empty minutes aren't inferred to be healthy; missing logs need uptime telemetry.
    """
    buckets = defaultdict(lambda: [0, 0])
    for record in parse_file(log_path):
        minute = record["timestamp"].astimezone(timezone.utc).replace(second=0, microsecond=0)
        endpoint = endpoint_for(record["path"], config.routes)
        failed = 500 <= record["status"] < 600
        for scope in (ALL, endpoint):
            row = buckets[(minute, scope)]
            row[0] += 1
            row[1] += int(failed)
    if not buckets:
        raise ValueError("No parseable log records found")
    result = pd.DataFrame(
        [(minute, endpoint, req, err) for (minute, endpoint), (req, err) in buckets.items()],
        columns=["minute", "endpoint", "requests", "errors_5xx"],
    ).sort_values(["minute", "endpoint"]).reset_index(drop=True)
    result["error_rate"] = result.errors_5xx / result.requests
    result["hour"] = result.minute.dt.tz_convert(ZoneInfo(config.timezone)).dt.hour
    return result


def chronological_split(features, fraction=0.25):
    """First fraction of *unique observed minutes* is historical calibration."""
    minutes = sorted(features.minute.unique())
    if not 0 < fraction < 1 or len(minutes) < 2:
        raise ValueError("Need at least two minutes and a split strictly between 0 and 1")
    cutoff = minutes[max(1, min(len(minutes) - 1, int(len(minutes) * fraction)))]
    return features[features.minute < cutoff].copy(), features[features.minute >= cutoff].copy()


class ContextDetector:
    def __init__(self, config=Config()):
        self.config = config
        self.baselines = {}
        self.model = None
        self.reference_end = None

    @staticmethod
    def _stats(group):
        # Jeffreys smoothing prevents a zero expected variance for all-success history.
        p = (group.errors_5xx.sum() + 0.5) / (group.requests.sum() + 1)
        return float(p), float(group.requests.median()), len(group)

    def _contextualize(self, frame):
        rows = []
        for row in frame.itertuples(index=False):
            hourly = self.baselines.get((row.endpoint, row.hour))
            pooled = self.baselines.get((row.endpoint, None))
            baseline = hourly if hourly and hourly[2] >= self.config.min_history_minutes else pooled
            enough = baseline is not None and baseline[2] >= self.config.min_history_minutes
            if not enough:
                rows.append((np.nan, np.nan, np.nan, "insufficient_history", 0))
                continue
            p, median, windows = baseline
            variance = max(row.requests * p * (1 - p), 1.0)
            z = (row.errors_5xx - row.requests * p) / np.sqrt(variance)
            rows.append((p, np.log((row.requests + 1) / (median + 1)), z,
                         "endpoint_hour" if baseline is hourly else "endpoint_pooled", windows))
        result = frame.copy()
        result[["expected_error_rate", "volume_ratio", "error_z", "baseline_source", "history_minutes"]] = pd.DataFrame(
            rows, index=frame.index
        )
        return result

    def fit(self, history):
        if history.empty:
            raise ValueError("Reference data is empty")
        self.reference_end = history.minute.max()
        self.baselines = {}
        for key, group in history.groupby(["endpoint", "hour"]):
            self.baselines[key] = self._stats(group)
        for endpoint, group in history.groupby("endpoint"):
            self.baselines[(endpoint, None)] = self._stats(group)
        train = self._contextualize(history)
        train = train[(train.baseline_source != "insufficient_history") & (train.requests >= self.config.min_requests)]
        if len(train) < self.config.min_history_minutes:
            raise ValueError("Insufficient reference traffic to fit; provide more historical logs")
        self.model = IsolationForest(n_estimators=100, contamination="auto", random_state=42, n_jobs=1)
        self.model.fit(train[MODEL_COLUMNS])
        return self

    def predict(self, features):
        if self.model is None:
            raise ValueError("Fit the detector before predicting")
        if features.empty:
            raise ValueError("Scoring data is empty")
        if features.minute.min() <= self.reference_end:
            raise ValueError("Reference must end before scoring begins (no overlapping minutes)")
        result = self._contextualize(features)
        has_history = result.baseline_source != "insufficient_history"
        eligible = has_history & (result.requests >= self.config.min_requests)
        result["score"] = np.nan
        if eligible.any():
            result.loc[eligible, "score"] = self.model.decision_function(result.loc[eligible, MODEL_COLUMNS])
        evidence = (
            eligible
            & (result.errors_5xx >= self.config.min_errors)
            & ((result.error_rate - result.expected_error_rate) >= self.config.min_rate_increase)
            & (result.error_z >= self.config.z_threshold)
        )
        unusual = (result.score < 0) | (result.error_z >= self.config.severe_z)
        result["is_anomaly"] = evidence & unusual
        result["decision"] = np.select(
            [~has_history, ~eligible, result.is_anomaly, ~evidence],
            ["insufficient_history", "low_traffic", "error_spike", "normal_or_weak_evidence"],
            default="not_isolation_outlier",
        )
        return result


def minute_predictions(result):
    """One alert per minute, no double-counting endpoint and service-wide alerts."""
    return set(result.loc[result.is_anomaly, "minute"])


def score_logs(log_path, reference_log=None, config=Config(), fraction=0.25):
    target = endpoint_features(log_path, config)
    if reference_log:
        history = endpoint_features(reference_log, config)
    else:
        history, target = chronological_split(target, fraction)
    return ContextDetector(config).fit(history).predict(target)
