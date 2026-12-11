"""Multi-tenant isolation + the shared-virtual-location carve-out (NAP-130).

The rule this file pins down: a tenant reads its own locations *plus* the shared
virtual endpoints, and writes only what it owns. Cross-tenant rows are invisible
(404); shared rows are visible but not writable (403).
"""


def _stock_location_id(client, headers):
    resp = client.get("/inventory/locations?size=100", headers=headers)
    return next(
        row for row in resp.json()["items"] if row["complete_name"] == "WH/Stock"
    )["id"]


def _shared_location(client, headers):
    resp = client.get("/inventory/locations?size=100", headers=headers)
    return next(row for row in resp.json()["items"] if row["is_shared"])


def test_cross_tenant_location_is_404(
    client, inventory_admin_headers, other_tenant_headers, seeded_inventory
):
    """AC — a location in company A is not found for company B."""
    stock_id = _stock_location_id(client, inventory_admin_headers)

    resp = client.get(f"/inventory/locations/{stock_id}", headers=other_tenant_headers)
    assert resp.status_code == 404, resp.text


def test_cross_tenant_update_is_404(
    client, inventory_admin_headers, other_tenant_headers, seeded_inventory
):
    stock_id = _stock_location_id(client, inventory_admin_headers)

    resp = client.patch(
        f"/inventory/locations/{stock_id}",
        json={"name": "Hijacked"},
        headers=other_tenant_headers,
    )
    assert resp.status_code == 404, resp.text


def test_cross_tenant_delete_is_404(
    client, inventory_admin_headers, other_tenant_headers, seeded_inventory
):
    stock_id = _stock_location_id(client, inventory_admin_headers)

    resp = client.delete(
        f"/inventory/locations/{stock_id}", headers=other_tenant_headers
    )
    assert resp.status_code == 404, resp.text


def test_list_never_leaks_another_tenants_locations(
    client, db, inventory_admin_headers, other_tenant_headers, seeded_inventory
):
    from api.v1.inventory.seed import seed_inventory_defaults

    seed_inventory_defaults(db)  # give the other tenant its own warehouse too

    mine = client.get("/inventory/locations?size=100", headers=inventory_admin_headers)
    theirs = client.get("/inventory/locations?size=100", headers=other_tenant_headers)

    my_owned = {r["id"] for r in mine.json()["items"] if not r["is_shared"]}
    their_owned = {r["id"] for r in theirs.json()["items"] if not r["is_shared"]}

    assert my_owned and their_owned
    assert my_owned.isdisjoint(their_owned)


def test_shared_virtual_locations_resolve_for_every_tenant(
    client, db, inventory_admin_headers, other_tenant_headers, seeded_inventory
):
    """NFR — shared virtuals resolve for all companies without leaking owned
    rows. Both tenants must see the *same* virtual location rows."""
    from api.v1.inventory.seed import seed_inventory_defaults

    seed_inventory_defaults(db)

    mine = client.get("/inventory/locations?size=100", headers=inventory_admin_headers)
    theirs = client.get("/inventory/locations?size=100", headers=other_tenant_headers)

    my_shared = {r["id"] for r in mine.json()["items"] if r["is_shared"]}
    their_shared = {r["id"] for r in theirs.json()["items"] if r["is_shared"]}

    assert my_shared
    assert my_shared == their_shared


def test_shared_virtual_location_is_read_only(
    client, inventory_admin_headers, seeded_inventory
):
    """403 not 404: the caller can plainly see the row, it just isn't theirs."""
    shared = _shared_location(client, inventory_admin_headers)

    resp = client.patch(
        f"/inventory/locations/{shared['id']}",
        json={"name": "Renamed Vendors"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 403, resp.text


def test_shared_virtual_location_cannot_be_deleted(
    client, inventory_admin_headers, seeded_inventory
):
    shared = _shared_location(client, inventory_admin_headers)

    resp = client.delete(
        f"/inventory/locations/{shared['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 403, resp.text


def test_shared_virtual_location_is_readable(
    client, inventory_admin_headers, seeded_inventory
):
    shared = _shared_location(client, inventory_admin_headers)

    resp = client.get(
        f"/inventory/locations/{shared['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_shared"] is True


def test_a_tenant_may_parent_onto_a_shared_virtual_location(
    client, inventory_admin_headers, seeded_inventory
):
    """Reading a shared location is enough to use it as a parent — the write
    guard is about editing the shared row itself, not referencing it."""
    shared = _shared_location(client, inventory_admin_headers)

    resp = client.post(
        "/inventory/locations",
        json={"name": "Vendor Staging", "location_id": shared["id"]},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["company_id"] is not None


def test_settings_are_per_tenant(
    client, inventory_admin_headers, other_tenant_headers, seeded_inventory
):
    client.put(
        "/inventory/settings/",
        json={"storage_locations": False},
        headers=inventory_admin_headers,
    )

    theirs = client.get("/inventory/settings/", headers=other_tenant_headers)
    assert theirs.status_code == 200, theirs.text
    assert theirs.json()["storage_locations"] is True  # untouched by the other tenant
