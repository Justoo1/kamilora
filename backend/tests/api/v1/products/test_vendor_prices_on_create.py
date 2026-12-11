"""Vendor prices typed on a new product, and editing them (Nii, 2026-10-20).

A product and the vendor prices on its form are one save: both land, or —
if any price is refused — neither, with the reason under that price's row.
A saved price can be edited; an edit made over someone else's newer save is
refused rather than overwriting it, even when both arrive at once. Adding,
editing and removing a price each leave an entry on the product's Audit
Trail.
"""

import threading
import uuid
from datetime import date
from decimal import Decimal

from fastapi import HTTPException

from api.v1.chatter.models import Message
from api.v1.products.models import ProductSupplier, ProductTemplate, UoM, UoMCategory
from api.v1.products.schemas import ProductSupplierUpdate


def _uom(db, company_id):
    uom = db.query(UoM).filter_by(company_id=company_id).first()
    if uom is None:
        cat = UoMCategory(company_id=company_id, name=f"U {uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        uom = UoM(company_id=company_id, category_id=cat.id, name="Units")
        db.add(uom)
        db.commit()
    return uom


def _partner(db, company_id, *, is_vendor=True, name=None):
    from api.v1.partners.models import Partner

    partner = Partner(
        company_id=company_id,
        name=name or f"Vendor {uuid.uuid4().hex[:6]}",
        is_vendor=is_vendor,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def _foreign_company(db):
    from api.v1.company.models import Company

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.commit()
    return other


def _create(client, db, headers, company_id, suppliers, *, expect=201, name=None):
    name = name or f"Gloves {uuid.uuid4().hex[:6]}"
    resp = client.post(
        "/products",
        json={
            "name": name,
            "uom_id": str(_uom(db, company_id).id),
            "suppliers": suppliers,
        },
        headers=headers,
    )
    assert resp.status_code == expect, resp.text
    return name, resp.json()


def _prices(client, headers, template_id):
    resp = client.get(
        f"/products/suppliers?product_tmpl_id={template_id}", headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


def _audit(client, headers, template_id):
    resp = client.get(
        f"/chatter/product.template/{template_id}/messages", headers=headers
    )
    assert resp.status_code == 200, resp.text
    return [
        tv
        for m in resp.json()
        if m["message_type"] == "tracking"
        for tv in m["tracking_values"]
        if tv["field_name"].startswith("vendor_price")
    ]


# ── One save ─────────────────────────────────────────────────────────────────


def test_a_product_and_its_vendor_prices_save_together(
    client, db, seeded_company, product_admin_headers
):
    medline = _partner(db, seeded_company.id, name="Medline Industries")
    fisher = _partner(db, seeded_company.id, name="Fisher Scientific")

    _, product = _create(
        client,
        db,
        product_admin_headers,
        seeded_company.id,
        [
            {
                "partner_id": str(medline.id),
                "price": "14.5",
                "min_qty": "10",
                "product_code": "MED-486802",
            },
            {"partner_id": str(fisher.id), "price": "16", "delay": 3},
        ],
    )

    prices = _prices(client, product_admin_headers, product["id"])
    assert {(p["partner_id"], Decimal(p["price"])) for p in prices} == {
        (str(medline.id), Decimal("14.5")),
        (str(fisher.id), Decimal("16")),
    }
    assert all(p["product_tmpl_id"] == product["id"] for p in prices)

    added = [
        tv["new_value"]
        for tv in _audit(client, product_admin_headers, product["id"])
        if tv["field_label"] == "Vendor price added"
    ]
    assert sorted(added) == [
        "Fisher Scientific · 16 USD",
        "Medline Industries · 14.5 USD · from 10 · their code MED-486802",
    ]


def test_a_refused_price_saves_neither_the_product_nor_the_other_prices(
    client, db, seeded_company, product_admin_headers
):
    medline = _partner(db, seeded_company.id)
    customer = _partner(db, seeded_company.id, is_vendor=False, name="Acme Clinic")

    name, body = _create(
        client,
        db,
        product_admin_headers,
        seeded_company.id,
        [
            {"partner_id": str(medline.id), "price": "14.5"},
            {"partner_id": str(customer.id), "price": "9"},
        ],
        expect=422,
    )

    assert body["details"]["fields"] == {
        "suppliers.1.partner_id": "Acme Clinic is not marked as a vendor in Contacts."
    }
    db.expire_all()
    assert db.query(ProductTemplate).filter_by(name=name).count() == 0
    assert db.query(ProductSupplier).filter_by(partner_id=medline.id).count() == 0


def test_dates_out_of_order_are_filed_under_their_row(
    client, db, seeded_company, product_admin_headers
):
    medline = _partner(db, seeded_company.id)

    name, body = _create(
        client,
        db,
        product_admin_headers,
        seeded_company.id,
        [
            {"partner_id": str(medline.id), "price": "1"},
            {
                "partner_id": str(medline.id),
                "price": "2",
                "date_start": "2026-11-02",
                "date_end": "2026-11-01",
            },
        ],
        expect=422,
    )

    assert body["details"]["fields"] == {
        "suppliers.1.date_end": "End date must be on or after Start date."
    }
    db.expire_all()
    assert db.query(ProductTemplate).filter_by(name=name).count() == 0


def test_another_companys_vendor_is_refused_on_the_form_and_on_its_own(
    client, db, seeded_company, product_admin_headers
):
    outsider = _partner(db, _foreign_company(db).id)

    name, body = _create(
        client,
        db,
        product_admin_headers,
        seeded_company.id,
        [{"partner_id": str(outsider.id), "price": "5"}],
        expect=404,
    )
    assert body["details"]["fields"] == {"suppliers.0.partner_id": "Vendor not found"}
    db.expire_all()
    assert db.query(ProductTemplate).filter_by(name=name).count() == 0

    _, product = _create(client, db, product_admin_headers, seeded_company.id, [])
    resp = client.post(
        "/products/suppliers",
        json={
            "partner_id": str(outsider.id),
            "product_tmpl_id": product["id"],
            "price": "5",
        },
        headers=product_admin_headers,
    )
    assert resp.status_code == 404, resp.text


def test_a_price_cannot_be_hung_on_another_companys_product(
    client, db, seeded_company, product_admin_headers
):
    other = _foreign_company(db)
    foreign = ProductTemplate(
        company_id=other.id, name="Foreign", uom_id=_uom(db, other.id).id
    )
    foreign.uom_po_id = foreign.uom_id
    db.add(foreign)
    db.commit()
    vendor = _partner(db, seeded_company.id)

    resp = client.post(
        "/products/suppliers",
        json={
            "partner_id": str(vendor.id),
            "product_tmpl_id": str(foreign.id),
            "price": "5",
        },
        headers=product_admin_headers,
    )
    assert resp.status_code == 404, resp.text
    assert db.query(ProductSupplier).filter_by(product_tmpl_id=foreign.id).count() == 0


# ── Editing ──────────────────────────────────────────────────────────────────


def test_a_vendor_price_can_be_edited_and_the_change_is_on_the_audit_trail(
    client, db, seeded_company, product_admin_headers
):
    medline = _partner(db, seeded_company.id, name="Medline Industries")
    _, product = _create(
        client,
        db,
        product_admin_headers,
        seeded_company.id,
        [{"partner_id": str(medline.id), "price": "14.5", "min_qty": "10"}],
    )
    [price] = _prices(client, product_admin_headers, product["id"])

    resp = client.put(
        f"/products/suppliers/{price['id']}",
        json={
            "price": "15.25",
            "min_qty": "10",
            "expected_updated_at": price["updated_at"],
        },
        headers=product_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert Decimal(resp.json()["price"]) == Decimal("15.25")
    assert resp.json()["updated_at"] != price["updated_at"]

    changed = [
        tv
        for tv in _audit(client, product_admin_headers, product["id"])
        if tv["field_name"].startswith("vendor_price.")
    ]
    # Only what changed: the minimum quantity was sent unchanged.
    assert [
        (tv["field_label"], tv["old_value"], tv["new_value"]) for tv in changed
    ] == [("Vendor price · Medline Industries · Price", "14.5", "15.25")]


def test_switching_to_a_partner_who_is_not_a_vendor_is_refused(
    client, db, seeded_company, product_admin_headers
):
    medline = _partner(db, seeded_company.id)
    customer = _partner(db, seeded_company.id, is_vendor=False, name="Acme Clinic")
    _, product = _create(
        client,
        db,
        product_admin_headers,
        seeded_company.id,
        [{"partner_id": str(medline.id), "price": "14.5"}],
    )
    [price] = _prices(client, product_admin_headers, product["id"])

    resp = client.put(
        f"/products/suppliers/{price['id']}",
        json={"partner_id": str(customer.id)},
        headers=product_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["details"]["fields"] == {
        "partner_id": "Acme Clinic is not marked as a vendor in Contacts."
    }


def test_an_edit_made_dates_out_of_order_is_refused(
    client, db, seeded_company, product_admin_headers
):
    medline = _partner(db, seeded_company.id)
    _, product = _create(
        client,
        db,
        product_admin_headers,
        seeded_company.id,
        [{"partner_id": str(medline.id), "price": "1", "date_start": "2026-11-02"}],
    )
    [price] = _prices(client, product_admin_headers, product["id"])

    # Only the end date is sent; it is checked against the stored start.
    resp = client.put(
        f"/products/suppliers/{price['id']}",
        json={"date_end": "2026-11-01"},
        headers=product_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["details"]["fields"] == {
        "date_end": "End date must be on or after Start date."
    }


def test_an_edit_over_someone_elses_newer_save_is_refused(
    client, db, seeded_company, product_admin_headers
):
    medline = _partner(db, seeded_company.id)
    _, product = _create(
        client,
        db,
        product_admin_headers,
        seeded_company.id,
        [{"partner_id": str(medline.id), "price": "14.5"}],
    )
    [price] = _prices(client, product_admin_headers, product["id"])

    first = client.put(
        f"/products/suppliers/{price['id']}",
        json={"price": "15", "expected_updated_at": price["updated_at"]},
        headers=product_admin_headers,
    )
    assert first.status_code == 200, first.text

    second = client.put(
        f"/products/suppliers/{price['id']}",
        json={"price": "13", "expected_updated_at": price["updated_at"]},
        headers=product_admin_headers,
    )
    assert second.status_code == 409, second.text
    assert "changed by someone else" in second.json()["message"]
    [now] = _prices(client, product_admin_headers, product["id"])
    assert Decimal(now["price"]) == Decimal("15")


def test_two_edits_at_once_cannot_both_win(
    client, db, seeded_company, product_admin_headers
):
    """Two people save the same price at the same moment, both from the
    version they opened. The second waits for the first's lock, then sees the
    first's save and is refused — it never overwrites it."""
    from api.v1.products import services
    from core.db import SessionLocal

    medline = _partner(db, seeded_company.id)
    _, product = _create(
        client,
        db,
        product_admin_headers,
        seeded_company.id,
        [{"partner_id": str(medline.id), "price": "14.5"}],
    )
    [price] = _prices(client, product_admin_headers, product["id"])
    opened = ProductSupplierUpdate.model_validate(
        {"expected_updated_at": price["updated_at"]}
    ).expected_updated_at

    first = SessionLocal()
    second = SessionLocal()
    outcome = {}
    try:
        # The first save holds the row, as update_supplier does mid-save.
        row = (
            first.query(ProductSupplier)
            .filter_by(id=price["id"])
            .with_for_update(of=ProductSupplier)
            .one()
        )

        def save_second():
            try:
                services.update_supplier(
                    second,
                    seeded_company.id,
                    uuid.UUID(price["id"]),
                    ProductSupplierUpdate(
                        price=Decimal("13"), expected_updated_at=opened
                    ),
                )
                outcome["second"] = "saved"
            except HTTPException as exc:
                outcome["second"] = exc.status_code

        racer = threading.Thread(target=save_second)
        racer.start()
        racer.join(timeout=1)
        assert racer.is_alive(), "the second save must wait for the first's lock"

        row.price = Decimal("15")
        first.commit()
        racer.join(timeout=10)
        assert not racer.is_alive()
    finally:
        first.close()
        second.close()

    assert outcome["second"] == 409
    db.expire_all()
    stored = db.get(ProductSupplier, uuid.UUID(price["id"]))
    assert stored.price == Decimal("15")


def test_removing_a_vendor_price_is_on_the_audit_trail(
    client, db, seeded_company, product_admin_headers
):
    medline = _partner(db, seeded_company.id, name="Medline Industries")
    _, product = _create(
        client,
        db,
        product_admin_headers,
        seeded_company.id,
        [{"partner_id": str(medline.id), "price": "14.5"}],
    )
    [price] = _prices(client, product_admin_headers, product["id"])

    resp = client.delete(
        f"/products/suppliers/{price['id']}", headers=product_admin_headers
    )
    assert resp.status_code == 204, resp.text

    removed = [
        tv
        for tv in _audit(client, product_admin_headers, product["id"])
        if tv["field_label"] == "Vendor price removed"
    ]
    assert [tv["old_value"] for tv in removed] == ["Medline Industries · 14.5 USD"]
    entry = (
        db.query(Message)
        .filter_by(res_model="product.template", res_id=uuid.UUID(product["id"]))
        .order_by(Message.created_at.desc())
        .first()
    )
    assert entry.author_id is not None


def test_a_price_dated_today_onwards_is_accepted(
    client, db, seeded_company, product_admin_headers
):
    medline = _partner(db, seeded_company.id)
    today = date.today().isoformat()
    _, product = _create(
        client,
        db,
        product_admin_headers,
        seeded_company.id,
        [
            {
                "partner_id": str(medline.id),
                "price": "1",
                "date_start": today,
                "date_end": today,
            }
        ],
    )
    [price] = _prices(client, product_admin_headers, product["id"])
    assert price["date_start"] == price["date_end"] == today


def test_the_audit_trail_opens_to_inventory_rights_and_no_further(
    client, db, seeded_company, product_admin_headers, partner_admin_headers
):
    """The product screens open to an Inventory grant, so its Audit Trail
    does too; someone with neither app still cannot read it."""
    _, product = _create(client, db, product_admin_headers, seeded_company.id, [])
    url = f"/chatter/product.template/{product['id']}/messages"

    assert client.get(url, headers=product_admin_headers).status_code == 200
    assert client.get(url, headers=partner_admin_headers).status_code == 403
