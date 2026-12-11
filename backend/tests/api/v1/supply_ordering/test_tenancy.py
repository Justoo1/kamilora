"""One tenant cannot see, change or count another's requests. The other
tenant's user is a Supply Admin, so every 404 here is about tenancy."""

from .conftest import BASE


def test_other_tenant_cannot_read_or_change_a_request(
    client, other_tenant_admin, item_request
):
    headers = other_tenant_admin["headers"]
    rid = item_request["id"]
    assert client.get(f"{BASE}/item-requests/{rid}", headers=headers).status_code == 404
    assert (
        client.patch(
            f"{BASE}/item-requests/{rid}", headers=headers, json={"quantity": "9"}
        ).status_code
        == 404
    )
    for action in ("approve", "reject", "archive", "unarchive"):
        assert (
            client.post(
                f"{BASE}/item-requests/{rid}/{action}", headers=headers
            ).status_code
            == 404
        ), action
    assert (
        client.delete(f"{BASE}/item-requests/{rid}", headers=headers).status_code == 404
    )


def test_other_tenant_list_and_summary_do_not_include_it(
    client, other_tenant_admin, item_request
):
    headers = other_tenant_admin["headers"]
    listed = client.get(f"{BASE}/item-requests", headers=headers).json()
    assert item_request["id"] not in [r["id"] for r in listed["items"]]
    summary = client.get(f"{BASE}/item-requests/summary", headers=headers).json()
    assert summary["total"] == 0


def test_bulk_action_skips_another_tenants_rows(
    client, other_tenant_admin, item_request
):
    response = client.post(
        f"{BASE}/item-requests/bulk/approve",
        headers=other_tenant_admin["headers"],
        json={"ids": [item_request["id"]]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["done"] == 0
    assert len(body["skipped"]) == 1


def test_cannot_request_another_tenants_product_or_vendor(
    client, other_tenant_admin, gloves, vendor
):
    from .conftest import next_week

    response = client.post(
        f"{BASE}/item-requests",
        headers=other_tenant_admin["headers"],
        json={
            "product_id": str(gloves.id),
            "quantity": "1",
            "date_needed": next_week(),
            "vendor_id": str(vendor.id),
            "unit_price": "1",
        },
    )
    assert response.status_code == 404, response.text
