"""The API's paths and verbs, read from the routing table.

Checks that a route exists (or was removed) used to fetch /openapi.json.
Building that document walks every route of the app: 23-29 s per xdist
worker on the CI runner. The routing table answers the same question
instantly. `tests/core/test_openapi.py` still builds the real document once
and checks it lists exactly what this returns.
"""

from fastapi.routing import APIRoute


def route_paths(app) -> dict[str, set[str]]:
    """``{path: {"get", "put", ...}}`` for every route the OpenAPI document
    lists (``include_in_schema``), with the same path templates."""
    paths: dict[str, set[str]] = {}
    for route in app.routes:
        if isinstance(route, APIRoute) and route.include_in_schema:
            paths.setdefault(route.path, set()).update(m.lower() for m in route.methods)
    return paths
