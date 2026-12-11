"""Inventory RBAC — one app, three tiers (groundwork for NAP-136 / S7).

The split that matters: every tier can operate, only Manager and up may
reconfigure the warehouse (locations, settings), and only Admin may delete.
"""

from api.v1.inventory.permissions import APP_PERMISSIONS


def _stock_location_id(client, headers):
    resp = client.get("/inventory/locations?size=100", headers=headers)
    return next(
        row for row in resp.json()["items"] if row["complete_name"] == "WH/Stock"
    )["id"]


# ── Group sync ────────────────────────────────────────────────────────────────


def test_security_groups_are_synced_at_startup(db):
    from api.v1.security_groups.models import SecurityGroup

    for group_name, perms in APP_PERMISSIONS["inventory"].items():
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == "inventory",
                SecurityGroup.name == group_name,
            )
            .first()
        )
        assert group is not None, f"{group_name} should be auto-synced"
        assert set(group.permissions.split(",")) == set(perms)


def test_inventory_is_a_single_app_not_a_sub_app_split():
    """Products merged its sub-apps to kill cross-app 403s; inventory starts
    that way on purpose."""
    assert list(APP_PERMISSIONS.keys()) == ["inventory"]


# ── Read tier ─────────────────────────────────────────────────────────────────


def test_user_can_read_locations(client, inventory_user_headers, seeded_inventory):
    resp = client.get("/inventory/locations", headers=inventory_user_headers)
    assert resp.status_code == 200, resp.text


def test_user_can_read_settings(client, inventory_user_headers, seeded_inventory):
    resp = client.get("/inventory/settings/", headers=inventory_user_headers)
    assert resp.status_code == 200, resp.text


# ── Configure tier (Manager and up) ───────────────────────────────────────────


def test_user_cannot_create_locations(client, inventory_user_headers, seeded_inventory):
    stock_id = _stock_location_id(client, inventory_user_headers)
    resp = client.post(
        "/inventory/locations",
        json={"name": "User Bay", "location_id": stock_id},
        headers=inventory_user_headers,
    )
    assert resp.status_code == 403, resp.text


def test_user_cannot_change_settings(client, inventory_user_headers, seeded_inventory):
    resp = client.put(
        "/inventory/settings/",
        json={"storage_locations": False},
        headers=inventory_user_headers,
    )
    assert resp.status_code == 403, resp.text


def test_manager_can_create_locations(
    client, inventory_manager_headers, seeded_inventory
):
    stock_id = _stock_location_id(client, inventory_manager_headers)
    resp = client.post(
        "/inventory/locations",
        json={"name": "Manager Bay", "location_id": stock_id},
        headers=inventory_manager_headers,
    )
    assert resp.status_code == 201, resp.text


def test_manager_can_change_settings(
    client, inventory_manager_headers, seeded_inventory
):
    resp = client.put(
        "/inventory/settings/",
        json={"storage_locations": True},
        headers=inventory_manager_headers,
    )
    assert resp.status_code == 200, resp.text


# ── Delete tier (Admin only) ──────────────────────────────────────────────────


def test_manager_cannot_delete_locations(
    client, inventory_manager_headers, seeded_inventory
):
    stock_id = _stock_location_id(client, inventory_manager_headers)
    created = client.post(
        "/inventory/locations",
        json={"name": "Manager Delete Bay", "location_id": stock_id},
        headers=inventory_manager_headers,
    ).json()

    resp = client.delete(
        f"/inventory/locations/{created['id']}", headers=inventory_manager_headers
    )
    assert resp.status_code == 403, resp.text


def test_admin_can_delete_locations(client, inventory_admin_headers, seeded_inventory):
    stock_id = _stock_location_id(client, inventory_admin_headers)
    created = client.post(
        "/inventory/locations",
        json={"name": "Admin Delete Bay", "location_id": stock_id},
        headers=inventory_admin_headers,
    ).json()

    resp = client.delete(
        f"/inventory/locations/{created['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 204, resp.text


# ── Unauthenticated ───────────────────────────────────────────────────────────


def test_anonymous_access_is_rejected(client, seeded_inventory):
    resp = client.get("/inventory/locations")
    assert resp.status_code in (401, 403), resp.text
