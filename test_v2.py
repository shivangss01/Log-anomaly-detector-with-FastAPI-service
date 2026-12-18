"""Regression tests for chronology, context, low traffic, privacy and API."""
from pathlib import Path
import subprocess
import sys
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import main
from parser import parse_line
from v2 import ALL, OTHER, Config, ContextDetector, endpoint_features, endpoint_for, chronological_split, minute_predictions
from evaluate_v2 import synthetic_day


def test_parser_common_combined_xff_and_invalid_timestamp():
    line = 'IP123 - - [01/Jan/2026:01:02:03 +0900] "GET /login?a=secret HTTP/1.1" 500 3'
    for suffix in ("", ' "-" "agent"', ' "-" "agent" "-"'):
        assert parse_line(line + suffix)["status"] == 500
    assert parse_line(line.replace("Jan", "XXX")) is None


def test_route_allowlist_and_private_queries():
    assert endpoint_for("/api/users/1234?secret=token") == "/api/users"
    assert endpoint_for("/api/usersX") == "/api"
    assert endpoint_for("/login?user=name") == "/login"
    assert endpoint_for("/unknown/sensitive-token") == OTHER
    assert endpoint_for("/static/app.js") == "/static"


def test_features_utc_and_counts(tmp_path):
    log = tmp_path / "sample.log"
    log.write_text(
        'IP123 - - [01/Jan/2026:01:02:03 +0900] "GET /login?secret=token HTTP/1.1" 500 3 "-" "agent" "-"\n'
        'IP123 - - [31/Dec/2025:16:02:24 +0000] "GET /login HTTP/1.1" 200 3 "-" "agent"\n'
    )
    frame = endpoint_features(log,Config(timezone="Asia/Tokyo"))
    assert frame.minute.nunique() == 1
    assert set(frame.endpoint) == {ALL,"/login"}
    assert frame.requests.tolist() == [2,2]
    assert frame.errors_5xx.tolist() == [1,1]
    assert frame.hour.tolist() == [1,1]


@pytest.fixture(scope="module")
def benchmark():
    history,_ = synthetic_day("2026-10-01T00:00:00Z",3,2026)
    target,truth = synthetic_day("2026-10-04T00:00:00Z",1,2027,inject=True)
    model = ContextDetector().fit(history)
    return history,target,truth,model,model.predict(target)


def test_time_aware_baseline_and_night_alerts(benchmark):
    _,_,truth,_,result = benchmark
    login = result[result.endpoint == "/login"]
    assert login[login.hour == 2].expected_error_rate.mean() > 4 * login[login.hour == 12].expected_error_rate.mean()
    assert (login.baseline_source == "endpoint_hour").all()
    assert truth <= minute_predictions(result)
    night = {m for m in minute_predictions(result) if m.hour < 6 or m.hour >= 22}
    assert night == {m for m in truth if m.hour < 6 or m.hour >= 22}


def test_low_traffic_failed_request_is_not_alert(benchmark):
    *_,result = benchmark
    low = result[(result.requests < 10) & (result.errors_5xx > 0)]
    assert len(low) > 0 and not low.is_anomaly.any()
    assert (low.decision == "low_traffic").all()


def test_heldout_chronology_enforced(benchmark):
    history,_,_,model,_ = benchmark
    with pytest.raises(ValueError,match="Reference must end"):
        model.predict(history.tail(5))


def test_fallback_and_unknown_endpoint(benchmark):
    history,target,_,_,_ = benchmark
    subset = history[(history.hour == 10) & (history.endpoint == "/login")]
    model = ContextDetector().fit(subset)
    observed = target[(target.hour == 11) & (target.endpoint == "/login")].head(1).copy()
    unknown = observed.copy()
    unknown["endpoint"] = "/missing"
    result = model.predict(pd.concat([observed,unknown],ignore_index=True))
    assert result.baseline_source.tolist() == ["endpoint_pooled","insufficient_history"]
    assert not bool(result.iloc[1].is_anomaly)


def test_chronological_split_never_overlaps(benchmark):
    _,target,_,_,_ = benchmark
    h,t=chronological_split(target)
    assert h.minute.max() < t.minute.min()


def test_v2_endpoints(monkeypatch, tmp_path):
    subprocess.run([sys.executable, str(Path(__file__).with_name('generate_logs.py'))], cwd=tmp_path, check=True)
    monkeypatch.delenv("V2_REFERENCE_LOG",raising=False)
    monkeypatch.setenv("V2_LOG_PATH",str(tmp_path / "access.log"))
    main.get_v2_result.cache_clear()
    main.get_v2_chart.cache_clear()
    try:
        with TestClient(main.app) as c:
            response = c.get("/v2/anomalies")
            assert response.status_code == 200
            body = response.json()
            assert body["flagged_minutes"] == 8
            assert body["flagged_count"] >= 8
            assert all("expected_error_rate" in row for row in body["anomalies"])
            summary = c.get("/v2/summary").json()
            assert summary["total_minutes"] == 180
            assert summary["flagged_minutes"] == 8
            chart = c.get("/v2/chart")
            assert chart.status_code == 200 and chart.content.startswith(b"\x89PNG")
    finally:
        main.get_v2_result.cache_clear()
        main.get_v2_chart.cache_clear()
