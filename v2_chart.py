"""In-memory, context-aware chart for the V2 API."""
from io import BytesIO
from threading import Lock

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

from v2 import ALL

PLOT_LOCK = Lock()


def render_v2_chart(result):
    with PLOT_LOCK:
        service = result[result.endpoint == ALL]
        flagged = result[result.is_anomaly]
        fig, (ax, alerts) = plt.subplots(2, 1, figsize=(12, 6), sharex=True,
                                         gridspec_kw={"height_ratios": [2, 1]},
                                         constrained_layout=True)
        try:
            ax.plot(service.minute, service.error_rate * 100, color="#526986", label="Observed service 5xx")
            ax.plot(service.minute, service.expected_error_rate * 100, color="#087f8c", ls="--", label="Historical expected rate")
            marked = service[service.is_anomaly]
            ax.scatter(marked.minute, marked.error_rate*100, color="#d97706", s=24, label="Service-wide alert", zorder=3)
            ax.set_ylabel("5xx rate (%)")
            ax.set_ylim(bottom=0)
            ax.set_title("V2 • contextual error rates", loc="left", fontweight="bold")
            ax.legend(frameon=False)
            ax.grid(alpha=.25)
            endpoints = sorted(result.endpoint.unique())
            for i, endpoint in enumerate(endpoints):
                matches = flagged[flagged.endpoint == endpoint]
                alerts.scatter(matches.minute, [i]*len(matches), marker="|", s=100, color="#d97706")
            alerts.set_yticks(range(len(endpoints)), ["Global" if ep == ALL else ep for ep in endpoints])
            alerts.set_ylim(-.5, len(endpoints)-.5)
            alerts.set_title("Endpoint-level alert minutes", loc="left", fontweight="bold")
            alerts.set_xlabel("Time (UTC)")
            alerts.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
            alerts.grid(axis="x", alpha=.25)
            buffer = BytesIO()
            fig.savefig(buffer, format="png", dpi=120)
            return buffer.getvalue()
        finally:
            plt.close(fig)
