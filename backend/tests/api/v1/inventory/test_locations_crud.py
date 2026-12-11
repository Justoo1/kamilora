"""Location CRUD + the derived complete_name path (NAP-130 / S1)."""

from api.v1.inventory.models import LocationUsage, StockLocation


def _stock_location_id(client, headers):
    """The tenant's WH/Stock — the usual parent for a new shelf."""
    resp = client.get("/inventory/locations?size=100", headers=headers)
    assert resp.status_code == 200, resp.text
    stock = next(
        row for row in resp.json()["items"] if row["complete_name"] == "WH/Stock"
    )
    return stock["id"]


def test_create_shelf_under_stock_builds_complete_name(
    client, inventory_admin_headers, seeded_inventory
):
    parent_id = _stock_location_id(client, inventory_admin_headers)

    resp = client.post(
        "/inventory/locations",
        json={"name": "Cellar", "usage": "internal", "location_id": parent_id},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["complete_name"] == "WH/Stock/Cellar"
    assert body["usage"] == "internal"
    assert body["is_shared"] is False


def test_create_top_level_location_has_bare_name_as_path(
    client, inventory_admin_headers, seeded_inventory
):
    resp = client.post(
        "/inventory/locations",
        json={"name": "Offsite Depot", "usage": "internal"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["complete_name"] == "Offsite Depot"


def test_rename_parent_cascades_to_descendants(
    client, db, inventory_admin_headers, seeded_inventory
):
    """AC — renaming a parent reflows every descendant's path."""
    stock_id = _stock_location_id(client, inventory_admin_headers)

    mid = client.post(
        "/inventory/locations",
        json={"name": "Aisle", "location_id": stock_id},
        headers=inventory_admin_headers,
    ).json()
    leaf = client.post(
        "/inventory/locations",
        json={"name": "Bin 7", "location_id": mid["id"]},
        headers=inventory_admin_headers,
    ).json()
    assert leaf["complete_name"] == "WH/Stock/Aisle/Bin 7"

    renamed = client.patch(
        f"/inventory/locations/{mid['id']}",
        json={"name": "Aisle A"},
        headers=inventory_admin_headers,
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["complete_name"] == "WH/Stock/Aisle A"

    db.expire_all()
    child = db.query(StockLocation).filter_by(id=leaf["id"]).first()
    assert child.complete_name == "WH/Stock/Aisle A/Bin 7"


def test_reparent_moves_the_whole_subtree(
    client, db, inventory_admin_headers, seeded_inventory
):
    stock_id = _stock_location_id(client, inventory_admin_headers)

    branch = client.post(
        "/inventory/locations",
        json={"name": "Zone Z", "location_id": stock_id},
        headers=inventory_admin_headers,
    ).json()
    leaf = client.post(
        "/inventory/locations",
        json={"name": "Rack 1", "location_id": branch["id"]},
        headers=inventory_admin_headers,
    ).json()

    # Move the branch to the top level; the leaf follows.
    moved = client.patch(
        f"/inventory/locations/{branch['id']}",
        json={"location_id": None},
        headers=inventory_admin_headers,
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["complete_name"] == "Zone Z"

    db.expire_all()
    assert (
        db.query(StockLocation).filter_by(id=leaf["id"]).first().complete_name
        == "Zone Z/Rack 1"
    )


def test_get_single_location(client, inventory_admin_headers, seeded_inventory):
    stock_id = _stock_location_id(client, inventory_admin_headers)
    resp = client.get(
        f"/inventory/locations/{stock_id}", headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["complete_name"] == "WH/Stock"


def test_list_filters_by_usage(client, inventory_admin_headers, seeded_inventory):
    resp = client.get(
        "/inventory/locations?usage=view&size=100", headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert items and all(row["usage"] == "view" for row in items)


def test_list_search_matches_path(client, inventory_admin_headers, spare_shelf):
    """A fragment of the PATH finds the row, not just a fragment of the name.

    Searched for "Shelf" before, which appears in both, so the test passed
    whether or not `complete_name` was being matched at all. "Stock/<name>"
    appears only in the path. Uses a shelf of its own: the seed makes none.
    """
    resp = client.get(
        f"/inventory/locations?q=Stock/{spare_shelf.name}&size=100",
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    names = {row["name"] for row in resp.json()["items"]}
    assert spare_shelf.name in names


def test_delete_leaf_location(client, inventory_admin_headers, seeded_inventory):
    stock_id = _stock_location_id(client, inventory_admin_headers)
    created = client.post(
        "/inventory/locations",
        json={"name": "Temp Bay", "location_id": stock_id},
        headers=inventory_admin_headers,
    ).json()

    resp = client.delete(
        f"/inventory/locations/{created['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 204, resp.text

    gone = client.get(
        f"/inventory/locations/{created['id']}", headers=inventory_admin_headers
    )
    assert gone.status_code == 404


def test_usage_defaults_to_internal(client, inventory_admin_headers, seeded_inventory):
    resp = client.post(
        "/inventory/locations",
        json={"name": "Default Usage Bay"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["usage"] == LocationUsage.internal.value


def test_warehouses_and_picking_types_are_readable(
    client, inventory_admin_headers, seeded_inventory
):
    wh = client.get("/inventory/warehouses", headers=inventory_admin_headers)
    assert wh.status_code == 200, wh.text
    assert wh.json()["items"][0]["code"] == "WH"

    types = client.get("/inventory/picking-types", headers=inventory_admin_headers)
    assert types.status_code == 200, types.text
    # Subset, not equality: the seed lays down these two, and this module's
    # tenant is shared and not rolled back between tests, so another module that
    # mints a type of its own must not fail this one. What is being asserted is
    # that the seeded pair is readable — not that nothing else exists.
    assert {"incoming", "outgoing"} <= {t["code"] for t in types.json()["items"]}
