"""The one test that builds /openapi.json.

Route checks elsewhere read the routing table (tests/helpers/routes.py)
because building this document takes 23-29 s per worker on the CI runner.
This test still builds it, so a route the schema cannot describe fails the
suite, and checks that the document lists exactly the paths and verbs
`route_paths` reports, so those checks mean what they used to.
"""

from tests.helpers.routes import route_paths


def test_the_api_description_builds_and_matches_the_routing_table(client):
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    documented = {
        path: set(item) - {"parameters"} for path, item in resp.json()["paths"].items()
    }
    assert documented, "the document lists no paths"
    assert documented == route_paths(client.app)
