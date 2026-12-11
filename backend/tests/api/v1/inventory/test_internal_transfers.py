"""Internal transfers — pickings with BOTH ends on our own shelves.

Receipts and deliveries each have one real end and one virtual counterparty, so
the engine used to answer one question: "is our end the source?" An internal
transfer breaks that — both ends are ours — so these tests pin the three things
that follow from it:

* both ends are editable, and each field means the end it names;
* Validate decrements the source AND increments the destination;
* **no journal entry is posted.** The same goods on a different shelf carry the
  same value, which is the documented rule for relocations too
  (``services.relocate_quant``, NAP-140).
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import (
    PickingState,
    PickingTypeCode,
    StockLocation,
    StockPicking,
    StockPickingType,
)
from api.v1.inventory.services import get_available_quantity
from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from tests.api.v1.inventory.conftest import picking_type_sequence_id, with_counterparty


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


def _loc(db, company_id, path):
    return (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name=path)
        .first()
    )


@pytest.fixture
def stock_loc(db, seeded_company, seeded_inventory):
    return _loc(db, seeded_company.id, "WH/Stock")


@pytest.fixture
def input_loc(db, seeded_company, seeded_inventory):
    return _loc(db, seeded_company.id, "WH/Input")


@pytest.fixture
def internal_type(db, seeded_company, seeded_inventory, input_loc, stock_loc):
    """An internal operation type for the seeded warehouse.

    The seed lays down incoming and outgoing types only, so an internal one is
    minted here. A fresh sequence code per test keeps the per-warehouse
    uniqueness constraint happy — this module's tenant is shared and not rolled
    back between tests (the NAP-157 pattern).
    """
    # sequence_code is String(8) and unique per warehouse on a tenant that is
    # never rolled back: 4 hex chars (65,536 codes) collided in CI.
    code = f"I{uuid.uuid4().hex[:7].upper()}"
    row = StockPickingType(
        company_id=seeded_company.id,
        name=f"Internal {uuid.uuid4().hex[:4]}",
        code=PickingTypeCode.internal,
        sequence=3,
        sequence_code=code,
        warehouse_id=seeded_inventory.id,
        default_location_src_id=input_loc.id,
        default_location_dest_id=stock_loc.id,
        sequence_id=picking_type_sequence_id(db, seeded_company.id, code),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _stock_up(client, headers, product_id, location_id, qty):
    """Put real stock on a shelf via a receipt, so a transfer has something to
    move. Going through the API rather than writing quants directly keeps the
    starting position one the app could actually have produced."""
    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "location_dest_id": str(location_id),
                "moves": [{"product_id": str(product_id), "product_uom_qty": str(qty)}],
            }
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    receipt = resp.json()
    done = client.post(
        f"/inventory/receipts/{receipt['id']}/validate", json={}, headers=headers
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "done"


def _create_transfer(client, headers, internal_type, product_id, qty, **extra):
    payload = {
        "picking_type_id": str(internal_type.id),
        "moves": [{"product_id": str(product_id), "product_uom_qty": str(qty)}],
        **extra,
    }
    resp = client.post("/inventory/internal-transfers", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


# ── Creating ──────────────────────────────────────────────────────────────────


def test_transfer_gets_a_sequenced_reference(
    client, inventory_admin_headers, internal_type, widget
):
    transfer = _create_transfer(
        client, inventory_admin_headers, internal_type, widget.id, 5
    )
    assert transfer["name"].startswith(f"WH/{internal_type.sequence_code}/")
    assert transfer["state"] == "draft"
    assert transfer["picking_type_code"] == "internal"


def test_both_ends_default_to_the_operation_types_own_pair(
    client, inventory_admin_headers, internal_type, widget, input_loc, stock_loc
):
    transfer = _create_transfer(
        client, inventory_admin_headers, internal_type, widget.id, 5
    )
    assert transfer["location_id"] == str(input_loc.id)
    assert transfer["location_dest_id"] == str(stock_loc.id)


def test_both_ends_are_independently_settable(
    client, inventory_admin_headers, internal_type, widget, input_loc, stock_loc
):
    """The whole point of the two-sided rewrite: each field means its own end.

    Under the old single-`override` logic these two would collapse into one and
    the source would be silently ignored.
    """
    transfer = _create_transfer(
        client,
        inventory_admin_headers,
        internal_type,
        widget.id,
        5,
        location_id=str(stock_loc.id),
        location_dest_id=str(input_loc.id),
    )
    assert transfer["location_id"] == str(stock_loc.id)
    assert transfer["location_dest_id"] == str(input_loc.id)


def test_a_shared_virtual_location_is_not_ours_to_transfer_from(
    client, inventory_admin_headers, internal_type, widget, db
):
    """404, not 422 — the endpoint resolution is tenant-scoped, so a
    company-shared row is not a location this tenant has at all."""
    vendors = (
        db.query(StockLocation)
        .filter(StockLocation.company_id.is_(None), StockLocation.name == "Vendors")
        .first()
    )
    resp = client.post(
        "/inventory/internal-transfers",
        json={
            "picking_type_id": str(internal_type.id),
            "location_id": str(vendors.id),
            "moves": [{"product_id": str(widget.id), "product_uom_qty": "1"}],
        },
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 404, resp.text


def test_a_view_location_cannot_hold_stock_on_either_end(
    client, inventory_admin_headers, internal_type, widget, seeded_company, db
):
    """Ours, but a grouping node — nothing is stocked in it, so neither end of a
    transfer may point at it."""
    wh_root = _loc(db, seeded_company.id, "WH")

    for field in ("location_id", "location_dest_id"):
        resp = client.post(
            "/inventory/internal-transfers",
            json={
                "picking_type_id": str(internal_type.id),
                field: str(wh_root.id),
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "1"}],
            },
            headers=inventory_admin_headers,
        )
        assert resp.status_code == 422, f"{field}: {resp.text}"
        assert "is not a shelf" in resp.json()["message"].lower()


def test_an_incoming_type_cannot_be_used_for_an_internal_transfer(
    client, inventory_admin_headers, seeded_inventory, widget, db
):
    incoming = (
        db.query(StockPickingType)
        .filter_by(warehouse_id=seeded_inventory.id, code=PickingTypeCode.incoming)
        .first()
    )
    resp = client.post(
        "/inventory/internal-transfers",
        json={
            "picking_type_id": str(incoming.id),
            "moves": [{"product_id": str(widget.id), "product_uom_qty": "1"}],
        },
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text


def test_the_boards_stay_separate(
    client, inventory_admin_headers, internal_type, widget
):
    """Asking the receipts endpoint for an internal transfer's id is a 404."""
    transfer = _create_transfer(
        client, inventory_admin_headers, internal_type, widget.id, 1
    )
    resp = client.get(
        f"/inventory/receipts/{transfer['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 404


# ── Validate ──────────────────────────────────────────────────────────────────


def test_validate_moves_stock_from_source_to_destination(
    client, inventory_admin_headers, internal_type, widget, input_loc, stock_loc, db
):
    _stock_up(client, inventory_admin_headers, widget.id, input_loc.id, 10)
    before_stock = get_available_quantity(db, widget, stock_loc)

    transfer = _create_transfer(
        client, inventory_admin_headers, internal_type, widget.id, 4
    )
    resp = client.post(
        f"/inventory/internal-transfers/{transfer['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "done"

    db.expire_all()
    assert get_available_quantity(db, widget, input_loc) == Decimal("6")
    assert get_available_quantity(db, widget, stock_loc) == before_stock + Decimal("4")


def test_validate_conserves_the_total_on_hand(
    client, inventory_admin_headers, internal_type, widget, input_loc, stock_loc, db
):
    """A move creates and consumes nothing — that is what makes it internal."""
    _stock_up(client, inventory_admin_headers, widget.id, input_loc.id, 7)
    total_before = get_available_quantity(
        db, widget, input_loc
    ) + get_available_quantity(db, widget, stock_loc)

    transfer = _create_transfer(
        client, inventory_admin_headers, internal_type, widget.id, 3
    )
    client.post(
        f"/inventory/internal-transfers/{transfer['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )

    db.expire_all()
    total_after = get_available_quantity(
        db, widget, input_loc
    ) + get_available_quantity(db, widget, stock_loc)
    assert total_after == total_before


def test_validate_posts_no_journal_entry(
    client, inventory_admin_headers, internal_type, widget, input_loc, db
):
    """NAP-140: internal → internal is the same value on a different shelf."""
    _stock_up(client, inventory_admin_headers, widget.id, input_loc.id, 5)

    transfer = _create_transfer(
        client, inventory_admin_headers, internal_type, widget.id, 2
    )
    resp = client.post(
        f"/inventory/internal-transfers/{transfer['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["picking"]["account_move_id"] is None

    row = db.query(StockPicking).filter_by(id=transfer["id"]).one()
    assert all(move.account_move_id is None for move in row.moves)


def test_cannot_move_more_than_is_on_the_source_shelf(
    client, inventory_admin_headers, internal_type, widget, input_loc
):
    """The source is a real shelf, so the delivery guard applies here too."""
    _stock_up(client, inventory_admin_headers, widget.id, input_loc.id, 2)

    transfer = _create_transfer(
        client, inventory_admin_headers, internal_type, widget.id, 5
    )
    resp = client.post(
        f"/inventory/internal-transfers/{transfer['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "on hand" in resp.json()["message"].lower()


def test_validated_transfer_is_done_and_stamped(
    client, inventory_admin_headers, internal_type, widget, input_loc, db
):
    _stock_up(client, inventory_admin_headers, widget.id, input_loc.id, 5)
    transfer = _create_transfer(
        client, inventory_admin_headers, internal_type, widget.id, 5
    )
    client.post(
        f"/inventory/internal-transfers/{transfer['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )

    row = db.query(StockPicking).filter_by(id=transfer["id"]).one()
    db.refresh(row)
    assert row.state == PickingState.done
    assert row.date_done is not None


# ── Partner ───────────────────────────────────────────────────────────────────


def test_any_partner_is_allowed_as_a_contact(
    client, inventory_admin_headers, internal_type, widget, db, seeded_company
):
    """No goods change hands, so neither the vendor nor the customer flag is
    required — Odoo calls the field "Contact" here for that reason."""
    from api.v1.partners.models import Partner

    partner = Partner(
        company_id=seeded_company.id,
        name=f"Neither {uuid.uuid4().hex[:4]}",
        is_vendor=False,
        is_customer=False,
    )
    db.add(partner)
    db.commit()

    transfer = _create_transfer(
        client,
        inventory_admin_headers,
        internal_type,
        widget.id,
        1,
        partner_id=str(partner.id),
    )
    assert transfer["partner_id"] == str(partner.id)
