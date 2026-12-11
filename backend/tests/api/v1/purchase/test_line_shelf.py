"""An order line can name the shelf its goods go to (2026-10-20).

Inventory's Replenish raises RFQs for reordering rules, and a rule can watch a
sub-shelf; the line remembers it so the receipt lands there. The order form
sends every line back on save, so the shelf is read out with each line and
taken back in — and, coming in through the API, it must be one of this
company's own shelves.
"""

import uuid

from api.v1.inventory.models import LocationUsage, StockLocation


def _vendor(db, company_id):
    from api.v1.partners.models import Partner, PartnerType

    partner = Partner(
        company_id=company_id,
        name=f"Shelf Probe Vendor {uuid.uuid4().hex[:6]}",
        partner_type=PartnerType.company,
        is_vendor=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def _location(db, company_id, usage=LocationUsage.internal):
    row = StockLocation(
        company_id=company_id,
        name=f"Bay {uuid.uuid4().hex[:6]}",
        complete_name=f"Bay {uuid.uuid4().hex[:6]}",
        usage=usage,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _order(client, headers, vendor_id, **line):
    return client.post(
        "/purchase/orders",
        headers=headers,
        json={
            "vendor_id": str(vendor_id),
            "date_order": "2026-02-01",
            "lines": [
                {
                    "description": "Shelf probe",
                    "product_qty": "2",
                    "price_unit": "5",
                    **line,
                }
            ],
        },
    )


def test_a_line_keeps_its_shelf_through_an_edit(
    client, db, admin_auth_headers, seeded_company
):
    vendor = _vendor(db, seeded_company.id)
    bay = _location(db, seeded_company.id)

    created = _order(
        client, admin_auth_headers, vendor.id, location_dest_id=str(bay.id)
    )
    assert created.status_code == 200, created.text
    [line] = created.json()["lines"]
    assert line["location_dest_id"] == str(bay.id)

    # The form's save: every line back, as loaded, with one figure changed.
    edited = client.patch(
        f"/purchase/orders/{created.json()['id']}",
        headers=admin_auth_headers,
        json={
            "lines": [
                {
                    "description": line["description"],
                    "product_qty": "3",
                    "price_unit": line["price_unit"],
                    "location_dest_id": line["location_dest_id"],
                }
            ]
        },
    )
    assert edited.status_code == 200, edited.text
    [line] = edited.json()["lines"]
    assert line["location_dest_id"] == str(bay.id)
    assert line["product_qty"].startswith("3")


def test_a_line_with_no_shelf_reads_as_none(
    client, db, admin_auth_headers, seeded_company
):
    vendor = _vendor(db, seeded_company.id)
    created = _order(client, admin_auth_headers, vendor.id)
    assert created.status_code == 200, created.text
    assert created.json()["lines"][0]["location_dest_id"] is None


def test_the_shelf_must_be_one_of_this_companys_shelves(
    client, db, admin_auth_headers, seeded_company
):
    from api.v1.company.models import Company

    vendor = _vendor(db, seeded_company.id)
    view = _location(db, seeded_company.id, usage=LocationUsage.view)
    refused = _order(
        client, admin_auth_headers, vendor.id, location_dest_id=str(view.id)
    )
    assert refused.status_code == 422, refused.text
    assert "is not a shelf" in refused.json()["message"]

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.commit()
    foreign = _location(db, other.id)
    refused = _order(
        client, admin_auth_headers, vendor.id, location_dest_id=str(foreign.id)
    )
    assert refused.status_code == 404, refused.text
