"""Sorting the purchase orders list by a selected field.

No dedicated `purchase` test directory existed before this file — uses the
root conftest's `admin_auth_headers`/`seeded_company` (admin bypasses the
`require_permission` check `create_purchase_order_endpoint` sits behind)
rather than adding a module-specific role-user fixture set for one feature.
"""

import uuid


def _vendor(db, seeded_company):
    from api.v1.partners.models import Partner, PartnerType

    partner = Partner(
        company_id=seeded_company.id,
        name=f"Sort Probe Vendor {uuid.uuid4().hex[:6]}",
        partner_type=PartnerType.company,
        is_vendor=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def _create_order(client, headers, vendor_id, *, amount, **overrides):
    payload = {
        "vendor_id": str(vendor_id),
        "date_order": "2026-02-01",
        "lines": [
            {"description": "Sort probe line", "product_qty": "1", "price_unit": amount}
        ],
        **overrides,
    }
    response = client.post("/purchase/orders", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def test_sort_by_amount_total_ascending_and_descending(
    client, db, admin_auth_headers, seeded_company
):
    vendor = _vendor(db, seeded_company)
    for amount in ("300.00", "100.00", "200.00"):
        _create_order(client, admin_auth_headers, vendor.id, amount=amount)

    def totals(sort: str) -> list[float]:
        items = client.get(
            f"/purchase/orders?vendor_id={vendor.id}&sort={sort}&size=50",
            headers=admin_auth_headers,
        ).json()["items"]
        return [float(r["amount_total"]) for r in items]

    assert totals("amount_total") == [100.0, 200.0, 300.0]
    assert totals("-amount_total") == [300.0, 200.0, 100.0]


def test_an_unrecognized_sort_key_falls_back_instead_of_erroring(
    client, db, admin_auth_headers, seeded_company
):
    vendor = _vendor(db, seeded_company)
    _create_order(client, admin_auth_headers, vendor.id, amount="100.00")
    response = client.get(
        "/purchase/orders?sort=not_a_real_column", headers=admin_auth_headers
    )
    assert response.status_code == 200, response.text
