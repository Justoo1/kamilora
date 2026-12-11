"""A purchase order's Audit Trail (Nii, 2026-10-20: "lets add the audit trail
on purchase").

Every change people make to an order is recorded in words: created, each status
change, each header field, each line added, changed or removed, a receipt
raised and a bill created — with who did it. Chatter's generic tracker printed
the one field it tracked as the raw value ("draft → purchase").
"""

import uuid
from datetime import date

from api.v1.chatter.models import Message


def _vendor(db, company_id, name=None):
    from api.v1.partners.models import Partner, PartnerType

    partner = Partner(
        company_id=company_id,
        name=name or f"Audit Vendor {uuid.uuid4().hex[:6]}",
        partner_type=PartnerType.company,
        is_vendor=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def _product(db, company_id, name):
    from api.v1.products.models import (
        ProductCategory,
        ProductTemplate,
        ProductVariant,
        UoM,
        UoMCategory,
    )

    uom = db.query(UoM).filter_by(company_id=company_id).first()
    if uom is None:
        cat = UoMCategory(company_id=company_id, name=f"C{uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        uom = UoM(company_id=company_id, category_id=cat.id, name="Units")
        db.add(uom)
        db.flush()
    category = ProductCategory(
        company_id=company_id, name=f"Cat {uuid.uuid4().hex[:6]}"
    )
    db.add(category)
    db.flush()
    template = ProductTemplate(
        company_id=company_id,
        name=name,
        categ_id=category.id,
        uom_id=uom.id,
        uom_po_id=uom.id,
        is_storable=True,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(company_id=company_id, product_tmpl_id=template.id)
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


def _order(client, headers, vendor, lines):
    resp = client.post(
        "/purchase/orders",
        headers=headers,
        json={
            "vendor_id": str(vendor.id),
            "date_order": "2026-11-02",
            "lines": [
                {
                    "product_id": str(product.id),
                    "description": product.template.name,
                    "product_qty": qty,
                    "price_unit": price,
                }
                for product, qty, price in lines
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _trail(db, order_id):
    """(label, old, new) for every tracked entry, oldest first."""
    db.expire_all()
    messages = (
        db.query(Message)
        .filter_by(res_model="purchase.order", res_id=uuid.UUID(order_id))
        .order_by(Message.created_at, Message.id)
        .all()
    )
    return [
        (tv.field_label, tv.old_value, tv.new_value)
        for m in messages
        for tv in m.tracking_values
    ]


def test_creating_an_order_and_moving_it_on_is_recorded_in_words(
    client, db, admin_auth_headers, seeded_company
):
    vendor = _vendor(db, seeded_company.id, "Audit Supplies Co.")
    gloves = _product(db, seeded_company.id, f"Gloves {uuid.uuid4().hex[:4]}")
    order = _order(client, admin_auth_headers, vendor, [(gloves, "12", "2.5")])

    today = date.today()
    created_on = f"{today:%b} {today.day}, {today.year}"
    assert _trail(db, order["id"]) == [
        (
            "Created",
            None,
            f"{order['name']} to Audit Supplies Co., 1 line, created {created_on}",
        )
    ]

    for action in ("send", "confirm"):
        resp = client.post(
            f"/purchase/orders/{order['id']}/{action}", headers=admin_auth_headers
        )
        assert resp.status_code == 200, resp.text
    assert _trail(db, order["id"])[1:] == [
        ("Status", "Draft", "Sent"),
        ("Status", "Sent", "Purchase Order"),
    ]


def test_header_changes_read_as_names_and_dates_not_codes(
    client, db, admin_auth_headers, seeded_company
):
    first = _vendor(db, seeded_company.id, "Audit First Vendor")
    second = _vendor(db, seeded_company.id, "Audit Second Vendor")
    gloves = _product(db, seeded_company.id, f"Gloves {uuid.uuid4().hex[:4]}")
    order = _order(client, admin_auth_headers, first, [(gloves, "1", "1")])

    resp = client.patch(
        f"/purchase/orders/{order['id']}",
        headers=admin_auth_headers,
        json={
            "vendor_id": str(second.id),
            "date_planned": "2026-11-13",
            "note": "Deliver to the back door.",
        },
    )
    assert resp.status_code == 200, resp.text
    assert set(_trail(db, order["id"])[1:]) == {
        ("Vendor", "Audit First Vendor", "Audit Second Vendor"),
        ("Planned Date", None, "Nov 13, 2026"),
        ("Notes", None, "Deliver to the back door."),
    }


def test_the_form_save_records_only_the_lines_that_changed(
    client, db, admin_auth_headers, seeded_company
):
    """The order form sends every line back on Save. An unchanged line says
    nothing; a changed one reads as a change, not a removal and an addition."""
    vendor = _vendor(db, seeded_company.id)
    gloves = _product(db, seeded_company.id, f"Gloves {uuid.uuid4().hex[:4]}")
    tips = _product(db, seeded_company.id, f"Tips {uuid.uuid4().hex[:4]}")
    masks = _product(db, seeded_company.id, f"Masks {uuid.uuid4().hex[:4]}")
    order = _order(
        client, admin_auth_headers, vendor, [(gloves, "2", "5"), (tips, "3", "1")]
    )

    resp = client.patch(
        f"/purchase/orders/{order['id']}",
        headers=admin_auth_headers,
        json={
            "lines": [
                {
                    "product_id": str(gloves.id),
                    "description": gloves.template.name,
                    "product_qty": "4",
                    "price_unit": "5",
                },
                {
                    "product_id": str(masks.id),
                    "description": masks.template.name,
                    "product_qty": "10",
                    "price_unit": "0.5",
                },
            ]
        },
    )
    assert resp.status_code == 200, resp.text
    # Recorded in one save, so in no particular order.
    assert set(_trail(db, order["id"])[1:]) == {
        (f"Line · {gloves.template.name} · Quantity", "2", "4"),
        ("Line added", None, f"10 × {masks.template.name} at 0.50"),
        ("Line removed", f"3 × {tips.template.name} at 1.00", None),
    }


def test_one_line_added_changed_and_removed_on_its_own(
    client, db, admin_auth_headers, seeded_company
):
    vendor = _vendor(db, seeded_company.id)
    gloves = _product(db, seeded_company.id, f"Gloves {uuid.uuid4().hex[:4]}")
    tips = _product(db, seeded_company.id, f"Tips {uuid.uuid4().hex[:4]}")
    order = _order(client, admin_auth_headers, vendor, [(gloves, "2", "5")])
    base = f"/purchase/orders/{order['id']}/lines"

    added = client.post(
        base,
        headers=admin_auth_headers,
        json={
            "product_id": str(tips.id),
            "description": tips.template.name,
            "product_qty": "6",
            "price_unit": "1.25",
        },
    )
    assert added.status_code in (200, 201), added.text
    line_id = added.json()["line"]["id"]
    changed = client.patch(
        f"{base}/{line_id}",
        headers=admin_auth_headers,
        json={"product_qty": "6", "price_unit": "1.5"},
    )
    assert changed.status_code == 200, changed.text
    removed = client.delete(f"{base}/{line_id}", headers=admin_auth_headers)
    assert removed.status_code in (200, 204), removed.text

    assert _trail(db, order["id"])[1:] == [
        ("Line added", None, f"6 × {tips.template.name} at 1.25"),
        (f"Line · {tips.template.name} · Unit Price", "1.25", "1.50"),
        ("Line removed", f"6 × {tips.template.name} at 1.50", None),
    ]


def test_a_receipt_raised_and_a_bill_created_are_on_it(
    client, db, admin_auth_headers, seeded_company
):
    from api.v1.accounting.models import Account, AccountType, Journal, JournalType
    from api.v1.accounting.seed import seed_accounting_defaults
    from api.v1.inventory.seed import seed_inventory_defaults

    seed_inventory_defaults(db)
    seed_accounting_defaults(db)
    db.commit()
    vendor = _vendor(db, seeded_company.id)
    gloves = _product(db, seeded_company.id, f"Gloves {uuid.uuid4().hex[:4]}")
    order = _order(client, admin_auth_headers, vendor, [(gloves, "2", "5")])
    client.post(f"/purchase/orders/{order['id']}/confirm", headers=admin_auth_headers)

    receipt = client.post(
        f"/purchase/orders/{order['id']}/create-receipt",
        headers=admin_auth_headers,
        json={},
    )
    assert receipt.status_code in (200, 201), receipt.text
    journal = (
        db.query(Journal)
        .filter(
            Journal.company_id == seeded_company.id,
            Journal.type == JournalType.purchase,
        )
        .first()
    )
    expense = (
        db.query(Account)
        .filter(
            Account.company_id == seeded_company.id,
            Account.type == AccountType.expense,
        )
        .first()
    )
    assert journal is not None and expense is not None, "accounting seed"
    bill = client.post(
        f"/purchase/orders/{order['id']}/create-bill",
        headers=admin_auth_headers,
        json={
            "journal_id": str(journal.id),
            "account_id": str(expense.id),
            "date": date.today().isoformat(),
        },
    )
    assert bill.status_code in (200, 201), bill.text

    trail = _trail(db, order["id"])
    assert ("Receipt raised", None, f"{receipt.json()['name']}, 1 line") in trail
    labels = [label for label, _, _ in trail]
    assert "Bill created" in labels


def test_the_entries_name_who_made_them(client, db, admin_auth_headers, seeded_company):
    vendor = _vendor(db, seeded_company.id)
    gloves = _product(db, seeded_company.id, f"Gloves {uuid.uuid4().hex[:4]}")
    order = _order(client, admin_auth_headers, vendor, [(gloves, "1", "1")])

    db.expire_all()
    [created] = db.query(Message).filter_by(
        res_model="purchase.order", res_id=uuid.UUID(order["id"])
    )
    assert created.author_id is not None
