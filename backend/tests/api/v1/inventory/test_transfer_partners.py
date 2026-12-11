"""Vendors on receipts, customers on deliveries (NAP-138 / S1).

The column already existed; what this pins down is the rule. A receipt is with
a vendor, a delivery with a customer, the flag is checked rather than
exclusivity, and leaving it blank stays perfectly valid.

Client-side the picker only offers eligible partners — but that's convenience.
Every test here goes at the API directly, because that's where the rule lives.
"""

import uuid

import pytest

from api.v1.partners.models import Partner, PartnerType
from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from tests.api.v1.inventory.conftest import with_counterparty


@pytest.fixture
def uom(db, seeded_company):
    row = db.query(UoM).filter_by(company_id=seeded_company.id).first()
    if row is None:
        cat = UoMCategory(company_id=seeded_company.id, name=f"C{uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        row = UoM(company_id=seeded_company.id, category_id=cat.id, name="Units")
        db.add(row)
        db.commit()
    return row


@pytest.fixture
def widget(db, seeded_company, uom, seeded_inventory):
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"Widget {uuid.uuid4().hex[:4]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=seeded_company.id, product_tmpl_id=template.id, active=True
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


def _partner(db, company_id, *, is_vendor=False, is_customer=False, is_active=True):
    row = Partner(
        company_id=company_id,
        partner_type=PartnerType.company,
        name=f"P {uuid.uuid4().hex[:6]}",
        is_vendor=is_vendor,
        is_customer=is_customer,
        is_active=is_active,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def vendor(db, seeded_company):
    return _partner(db, seeded_company.id, is_vendor=True)


@pytest.fixture
def customer(db, seeded_company):
    return _partner(db, seeded_company.id, is_customer=True)


@pytest.fixture
def both(db, seeded_company):
    """Many real partners buy from us *and* sell to us."""
    return _partner(db, seeded_company.id, is_vendor=True, is_customer=True)


@pytest.fixture
def neither(db, seeded_company):
    return _partner(db, seeded_company.id)


def _create(client, headers, kind, product_id, qty=3, **extra):
    return client.post(
        f"/inventory/{kind}",
        json=with_counterparty(
            {
                "moves": [{"product_id": str(product_id), "product_uom_qty": str(qty)}],
                **extra,
            }
        ),
        headers=headers,
    )


# ── The happy path, both directions ──────────────────────────────────────────


def test_receipt_accepts_a_vendor(client, inventory_admin_headers, widget, vendor):
    resp = _create(
        client,
        inventory_admin_headers,
        "receipts",
        widget.id,
        partner_id=str(vendor.id),
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["partner_id"] == str(vendor.id)
    assert resp.json()["partner_name"] == vendor.name


def test_delivery_accepts_a_customer(client, inventory_admin_headers, widget, customer):
    """AC — pick a customer, save, and their name is on the board."""
    resp = _create(
        client,
        inventory_admin_headers,
        "deliveries",
        widget.id,
        partner_id=str(customer.id),
    )
    assert resp.status_code == 201, resp.text
    picking_id = resp.json()["id"]

    board = client.get("/inventory/deliveries", headers=inventory_admin_headers)
    row = next(r for r in board.json()["items"] if r["id"] == picking_id)
    assert row["partner_name"] == customer.name


def test_partner_can_be_changed_after_the_fact(
    client, inventory_admin_headers, widget, vendor
):
    receipt = _create(client, inventory_admin_headers, "receipts", widget.id).json()
    assert receipt["partner_id"] != str(vendor.id)

    resp = client.patch(
        f"/inventory/receipts/{receipt['id']}",
        json={"partner_id": str(vendor.id)},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["partner_name"] == vendor.name


def test_a_receipts_vendor_cannot_be_cleared(
    client, inventory_admin_headers, widget, vendor
):
    """Clearing it is the one way a draft could lose who it is from — and a
    receipt from nobody was a dash on every board, with nothing to fill it in
    from later."""
    receipt = _create(
        client,
        inventory_admin_headers,
        "receipts",
        widget.id,
        partner_id=str(vendor.id),
    ).json()

    resp = client.patch(
        f"/inventory/receipts/{receipt['id']}",
        json={"partner_id": None},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "vendor" in resp.json()["message"]


# ── The rule ─────────────────────────────────────────────────────────────────


def test_receipt_rejects_a_non_vendor(
    client, inventory_admin_headers, widget, customer
):
    """AC — the server rejects a partner lacking the flag, and says why."""
    resp = _create(
        client,
        inventory_admin_headers,
        "receipts",
        widget.id,
        partner_id=str(customer.id),
    )
    assert resp.status_code == 422, resp.text
    assert "vendor" in resp.json()["message"]
    assert customer.name in resp.json()["message"]


def test_delivery_rejects_a_non_customer(
    client, inventory_admin_headers, widget, vendor
):
    resp = _create(
        client,
        inventory_admin_headers,
        "deliveries",
        widget.id,
        partner_id=str(vendor.id),
    )
    assert resp.status_code == 422, resp.text
    assert "customer" in resp.json()["message"]


def test_partner_with_neither_flag_is_rejected_both_ways(
    client, inventory_admin_headers, widget, neither
):
    """AC — a partner who is neither is a 422 naming the reason."""
    for kind in ("receipts", "deliveries"):
        resp = _create(
            client,
            inventory_admin_headers,
            kind,
            widget.id,
            partner_id=str(neither.id),
        )
        assert resp.status_code == 422, resp.text
        assert neither.name in resp.json()["message"]


def test_a_partner_who_is_both_works_on_either_document(
    client, inventory_admin_headers, widget, both
):
    """AC — the check is "has the flag we need", not "is exclusively this"."""
    for kind in ("receipts", "deliveries"):
        resp = _create(
            client, inventory_admin_headers, kind, widget.id, partner_id=str(both.id)
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["partner_id"] == str(both.id)


def test_the_rule_also_applies_on_update(
    client, inventory_admin_headers, widget, customer
):
    """Validating only on create would leave the obvious back door open."""
    receipt = _create(client, inventory_admin_headers, "receipts", widget.id).json()

    resp = client.patch(
        f"/inventory/receipts/{receipt['id']}",
        json={"partner_id": str(customer.id)},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text


def test_archived_partner_keeps_their_place(
    client, db, inventory_admin_headers, widget, vendor
):
    """Edge case — archived after being set, the transfer still shows the name."""
    receipt = _create(
        client,
        inventory_admin_headers,
        "receipts",
        widget.id,
        partner_id=str(vendor.id),
    ).json()

    vendor.is_active = False
    db.commit()

    resp = client.get(
        f"/inventory/receipts/{receipt['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["partner_name"] == vendor.name


# ── Required, and cross-tenant ───────────────────────────────────────────────


@pytest.mark.parametrize(
    ("kind", "says"),
    [("receipts", "vendor this receipt is from"), ("deliveries", "customer")],
)
def test_a_transfer_naming_nobody_is_refused(
    client, inventory_admin_headers, widget, kind, says
):
    """A receipt names its vendor and a sale its customer — without one the
    document showed as a dash on every board, with nothing to fill it in from."""
    resp = _create(client, inventory_admin_headers, kind, widget.id, partner_id=None)
    assert resp.status_code == 422, resp.text
    assert says in resp.json()["message"]


def test_a_receipt_made_before_the_rule_still_validates(
    client, db, inventory_admin_headers, widget
):
    """Documents raised before the vendor was required have none. They are
    left as they are: the rule is asked on create and on clearing, never on
    Validate."""
    from api.v1.inventory.models import StockPicking

    receipt = _create(client, inventory_admin_headers, "receipts", widget.id).json()
    db.query(StockPicking).filter_by(id=receipt["id"]).update({"partner_id": None})
    db.commit()

    resp = client.post(
        f"/inventory/receipts/{receipt['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "done"


def test_another_tenants_partner_is_404(
    client, db, inventory_admin_headers, fresh_company, widget
):
    """AC — referenced from outside its company, the partner doesn't exist."""
    outsider = _partner(db, fresh_company.id, is_vendor=True)

    resp = _create(
        client,
        inventory_admin_headers,
        "receipts",
        widget.id,
        partner_id=str(outsider.id),
    )
    assert resp.status_code == 404, resp.text


def test_unknown_partner_is_404(client, inventory_admin_headers, widget):
    resp = _create(
        client,
        inventory_admin_headers,
        "receipts",
        widget.id,
        partner_id=str(uuid.uuid4()),
    )
    assert resp.status_code == 404, resp.text


def test_partner_cannot_be_changed_on_a_validated_transfer(
    client, inventory_admin_headers, widget, vendor, both
):
    """Edge case — blocked like every other edit to a done document."""
    receipt = _create(
        client,
        inventory_admin_headers,
        "receipts",
        widget.id,
        partner_id=str(vendor.id),
    ).json()
    client.post(
        f"/inventory/receipts/{receipt['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )

    resp = client.patch(
        f"/inventory/receipts/{receipt['id']}",
        json={"partner_id": str(both.id)},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 409, resp.text


# ── Board filter ─────────────────────────────────────────────────────────────


def test_board_filters_by_partner(client, inventory_admin_headers, widget, vendor):
    """AC — "everything we're expecting from this vendor" in one click."""
    mine = _create(
        client,
        inventory_admin_headers,
        "receipts",
        widget.id,
        partner_id=str(vendor.id),
    ).json()
    theirs = _create(client, inventory_admin_headers, "receipts", widget.id).json()

    resp = client.get(
        f"/inventory/receipts?partner_id={vendor.id}", headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text
    ids = {row["id"] for row in resp.json()["items"]}
    assert mine["id"] in ids
    assert theirs["id"] not in ids


def test_board_filter_by_an_unknown_partner_is_simply_empty(
    client, inventory_admin_headers, widget
):
    _create(client, inventory_admin_headers, "receipts", widget.id)

    resp = client.get(
        f"/inventory/receipts?partner_id={uuid.uuid4()}",
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []


def test_backorder_inherits_the_partner(
    client, inventory_admin_headers, widget, vendor
):
    """The shortfall is still owed by the same vendor."""
    receipt = _create(
        client,
        inventory_admin_headers,
        "receipts",
        widget.id,
        qty=10,
        partner_id=str(vendor.id),
    ).json()
    line = receipt["moves"][0]["move_lines"][0]
    client.patch(
        f"/inventory/receipts/{receipt['id']}/lines/{line['id']}",
        json={"qty_done": "4"},
        headers=inventory_admin_headers,
    )

    resp = client.post(
        f"/inventory/receipts/{receipt['id']}/validate",
        json={"create_backorder": True},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["backorder"]["partner_name"] == vendor.name
