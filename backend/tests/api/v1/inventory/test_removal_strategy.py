"""Picking the batch nobody named (NAP-194).

A lot-tracked product keeps its stock under a batch, so a delivery line asking
for ``lot_id = NULL`` matched no quant and held nothing — always, not sometimes.
The screen then reported the delivery fully short and told the operator to press
Check availability once more stock arrived, while the goods sat on the shelf in
front of them.

Odoo answers this with a removal strategy applied at reservation. What this
suite pins:

* **FEFO.** The batch closest to expiring leaves first; undated batches go last,
  because a batch with no expiry is not urgent and putting it first strands the
  ones that are.
* **Splitting is ordinary.** Sixty across a forty and a thirty is one line
  becoming two, each naming its own batch.
* **An explicit batch is never overridden.** The operator naming one outranks
  the strategy — that is the whole reason the field stays editable.
* **Short still means short.** With nothing free under any batch the delivery
  reports a shortage, and now that report is true.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from api.v1.inventory.models import (
    LocationUsage,
    StockLocation,
    StockLot,
    StockQuant,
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
from tests.api.v1.inventory.conftest import with_counterparty

D = Decimal
TODAY = date(2026, 8, 24)

# Products created here are torn down at the end: the shared tenant's quant
# list is read whole by other suites, and stock left behind changes what they
# see. Same trap as `test_move_editing`.
_CREATED: list = []


@pytest.fixture(autouse=True)
def _tidy(db):
    _CREATED.clear()
    yield
    from api.v1.inventory.models import StockMove, StockMoveLine, StockPicking

    if not _CREATED:
        return
    picking_ids = {
        m.picking_id
        for m in db.query(StockMove).filter(StockMove.product_id.in_(_CREATED)).all()
        if m.picking_id
    }
    for model in (StockMoveLine, StockMove, StockQuant):
        db.query(model).filter(model.product_id.in_(_CREATED)).delete(
            synchronize_session=False
        )
    if picking_ids:
        db.query(StockPicking).filter(StockPicking.id.in_(picking_ids)).delete(
            synchronize_session=False
        )
    db.query(StockLot).filter(StockLot.product_id.in_(_CREATED)).delete(
        synchronize_session=False
    )
    db.commit()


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
def reagent(db, seeded_company, uom, seeded_inventory):
    """Lot-tracked, which is the only interesting case here."""
    category = ProductCategory(
        company_id=seeded_company.id, name=f"C{uuid.uuid4().hex[:6]}"
    )
    db.add(category)
    db.flush()
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"R{uuid.uuid4().hex[:6]}",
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
        standard_price=D("10"),
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    _CREATED.append(variant.id)
    return variant


@pytest.fixture
def shelf(db, seeded_company, seeded_inventory):
    row = StockLocation(
        company_id=seeded_company.id,
        name=f"Bay {uuid.uuid4().hex[:8]}",
        usage=LocationUsage.internal,
        location_id=(
            db.query(StockLocation)
            .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
            .first()
            .id
        ),
    )
    db.add(row)
    recompute_complete_name(db, row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def customer(db, seeded_company):
    from api.v1.partners.models import Partner

    partner = Partner(
        company_id=seeded_company.id, name=f"C {uuid.uuid4().hex[:6]}", is_customer=True
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


# ── Helpers ───────────────────────────────────────────────────────────────────


def _lot(db, company_id, variant, name, expires):
    row = StockLot(
        company_id=company_id,
        product_id=variant.id,
        name=name,
        expiration_date=expires,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _stock(db, company_id, variant, location, lot, qty):
    """Put stock on the shelf under a batch, without going through a receipt.

    The receipt path is exercised plenty elsewhere; here the starting position
    is the fixture, not the thing under test.
    """
    quant = StockQuant(
        company_id=company_id,
        product_id=variant.id,
        location_id=location.id,
        lot_id=lot.id,
        quantity=D(str(qty)),
        reserved_quantity=D("0"),
    )
    db.add(quant)
    db.commit()
    return quant


def _delivery(client, headers, variant, shelf, customer, qty, lot_id=None):
    move = {"product_id": str(variant.id), "product_uom_qty": str(qty)}
    if lot_id:
        move["lot_id"] = str(lot_id)
    resp = client.post(
        "/inventory/deliveries",
        json=with_counterparty(
            {
                "location_id": str(shelf.id),
                "partner_id": str(customer.id),
                "moves": [move],
            }
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _confirm(client, headers, picking_id):
    resp = client.post(
        f"/inventory/deliveries/{picking_id}/confirm", json={}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _lines(client, headers, picking_id):
    body = client.get(f"/inventory/deliveries/{picking_id}", headers=headers).json()
    return [line for move in body["moves"] for line in move["move_lines"]]


# ── The trap itself ───────────────────────────────────────────────────────────


def test_a_line_with_no_batch_now_holds_stock(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """The whole defect in one test.

    Before this the line matched no quant, held zero, and the delivery reported
    itself short 60 with 140 on the shelf.
    """
    lot = _lot(db, seeded_company.id, reagent, "RGB-2411", TODAY + timedelta(days=180))
    _stock(db, seeded_company.id, reagent, shelf, lot, 140)

    delivery = _delivery(client, inventory_admin_headers, reagent, shelf, customer, 60)
    body = _confirm(client, inventory_admin_headers, delivery["id"])

    assert body.get("shortfall") in (None, []), body.get("shortfall")

    lines = _lines(client, inventory_admin_headers, delivery["id"])
    assert len(lines) == 1
    assert lines[0]["lot_id"] == str(lot.id), "the batch should have been chosen for us"

    db.expire_all()
    quant = db.query(StockQuant).filter_by(product_id=reagent.id, lot_id=lot.id).one()
    assert quant.reserved_quantity == D("60")


def test_the_earliest_expiry_goes_first(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """FEFO. Perishable stock is why batches exist here, so the one closest to
    expiring leaves first — not the one that happens to be cheapest to find."""
    later = _lot(db, seeded_company.id, reagent, "LATE", TODAY + timedelta(days=300))
    sooner = _lot(db, seeded_company.id, reagent, "SOON", TODAY + timedelta(days=10))
    _stock(db, seeded_company.id, reagent, shelf, later, 100)
    _stock(db, seeded_company.id, reagent, shelf, sooner, 100)

    delivery = _delivery(client, inventory_admin_headers, reagent, shelf, customer, 40)
    _confirm(client, inventory_admin_headers, delivery["id"])

    lines = _lines(client, inventory_admin_headers, delivery["id"])
    assert len(lines) == 1
    assert lines[0]["lot_id"] == str(sooner.id)


def test_an_undated_batch_is_kept_for_last(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """A batch with no expiry is not urgent. Sending it first would strand the
    dated ones, which is the opposite of what FEFO is for."""
    undated = _lot(db, seeded_company.id, reagent, "NODATE", None)
    dated = _lot(db, seeded_company.id, reagent, "DATED", TODAY + timedelta(days=90))
    _stock(db, seeded_company.id, reagent, shelf, undated, 100)
    _stock(db, seeded_company.id, reagent, shelf, dated, 100)

    delivery = _delivery(client, inventory_admin_headers, reagent, shelf, customer, 30)
    _confirm(client, inventory_admin_headers, delivery["id"])

    lines = _lines(client, inventory_admin_headers, delivery["id"])
    assert lines[0]["lot_id"] == str(dated.id)


# ── Splitting ─────────────────────────────────────────────────────────────────


def test_one_line_becomes_two_when_a_batch_cannot_cover_it(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """Sixty across a forty and a thirty is an ordinary Tuesday, not an error."""
    first = _lot(db, seeded_company.id, reagent, "A-SOON", TODAY + timedelta(days=10))
    second = _lot(db, seeded_company.id, reagent, "B-LATER", TODAY + timedelta(days=60))
    _stock(db, seeded_company.id, reagent, shelf, first, 40)
    _stock(db, seeded_company.id, reagent, shelf, second, 30)

    delivery = _delivery(client, inventory_admin_headers, reagent, shelf, customer, 60)
    body = _confirm(client, inventory_admin_headers, delivery["id"])
    assert body.get("shortfall") in (None, []), body.get("shortfall")

    lines = _lines(client, inventory_admin_headers, delivery["id"])
    assert len(lines) == 2, lines
    by_lot = {line["lot_id"]: D(line["qty_done"]) for line in lines}
    # The whole of the nearest-expiry batch, then the remainder from the next.
    assert by_lot[str(first.id)] == D("40")
    assert by_lot[str(second.id)] == D("20")

    db.expire_all()
    held = {
        q.lot_id: q.reserved_quantity
        for q in db.query(StockQuant).filter_by(product_id=reagent.id).all()
    }
    assert held[first.id] == D("40")
    assert held[second.id] == D("20")


def test_a_partial_fill_reports_one_shortage_not_several(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """Splitting must not turn one shortage into a list of them — "short 20"
    and "short 15" for the same product on the same shelf reads as two separate
    problems and adds up to neither figure anyone cares about."""
    first = _lot(db, seeded_company.id, reagent, "A-SOON", TODAY + timedelta(days=10))
    second = _lot(db, seeded_company.id, reagent, "B-LATER", TODAY + timedelta(days=60))
    _stock(db, seeded_company.id, reagent, shelf, first, 30)
    _stock(db, seeded_company.id, reagent, shelf, second, 20)

    delivery = _delivery(client, inventory_admin_headers, reagent, shelf, customer, 80)
    body = _confirm(client, inventory_admin_headers, delivery["id"])

    shortfall = body.get("shortfall") or []
    assert len(shortfall) == 1, shortfall
    assert D(shortfall[0]["reserved"]) == D("50")
    assert D(shortfall[0]["short_by"]) == D("30")


# ── The operator's own choice wins ────────────────────────────────────────────


def test_a_batch_the_operator_named_is_not_overridden(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """FEFO would have picked the other one. An explicit choice outranks the
    strategy — otherwise the field may as well not be editable."""
    sooner = _lot(db, seeded_company.id, reagent, "SOON", TODAY + timedelta(days=10))
    later = _lot(db, seeded_company.id, reagent, "LATE", TODAY + timedelta(days=300))
    _stock(db, seeded_company.id, reagent, shelf, sooner, 100)
    _stock(db, seeded_company.id, reagent, shelf, later, 100)

    delivery = _delivery(
        client, inventory_admin_headers, reagent, shelf, customer, 25, lot_id=later.id
    )
    _confirm(client, inventory_admin_headers, delivery["id"])

    lines = _lines(client, inventory_admin_headers, delivery["id"])
    assert len(lines) == 1
    assert lines[0]["lot_id"] == str(later.id)

    db.expire_all()
    quant = db.query(StockQuant).filter_by(product_id=reagent.id, lot_id=later.id).one()
    assert quant.reserved_quantity == D("25")


# ── Genuine shortage, and idempotence ─────────────────────────────────────────


def test_no_stock_anywhere_still_reports_short(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """The one case where "short" was always the honest answer, and still is."""
    _lot(db, seeded_company.id, reagent, "EMPTY", TODAY + timedelta(days=30))

    delivery = _delivery(client, inventory_admin_headers, reagent, shelf, customer, 10)
    body = _confirm(client, inventory_admin_headers, delivery["id"])

    shortfall = body.get("shortfall") or []
    assert len(shortfall) == 1
    assert D(shortfall[0]["short_by"]) == D("10")


def test_a_batch_another_delivery_holds_is_not_offered_twice(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """Free means on hand less what is already promised, or the strategy would
    hand the same units to two customers — which is the bug reservations exist
    to prevent."""
    only = _lot(db, seeded_company.id, reagent, "ONLY", TODAY + timedelta(days=30))
    _stock(db, seeded_company.id, reagent, shelf, only, 50)

    first = _delivery(client, inventory_admin_headers, reagent, shelf, customer, 40)
    _confirm(client, inventory_admin_headers, first["id"])

    second = _delivery(client, inventory_admin_headers, reagent, shelf, customer, 40)
    body = _confirm(client, inventory_admin_headers, second["id"])

    shortfall = body.get("shortfall") or []
    assert len(shortfall) == 1
    assert D(shortfall[0]["reserved"]) == D("10")
    assert D(shortfall[0]["short_by"]) == D("30")


def test_checking_availability_twice_converges(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """Assignment runs on every reservation pass, so it has to be idempotent —
    a second check must not split the line again or double the hold."""
    lot = _lot(db, seeded_company.id, reagent, "ONE", TODAY + timedelta(days=30))
    _stock(db, seeded_company.id, reagent, shelf, lot, 100)

    delivery = _delivery(client, inventory_admin_headers, reagent, shelf, customer, 60)
    _confirm(client, inventory_admin_headers, delivery["id"])
    for _ in range(3):
        client.post(
            f"/inventory/deliveries/{delivery['id']}/check-availability",
            json={},
            headers=inventory_admin_headers,
        )

    lines = _lines(client, inventory_admin_headers, delivery["id"])
    assert len(lines) == 1, lines

    db.expire_all()
    quant = db.query(StockQuant).filter_by(product_id=reagent.id, lot_id=lot.id).one()
    assert quant.reserved_quantity == D("60")


# ── Intent survives until shipping (NAP-198) ──────────────────────────────────


def test_check_availability_tops_up_when_stock_arrives(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """The promise the shortfall banner makes, and could not keep.

    Assignment used to shorten the line to what the batches covered, which threw
    away the figure the customer asked for. The delivery then looked satisfied
    at 30 of 60, and pressing Check availability after a delivery arrived could
    never take it past 30 — nothing remembered that 60 was wanted.
    """
    lot = _lot(db, seeded_company.id, reagent, "L1", TODAY + timedelta(days=30))
    _stock(db, seeded_company.id, reagent, shelf, lot, 30)

    delivery = _delivery(client, inventory_admin_headers, reagent, shelf, customer, 60)
    body = _confirm(client, inventory_admin_headers, delivery["id"])
    assert D(body["shortfall"][0]["short_by"]) == D("30")

    # 40 more turns up on the same batch.
    quant = db.query(StockQuant).filter_by(product_id=reagent.id, lot_id=lot.id).one()
    quant.quantity = D("70")
    db.commit()

    resp = client.post(
        f"/inventory/deliveries/{delivery['id']}/check-availability",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["fully_reserved"] is True

    db.expire_all()
    quant = db.query(StockQuant).filter_by(product_id=reagent.id, lot_id=lot.id).one()
    assert quant.reserved_quantity == D("60")


def test_a_short_delivery_ships_what_it_holds(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """Validating a partly-held delivery moves the held part and leaves the rest
    as a backorder, the same shape a short receipt has."""
    lot = _lot(db, seeded_company.id, reagent, "L1", TODAY + timedelta(days=30))
    _stock(db, seeded_company.id, reagent, shelf, lot, 40)

    delivery = _delivery(client, inventory_admin_headers, reagent, shelf, customer, 60)
    _confirm(client, inventory_admin_headers, delivery["id"])

    resp = client.post(
        f"/inventory/deliveries/{delivery['id']}/validate",
        json={"create_backorder": True},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "done"

    picking = body.get("picking", body)
    assert D(picking["moves"][0]["quantity_done"]) == D("40")
    # Demand is untouched — 60 is what was asked for and stays on the record.
    assert D(picking["moves"][0]["product_uom_qty"]) == D("60")

    summary = body.get("backorder")
    assert summary, "the unshipped 20 has to stay somewhere"
    backorder = client.get(
        f"/inventory/deliveries/{summary['id']}", headers=inventory_admin_headers
    ).json()
    assert D(backorder["moves"][0]["product_uom_qty"]) == D("20")


def test_a_hand_named_batch_gets_the_same_answer(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """The inconsistency this closes.

    Naming the batch skips auto-assignment, so the line kept its full figure,
    exceeded what was held, and validate refused — where an auto-assigned line
    was offered a backorder. Same shortage, two answers, decided by something
    neither screen showed.
    """
    lot = _lot(db, seeded_company.id, reagent, "L1", TODAY + timedelta(days=30))
    _stock(db, seeded_company.id, reagent, shelf, lot, 40)

    delivery = _delivery(
        client, inventory_admin_headers, reagent, shelf, customer, 60, lot_id=lot.id
    )
    _confirm(client, inventory_admin_headers, delivery["id"])

    resp = client.post(
        f"/inventory/deliveries/{delivery['id']}/validate",
        json={"create_backorder": True},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "done"
    assert D(body["picking"]["moves"][0]["quantity_done"]) == D("40")
    assert body.get("backorder"), "and it backorders the rest, like the other path"


def test_validating_with_nothing_held_says_so(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """Dropping every line would otherwise leave a confusing message about
    batches when the real problem is that there is no stock."""
    _lot(db, seeded_company.id, reagent, "EMPTY", TODAY + timedelta(days=30))

    delivery = _delivery(client, inventory_admin_headers, reagent, shelf, customer, 10)
    _confirm(client, inventory_admin_headers, delivery["id"])

    resp = client.post(
        f"/inventory/deliveries/{delivery['id']}/validate",
        json={"create_backorder": True},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "nothing to deliver" in resp.text.lower()


# ── Internal transfers pick batches too (NAP-205) ─────────────────────────────


def _internal(client, H, reagent, src, dest, qty, two_step=False, lot_id=None):
    """A transfer on an operation type this test owns.

    It used to reuse whatever internal type happened to exist, which made the
    result depend on what earlier tests in the shared database had left behind:
    these two ask for a ONE-step type and would silently run on a two-step one,
    where `validate` is refused in favour of send/receive. Passing alone and
    failing in a group is the signature.
    """
    wh = client.get("/inventory/warehouses?size=10", headers=H).json()["items"][0]
    internal = client.post(
        "/inventory/picking-types",
        json={
            "name": f"Internal {uuid.uuid4().hex[:5]}",
            "code": "internal",
            "warehouse_id": wh["id"],
            "sequence_code": f"I{uuid.uuid4().hex[:3].upper()}",
            "two_step": two_step,
            "default_location_src_id": str(src.id),
            "default_location_dest_id": str(dest.id),
        },
        headers=H,
    ).json()
    move = {"product_id": str(reagent.id), "product_uom_qty": str(qty)}
    if lot_id is not None:
        move["lot_id"] = lot_id
    resp = client.post(
        "/inventory/internal-transfers",
        json={
            "picking_type_id": internal["id"],
            "location_id": str(src.id),
            "location_dest_id": str(dest.id),
            "moves": [move],
        },
        headers=H,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_an_internal_transfer_picks_its_own_batch(
    client, db, seeded_company, reagent, shelf, customer, inventory_admin_headers
):
    """The gap this closes.

    Batch assignment lived inside reservation, and only deliveries reserve. So a
    lot-tracked internal transfer reached the lot check with nothing assigned
    and could not be validated at all — the operator had to set every batch by
    hand on a document the system could have filled in itself.
    """
    lot = _lot(db, seeded_company.id, reagent, "L1", TODAY + timedelta(days=30))
    _stock(db, seeded_company.id, reagent, shelf, lot, 40)

    bay = StockLocation(
        company_id=seeded_company.id,
        name=f"Bay {uuid.uuid4().hex[:6]}",
        usage=LocationUsage.internal,
        location_id=shelf.location_id,
    )
    db.add(bay)
    recompute_complete_name(db, bay)
    db.commit()
    db.refresh(bay)

    transfer = _internal(client, inventory_admin_headers, reagent, shelf, bay, 25)
    # No batch named anywhere — exactly what the creation form sends.
    assert transfer["moves"][0]["move_lines"][0]["lot_id"] is None

    resp = client.post(
        f"/inventory/internal-transfers/{transfer['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    db.expire_all()
    moved = (
        db.query(StockQuant)
        .filter_by(product_id=reagent.id, location_id=bay.id, lot_id=lot.id)
        .one()
    )
    assert moved.quantity == D("25"), "the batch travelled with the goods"


def test_an_internal_transfer_still_honours_a_named_batch(
    client, db, seeded_company, reagent, shelf, inventory_admin_headers
):
    """Same rule as a delivery: an explicit choice outranks the strategy."""
    sooner = _lot(db, seeded_company.id, reagent, "SOON", TODAY + timedelta(days=5))
    later = _lot(db, seeded_company.id, reagent, "LATE", TODAY + timedelta(days=300))
    _stock(db, seeded_company.id, reagent, shelf, sooner, 40)
    _stock(db, seeded_company.id, reagent, shelf, later, 40)

    bay = StockLocation(
        company_id=seeded_company.id,
        name=f"Bay {uuid.uuid4().hex[:6]}",
        usage=LocationUsage.internal,
        location_id=shelf.location_id,
    )
    db.add(bay)
    recompute_complete_name(db, bay)
    db.commit()
    db.refresh(bay)

    # A picking type this test OWNS — page 1 of the shared tenant's
    # picking-type list overflows 100 rows in a full run (StopIteration on
    # the next()), and whatever "internal" type it found could be two-step.
    transfer = _internal(
        client,
        inventory_admin_headers,
        reagent,
        shelf,
        bay,
        10,
        lot_id=str(later.id),
    )

    client.post(
        f"/inventory/internal-transfers/{transfer['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )

    db.expire_all()
    moved = (
        db.query(StockQuant)
        .filter_by(product_id=reagent.id, location_id=bay.id, lot_id=later.id)
        .one()
    )
    assert moved.quantity == D("10"), (
        "the batch the operator named, not the nearest expiry"
    )
