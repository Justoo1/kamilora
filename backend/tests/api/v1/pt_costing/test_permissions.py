"""A systematic sweep of every ``pt_costing`` route: an outsider (no
pt_costing group at all) must get 403 everywhere, and the specific role
boundaries ``permissions.py`` describes are spot-checked individually.

The outsider sweep uses a nil UUID for every path parameter and a body that
is schema-plausible but references nothing real — if permission checking
ever regressed to run *after* the route tries to look up or validate its
target, this would start surfacing as 404/422 instead of 403, which is
exactly the regression this file exists to catch.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

BASE = "/pt_costing"
NIL = "00000000-0000-0000-0000-000000000000"

#: (method, path, json body or None) — one entry per route in controllers.py.
ROUTES: list[tuple[str, str, dict | None]] = [
    # Cost Types
    ("GET", "/cost-types", None),
    ("POST", "/cost-types", {"name": "X"}),
    ("PATCH", f"/cost-types/{NIL}", {"name": "X"}),
    ("DELETE", f"/cost-types/{NIL}", None),
    ("POST", "/cost-types/bulk-delete", {"ids": [NIL]}),
    # Phases
    ("GET", "/phases", None),
    ("POST", "/phases", {"name": "X"}),
    ("PATCH", f"/phases/{NIL}", {"name": "X"}),
    ("DELETE", f"/phases/{NIL}", None),
    ("POST", "/phases/bulk-delete", {"ids": [NIL]}),
    # Tasks
    ("GET", "/tasks", None),
    ("POST", "/tasks", {"name": "X", "phase_id": NIL}),
    ("PATCH", f"/tasks/{NIL}", {"name": "X"}),
    ("DELETE", f"/tasks/{NIL}", None),
    ("POST", "/tasks/bulk-delete", {"ids": [NIL]}),
    # Direct Costs
    ("GET", "/direct-costs", None),
    ("POST", "/direct-costs", {"product_id": NIL, "cost_kind": "consumable"}),
    ("PATCH", f"/direct-costs/{NIL}", {"cost": "1"}),
    ("DELETE", f"/direct-costs/{NIL}", None),
    ("POST", "/direct-costs/bulk-delete", {"ids": [NIL]}),
    # PK Models
    ("GET", "/pk-models", None),
    ("POST", "/pk-models", {"name": "X"}),
    ("PATCH", f"/pk-models/{NIL}", {"name": "X"}),
    ("DELETE", f"/pk-models/{NIL}", None),
    ("POST", "/pk-models/bulk-delete", {"ids": [NIL]}),
    # PK Expenses
    ("GET", "/pk-expenses", None),
    ("POST", "/pk-expenses", {"name": "X"}),
    ("PATCH", f"/pk-expenses/{NIL}", {"name": "X"}),
    ("DELETE", f"/pk-expenses/{NIL}", None),
    ("POST", "/pk-expenses/bulk-delete", {"ids": [NIL]}),
    # PK Samples
    ("GET", "/pk-samples", None),
    ("POST", "/pk-samples", {"name": "X"}),
    ("PATCH", f"/pk-samples/{NIL}", {"name": "X"}),
    ("DELETE", f"/pk-samples/{NIL}", None),
    ("POST", "/pk-samples/bulk-delete", {"ids": [NIL]}),
    # PK Productions
    ("GET", "/pk-productions", None),
    ("POST", "/pk-productions", {"name": "X"}),
    ("PATCH", f"/pk-productions/{NIL}", {"name": "X"}),
    ("DELETE", f"/pk-productions/{NIL}", None),
    ("POST", "/pk-productions/bulk-delete", {"ids": [NIL]}),
    # Settings
    ("GET", "/settings", None),
    ("PUT", "/settings", {"cost_per_man_hour": "1"}),
    # Estimates
    ("GET", "/cost-estimates", None),
    ("GET", f"/cost-estimates/{NIL}", None),
    ("POST", "/cost-estimates", {"cost_type_id": NIL, "quotation_product_id": NIL}),
    ("PATCH", f"/cost-estimates/{NIL}", {"description": "x"}),
    ("DELETE", f"/cost-estimates/{NIL}", None),
    ("POST", "/cost-estimates/bulk-delete", {"ids": [NIL]}),
    # Estimate actions
    ("POST", f"/cost-estimates/{NIL}/build", None),
    ("POST", f"/cost-estimates/{NIL}/quotation", None),
    ("POST", f"/cost-estimates/{NIL}/quotation/update", None),
    ("POST", f"/cost-estimates/{NIL}/revise", None),
    ("GET", f"/cost-estimates/{NIL}/revisions", None),
    ("GET", f"/cost-estimates/{NIL}/breakdown", None),
    # Task lines
    ("POST", f"/cost-estimates/{NIL}/task-lines", {}),
    ("PATCH", f"/cost-estimates/{NIL}/task-lines/{NIL}", {}),
    ("DELETE", f"/cost-estimates/{NIL}/task-lines/{NIL}", None),
    # Direct lines
    ("POST", f"/cost-estimates/{NIL}/direct-lines", {}),
    ("PATCH", f"/cost-estimates/{NIL}/direct-lines/{NIL}", {}),
    ("DELETE", f"/cost-estimates/{NIL}/direct-lines/{NIL}", None),
    # PK model lines
    ("POST", f"/cost-estimates/{NIL}/pk-model-lines", {"model_id": NIL}),
    ("PATCH", f"/cost-estimates/{NIL}/pk-model-lines/{NIL}", {}),
    ("DELETE", f"/cost-estimates/{NIL}/pk-model-lines/{NIL}", None),
    # PK expense lines
    ("POST", f"/cost-estimates/{NIL}/pk-expense-lines", {"expense_id": NIL}),
    ("PATCH", f"/cost-estimates/{NIL}/pk-expense-lines/{NIL}", {}),
    ("DELETE", f"/cost-estimates/{NIL}/pk-expense-lines/{NIL}", None),
    # PK sample lines
    ("POST", f"/cost-estimates/{NIL}/pk-sample-lines", {"sample_id": NIL}),
    ("PATCH", f"/cost-estimates/{NIL}/pk-sample-lines/{NIL}", {}),
    ("DELETE", f"/cost-estimates/{NIL}/pk-sample-lines/{NIL}", None),
    # PK production lines
    ("POST", f"/cost-estimates/{NIL}/pk-production-lines", {"production_id": NIL}),
    ("PATCH", f"/cost-estimates/{NIL}/pk-production-lines/{NIL}", {}),
    ("DELETE", f"/cost-estimates/{NIL}/pk-production-lines/{NIL}", None),
]


assert len(ROUTES) == 72, f"expected 72 routes, found {len(ROUTES)}"


@pytest.mark.parametrize(
    "method,path,body", ROUTES, ids=[f"{m} {p}" for m, p, _ in ROUTES]
)
def test_outsider_is_denied_on_every_route(
    client, seeded_pt_costing_config, pt_outsider_headers, method, path, body
):
    kwargs = {"headers": pt_outsider_headers}
    if body is not None:
        kwargs["json"] = body
    response = client.request(method, f"{BASE}{path}", **kwargs)
    assert response.status_code == 403, (method, path, response.text)


# ── Role-boundary spot checks ────────────────────────────────────────────────


def test_user_can_create_and_update_an_estimate_and_its_lines_but_not_delete_them(
    client,
    seeded_pt_costing_config,
    pt_user_headers,
    standard_cost_type,
    make_quotation_product,
):
    estimate = client.post(
        f"{BASE}/cost-estimates",
        headers=pt_user_headers,
        json={
            "cost_type_id": str(standard_cost_type.id),
            "quotation_product_id": str(make_quotation_product()),
        },
    )
    assert estimate.status_code == 201, estimate.text
    estimate_id = estimate.json()["id"]

    patched = client.patch(
        f"{BASE}/cost-estimates/{estimate_id}",
        headers=pt_user_headers,
        json={"description": "User-edited"},
    )
    assert patched.status_code == 200, patched.text

    line = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/task-lines",
        headers=pt_user_headers,
        json={"name": "Note row", "display_type": "note"},
    )
    assert line.status_code == 201, line.text
    line_id = line.json()["id"]

    line_patched = client.patch(
        f"{BASE}/cost-estimates/{estimate_id}/task-lines/{line_id}",
        headers=pt_user_headers,
        json={"name": "Renamed note row"},
    )
    assert line_patched.status_code == 200, line_patched.text

    # Line deletion rides on `update` (controllers.py), same as build/
    # quotation/revise — a plain User can remove a line it is allowed to add.
    line_deleted = client.delete(
        f"{BASE}/cost-estimates/{estimate_id}/task-lines/{line_id}",
        headers=pt_user_headers,
    )
    assert line_deleted.status_code == 204, line_deleted.text

    # But the estimate itself needs `delete` (Manager+).
    denied = client.delete(
        f"{BASE}/cost-estimates/{estimate_id}", headers=pt_user_headers
    )
    assert denied.status_code == 403, denied.text

    denied_bulk = client.post(
        f"{BASE}/cost-estimates/bulk-delete",
        headers=pt_user_headers,
        json={"ids": [estimate_id]},
    )
    assert denied_bulk.status_code == 403, denied_bulk.text

    denied_catalogue = client.post(
        f"{BASE}/cost-types", headers=pt_user_headers, json={"name": "Nope"}
    )
    assert denied_catalogue.status_code == 403, denied_catalogue.text


def test_manager_can_delete_and_configure_but_not_adjust(
    client, priced_standard_estimate, pt_manager_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]

    denied_adjust = client.patch(
        f"{BASE}/cost-estimates/{estimate_id}",
        headers=pt_manager_headers,
        json={"adj_percentage": "10"},
    )
    assert denied_adjust.status_code == 403, denied_adjust.text

    configured = client.post(
        f"{BASE}/cost-types",
        headers=pt_manager_headers,
        json={"name": "Manager Can Configure"},
    )
    assert configured.status_code == 201, configured.text

    deleted = client.delete(
        f"{BASE}/cost-estimates/{estimate_id}", headers=pt_manager_headers
    )
    assert deleted.status_code == 204, deleted.text


def test_super_user_can_do_everything_including_adjust(
    client, priced_standard_estimate, pt_super_user_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]

    allowed_adjust = client.patch(
        f"{BASE}/cost-estimates/{estimate_id}",
        headers=pt_super_user_headers,
        json={"adj_percentage": "15"},
    )
    assert allowed_adjust.status_code == 200, allowed_adjust.text
    assert Decimal(str(allowed_adjust.json()["adj_percentage"])) == Decimal("15")

    configured = client.post(
        f"{BASE}/cost-types",
        headers=pt_super_user_headers,
        json={"name": "Super User Can Configure"},
    )
    assert configured.status_code == 201, configured.text

    deleted = client.delete(
        f"{BASE}/cost-estimates/{estimate_id}", headers=pt_super_user_headers
    )
    assert deleted.status_code == 204, deleted.text
