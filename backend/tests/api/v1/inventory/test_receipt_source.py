"""A receipt names its source document before it is validated (Nii, 2026-10-22).

Goods mostly arrive against a purchase order, whose receipt carries the
order's number. One made by hand must say where its goods came from too: a
reference, the document itself, or both. Asked at Validate rather than at
creation — "user might want to create even when the Source document is not in
hand yet but on the way". Receipts only: deliveries and internal transfers are
unchanged.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import StockPicking
from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from tests.api.v1.inventory.test_cancel_and_return import (
    _create,
    _line,
    _received,
    _return,
    _validate,
)
from tests.api.v1.inventory.test_origin_document import PDF, _attach


@pytest.fixture
def plain(db, seeded_company, seeded_inventory):
    # The tenant is shared and not rolled back, so a unit is reused rather than
    # added per test: a second "Units" made product import refuse its rows.
    uom = db.query(UoM).filter_by(company_id=seeded_company.id).first()
    if uom is None:
        cat = UoMCategory(company_id=seeded_company.id, name=f"C{uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        uom = UoM(company_id=seeded_company.id, category_id=cat.id, name="Units")
        db.add(uom)
        db.flush()
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"P{uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=seeded_company.id,
        product_tmpl_id=template.id,
        active=True,
        standard_price=Decimal("0"),
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def vendor(db, seeded_company):
    from api.v1.partners.models import Partner

    partner = Partner(
        company_id=seeded_company.id,
        name=f"V {uuid.uuid4().hex[:6]}",
        is_vendor=True,
        is_customer=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


REFUSED = "Add the source document before validating: its reference or the file."


def _receipt(client, headers, product, qty=5, **over):
    return _create(client, headers, "receipts", [_line(product.id, qty)], **over)


def test_a_receipt_can_be_opened_before_its_paperwork_arrives(
    client, plain, inventory_admin_headers
):
    receipt = _receipt(client, inventory_admin_headers, plain, origin=None)
    assert receipt["state"] in ("draft", "assigned")
    assert receipt["origin"] is None


def test_validating_a_receipt_with_no_source_is_refused(
    client, db, plain, inventory_admin_headers
):
    receipt = _receipt(client, inventory_admin_headers, plain, origin=None)

    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    assert resp.status_code == 422, resp.text
    body = resp.json()
    assert body["message"] == REFUSED
    assert body["details"]["fields"]["origin"] == REFUSED
    db.expire_all()
    row = db.get(StockPicking, uuid.UUID(receipt["id"]))
    assert row.state.value != "done"


def test_blank_reference_counts_as_none(client, plain, inventory_admin_headers):
    receipt = _receipt(client, inventory_admin_headers, plain, origin="   ")

    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    assert resp.status_code == 422, resp.text


def test_a_reference_typed_later_lets_it_through(
    client, plain, inventory_admin_headers
):
    receipt = _receipt(client, inventory_admin_headers, plain, origin=None)
    client.patch(
        f"/inventory/receipts/{receipt['id']}",
        json={"origin": "DN-2231"},
        headers=inventory_admin_headers,
    )

    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    assert resp.status_code == 200, resp.text
    assert resp.json()["picking"]["state"] == "done"


def test_the_file_alone_is_enough(client, plain, inventory_admin_headers):
    receipt = _receipt(client, inventory_admin_headers, plain, origin=None)
    attached = _attach(
        client,
        inventory_admin_headers,
        receipt["id"],
        PDF,
        "DN-2231.pdf",
        "application/pdf",
    )
    assert attached.status_code == 200, attached.text

    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    assert resp.status_code == 200, resp.text


def test_a_backorder_answers_to_its_originals_source(
    client, plain, inventory_admin_headers
):
    receipt = _receipt(client, inventory_admin_headers, plain, qty=10, origin="DN-2231")
    line = receipt["moves"][0]["move_lines"][0]
    client.patch(
        f"/inventory/receipts/{receipt['id']}/lines/{line['id']}",
        json={"qty_done": "4"},
        headers=inventory_admin_headers,
    )
    first = _validate(
        client,
        inventory_admin_headers,
        "receipts",
        receipt["id"],
        create_backorder=True,
    )
    assert first.status_code == 200, first.text

    rest = _validate(
        client, inventory_admin_headers, "receipts", first.json()["backorder"]["id"]
    )

    assert rest.status_code == 200, rest.text


def test_a_customer_return_names_the_delivery_it_reverses(
    client, db, plain, vendor, inventory_admin_headers
):
    _received(client, db, inventory_admin_headers, plain, 10)
    delivery = _create(
        client,
        inventory_admin_headers,
        "deliveries",
        [_line(plain.id, 4)],
        partner_id=str(vendor.id),
        origin=None,
    )
    _validate(client, inventory_admin_headers, "deliveries", delivery["id"])
    taken_back = _return(client, inventory_admin_headers, "deliveries", delivery["id"])
    assert taken_back.status_code == 201, taken_back.text
    assert taken_back.json()["origin"] == delivery["name"]

    resp = _validate(
        client, inventory_admin_headers, "receipts", taken_back.json()["id"]
    )

    assert resp.status_code == 200, resp.text


def test_a_delivery_needs_no_source(client, db, plain, vendor, inventory_admin_headers):
    _received(client, db, inventory_admin_headers, plain, 10)
    delivery = _create(
        client,
        inventory_admin_headers,
        "deliveries",
        [_line(plain.id, 3)],
        partner_id=str(vendor.id),
        origin=None,
    )

    resp = _validate(client, inventory_admin_headers, "deliveries", delivery["id"])

    assert resp.status_code == 200, resp.text


# ── The file on a validated receipt ───────────────────────────────────────────


def test_a_validated_receipt_keeps_its_file(client, plain, inventory_admin_headers):
    """Attach and Remove skipped the lock every other header change has, so a
    validated receipt could lose the only source it had."""
    receipt = _receipt(client, inventory_admin_headers, plain, origin=None)
    _attach(
        client, inventory_admin_headers, receipt["id"], PDF, "DN.pdf", "application/pdf"
    )
    assert (
        _validate(
            client, inventory_admin_headers, "receipts", receipt["id"]
        ).status_code
        == 200
    )

    removed = client.delete(
        f"/inventory/receipts/{receipt['id']}/origin-document",
        headers=inventory_admin_headers,
    )
    replaced = _attach(
        client,
        inventory_admin_headers,
        receipt["id"],
        PDF,
        "other.pdf",
        "application/pdf",
    )

    assert removed.status_code == 409, removed.text
    assert replaced.status_code == 409, replaced.text
    assert "already validated" in removed.json()["message"]


def test_changing_the_backorders_file_leaves_the_originals(
    client, db, plain, inventory_admin_headers
):
    """The backorder copies the original's file reference, so they share the
    bytes; replacing it on one used to delete the other's."""
    from core.storage import BACKEND_LOCAL, open_stored

    receipt = _receipt(client, inventory_admin_headers, plain, qty=10, origin=None)
    shared = _attach(
        client, inventory_admin_headers, receipt["id"], PDF, "DN.pdf", "application/pdf"
    ).json()["origin_document"]
    line = receipt["moves"][0]["move_lines"][0]
    client.patch(
        f"/inventory/receipts/{receipt['id']}/lines/{line['id']}",
        json={"qty_done": "4"},
        headers=inventory_admin_headers,
    )
    first = _validate(
        client,
        inventory_admin_headers,
        "receipts",
        receipt["id"],
        create_backorder=True,
    )
    backorder_id = first.json()["backorder"]["id"]

    replaced = _attach(
        client,
        inventory_admin_headers,
        backorder_id,
        PDF,
        "DN-rest.pdf",
        "application/pdf",
    )
    assert replaced.status_code == 200, replaced.text
    removed = client.delete(
        f"/inventory/receipts/{backorder_id}/origin-document",
        headers=inventory_admin_headers,
    )
    assert removed.status_code == 200, removed.text

    db.expire_all()
    original = db.get(StockPicking, uuid.UUID(receipt["id"]))
    assert original.origin_document == shared
    if shared.startswith("/uploads/"):
        with open_stored(BACKEND_LOCAL, shared[len("/uploads/") :]) as fh:
            assert fh.read() == PDF
