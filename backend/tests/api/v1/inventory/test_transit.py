"""NAP-188 — goods in transit, and undoing either leg.

An internal transfer used to complete in one action, so stock teleported. This
splits the journey so the goods sit somewhere real in between.

What this suite is really pinning:

* **A one-step transfer is untouched.** Opting in is per operation type, and the
  common case must not get worse to serve the rare one.
* **Total on hand never changes mid-journey.** Stock in transit is still ours —
  it has just left one shelf and not yet reached the other.
* **Undo is additive.** A reversal is its own movement, so the history reads
  "sent, un-sent, sent again". An undo that erases evidence is how stock records
  stop being trustworthy — which is why "has this been sent?" is a NET figure
  and never a stored flag.
* **No journal entry on any leg.** Both ends stay inside the company.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import (
    LocationUsage,
    PickingState,
    PickingTypeCode,
    StockLocation,
    StockLot,
    StockPickingType,
    StockQuant,
    TransitLeg,
)
from api.v1.inventory.services import recompute_complete_name
from api.v1.products.models import (
    ProductCategory,
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from tests.api.v1.inventory.conftest import picking_type_sequence_id

# ── Fixtures ──────────────────────────────────────────────────────────────────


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
    category = ProductCategory(
        company_id=seeded_company.id, name=f"Cat {uuid.uuid4().hex[:6]}"
    )
    db.add(category)
    db.flush()
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"P{uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.none,
        categ_id=category.id,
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
def tracked_widget(db, seeded_company, uom, seeded_inventory):
    """A lot-tracked twin of ``widget`` — the only kind that hits the batch
    checks on either leg."""
    category = ProductCategory(
        company_id=seeded_company.id, name=f"Cat {uuid.uuid4().hex[:6]}"
    )
    db.add(category)
    db.flush()
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"T{uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.lot,
        categ_id=category.id,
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
def lot_a(db, seeded_company, tracked_widget):
    row = StockLot(
        company_id=seeded_company.id,
        product_id=tracked_widget.id,
        name=f"LOT-{uuid.uuid4().hex[:5].upper()}",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _tracked_transfer(client, H, ptype, variant, lot, here, there, qty):
    """Put `qty` on the source shelf under `lot`, then open a transfer for it."""
    resp = client.post(
        "/inventory/quants/adjust",
        json={
            "product_id": str(variant.id),
            "location_id": str(here.id),
            "lot_id": str(lot.id),
            "counted_quantity": str(qty + 6),
        },
        headers=H,
    )
    assert resp.status_code == 200, resp.text
    return _transfer(client, H, ptype, variant.id, qty, here, there)["id"]


def _loc(db, company_id, name):
    return (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name=name)
        .first()
    )


def _shelf(db, company_id, label):
    row = StockLocation(
        company_id=company_id,
        name=f"{label} {uuid.uuid4().hex[:8]}",
        usage=LocationUsage.internal,
        location_id=_loc(db, company_id, "WH/Stock").id,
    )
    db.add(row)
    recompute_complete_name(db, row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def here(db, seeded_company, seeded_inventory):
    return _shelf(db, seeded_company.id, "Here")


@pytest.fixture
def there(db, seeded_company, seeded_inventory):
    return _shelf(db, seeded_company.id, "There")


def _make_type(db, seeded_company, seeded_inventory, here, there, *, two_step):
    # sequence_code is String(8) and unique per warehouse on a tenant that is
    # never rolled back: 4 hex chars (65,536 codes) collided in CI.
    code = f"T{uuid.uuid4().hex[:7].upper()}"
    row = StockPickingType(
        company_id=seeded_company.id,
        name=f"Move {uuid.uuid4().hex[:4]}",
        code=PickingTypeCode.internal,
        sequence=3,
        sequence_code=code,
        warehouse_id=seeded_inventory.id,
        two_step=two_step,
        default_location_src_id=here.id,
        default_location_dest_id=there.id,
        sequence_id=picking_type_sequence_id(db, seeded_company.id, code),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def two_step_type(db, seeded_company, seeded_inventory, here, there):
    return _make_type(db, seeded_company, seeded_inventory, here, there, two_step=True)


@pytest.fixture
def one_step_type(db, seeded_company, seeded_inventory, here, there):
    return _make_type(db, seeded_company, seeded_inventory, here, there, two_step=False)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _stock_in(client, headers, product_id, location_id, qty):
    resp = client.post(
        "/inventory/quants/adjust",
        json={
            "product_id": str(product_id),
            "location_id": str(location_id),
            "counted_quantity": str(qty),
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text


def _transfer(client, headers, ptype, product_id, qty, here, there):
    resp = client.post(
        "/inventory/internal-transfers",
        json={
            "picking_type_id": str(ptype.id),
            "location_id": str(here.id),
            "location_dest_id": str(there.id),
            "moves": [{"product_id": str(product_id), "product_uom_qty": str(qty)}],
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _act(client, headers, picking_id, action):
    return client.post(
        f"/inventory/internal-transfers/{picking_id}/{action}",
        json={},
        headers=headers,
    )


def _at(db, product_id, location_id):
    db.expire_all()
    quant = (
        db.query(StockQuant)
        .filter_by(product_id=product_id, location_id=location_id)
        .first()
    )
    return quant.quantity if quant is not None else Decimal("0")


def _total(db, product_id):
    db.expire_all()
    rows = db.query(StockQuant).filter_by(product_id=product_id).all()
    return sum((r.quantity or Decimal("0") for r in rows), Decimal("0"))


def _transit(db):
    return (
        db.query(StockLocation)
        .filter(
            StockLocation.company_id.is_(None),
            StockLocation.usage == LocationUsage.transit,
        )
        .first()
    )


# ── The one-step path must not change ─────────────────────────────────────────


def test_a_one_step_transfer_still_validates_in_one_action(
    client, db, widget, here, there, one_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, one_step_type, widget.id, 4, here, there
    )
    assert transfer["two_step"] is False

    resp = client.post(
        f"/inventory/internal-transfers/{transfer['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert _at(db, widget.id, here.id) == Decimal("6")
    assert _at(db, widget.id, there.id) == Decimal("4")


def test_send_is_refused_on_a_one_step_transfer(
    client, db, widget, here, there, one_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, one_step_type, widget.id, 4, here, there
    )
    resp = _act(client, inventory_admin_headers, transfer["id"], "send")
    assert resp.status_code == 409, resp.text
    assert "one step" in resp.json()["message"]


def test_validate_is_refused_on_a_two_step_transfer(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    resp = client.post(
        f"/inventory/internal-transfers/{transfer['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 409, resp.text
    assert "two steps" in resp.json()["message"]


# ── The journey ───────────────────────────────────────────────────────────────


def test_sending_puts_the_goods_on_the_van(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )

    resp = _act(client, inventory_admin_headers, transfer["id"], "send")
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "in_transit"
    assert Decimal(resp.json()["qty_in_transit"]) == Decimal("4")

    assert _at(db, widget.id, here.id) == Decimal("6")
    assert _at(db, widget.id, there.id) == Decimal("0"), "destination untouched"
    assert _at(db, widget.id, _transit(db).id) == Decimal("4")
    # Still ours the whole time.
    assert _total(db, widget.id) == Decimal("10")


def test_receiving_completes_the_journey(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    _act(client, inventory_admin_headers, transfer["id"], "send")

    resp = _act(client, inventory_admin_headers, transfer["id"], "receive")
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "done"
    assert resp.json()["date_done"] is not None

    assert _at(db, widget.id, here.id) == Decimal("6")
    assert _at(db, widget.id, there.id) == Decimal("4")
    assert _at(db, widget.id, _transit(db).id) == Decimal("0")
    assert _total(db, widget.id) == Decimal("10")


def test_receiving_before_sending_is_refused(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    resp = _act(client, inventory_admin_headers, transfer["id"], "receive")
    assert resp.status_code == 409, resp.text
    assert "Nothing has been sent" in resp.json()["message"]


def test_sending_twice_is_refused(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    _act(client, inventory_admin_headers, transfer["id"], "send")
    assert (
        _act(client, inventory_admin_headers, transfer["id"], "send").status_code == 409
    )


def test_sending_more_than_is_on_the_shelf_is_refused(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 2)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 9, here, there
    )
    resp = _act(client, inventory_admin_headers, transfer["id"], "send")
    assert resp.status_code == 422, resp.text
    assert "on hand at" in resp.json()["message"]
    assert _at(db, widget.id, here.id) == Decimal("2")


# ── Undo ──────────────────────────────────────────────────────────────────────


def test_undo_send_puts_it_back_on_the_source_shelf(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    _act(client, inventory_admin_headers, transfer["id"], "send")

    resp = _act(client, inventory_admin_headers, transfer["id"], "undo-send")
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "draft"
    assert Decimal(resp.json()["qty_in_transit"]) == Decimal("0")

    assert _at(db, widget.id, here.id) == Decimal("10")
    assert _at(db, widget.id, _transit(db).id) == Decimal("0")


def test_it_can_be_sent_again_after_an_undo(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    """The net figure is what decides, so an undone send genuinely un-sends."""
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    _act(client, inventory_admin_headers, transfer["id"], "send")
    _act(client, inventory_admin_headers, transfer["id"], "undo-send")

    resp = _act(client, inventory_admin_headers, transfer["id"], "send")
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "in_transit"
    assert _at(db, widget.id, _transit(db).id) == Decimal("4")


def test_the_history_shows_sent_unsent_and_sent_again(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    """An undo that erased the original would make the record a lie."""
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    _act(client, inventory_admin_headers, transfer["id"], "send")
    _act(client, inventory_admin_headers, transfer["id"], "undo-send")
    _act(client, inventory_admin_headers, transfer["id"], "send")

    resp = client.get(
        f"/inventory/moves?product_id={widget.id}", headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text
    rows = resp.json()["items"]
    # The adjustment that stocked it, plus send, undo-send, send.
    assert len(rows) >= 4

    db.expire_all()
    from api.v1.inventory.models import StockMove

    legs = (
        db.query(StockMove)
        .filter_by(picking_id=transfer["id"])
        .filter(StockMove.transit_leg.isnot(None))
        .all()
    )
    undone = [m for m in legs if m.transit_leg == TransitLeg.undo_send]
    assert len(undone) == 1, "the reversal is its own movement, not an edit"
    assert undone[0].state == PickingState.done


def test_undo_send_is_refused_once_anything_has_been_received(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    _act(client, inventory_admin_headers, transfer["id"], "send")
    _act(client, inventory_admin_headers, transfer["id"], "receive")

    resp = _act(client, inventory_admin_headers, transfer["id"], "undo-send")
    assert resp.status_code == 409, resp.text
    assert "already been received" in resp.json()["message"]


def test_undo_receive_works_on_a_completed_transfer(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    """ "Wrong pallet booked in" happens after the document has closed — that is
    the whole case this exists for."""
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    _act(client, inventory_admin_headers, transfer["id"], "send")
    done = _act(client, inventory_admin_headers, transfer["id"], "receive")
    assert done.json()["state"] == "done"

    resp = _act(client, inventory_admin_headers, transfer["id"], "undo-receive")
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "in_transit"
    assert resp.json()["date_done"] is None

    assert _at(db, widget.id, there.id) == Decimal("0")
    assert _at(db, widget.id, _transit(db).id) == Decimal("4")
    assert _total(db, widget.id) == Decimal("10")


def test_it_can_be_received_again_after_undoing_the_receipt(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    _act(client, inventory_admin_headers, transfer["id"], "send")
    _act(client, inventory_admin_headers, transfer["id"], "receive")
    _act(client, inventory_admin_headers, transfer["id"], "undo-receive")

    resp = _act(client, inventory_admin_headers, transfer["id"], "receive")
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "done"
    assert _at(db, widget.id, there.id) == Decimal("4")


def test_undo_receive_before_receiving_is_refused(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    _act(client, inventory_admin_headers, transfer["id"], "send")
    resp = _act(client, inventory_admin_headers, transfer["id"], "undo-receive")
    assert resp.status_code == 409, resp.text


# ── Frozen while the goods are moving ─────────────────────────────────────────


def test_a_transfer_in_transit_cannot_be_edited_or_cancelled(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    _act(client, inventory_admin_headers, transfer["id"], "send")

    edited = client.patch(
        f"/inventory/internal-transfers/{transfer['id']}",
        json={"origin": "nope"},
        headers=inventory_admin_headers,
    )
    assert edited.status_code == 409, edited.text
    assert "in transit" in edited.json()["message"]

    cancelled = _act(client, inventory_admin_headers, transfer["id"], "cancel")
    assert cancelled.status_code == 409, cancelled.text
    assert "strand the goods" in cancelled.json()["message"]


# ── Accounting stays out of it ────────────────────────────────────────────────


def test_no_journal_entry_on_either_leg(
    client,
    db,
    widget,
    here,
    there,
    two_step_type,
    seeded_company,
    inventory_admin_headers,
):
    """Both ends are ours, so total value never changed — the same rule a
    one-step internal transfer already follows."""
    from api.v1.accounting.models import AccountMove

    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    before = {row.id for row in db.query(AccountMove).all()}

    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    _act(client, inventory_admin_headers, transfer["id"], "send")
    _act(client, inventory_admin_headers, transfer["id"], "receive")

    db.expire_all()
    after = {row.id for row in db.query(AccountMove).all()}
    assert after == before


# ── Who did it ────────────────────────────────────────────────────────────────


def test_each_leg_records_who_did_it(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    from api.v1.inventory.models import StockMove

    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    _act(client, inventory_admin_headers, transfer["id"], "send")
    _act(client, inventory_admin_headers, transfer["id"], "receive")

    db.expire_all()
    legs = (
        db.query(StockMove)
        .filter_by(picking_id=transfer["id"])
        .filter(StockMove.transit_leg.isnot(None))
        .all()
    )
    moved = [m for m in legs if m.state == PickingState.done]
    assert moved and all(m.user_id is not None for m in moved)


# ── Tenancy ───────────────────────────────────────────────────────────────────


def test_another_tenant_cannot_send(
    client,
    db,
    widget,
    here,
    there,
    two_step_type,
    inventory_admin_headers,
    other_tenant_headers,
):
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    assert _act(client, other_tenant_headers, transfer["id"], "send").status_code == 404


# ── Turning two-step on through the API (found by the runbook run) ────────────


def test_a_second_undo_reverses_only_what_is_still_out(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    """Send, undo, send, undo — the last undo must move 4 back, not 8.

    ``_record_reversal`` reversed EVERY done move on the leg, and after one
    round trip there are two of them. The second undo therefore tried to take
    8 out of a transit shelf holding 4, and only the on-hand guard stopped it
    inventing stock out of nothing. The amount still out is what gets reversed.
    """
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 10)
    transfer = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 4, here, there
    )
    tid = transfer["id"]

    assert _act(client, inventory_admin_headers, tid, "send").status_code == 200
    assert _act(client, inventory_admin_headers, tid, "undo-send").status_code == 200
    assert _act(client, inventory_admin_headers, tid, "send").status_code == 200

    resp = _act(client, inventory_admin_headers, tid, "undo-send")
    assert resp.status_code == 200, resp.text

    # Back where it started, and nothing left on the van.
    assert _at(db, widget.id, here.id) == Decimal("10")
    assert _total(db, widget.id) == Decimal("10")


def test_a_lot_tracked_transfer_survives_a_round_trip(
    client,
    db,
    tracked_widget,
    lot_a,
    here,
    there,
    two_step_type,
    inventory_admin_headers,
):
    """Send, undo, send, receive — the whole scenario 3.3 loop.

    Two bugs met here. The receive leg was never given a batch, so it failed
    the tracked-line check with "every line needs one"; and the second undo
    double-reversed. Neither shows up in a straight send-then-receive.
    """
    tid = _tracked_transfer(
        client,
        inventory_admin_headers,
        two_step_type,
        tracked_widget,
        lot_a,
        here,
        there,
        4,
    )

    assert _act(client, inventory_admin_headers, tid, "send").status_code == 200
    assert _act(client, inventory_admin_headers, tid, "undo-send").status_code == 200
    assert _act(client, inventory_admin_headers, tid, "send").status_code == 200

    resp = _act(client, inventory_admin_headers, tid, "receive")
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "done"

    assert _at(db, tracked_widget.id, there.id) == Decimal("4")
    assert _at(db, tracked_widget.id, here.id) == Decimal("6")


def test_the_receive_leg_moves_the_batch_that_was_sent(
    client,
    db,
    tracked_widget,
    lot_a,
    here,
    there,
    two_step_type,
    inventory_admin_headers,
):
    """Not one re-picked out of transit.

    Transit is a single shared location, so another transfer's goods sit on it
    too. Choosing by expiry there could hand this document the other one's
    batch — the receive leg has to move exactly what the send leg put in.
    """
    tid = _tracked_transfer(
        client,
        inventory_admin_headers,
        two_step_type,
        tracked_widget,
        lot_a,
        here,
        there,
        4,
    )
    assert _act(client, inventory_admin_headers, tid, "send").status_code == 200

    resp = client.get(
        f"/inventory/internal-transfers/{tid}", headers=inventory_admin_headers
    )
    receive = next(
        m
        for m in resp.json()["moves"]
        if m["transit_leg"] == "receive" and m["state"] == "draft"
    )
    assert [line["lot_id"] for line in receive["move_lines"]] == [str(lot_a.id)]


def _new_type(client, H, code, wh_id, **over):
    body = {
        "name": f"T{uuid.uuid4().hex[:5]}",
        "code": code,
        "warehouse_id": str(wh_id),
        "sequence_code": f"{code[0].upper()}{uuid.uuid4().hex[:3].upper()}",
    }
    body.update(over)
    resp = client.post("/inventory/picking-types", json=body, headers=H)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_an_internal_type_travels_in_two_steps_unless_told_otherwise(
    client, inventory_admin_headers, seeded_inventory
):
    """Because that is what the operation is.

    Goods leave one shelf and arrive at another some time later; one-step asks
    everyone to pretend the journey took none. Nothing in the create form sends
    the flag, so leaving the default off meant every internal type had to be
    found and ticked by hand before it could send anything.
    """
    wh = client.get(
        "/inventory/warehouses?size=10", headers=inventory_admin_headers
    ).json()["items"][0]

    created = _new_type(client, inventory_admin_headers, "internal", wh["id"])

    assert created["two_step"] is True


def test_a_receipt_or_delivery_stays_one_step(
    client, inventory_admin_headers, seeded_inventory
):
    """There is nowhere for the goods to wait.

    Both have a virtual counterparty at one end — Vendors or Customers — so the
    in-transit stop the flag exists to create has no meaning for them.
    """
    wh = client.get(
        "/inventory/warehouses?size=10", headers=inventory_admin_headers
    ).json()["items"][0]

    for code in ("incoming", "outgoing"):
        created = _new_type(client, inventory_admin_headers, code, wh["id"])
        assert created["two_step"] is False, code


def test_asking_for_one_step_still_gets_one_step(
    client, inventory_admin_headers, seeded_inventory
):
    """The default is a default, not a rule.

    `null` means unstated; `false` means the caller has an opinion. Collapsing
    the two would take the choice away from anyone who wants a shelf-to-shelf
    move that completes in one action.
    """
    wh = client.get(
        "/inventory/warehouses?size=10", headers=inventory_admin_headers
    ).json()["items"][0]

    created = _new_type(
        client, inventory_admin_headers, "internal", wh["id"], two_step=False
    )

    assert created["two_step"] is False


def test_the_response_says_which_leg_each_move_is(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    """Without this the screen cannot tell the two legs apart.

    A two-step transfer carries a ``send`` move and a ``receive`` move per
    product, and every undo adds a reversal beside them. Rendering the move
    list whole listed the same product two, three or four times with nothing
    marking which row was the one to act on. The leg is what lets the UI show
    one.
    """
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 40)
    picking = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 25, here, there
    )

    legs = {m["transit_leg"] for m in picking["moves"]}
    assert legs == {"send", "receive"}

    # And the ends match the leg, so a filtered table reads correctly.
    send = next(m for m in picking["moves"] if m["transit_leg"] == "send")
    receive = next(m for m in picking["moves"] if m["transit_leg"] == "receive")
    assert send["location_id"] == str(here.id)
    assert receive["location_dest_id"] == str(there.id)
    # Both ends of the hop in between are the same place.
    assert send["location_dest_id"] == receive["location_id"]


def test_a_one_step_transfer_has_no_leg(
    client, db, widget, here, there, one_step_type, inventory_admin_headers
):
    """Null, not a guessed default — the UI shows every move on a one-step."""
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 40)
    picking = _transfer(
        client, inventory_admin_headers, one_step_type, widget.id, 25, here, there
    )

    assert [m["transit_leg"] for m in picking["moves"]] == [None]


def test_an_undo_is_marked_as_a_reversal(
    client, db, widget, here, there, two_step_type, inventory_admin_headers
):
    """So the screen can keep reversals out of the work list.

    Undo is additive: the original done leg stays, a reversal is added, and a
    fresh draft leg is put beside it. That is three ``send``-ish moves, and
    only one of them is work anyone does.
    """
    _stock_in(client, inventory_admin_headers, widget.id, here.id, 40)
    picking = _transfer(
        client, inventory_admin_headers, two_step_type, widget.id, 25, here, there
    )
    assert (
        _act(client, inventory_admin_headers, picking["id"], "send").status_code == 200
    )
    resp = _act(client, inventory_admin_headers, picking["id"], "undo-send")
    assert resp.status_code == 200, resp.text

    moves = resp.json()["moves"]
    assert any(m["transit_leg"] == "undo_send" for m in moves)
    # Exactly one send leg is still to be done, and it is the fresh draft.
    todo = [m for m in moves if m["transit_leg"] == "send" and m["state"] == "draft"]
    assert len(todo) == 1


def test_a_two_step_type_can_be_created(
    client, db, seeded_company, seeded_inventory, inventory_admin_headers
):
    """The whole transit feature was unreachable.

    `two_step` was declared on the create schema, the update schema *and* the
    response, and read by none of the three: the service dropped it on create,
    the update loop did not list it, and the response builder never set it. So a
    caller asking for a two-step type got a one-step type back reporting
    `two_step: false` — no error anywhere — and Send/Receive answered every
    transfer with "this transfer moves in one step".

    Every test above builds `StockPickingType` directly, which is exactly why
    none of them noticed.
    """
    warehouse = seeded_inventory
    resp = client.post(
        "/inventory/picking-types",
        json={
            "name": "Two Step Internal",
            "code": "internal",
            "warehouse_id": str(warehouse.id),
            "sequence_code": "TSI",
            "two_step": True,
        },
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["two_step"] is True

    # And it survives a re-read, so this is stored rather than echoed back.
    again = client.get(
        f"/inventory/picking-types/{resp.json()['id']}", headers=inventory_admin_headers
    )
    assert again.json()["two_step"] is True


def test_two_step_can_be_switched_off_again(
    client, seeded_inventory, inventory_admin_headers
):
    """False is a real value here, not "unset" — a warehouse that stops using
    transit has to be able to say so."""
    created = client.post(
        "/inventory/picking-types",
        json={
            "name": "Switchable",
            "code": "internal",
            "warehouse_id": str(seeded_inventory.id),
            "sequence_code": "SWI",
            "two_step": True,
        },
        headers=inventory_admin_headers,
    ).json()

    resp = client.patch(
        f"/inventory/picking-types/{created['id']}",
        json={"two_step": False},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["two_step"] is False


def test_omitting_two_step_leaves_it_alone(
    client, seeded_inventory, inventory_admin_headers
):
    """Renaming a type must not quietly turn transit off."""
    created = client.post(
        "/inventory/picking-types",
        json={
            "name": "Keeps Its Flag",
            "code": "internal",
            "warehouse_id": str(seeded_inventory.id),
            "sequence_code": "KIF",
            "two_step": True,
        },
        headers=inventory_admin_headers,
    ).json()

    resp = client.patch(
        f"/inventory/picking-types/{created['id']}",
        json={"name": "Renamed"},
        headers=inventory_admin_headers,
    )
    assert resp.json()["name"] == "Renamed"
    assert resp.json()["two_step"] is True
