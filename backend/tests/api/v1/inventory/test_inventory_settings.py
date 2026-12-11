"""Inventory settings singleton — the Storage Locations toggle (NAP-130)."""


def test_get_creates_singleton_on_first_call(client, inventory_admin_headers):
    resp = client.get("/inventory/settings/", headers=inventory_admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["storage_locations"] is True


def test_toggle_persists(client, inventory_admin_headers):
    """AC — toggle Storage Locations off, reload, it stays off."""
    off = client.put(
        "/inventory/settings/",
        json={"storage_locations": False},
        headers=inventory_admin_headers,
    )
    assert off.status_code == 200, off.text
    assert off.json()["storage_locations"] is False

    reload = client.get("/inventory/settings/", headers=inventory_admin_headers)
    assert reload.json()["storage_locations"] is False


def test_toggle_back_on(client, inventory_admin_headers):
    client.put(
        "/inventory/settings/",
        json={"storage_locations": False},
        headers=inventory_admin_headers,
    )
    on = client.put(
        "/inventory/settings/",
        json={"storage_locations": True},
        headers=inventory_admin_headers,
    )
    assert on.json()["storage_locations"] is True


def test_empty_payload_is_a_no_op(client, inventory_admin_headers):
    before = client.get("/inventory/settings/", headers=inventory_admin_headers).json()
    resp = client.put("/inventory/settings/", json={}, headers=inventory_admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["storage_locations"] == before["storage_locations"]


def test_settings_id_is_stable_across_calls(client, inventory_admin_headers):
    """It's a singleton — repeated GETs must not keep minting rows."""
    first = client.get("/inventory/settings/", headers=inventory_admin_headers).json()
    second = client.get("/inventory/settings/", headers=inventory_admin_headers).json()
    assert first["id"] == second["id"]


# ── The company-wide expiry window (NAP-208) ─────────────────────────────────


def test_no_window_set_means_the_built_in_default(client, inventory_admin_headers):
    """None, not 30. The two are different answers: a stored 30 would be a
    decision somebody made, and there would be no way left to say "I have not
    decided" — which is what a product category needs to inherit through.
    """
    resp = client.get("/inventory/settings/", headers=inventory_admin_headers)

    assert resp.status_code == 200, resp.text
    assert resp.json()["expiry_horizon_days"] is None


def test_the_window_persists(client, inventory_admin_headers):
    saved = client.put(
        "/inventory/settings/",
        json={"expiry_horizon_days": 90},
        headers=inventory_admin_headers,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["expiry_horizon_days"] == 90

    reload = client.get("/inventory/settings/", headers=inventory_admin_headers)
    assert reload.json()["expiry_horizon_days"] == 90

    # Put it back: this row is a per-company singleton that outlives the test,
    # so leaving 90 on it rewrites the answer for everything that runs after.
    client.put(
        "/inventory/settings/",
        json={"expiry_horizon_days": None},
        headers=inventory_admin_headers,
    )


def test_clearing_the_window_is_a_different_request_from_omitting_it(
    client, inventory_admin_headers
):
    """Sending null means "go back to the built-in default". Not sending the
    field means "leave it alone" — and the storage-locations toggle beside it
    must survive either."""
    client.put(
        "/inventory/settings/",
        json={"expiry_horizon_days": 90},
        headers=inventory_admin_headers,
    )

    untouched = client.put(
        "/inventory/settings/",
        json={"storage_locations": True},
        headers=inventory_admin_headers,
    )
    assert untouched.json()["expiry_horizon_days"] == 90

    cleared = client.put(
        "/inventory/settings/",
        json={"expiry_horizon_days": None},
        headers=inventory_admin_headers,
    )
    assert cleared.json()["expiry_horizon_days"] is None
    assert cleared.json()["storage_locations"] is True


def test_a_window_nobody_meant_to_type_is_refused(client, inventory_admin_headers):
    resp = client.put(
        "/inventory/settings/",
        json={"expiry_horizon_days": 9999},
        headers=inventory_admin_headers,
    )

    assert resp.status_code == 422, resp.text
