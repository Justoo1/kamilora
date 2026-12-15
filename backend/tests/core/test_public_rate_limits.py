"""Every rate-limited route must work with the limiter on.

The limiter is off in the test run, which hides one mistake completely: a
limited route that returns plain data (a dict, a schema) and takes no
``response`` parameter answers 500 as soon as the limiter is on, because the
limiter has nowhere to write its headers. So: one check over every limited
route in the app, and the public site's routes called for real.
"""

import inspect
import uuid

import pytest
from fastapi.routing import APIRoute

from tests.helpers.clients import fresh_client

# Fixed, so every test worker collects the same test names.
NO_FORM = "00000000-0000-4000-8000-000000000000"

# Limited routes with no ``response`` parameter that are still right, because
# every path through them returns a Response object the limiter can write to.
# Read the route before adding one here.
ALWAYS_RETURN_A_RESPONSE = {
    "api.v1.auth.controllers.record_activity",
    "api.v1.support.controllers.slack_events_endpoint",
}


@pytest.fixture()
def limited(app):
    from core.middlewares import limiter

    original = limiter.enabled
    limiter.enabled = True
    client = fresh_client(app, raise_server_exceptions=False)
    yield client
    client.close()
    limiter.enabled = original


def _ip() -> str:
    n = uuid.uuid4().int
    return f"10.{(n >> 16) % 256}.{(n >> 8) % 256}.{n % 256}"


def test_every_limited_route_takes_a_response(app):
    from core.middlewares import limiter

    limited_names = set(limiter._route_limits) | set(limiter._dynamic_route_limits)
    missing = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        endpoint = inspect.unwrap(route.endpoint)
        name = f"{endpoint.__module__}.{endpoint.__name__}"
        if name not in limited_names:
            continue
        if name in ALWAYS_RETURN_A_RESPONSE:
            continue
        if "response" not in inspect.signature(endpoint).parameters:
            missing.append(f"{sorted(route.methods)} {route.path} ({name})")
    assert not missing, (
        "Rate-limited routes with no `response: Response` parameter (they fail "
        "with the limiter on unless they always return a Response):\n"
        + "\n".join(missing)
    )


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("get", "/website/public/ping", None),
        ("post", "/website/public/view", {"path": "/"}),
        (
            "post",
            f"/website/public/forms/{NO_FORM}/submit",
            {"answers": {}, "token": "x"},
        ),
        ("get", "/admissions/public/info", None),
        ("get", "/admissions/public/status?ref=ADM-1&token=abc", None),
    ],
)
def test_public_routes_answer_with_the_limiter_on(limited, method, path, body):
    """An unknown hostname: each route says so (or says nothing), never 500."""
    headers = {"X-Site-Host": "nobody.example.test", "X-Forwarded-For": _ip()}
    kwargs = {"json": body} if body is not None else {}
    r = getattr(limited, method)(path, headers=headers, **kwargs)
    assert r.status_code in (204, 404, 422), r.text


def test_apply_answers_with_the_limiter_on(limited):
    r = limited.post(
        "/admissions/public/apply",
        headers={"X-Site-Host": "nobody.example.test", "X-Forwarded-For": _ip()},
        data={"payload": "{}"},
    )
    assert r.status_code == 422, r.text


def test_a_public_route_is_limited(limited):
    headers = {"X-Site-Host": "nobody.example.test", "X-Forwarded-For": _ip()}
    codes = [
        limited.get(
            "/admissions/public/status?ref=A&token=b", headers=headers
        ).status_code
        for _ in range(31)
    ]
    assert codes[:30] == [404] * 30 and codes[30] == 429
