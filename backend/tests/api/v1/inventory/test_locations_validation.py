"""Location guards — cycles, duplicate siblings, and delete protection.

These are the edge cases NAP-130 calls out: a location must never end up inside
its own subtree, siblings must stay distinguishable, and nothing gets orphaned.
"""

import pytest


def _stock_location_id(client, headers):
    resp = client.get("/inventory/locations?size=100", headers=headers)
    return next(
        row for row in resp.json()["items"] if row["complete_name"] == "WH/Stock"
    )["id"]


def _create(client, headers, name, parent_id=None):
    return client.post(
        "/inventory/locations",
        json={"name": name, "location_id": parent_id},
        headers=headers,
    )


# ── Cycles ────────────────────────────────────────────────────────────────────


def test_location_cannot_be_its_own_parent(
    client, inventory_admin_headers, seeded_inventory
):
    stock_id = _stock_location_id(client, inventory_admin_headers)
    loc = _create(client, inventory_admin_headers, "Self Ref Bay", stock_id).json()

    resp = client.patch(
        f"/inventory/locations/{loc['id']}",
        json={"location_id": loc["id"]},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 409, resp.text


def test_location_cannot_move_into_its_own_subtree(
    client, inventory_admin_headers, seeded_inventory
):
    stock_id = _stock_location_id(client, inventory_admin_headers)
    parent = _create(client, inventory_admin_headers, "Cycle Parent", stock_id).json()
    child = _create(client, inventory_admin_headers, "Cycle Child", parent["id"]).json()

    resp = client.patch(
        f"/inventory/locations/{parent['id']}",
        json={"location_id": child["id"]},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 409, resp.text


def test_unknown_parent_is_404(client, inventory_admin_headers, seeded_inventory):
    resp = _create(
        client,
        inventory_admin_headers,
        "Orphan Bay",
        "00000000-0000-0000-0000-000000000000",
    )
    assert resp.status_code == 404, resp.text


# ── Duplicate siblings ────────────────────────────────────────────────────────


def test_duplicate_sibling_name_rejected(
    client, inventory_admin_headers, seeded_inventory
):
    stock_id = _stock_location_id(client, inventory_admin_headers)
    assert (
        _create(client, inventory_admin_headers, "Twin Bay", stock_id).status_code
        == 201
    )

    dupe = _create(client, inventory_admin_headers, "Twin Bay", stock_id)
    assert dupe.status_code == 409, dupe.text


def test_duplicate_check_is_case_insensitive(
    client, inventory_admin_headers, seeded_inventory
):
    stock_id = _stock_location_id(client, inventory_admin_headers)
    _create(client, inventory_admin_headers, "Case Bay", stock_id)

    dupe = _create(client, inventory_admin_headers, "case bay", stock_id)
    assert dupe.status_code == 409, dupe.text


def test_same_name_allowed_under_different_parents(
    client, inventory_admin_headers, seeded_inventory
):
    stock_id = _stock_location_id(client, inventory_admin_headers)
    other = _create(client, inventory_admin_headers, "Other Branch", stock_id).json()

    a = _create(client, inventory_admin_headers, "Bay 1", stock_id)
    b = _create(client, inventory_admin_headers, "Bay 1", other["id"])
    assert a.status_code == 201, a.text
    assert b.status_code == 201, b.text


def test_duplicate_top_level_name_rejected(
    client, inventory_admin_headers, seeded_inventory
):
    """Top-level rows have a NULL parent, which the table's unique index can't
    police — the service check is the only thing standing here."""
    assert _create(client, inventory_admin_headers, "Root Depot").status_code == 201
    dupe = _create(client, inventory_admin_headers, "Root Depot")
    assert dupe.status_code == 409, dupe.text


def test_rename_onto_existing_sibling_rejected(
    client, inventory_admin_headers, seeded_inventory
):
    stock_id = _stock_location_id(client, inventory_admin_headers)
    _create(client, inventory_admin_headers, "Rename Target", stock_id)
    mover = _create(client, inventory_admin_headers, "Rename Source", stock_id).json()

    resp = client.patch(
        f"/inventory/locations/{mover['id']}",
        json={"name": "Rename Target"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 409, resp.text


def test_renaming_a_location_to_its_own_name_is_allowed(
    client, inventory_admin_headers, seeded_inventory
):
    """The duplicate check must exclude the row being edited, or every no-op
    save would 409."""
    stock_id = _stock_location_id(client, inventory_admin_headers)
    loc = _create(client, inventory_admin_headers, "Idle Bay", stock_id).json()

    resp = client.patch(
        f"/inventory/locations/{loc['id']}",
        json={"name": "Idle Bay"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text


def test_blank_name_rejected(client, inventory_admin_headers, seeded_inventory):
    resp = client.post(
        "/inventory/locations",
        json={"name": "   "},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text


def test_invalid_usage_rejected(client, inventory_admin_headers, seeded_inventory):
    resp = client.post(
        "/inventory/locations",
        json={"name": "Bad Usage Bay", "usage": "warehouse"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text


@pytest.mark.parametrize("usage", ["view", "transit"])
def test_only_internal_locations_can_be_created(
    client, inventory_admin_headers, seeded_inventory, usage
):
    """View and transit locations are the system's own (the warehouse root, the
    two-step "In transit" hop); a person only ever makes shelves and rooms."""
    resp = client.post(
        "/inventory/locations",
        json={"name": f"{usage.title()} Bay", "usage": usage},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "Only shelves can be created here." in resp.text


def test_an_edit_cannot_change_a_locations_type(
    client, inventory_admin_headers, seeded_inventory
):
    created = client.post(
        "/inventory/locations",
        json={"name": "Typed Bay"},
        headers=inventory_admin_headers,
    ).json()

    resp = client.patch(
        f"/inventory/locations/{created['id']}",
        json={"name": "Typed Bay 2", "usage": "view"},
        headers=inventory_admin_headers,
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "Typed Bay 2"
    assert resp.json()["usage"] == "internal"


# ── Delete guards ─────────────────────────────────────────────────────────────


def test_delete_blocked_when_children_exist(
    client, inventory_admin_headers, seeded_inventory
):
    stock_id = _stock_location_id(client, inventory_admin_headers)
    parent = _create(client, inventory_admin_headers, "Guard Parent", stock_id).json()
    _create(client, inventory_admin_headers, "Guard Child", parent["id"])

    resp = client.delete(
        f"/inventory/locations/{parent['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 409, resp.text


def test_delete_blocked_for_seeded_structure(
    client, inventory_admin_headers, seeded_inventory
):
    """WH/Input is part of the warehouse skeleton — undeletable even though it
    has no children."""
    resp = client.get("/inventory/locations?size=100", headers=inventory_admin_headers)
    wh_input = next(
        row for row in resp.json()["items"] if row["complete_name"] == "WH/Input"
    )

    deleted = client.delete(
        f"/inventory/locations/{wh_input['id']}", headers=inventory_admin_headers
    )
    assert deleted.status_code == 409, deleted.text
