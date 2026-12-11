"""Guards for the suite's own speed.

`with TestClient(app)` starts the app's lifespan again, and once /openapi.json
has been built in a worker that rebuilds the whole schema (15-28 s per client
on the CI runner; tests/helpers/clients.py). Only the session `client` in
tests/conftest.py may do it; every other client is a `fresh_client`.
"""

from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
ALLOWED = {"conftest.py"}  # the session `client`


def test_only_the_session_client_starts_the_app():
    offenders = []
    for path in TESTS.rglob("*.py"):
        rel = path.relative_to(TESTS).as_posix()
        if rel in ALLOWED or rel.startswith("helpers/") or path == Path(__file__):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "with TestClient(" in line and not line.lstrip().startswith("#"):
                offenders.append(f"{rel}:{number}")
    assert not offenders, (
        "Use tests.helpers.clients.fresh_client(app) instead of "
        f"`with TestClient(app)`: {offenders}"
    )
