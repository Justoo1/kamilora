"""Error reporting and metrics for the monitoring server (infra/monitoring/).

Two switches, both off unless their environment variable is set, so local dev
and the test suite never send anything anywhere:

- ``SENTRY_DSN``: errors from the API and the Celery workers go to the
  self-hosted GlitchTip server through the Sentry SDK.
- ``METRICS_PORT``: request counts and latencies per route, plus the process's
  own CPU and memory, are served in Prometheus format on that port.

GLP data stays out of error reports: no request bodies, no local variables,
no cookies, headers or user IP addresses (``send_default_pii=False``). What an
error report carries is the stack trace, the route, the region and the user id.
"""

import logging
import os

from .config import config

logger = logging.getLogger(__name__)

# Long-lived Server-Sent Events streams: their "duration" is how long a tab
# stayed open, which would drown the real latency figures.
_EXCLUDED_ROUTES = [r".*/events/stream$", r"^/health$"]

# Per-route latency buckets (seconds). The library default (0.1, 0.5, 1) put
# nearly every route "between 0.1 and 0.5 s", so the slowest-routes panel read
# ~450 ms for everything and could not rank them (2026-11-23). Ten buckets x
# the routes actually used stays a few thousand series.
_LATENCY_BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)

_metrics_started = False


def init_error_reporting(component: str) -> bool:
    """Start the Sentry SDK once per process. Returns True when it is active.

    ``component`` names the process in each report ("backend", "worker").
    The FastAPI process also imports the Celery app, so whichever calls first
    wins and the second call is a no-op.
    """
    if not config.SENTRY_DSN:
        return False

    import sentry_sdk

    if sentry_sdk.get_client().is_active():
        return True

    sentry_sdk.init(
        dsn=config.SENTRY_DSN,
        environment=os.getenv("APP_ENV", "development"),
        server_name=f"{config.REGION}-{component}",
        send_default_pii=False,
        max_request_body_size="never",
        include_local_variables=False,
        traces_sample_rate=config.SENTRY_TRACES_SAMPLE_RATE,
    )
    sentry_sdk.set_tag("region", config.REGION)
    sentry_sdk.set_tag("component", component)
    return True


def init_metrics(app) -> bool:
    """Instrument ``app`` and serve its metrics on ``METRICS_PORT``.

    Runs once per process: the metric objects live in prometheus_client's
    global registry, so a second instrumentation would raise on the duplicate
    names.
    """
    global _metrics_started
    if not config.METRICS_PORT or _metrics_started:
        return False

    from prometheus_client import start_http_server
    from prometheus_fastapi_instrumentator import Instrumentator

    Instrumentator(
        excluded_handlers=_EXCLUDED_ROUTES,
        # Unmatched paths (scanners probing /wp-login.php) would otherwise each
        # become their own time series.
        should_ignore_untemplated=True,
        should_group_status_codes=False,
    ).instrument(app, latency_lowr_buckets=_LATENCY_BUCKETS)

    try:
        start_http_server(config.METRICS_PORT)
    except OSError:
        logger.warning(
            "Metrics port %s is already in use; metrics not served.",
            config.METRICS_PORT,
            exc_info=True,
        )
        return False

    _metrics_started = True
    return True
