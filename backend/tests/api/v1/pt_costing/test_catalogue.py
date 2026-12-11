"""The 7 lookup tables (Cost Types, Phases, Tasks, Direct Costs, and the four
PK lists), plus Settings: CRUD, bulk-delete, read-vs-configure permission
gating, per-company name uniqueness where the model has it, and the two
Direct Cost-specific rules (purchasable product only; cost/description/
category default from the product when not supplied on create).
"""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation

import pytest

BASE = "/pt_costing"


# ── Generic simple lookups: Cost Types, Phases, PK Models/Expenses/Samples/
# Productions. Different Create/Update payload shapes, same CRUD+permission
# shape. ─────────────────────────────────────────────────────────────────────


def _cost_type_payload():
    return {"name": f"CT {uuid.uuid4().hex[:8]}", "is_pk": False}


def _phase_payload():
    return {"name": f"Phase {uuid.uuid4().hex[:8]}"}


def _pk_model_payload():
    return {"name": f"Model {uuid.uuid4().hex[:8]}", "cost": "10.50"}


def _pk_expense_payload():
    return {"name": f"Expense {uuid.uuid4().hex[:8]}", "cost": "5.25"}


def _pk_sample_payload():
    return {"name": f"Sample {uuid.uuid4().hex[:8]}", "time": "2.50"}


def _pk_production_payload():
    return {
        "name": f"Production {uuid.uuid4().hex[:8]}",
        "labor_rate": "3.00",
        "est_hours": "4.00",
    }


#: (path, create_payload, patch_payload)
SIMPLE_LOOKUPS = [
    ("cost-types", _cost_type_payload, {"name": f"CT Renamed {uuid.uuid4().hex[:6]}"}),
    ("phases", _phase_payload, {"name": f"Phase Renamed {uuid.uuid4().hex[:6]}"}),
    ("pk-models", _pk_model_payload, {"cost": "99.00"}),
    ("pk-expenses", _pk_expense_payload, {"cost": "88.00"}),
    ("pk-samples", _pk_sample_payload, {"time": "7.00"}),
    ("pk-productions", _pk_production_payload, {"labor_rate": "20.00"}),
]


@pytest.mark.parametrize("path,make_payload,_patch", SIMPLE_LOOKUPS)
def test_read_allows_user_write_requires_configure(
    client,
    seeded_pt_costing_config,
    pt_user_headers,
    pt_manager_headers,
    path,
    make_payload,
    _patch,
):
    # A plain User (read/create/update, no configure) can read the list...
    read = client.get(f"{BASE}/{path}", headers=pt_user_headers)
    assert read.status_code == 200, read.text

    # ...but cannot create, patch, delete, or bulk-delete an entry.
    denied_create = client.post(
        f"{BASE}/{path}", headers=pt_user_headers, json=make_payload()
    )
    assert denied_create.status_code == 403, denied_create.text

    # Manager (holds configure) creates one so there is something to deny
    # write access to.
    created = client.post(
        f"{BASE}/{path}", headers=pt_manager_headers, json=make_payload()
    )
    assert created.status_code == 201, created.text
    row = created.json()

    denied_patch = client.patch(
        f"{BASE}/{path}/{row['id']}", headers=pt_user_headers, json=_patch
    )
    assert denied_patch.status_code == 403, denied_patch.text

    denied_delete = client.delete(f"{BASE}/{path}/{row['id']}", headers=pt_user_headers)
    assert denied_delete.status_code == 403, denied_delete.text

    denied_bulk = client.post(
        f"{BASE}/{path}/bulk-delete",
        headers=pt_user_headers,
        json={"ids": [row["id"]]},
    )
    assert denied_bulk.status_code == 403, denied_bulk.text


@pytest.mark.parametrize("path,make_payload,patch_payload", SIMPLE_LOOKUPS)
def test_crud_round_trip(
    client,
    seeded_pt_costing_config,
    pt_manager_headers,
    path,
    make_payload,
    patch_payload,
):
    created = client.post(
        f"{BASE}/{path}", headers=pt_manager_headers, json=make_payload()
    )
    assert created.status_code == 201, created.text
    row = created.json()

    listing = client.get(f"{BASE}/{path}", headers=pt_manager_headers)
    assert listing.status_code == 200, listing.text
    assert any(r["id"] == row["id"] for r in listing.json())

    patched = client.patch(
        f"{BASE}/{path}/{row['id']}", headers=pt_manager_headers, json=patch_payload
    )
    assert patched.status_code == 200, patched.text
    for field, value in patch_payload.items():
        actual = patched.json()[field]
        # Decimal fields come back at the column's own scale ("99.0000"),
        # not the scale the payload happened to use ("99.00") — compare
        # numerically where that applies, falling back to a straight
        # equality check for non-numeric fields (e.g. name).
        try:
            assert Decimal(str(actual)) == Decimal(str(value))
        except InvalidOperation:
            assert actual == value

    deleted = client.delete(f"{BASE}/{path}/{row['id']}", headers=pt_manager_headers)
    assert deleted.status_code == 204, deleted.text

    gone = client.get(f"{BASE}/{path}", headers=pt_manager_headers)
    assert not any(r["id"] == row["id"] for r in gone.json())


@pytest.mark.parametrize("path,make_payload,_patch", SIMPLE_LOOKUPS)
def test_bulk_delete(
    client, seeded_pt_costing_config, pt_manager_headers, path, make_payload, _patch
):
    a = client.post(
        f"{BASE}/{path}", headers=pt_manager_headers, json=make_payload()
    ).json()
    b = client.post(
        f"{BASE}/{path}", headers=pt_manager_headers, json=make_payload()
    ).json()

    response = client.post(
        f"{BASE}/{path}/bulk-delete",
        headers=pt_manager_headers,
        json={"ids": [a["id"], b["id"]]},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"deleted": 2}

    listing = client.get(f"{BASE}/{path}", headers=pt_manager_headers).json()
    remaining_ids = {r["id"] for r in listing}
    assert a["id"] not in remaining_ids
    assert b["id"] not in remaining_ids


@pytest.mark.parametrize("path,make_payload,_patch", SIMPLE_LOOKUPS)
def test_bulk_delete_is_all_or_nothing_on_an_unknown_id(
    client, seeded_pt_costing_config, pt_manager_headers, path, make_payload, _patch
):
    a = client.post(
        f"{BASE}/{path}", headers=pt_manager_headers, json=make_payload()
    ).json()
    response = client.post(
        f"{BASE}/{path}/bulk-delete",
        headers=pt_manager_headers,
        json={"ids": [a["id"], "00000000-0000-0000-0000-000000000000"]},
    )
    assert response.status_code == 404, response.text

    listing = client.get(f"{BASE}/{path}", headers=pt_manager_headers).json()
    assert any(r["id"] == a["id"] for r in listing)


@pytest.mark.parametrize("path,make_payload,_patch", SIMPLE_LOOKUPS)
def test_outsider_denied(
    client, seeded_pt_costing_config, pt_outsider_headers, path, make_payload, _patch
):
    assert client.get(f"{BASE}/{path}", headers=pt_outsider_headers).status_code == 403
    assert (
        client.post(
            f"{BASE}/{path}", headers=pt_outsider_headers, json=make_payload()
        ).status_code
        == 403
    )


# ── Cost Type / Task Phase: per-company name uniqueness ────────────────────


def test_cost_type_name_is_unique_per_company(
    client, seeded_pt_costing_config, pt_manager_headers
):
    name = f"Dup CT {uuid.uuid4().hex[:8]}"
    first = client.post(
        f"{BASE}/cost-types", headers=pt_manager_headers, json={"name": name}
    )
    assert first.status_code == 201, first.text

    dup = client.post(
        f"{BASE}/cost-types", headers=pt_manager_headers, json={"name": name}
    )
    assert dup.status_code == 409, dup.text


def test_task_phase_name_is_unique_per_company(
    client, seeded_pt_costing_config, pt_manager_headers
):
    name = f"Dup Phase {uuid.uuid4().hex[:8]}"
    first = client.post(
        f"{BASE}/phases", headers=pt_manager_headers, json={"name": name}
    )
    assert first.status_code == 201, first.text

    dup = client.post(f"{BASE}/phases", headers=pt_manager_headers, json={"name": name})
    assert dup.status_code == 409, dup.text


# ── Cost Task: phase_id must reference a real Phase ─────────────────────────


def test_cost_task_requires_a_real_phase(
    client, seeded_pt_costing_config, pt_manager_headers
):
    response = client.post(
        f"{BASE}/tasks",
        headers=pt_manager_headers,
        json={
            "name": "Orphan Task",
            "phase_id": "00000000-0000-0000-0000-000000000000",
        },
    )
    assert response.status_code == 404, response.text


def test_cost_task_crud_and_permissions(
    client,
    seeded_pt_costing_config,
    pt_user_headers,
    pt_manager_headers,
    pt_outsider_headers,
):
    phase = client.post(
        f"{BASE}/phases",
        headers=pt_manager_headers,
        json={"name": f"Task Phase {uuid.uuid4().hex[:8]}"},
    ).json()

    denied = client.post(
        f"{BASE}/tasks",
        headers=pt_user_headers,
        json={"name": "Sub Task", "phase_id": phase["id"]},
    )
    assert denied.status_code == 403, denied.text

    outsider_denied = client.get(f"{BASE}/tasks", headers=pt_outsider_headers)
    assert outsider_denied.status_code == 403, outsider_denied.text

    created = client.post(
        f"{BASE}/tasks",
        headers=pt_manager_headers,
        json={
            "name": "Sub Task",
            "phase_id": phase["id"],
            "work_code": "WC-1",
            "is_default": True,
        },
    )
    assert created.status_code == 201, created.text
    task = created.json()
    assert task["phase_id"] == phase["id"]
    assert task["is_default"] is True

    other_phase = client.post(
        f"{BASE}/phases",
        headers=pt_manager_headers,
        json={"name": f"Other Phase {uuid.uuid4().hex[:8]}"},
    ).json()
    patched = client.patch(
        f"{BASE}/tasks/{task['id']}",
        headers=pt_manager_headers,
        json={"phase_id": other_phase["id"]},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["phase_id"] == other_phase["id"]

    bad_patch = client.patch(
        f"{BASE}/tasks/{task['id']}",
        headers=pt_manager_headers,
        json={"phase_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert bad_patch.status_code == 404, bad_patch.text

    deleted = client.delete(f"{BASE}/tasks/{task['id']}", headers=pt_manager_headers)
    assert deleted.status_code == 204, deleted.text


# ── Direct Cost: purchasable-only, defaults from the product, dup product ──


def test_direct_cost_requires_a_purchasable_product(
    client, seeded_pt_costing_config, pt_manager_headers, make_non_purchasable_product
):
    product_id = make_non_purchasable_product()
    response = client.post(
        f"{BASE}/direct-costs",
        headers=pt_manager_headers,
        json={"product_id": str(product_id), "cost_kind": "service"},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "direct_cost.not_purchasable"


def test_direct_cost_defaults_cost_and_description_from_the_product(
    client, seeded_pt_costing_config, pt_manager_headers, make_purchasable_product
):
    """Pin: ``DirectCostCreate.cost`` must default to ``None`` (not ``0``) so
    an omitted ``cost`` falls through to the product's own
    ``standard_price`` — a schema default of ``0`` would look identical to
    "the caller explicitly chose free" and silently defeat this branch. This
    was a real bug, already fixed in ``schemas.py``; this test pins the fix.
    """
    product_id = make_purchasable_product(standard_price=Decimal("42.5000"))

    response = client.post(
        f"{BASE}/direct-costs",
        headers=pt_manager_headers,
        json={"product_id": str(product_id), "cost_kind": "consumable"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert Decimal(str(body["cost"])) == Decimal("42.5000")
    assert body["product_name"] is not None


def test_direct_cost_honors_an_explicit_zero_cost(
    client, seeded_pt_costing_config, pt_manager_headers, make_purchasable_product
):
    """An explicit ``0`` must NOT be treated as "omitted" — only the key's
    absence (or a JSON ``null``) should trigger the product-default
    fallback."""
    product_id = make_purchasable_product(standard_price=Decimal("42.5000"))

    response = client.post(
        f"{BASE}/direct-costs",
        headers=pt_manager_headers,
        json={"product_id": str(product_id), "cost_kind": "consumable", "cost": "0"},
    )
    assert response.status_code == 201, response.text
    assert Decimal(str(response.json()["cost"])) == Decimal("0")


def test_direct_cost_duplicate_product_is_rejected(
    client, seeded_pt_costing_config, pt_manager_headers, make_purchasable_product
):
    product_id = make_purchasable_product()
    first = client.post(
        f"{BASE}/direct-costs",
        headers=pt_manager_headers,
        json={"product_id": str(product_id), "cost_kind": "consumable"},
    )
    assert first.status_code == 201, first.text

    dup = client.post(
        f"{BASE}/direct-costs",
        headers=pt_manager_headers,
        json={"product_id": str(product_id), "cost_kind": "animal"},
    )
    assert dup.status_code == 409, dup.text
    assert dup.json()["code"] == "direct_cost.duplicate_product"


def test_direct_cost_crud_round_trip(
    client,
    seeded_pt_costing_config,
    pt_manager_headers,
    pt_user_headers,
    make_purchasable_product,
):
    product_id = make_purchasable_product(standard_price=Decimal("5"))
    created = client.post(
        f"{BASE}/direct-costs",
        headers=pt_manager_headers,
        json={
            "product_id": str(product_id),
            "cost_kind": "animal",
            "cost": "15.00",
            "description": "Explicit description",
            "is_default": True,
        },
    )
    assert created.status_code == 201, created.text
    row = created.json()
    assert row["description"] == "Explicit description"

    denied = client.patch(
        f"{BASE}/direct-costs/{row['id']}",
        headers=pt_user_headers,
        json={"cost": "20.00"},
    )
    assert denied.status_code == 403, denied.text

    patched = client.patch(
        f"{BASE}/direct-costs/{row['id']}",
        headers=pt_manager_headers,
        json={"cost": "20.00", "cost_kind": "service"},
    )
    assert patched.status_code == 200, patched.text
    assert Decimal(str(patched.json()["cost"])) == Decimal("20.00")
    assert patched.json()["cost_kind"] == "service"

    deleted = client.delete(
        f"{BASE}/direct-costs/{row['id']}", headers=pt_manager_headers
    )
    assert deleted.status_code == 204, deleted.text


# ── Settings ─────────────────────────────────────────────────────────────────


def test_settings_require_configure_to_read_or_write(
    client, seeded_pt_costing_config, pt_user_headers, pt_manager_headers
):
    denied = client.get(f"{BASE}/settings", headers=pt_user_headers)
    assert denied.status_code == 403, denied.text

    denied_put = client.put(
        f"{BASE}/settings",
        headers=pt_user_headers,
        json={"cost_per_man_hour": "1"},
    )
    assert denied_put.status_code == 403, denied_put.text

    allowed = client.get(f"{BASE}/settings", headers=pt_manager_headers)
    assert allowed.status_code == 200, allowed.text


def test_settings_put_round_trips(client, seeded_pt_costing_config, pt_manager_headers):
    updated = client.put(
        f"{BASE}/settings",
        headers=pt_manager_headers,
        json={"cost_per_man_hour": "77.5000", "margin_percentage": "12.5000"},
    )
    assert updated.status_code == 200, updated.text
    assert Decimal(str(updated.json()["cost_per_man_hour"])) == Decimal("77.5000")
    assert Decimal(str(updated.json()["margin_percentage"])) == Decimal("12.5000")

    fetched = client.get(f"{BASE}/settings", headers=pt_manager_headers)
    assert fetched.status_code == 200, fetched.text
    assert Decimal(str(fetched.json()["cost_per_man_hour"])) == Decimal("77.5000")
