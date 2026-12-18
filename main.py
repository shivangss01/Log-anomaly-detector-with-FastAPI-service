"""
FastAPI service for the log anomaly detector.

Endpoints:
- GET /           health check and list of endpoints
- GET /anomalies  flagged minutes as JSON
- GET /chart      error-rate chart with anomalies marked, as PNG
"""
import os
from functools import lru_cache

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response

from features import build_minute_features
from detect import LOG_PATH, detect
from plot import plot_anomalies, OUTPUT_IMAGE
from v2 import Config, DEFAULT_ROUTES, score_logs, minute_predictions
from v2_chart import render_v2_chart

app = FastAPI(title="Log Anomaly Detector")


@lru_cache(maxsize=1)
def get_result():
    """Run feature building and detection once, then reuse the result."""
    features = build_minute_features(LOG_PATH)
    return detect(features)


@app.get("/")
def root():
    return {"status": "ok", "endpoints": ["/anomalies", "/chart", "/v2/anomalies", "/v2/summary", "/v2/chart"]}


@app.get("/anomalies")
def anomalies():
    result = get_result()
    flagged = result[result["is_anomaly"]].sort_values("score")
    return {
        "total_minutes": len(result),
        "flagged_count": len(flagged),
        "anomalies": [
            {
                "minute": minute.isoformat(),
                "requests": int(row["requests"]),
                "errors_5xx": int(row["errors_5xx"]),
                "error_rate": round(float(row["error_rate"]), 3),
                "score": round(float(row["score"]), 4),
            }
            for minute, row in flagged.iterrows()
        ],
    }


@app.get("/chart")
def chart():
    if not os.path.exists(OUTPUT_IMAGE):
        plot_anomalies(get_result(), OUTPUT_IMAGE)
    return FileResponse(OUTPUT_IMAGE, media_type="image/png")



@lru_cache(maxsize=1)
def get_v2_result():
    """Read a static historical/scoring snapshot once per process."""
    try:
        config = Config(
            timezone=os.getenv("V2_TIMEZONE", "UTC"),
            routes=tuple(os.getenv("V2_ROUTES", ",".join(DEFAULT_ROUTES)).split(",")),
            min_requests=int(os.getenv("V2_MIN_REQUESTS", "10")),
        )
        return score_logs(os.getenv("V2_LOG_PATH", LOG_PATH), os.getenv("V2_REFERENCE_LOG"), config)
    except (ValueError, OSError, KeyError):
        # Don't expose filesystem paths or raw access log records.
        raise HTTPException(422, "V2 needs readable, sufficiently populated, chronological reference and scoring logs.")


@app.get("/v2/summary")
def v2_summary():
    result = get_v2_result()
    return {
        "version": "2",
        "reference_mode": "external" if os.getenv("V2_REFERENCE_LOG") else "first_25_percent_of_observed_minutes",
        "evaluation_start": result.minute.min().isoformat(),
        "evaluation_end": result.minute.max().isoformat(),
        "total_minutes": int(result.minute.nunique()),
        "flagged_minutes": len(minute_predictions(result)),
        "flagged_endpoint_rows": int(result.is_anomaly.sum()),
        "decisions": {str(k): int(v) for k, v in result.decision.value_counts().items()},
        "baseline_sources": {str(k): int(v) for k, v in result.baseline_source.value_counts().items()},
    }


@app.get("/v2/anomalies")
def v2_anomalies():
    result = get_v2_result()
    flagged = result[result.is_anomaly].sort_values(["minute", "endpoint"])
    return {
        "total_minutes": int(result.minute.nunique()),
        "flagged_minutes": len(minute_predictions(result)),
        "flagged_count": len(flagged),
        "anomalies": [{
            "minute": row.minute.isoformat(), "endpoint": row.endpoint,
            "requests": int(row.requests), "errors_5xx": int(row.errors_5xx),
            "error_rate": round(float(row.error_rate), 4),
            "expected_error_rate": round(float(row.expected_error_rate), 4),
            "error_z": round(float(row.error_z), 4),
            "score": round(float(row.score), 4),
            "baseline_source": row.baseline_source,
            "history_minutes": int(row.history_minutes),
            "decision": row.decision,
        } for row in flagged.itertuples(index=False)],
    }


@lru_cache(maxsize=1)
def get_v2_chart():
    return render_v2_chart(get_v2_result())


@app.get("/v2/chart")
def v2_chart():
    return Response(get_v2_chart(), media_type="image/png")
