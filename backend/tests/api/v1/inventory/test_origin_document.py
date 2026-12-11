"""The source document, given as a file instead of a reference.

`origin` is free text someone types, which works when the vendor quotes a
number and not at all when they email a PDF. That is the common case, and it
left the operator typing something approximate into `origin` and filing the
real thing somewhere else, where the two drift apart. Either may be given now,
or both, or neither.
"""

import io
import uuid
import zlib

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
from tests.api.v1.inventory.conftest import with_counterparty

# A real one-pixel PNG and a real one-page PDF. Both uploads are checked with
# libmagic, so bytes that merely claim to be a PDF are rejected — which is the
# point of the last test below.
PNG = (
    b"\x89PNG\r\n\x1a\n"
    + b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"
    + b"\x90wS\xde"
    + b"\x00\x00\x00\x0cIDAT\x08\xd7c\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
    + zlib.crc32(b"IDAT").to_bytes(4, "big")
    + b"\x00\x00\x00\x00IEND\xaeB`\x82"
)
PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


@pytest.fixture
def uom(db, seeded_company):
    cat = UoMCategory(company_id=seeded_company.id, name=f"C{uuid.uuid4().hex[:6]}")
    db.add(cat)
    db.flush()
    row = UoM(
        company_id=seeded_company.id,
        name=f"U{uuid.uuid4().hex[:6]}",
        category_id=cat.id,
        factor=1,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def widget(db, seeded_company, uom, seeded_inventory):
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"W{uuid.uuid4().hex[:6]}",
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


def _receipt(client, headers, product_id, **extra):
    body = {"moves": [{"product_id": str(product_id), "product_uom_qty": "3"}]}
    body.update(extra)
    resp = client.post(
        "/inventory/receipts", json=with_counterparty(body), headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _attach(client, headers, picking_id, data, name, mime, board="receipts"):
    return client.post(
        f"/inventory/{board}/{picking_id}/origin-document",
        files={"file": (name, io.BytesIO(data), mime)},
        headers=headers,
    )


def test_a_transfer_starts_with_neither(client, inventory_admin_headers, widget):
    """Both are optional when a receipt is opened: the paperwork may still be on
    its way. Validating it asks for one (test_receipt_source.py)."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, origin=None)

    assert receipt["origin"] is None
    assert receipt["origin_document"] is None
    assert receipt["origin_document_name"] is None


def test_a_pdf_can_stand_in_for_the_reference(client, inventory_admin_headers, widget):
    receipt = _receipt(client, inventory_admin_headers, widget.id)

    resp = _attach(
        client,
        inventory_admin_headers,
        receipt["id"],
        PDF,
        "PO-1188.pdf",
        "application/pdf",
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["origin_document"]
    # The name it arrived under, not the UUID it is stored as — that is the
    # only part of the stored name worth showing anybody.
    assert body["origin_document_name"] == "PO-1188.pdf"


def test_both_can_be_given(client, inventory_admin_headers, widget):
    """A reference AND the document behind it. Neither replaces the other."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, origin="PO-1188")

    resp = _attach(
        client,
        inventory_admin_headers,
        receipt["id"],
        PDF,
        "PO-1188.pdf",
        "application/pdf",
    )
    assert resp.status_code == 200, resp.text

    assert resp.json()["origin"] == "PO-1188"
    assert resp.json()["origin_document_name"] == "PO-1188.pdf"


def test_a_scanned_note_is_accepted_too(client, inventory_admin_headers, widget):
    """Half of these arrive as a photo of a piece of paper."""
    receipt = _receipt(client, inventory_admin_headers, widget.id)

    resp = _attach(
        client,
        inventory_admin_headers,
        receipt["id"],
        PNG,
        "note.png",
        "image/png",
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["origin_document_name"] == "note.png"


def test_replacing_it_drops_the_old_bytes(client, db, inventory_admin_headers, widget):
    """Otherwise every correction leaves an orphan nobody can reach."""
    from core.storage import BACKEND_LOCAL, open_stored

    receipt = _receipt(client, inventory_admin_headers, widget.id)
    first = _attach(
        client,
        inventory_admin_headers,
        receipt["id"],
        PDF,
        "old.pdf",
        "application/pdf",
    ).json()["origin_document"]

    second = _attach(
        client,
        inventory_admin_headers,
        receipt["id"],
        PDF,
        "new.pdf",
        "application/pdf",
    )
    assert second.status_code == 200, second.text
    assert second.json()["origin_document"] != first
    assert second.json()["origin_document_name"] == "new.pdf"

    if first.startswith("/uploads/"):
        with pytest.raises(FileNotFoundError):
            open_stored(BACKEND_LOCAL, first[len("/uploads/") :])


def test_removing_it_clears_both_fields(client, db, inventory_admin_headers, widget):
    receipt = _receipt(client, inventory_admin_headers, widget.id)
    _attach(
        client, inventory_admin_headers, receipt["id"], PDF, "PO.pdf", "application/pdf"
    )

    resp = client.delete(
        f"/inventory/receipts/{receipt['id']}/origin-document",
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["origin_document"] is None
    assert resp.json()["origin_document_name"] is None


def test_an_executable_is_refused_however_it_is_labelled(
    client, inventory_admin_headers, widget
):
    """The name and the Content-Type both come from the client.

    libmagic reads the bytes, so calling a script "PO-1188.pdf" and declaring it
    application/pdf does not get it stored.
    """
    receipt = _receipt(client, inventory_admin_headers, widget.id)

    resp = _attach(
        client,
        inventory_admin_headers,
        receipt["id"],
        b"#!/bin/sh\nrm -rf /\n",
        "PO-1188.pdf",
        "application/pdf",
    )

    assert resp.status_code == 400, resp.text


def test_a_delivery_can_carry_one_too(client, inventory_admin_headers, widget, db):
    """Same endpoint on every board — a delivery note is a source document."""
    resp = client.post(
        "/inventory/deliveries",
        json=with_counterparty(
            {"moves": [{"product_id": str(widget.id), "product_uom_qty": "1"}]}
        ),
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text

    attached = _attach(
        client,
        inventory_admin_headers,
        resp.json()["id"],
        PDF,
        "DN-77.pdf",
        "application/pdf",
        board="deliveries",
    )
    assert attached.status_code == 200, attached.text
    assert attached.json()["origin_document_name"] == "DN-77.pdf"


def test_the_wrong_board_cannot_reach_it(client, inventory_admin_headers, widget):
    """A receipt's id on the deliveries endpoint is a 404, as everywhere else."""
    receipt = _receipt(client, inventory_admin_headers, widget.id)

    resp = _attach(
        client,
        inventory_admin_headers,
        receipt["id"],
        PDF,
        "PO.pdf",
        "application/pdf",
        board="deliveries",
    )

    assert resp.status_code == 404, resp.text


def test_a_backorder_inherits_the_paperwork(
    client, db, inventory_admin_headers, widget
):
    """It is the rest of the same order, so it answers to the same document.

    Copying `origin` and dropping the file would leave the second half looking
    like it came from nowhere.
    """
    receipt = _receipt(client, inventory_admin_headers, widget.id, origin="PO-1188")
    _attach(
        client,
        inventory_admin_headers,
        receipt["id"],
        PDF,
        "PO-1188.pdf",
        "application/pdf",
    )

    # Receive less than was asked for, which is what makes a backorder.
    line = receipt["moves"][0]["move_lines"][0]
    client.patch(
        f"/inventory/receipts/{receipt['id']}/lines/{line['id']}",
        json={"qty_done": "1"},
        headers=inventory_admin_headers,
    )
    resp = client.post(
        f"/inventory/receipts/{receipt['id']}/validate",
        json={"create_backorder": True},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    backorder_id = resp.json()["backorder"]["id"]
    row = db.query(StockPicking).filter_by(id=uuid.UUID(backorder_id)).one()

    assert row.origin == "PO-1188"
    assert row.origin_document_name == "PO-1188.pdf"
    assert row.origin_document
