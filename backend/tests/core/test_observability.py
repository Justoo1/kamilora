"""core/observability.py: error reporting and metrics stay off by default,
keep GLP data out of error reports, and never put metrics on the public router.
"""

import socket
import urllib.request

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core import observability
from core.config import config


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_error_reporting_is_off_without_a_dsn(monkeypatch):
    monkeypatch.setattr(config, "SENTRY_DSN", "")
    calls = []
    monkeypatch.setattr("sentry_sdk.init", lambda **kw: calls.append(kw))

    assert observability.init_error_reporting("backend") is False
    assert calls == []


def test_error_reports_carry_no_request_data_or_variables(monkeypatch):
    monkeypatch.setattr(config, "SENTRY_DSN", "http://key@monitor.invalid:8080/1")
    monkeypatch.setattr(config, "REGION", "kenya")
    calls = []
    monkeypatch.setattr("sentry_sdk.init", lambda **kw: calls.append(kw))
    monkeypatch.setattr("sentry_sdk.set_tag", lambda *a: None)

    assert observability.init_error_reporting("worker") is True

    (kwargs,) = calls
    assert kwargs["send_default_pii"] is False
    assert kwargs["max_request_body_size"] == "never"
    assert kwargs["include_local_variables"] is False
    assert kwargs["server_name"] == "kenya-worker"


def test_metrics_are_off_without_a_port(monkeypatch):
    monkeypatch.setattr(config, "METRICS_PORT", 0)
    assert observability.init_metrics(FastAPI()) is False


@pytest.mark.asyncio
async def test_public_app_has_no_metrics_route(app):
    # nginx rewrites /api/<x> to /<x>: a /metrics route here would be public.
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/metrics")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_metrics_port_counts_requests_by_route(monkeypatch):
    port = _free_port()
    monkeypatch.setattr(config, "METRICS_PORT", port)
    monkeypatch.setattr(observability, "_metrics_started", False)

    small = FastAPI()

    @small.get("/items/{item_id}")
    def item(item_id: int):
        return {"id": item_id}

    @small.get("/auth/events/stream")
    def stream():
        return {}

    assert observability.init_metrics(small) is True

    async with AsyncClient(
        transport=ASGITransport(app=small), base_url="http://test"
    ) as client:
        await client.get("/items/1")
        await client.get("/items/2")
        await client.get("/auth/events/stream")

    body = urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics").read().decode()
    # One series per route template, not per id.
    assert 'handler="/items/{item_id}"' in body
    # Fine-grained buckets, so a 30 ms route and a 400 ms one are told apart.
    for le in ("0.01", "0.025", "0.05", "0.25", "2.5"):
        assert f'le="{le}"' in body, le
    assert "/items/1" not in body
    # Event streams would drown the latency figures.
    assert "/events/stream" not in body
    # A second call in the same process is a no-op, not a duplicate-metric error.
    assert observability.init_metrics(small) is False
