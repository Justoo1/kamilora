"""ProductSettings singleton + implication graph (§7 / PROD-105b)."""


def test_get_creates_singleton_on_first_call(client, product_admin_headers):
    resp = client.get("/products/settings/", headers=product_admin_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # default flags + the five decimal-display digits present
    assert body["pricelist_mode"] == "basic"
    assert body["digits_product_price"] == 2


def test_update_partial(client, product_admin_headers):
    resp = client.put(
        "/products/settings/",
        json={"digits_product_price": 4},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["digits_product_price"] == 4
    assert body["digits_discount"] == 2  # untouched


def test_advanced_mode_requires_pricelists_enabled(client, product_admin_headers):
    resp = client.put(
        "/products/settings/",
        json={"pricelist_mode": "advanced", "pricelists_enabled": False},
        headers=product_admin_headers,
    )
    assert resp.status_code == 422


def test_disable_pricelists_forces_basic_mode(client, product_admin_headers):
    # First enable pricelists + advanced mode.
    r1 = client.put(
        "/products/settings/",
        json={"pricelists_enabled": True, "pricelist_mode": "advanced"},
        headers=product_admin_headers,
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["pricelist_mode"] == "advanced"
    # Disabling pricelists forces the mode back to basic.
    r2 = client.put(
        "/products/settings/",
        json={"pricelists_enabled": False},
        headers=product_admin_headers,
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["pricelist_mode"] == "basic"


def test_disable_discount_per_line_saves_cleanly(client, product_admin_headers):
    resp = client.put(
        "/products/settings/",
        json={"discount_per_line_enabled": False},
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text


# ── uom_enabled (NAP-156) ─────────────────────────────────────────────────────


def test_uom_enabled_defaults_on(client, product_admin_headers):
    """Deliberately unlike its neighbours in the flag block, which default off.

    Every tenant already holds UoM rows from the products seed, so defaulting
    this off would empty a screen that has real data on it the moment it ships —
    the NAP-143 `excluded_index` trap.
    """
    resp = client.get("/products/settings/", headers=product_admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["uom_enabled"] is True


def test_uom_enabled_round_trips(client, product_admin_headers):
    off = client.put(
        "/products/settings/",
        json={"uom_enabled": False},
        headers=product_admin_headers,
    )
    assert off.status_code == 200, off.text
    assert off.json()["uom_enabled"] is False

    reload = client.get("/products/settings/", headers=product_admin_headers)
    assert reload.json()["uom_enabled"] is False

    on = client.put(
        "/products/settings/",
        json={"uom_enabled": True},
        headers=product_admin_headers,
    )
    assert on.json()["uom_enabled"] is True


def test_turning_uom_off_leaves_the_uom_endpoints_working(
    client, product_admin_headers
):
    """Visibility is not access control (NAP-156). The flag hides the nav entry;
    it must not start refusing requests, or a tenant that switched it off could
    no longer read the units their products are priced in."""
    client.put(
        "/products/settings/",
        json={"uom_enabled": False},
        headers=product_admin_headers,
    )
    try:
        for path in ("/products/uoms", "/products/uom-categories"):
            resp = client.get(path, headers=product_admin_headers)
            assert resp.status_code == 200, f"{path}: {resp.text}"
    finally:
        client.put(
            "/products/settings/",
            json={"uom_enabled": True},
            headers=product_admin_headers,
        )


def test_uom_flag_is_not_writable_by_a_read_only_user(client, product_user_headers):
    """The toggle is rendered on an *inventory* screen, so the right that gates
    it is easy to get wrong — it is a products write, and nothing else."""
    resp = client.put(
        "/products/settings/",
        json={"uom_enabled": False},
        headers=product_user_headers,
    )
    assert resp.status_code == 403


def test_settings_user_cannot_update(client, product_user_headers):
    resp = client.put(
        "/products/settings/",
        json={"digits_product_price": 3},
        headers=product_user_headers,
    )
    assert resp.status_code == 403


def test_unauthenticated_blocked(isolated_client):
    assert isolated_client.get("/products/settings/").status_code in (401, 403)
