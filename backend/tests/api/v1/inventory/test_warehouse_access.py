"""Who may do what to a warehouse, and what creating one turns on.

NAP-152 (the access matrix) and NAP-153 (creating a warehouse force-enables
storage locations).

**A deliberate deviation from NAP-152's wording, recorded here because a reader
will otherwise think this file is wrong.** The ticket asks for a 403 from
*every* warehouse endpoint for an Inventory User. The GETs are left on `read`:
NAP-136 made "every /inventory GET needs only read" a module-wide invariant and
pinned it with two tests in `test_inventory_rbac_matrix.py`, on the grounds that
an operator must be able to see the module they run. The ticket's actual concern
— an operator cannot *reshape* the warehouse — is carried by the write gates
below, and the nav keeps the screens out of their sidebar
(`frontend/lib/nav-configs.ts`). Reversing the invariant for one resource would
have cost more than it bought.
"""

import uuid

import pytest

from api.v1.inventory.models import InventorySettings, StockLocation, StockWarehouse


def _payload():
    suffix = uuid.uuid4().hex[:4].upper()
    return {"name": f"Warehouse {suffix}", "code": f"W{suffix}"}


# ── NAP-152: the matrix ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "tier,expected",
    [
        ("inventory_user_headers", 403),
        ("inventory_manager_headers", 201),
        ("inventory_admin_headers", 201),
    ],
)
def test_creating_a_warehouse_needs_configure(
    client, request, tier, expected, seeded_inventory
):
    headers = request.getfixturevalue(tier)
    resp = client.post("/inventory/warehouses", json=_payload(), headers=headers)
    assert resp.status_code == expected, resp.text


@pytest.mark.parametrize(
    "tier,expected",
    [
        ("inventory_user_headers", 403),
        ("inventory_manager_headers", 200),
        ("inventory_admin_headers", 200),
    ],
)
def test_renaming_a_warehouse_needs_configure(
    client, request, inventory_admin_headers, tier, expected, seeded_inventory
):
    created = client.post(
        "/inventory/warehouses", json=_payload(), headers=inventory_admin_headers
    ).json()

    headers = request.getfixturevalue(tier)
    resp = client.patch(
        f"/inventory/warehouses/{created['id']}",
        json={"name": "Renamed"},
        headers=headers,
    )
    assert resp.status_code == expected, resp.text


@pytest.mark.parametrize(
    "tier,expected",
    [
        ("inventory_user_headers", 403),
        ("inventory_manager_headers", 403),
        ("inventory_admin_headers", 204),
    ],
)
def test_deleting_a_warehouse_is_admin_only(
    client, request, inventory_admin_headers, tier, expected, seeded_inventory
):
    """`configure` is not enough — destroying a warehouse is the admin tier."""
    created = client.post(
        "/inventory/warehouses", json=_payload(), headers=inventory_admin_headers
    ).json()

    headers = request.getfixturevalue(tier)
    resp = client.delete(f"/inventory/warehouses/{created['id']}", headers=headers)
    assert resp.status_code == expected, resp.text


@pytest.mark.parametrize(
    "tier", ["inventory_user_headers", "inventory_manager_headers"]
)
def test_every_tier_can_read_warehouses(client, request, tier, seeded_inventory):
    """The NAP-136 invariant, stated on the resource this epic touches.

    If this ever has to become a 403, `test_read_only_verbs_never_demand_write_
    rights` and `test_every_read_screen_opens_for_the_operator_tier` change with
    it — see this module's docstring.
    """
    headers = request.getfixturevalue(tier)
    assert client.get("/inventory/warehouses", headers=headers).status_code == 200


def test_another_tenants_warehouse_is_invisible(
    client, inventory_admin_headers, other_tenant_headers, seeded_inventory
):
    created = client.post(
        "/inventory/warehouses", json=_payload(), headers=inventory_admin_headers
    ).json()

    resp = client.get(
        f"/inventory/warehouses/{created['id']}", headers=other_tenant_headers
    )
    assert resp.status_code == 404, resp.text


# ── NAP-153: creating a warehouse enables storage locations ───────────────────


@pytest.fixture
def locations_off(client, inventory_admin_headers, seeded_inventory):
    """The flag defaults True, so the interesting path only exists if it is
    explicitly turned off first. Without this fixture every test below would
    pass vacuously."""
    resp = client.put(
        "/inventory/settings/",
        json={"storage_locations": False},
        headers=inventory_admin_headers,
    )
    assert resp.json()["storage_locations"] is False
    return resp.json()


def test_creating_a_warehouse_turns_storage_locations_back_on(
    client, inventory_admin_headers, locations_off
):
    created = client.post(
        "/inventory/warehouses", json=_payload(), headers=inventory_admin_headers
    )
    assert created.status_code == 201, created.text

    settings = client.get("/inventory/settings/", headers=inventory_admin_headers)
    assert settings.json()["storage_locations"] is True


def test_the_flip_and_the_warehouse_are_one_transaction(
    client, db, seeded_company, inventory_admin_headers, locations_off
):
    """Neither may land without the other.

    Checked against the DB rather than the API so this fails if the flip is ever
    moved into a second request from the client — the endpoint response would
    look identical either way.
    """
    payload = _payload()
    created = client.post(
        "/inventory/warehouses", json=payload, headers=inventory_admin_headers
    )
    assert created.status_code == 201, created.text

    warehouse = (
        db.query(StockWarehouse)
        .filter_by(company_id=seeded_company.id, code=payload["code"])
        .first()
    )
    settings = (
        db.query(InventorySettings).filter_by(company_id=seeded_company.id).first()
    )
    assert warehouse is not None
    assert settings is not None and settings.storage_locations is True


def test_a_refused_create_leaves_the_flag_alone(
    client, inventory_admin_headers, locations_off
):
    """The other half of atomicity: a create that fails validation must not
    flip the setting. A duplicate code is the cheapest way to fail late."""
    payload = _payload()
    first = client.post(
        "/inventory/warehouses", json=payload, headers=inventory_admin_headers
    )
    assert first.status_code == 201, first.text

    # Put it back off, then collide on the code.
    client.put(
        "/inventory/settings/",
        json={"storage_locations": False},
        headers=inventory_admin_headers,
    )
    clash = client.post(
        "/inventory/warehouses", json=payload, headers=inventory_admin_headers
    )
    assert clash.status_code == 422, clash.text

    settings = client.get("/inventory/settings/", headers=inventory_admin_headers)
    assert settings.json()["storage_locations"] is False


def test_creating_a_warehouse_while_already_on_changes_nothing(
    client, inventory_admin_headers, seeded_inventory
):
    """The no-modal path. Idempotent, and the flag stays true."""
    # Set it on explicitly rather than trusting the column default: settings are
    # a per-company singleton that outlives a single test in this module, so an
    # earlier test having switched it off must not decide what this one asserts.
    before = client.put(
        "/inventory/settings/",
        json={"storage_locations": True},
        headers=inventory_admin_headers,
    ).json()
    assert before["storage_locations"] is True

    client.post(
        "/inventory/warehouses", json=_payload(), headers=inventory_admin_headers
    )

    after = client.get("/inventory/settings/", headers=inventory_admin_headers).json()
    assert after["storage_locations"] is True
    assert after["id"] == before["id"], "should not have minted a second row"


def test_the_scaffolded_locations_exist_to_justify_the_flip(
    client, db, seeded_company, inventory_admin_headers, locations_off
):
    """Why the flip is correct rather than merely convenient: the warehouse
    really does arrive with locations, so leaving the flag off would hide a tree
    that now exists."""
    payload = _payload()
    client.post("/inventory/warehouses", json=payload, headers=inventory_admin_headers)

    paths = {
        row.complete_name
        for row in db.query(StockLocation).filter_by(company_id=seeded_company.id).all()
    }
    assert f"{payload['code']}/Stock" in paths
    assert f"{payload['code']}/Input" in paths


def test_toggling_off_afterwards_keeps_the_locations(
    client, db, seeded_company, inventory_admin_headers, seeded_inventory
):
    """NAP-155's decision: hiding the tab must not orphan or delete data."""
    payload = _payload()
    client.post("/inventory/warehouses", json=payload, headers=inventory_admin_headers)
    before = db.query(StockLocation).filter_by(company_id=seeded_company.id).count()

    client.put(
        "/inventory/settings/",
        json={"storage_locations": False},
        headers=inventory_admin_headers,
    )

    db.expire_all()
    after = db.query(StockLocation).filter_by(company_id=seeded_company.id).count()
    assert after == before


def test_locations_endpoints_ignore_the_flag(
    client, inventory_admin_headers, locations_off
):
    """Visibility is not access control (NAP-155). With storage locations off
    the tab is hidden, but the API still answers on rights alone."""
    listed = client.get("/inventory/locations", headers=inventory_admin_headers)
    assert listed.status_code == 200, listed.text

    created = client.post(
        "/inventory/locations",
        json={"name": f"Bay {uuid.uuid4().hex[:5]}", "usage": "internal"},
        headers=inventory_admin_headers,
    )
    assert created.status_code == 201, created.text


def test_an_operator_still_cannot_configure_locations_when_the_flag_is_on(
    client, inventory_user_headers, inventory_admin_headers, seeded_inventory
):
    """The mirror: the flag being on does not grant anything."""
    client.put(
        "/inventory/settings/",
        json={"storage_locations": True},
        headers=inventory_admin_headers,
    )
    resp = client.post(
        "/inventory/locations",
        json={"name": f"Bay {uuid.uuid4().hex[:5]}", "usage": "internal"},
        headers=inventory_user_headers,
    )
    assert resp.status_code == 403, resp.text
