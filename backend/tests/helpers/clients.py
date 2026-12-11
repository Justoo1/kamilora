"""Extra test clients that do not start the app a second time.

`with TestClient(app)` runs the app's lifespan, and fastapi-pagination's
lifespan hook (`add_pagination`) regenerates the whole OpenAPI schema
whenever one is already cached. Once any test in a worker has built
/openapi.json, every such client costs a full rebuild: 15-28 s each on the
CI runner, which made ~40 tests (CSRF, rate limits, IP restriction) a large
share of the backend job. The session `client` fixture has already run the
lifespan once, which is all the app needs; a client made here has its own
cookies and sees the same app.
"""

from fastapi.testclient import TestClient


def fresh_client(app, **kwargs) -> TestClient:
    """A TestClient with its own cookie jar. Do not use it in a `with`
    block: that is what starts the app again. Call `.close()` when done."""
    return TestClient(app, **kwargs)
