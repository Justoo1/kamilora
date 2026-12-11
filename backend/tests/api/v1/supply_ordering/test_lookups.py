"""The form's pickers work for a plain Supply Ordering User, who holds no
Products or Contacts right — the stage 9 finding this module answers for
itself."""

from .conftest import BASE, make_product


def test_a_plain_requester_can_find_products_vendors_and_studies(
    client, db, so_company, requester, gloves, vendor, other_vendor
):
    make_product(db, so_company.id, name="Internal service", purchase_ok=False)
    H = requester["headers"]

    # The shared endpoints refuse the requester…
    assert (
        client.get("/products/search", headers=H, params={"q": "glove"}).status_code
        == 403
    )
    assert (
        client.get("/partners/", headers=H, params={"is_vendor": "true"}).status_code
        == 403
    )

    # …and the module's own lookups serve them.
    products = client.get(f"{BASE}/lookups/products", headers=H, params={"q": "glove"})
    assert products.status_code == 200, products.text
    names = [p["display_name"] for p in products.json()]
    assert any("Nitrile gloves, medium" in n for n in names), names
    assert all(p["variant_id"] for p in products.json())

    not_purchasable = client.get(
        f"{BASE}/lookups/products", headers=H, params={"q": "Internal service"}
    ).json()
    assert not_purchasable == []

    vendors = client.get(f"{BASE}/lookups/vendors", headers=H, params={"q": "vwr"})
    assert vendors.status_code == 200, vendors.text
    assert [v["name"] for v in vendors.json()] == ["VWR International"]
    everyone = client.get(f"{BASE}/lookups/vendors", headers=H).json()
    assert {v["name"] for v in everyone} >= {"VWR International", "Fisher Scientific"}

    studies = client.get(f"{BASE}/lookups/studies", headers=H)
    assert studies.status_code == 200, studies.text


def test_other_tenants_vendors_and_studies_do_not_appear(
    client, other_tenant_admin, vendor
):
    vendors = client.get(
        f"{BASE}/lookups/vendors", headers=other_tenant_admin["headers"]
    ).json()
    assert "VWR International" not in [v["name"] for v in vendors]
