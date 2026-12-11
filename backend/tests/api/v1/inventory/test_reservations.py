"""NAP-189 — reserving stock against an open delivery.

Available always equalled on hand, so the same stock could be promised twice
and nothing noticed until the second delivery failed at validate.

What this suite pins:

* **Reserved never exceeds on hand.** Enforced in the writer and again by the
  database — promising more than exists is the whole failure being fixed.
* **Partial is a real answer.** Six of the ten are here, so six are held and the
  shortfall says what is missing. Refusing the lot would be worse.
* **Releasing is exact.** Validate, cancel, delete and line edits each give back
  precisely what was taken, driven by the move's own stored figure.
* **A row holding a reservation is never pruned**, or the reservation vanishes
  with it and the delivery silently owns nothing.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import (
    LocationUsage,
    PickingState,
    StockLocation,
    StockPicking,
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
        company_id=seeded_company.id,
        name=f"C {uuid.uuid4().hex[:6]}",
        is_customer=True,
        is_vendor=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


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


def _delivery(client, headers, product_id, qty, shelf, customer):
    resp = client.post(
        "/inventory/deliveries",
        json=with_counterparty(
            {
                "location_id": str(shelf.id),
                "partner_id": str(customer.id),
                "moves": [{"product_id": str(product_id), "product_uom_qty": str(qty)}],
            }
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _act(client, headers, picking_id, action):
    return client.post(
        f"/inventory/deliveries/{picking_id}/{action}", json={}, headers=headers
    )


def _quant(db, product_id, location_id):
    db.expire_all()
    return (
        db.query(StockQuant)
        .filter_by(product_id=product_id, location_id=location_id)
        .first()
    )


def _figures(db, product_id, location_id):
    """(on hand, reserved, available) — the three numbers that matter."""
    q = _quant(db, product_id, location_id)
    if q is None:
        return Decimal("0"), Decimal("0"), Decimal("0")
    on_hand = q.quantity or Decimal("0")
    reserved = q.reserved_quantity or Decimal("0")
    return on_hand, reserved, on_hand - reserved


# ── Holding ───────────────────────────────────────────────────────────────────


def test_confirming_holds_the_stock(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )

    resp = _act(client, inventory_admin_headers, delivery["id"], "confirm")
    assert resp.status_code == 200, resp.text
    assert resp.json()["fully_reserved"] is True
    assert resp.json()["picking"]["state"] == "confirmed"

    assert _figures(db, widget.id, shelf.id) == (
        Decimal("40"),
        Decimal("10"),
        Decimal("30"),
    )


def test_a_second_delivery_can_only_take_what_is_left(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """The whole point. Before this, both would look fine until the second
    one failed at validate — after someone had been promised the goods."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    first = _delivery(client, inventory_admin_headers, widget.id, 30, shelf, customer)
    _act(client, inventory_admin_headers, first["id"], "confirm")

    second = _delivery(client, inventory_admin_headers, widget.id, 20, shelf, customer)
    resp = _act(client, inventory_admin_headers, second["id"], "confirm")
    assert resp.status_code == 200, resp.text

    body = resp.json()
    assert body["fully_reserved"] is False
    assert len(body["shortfall"]) == 1
    assert Decimal(body["shortfall"][0]["reserved"]) == Decimal("10")
    assert Decimal(body["shortfall"][0]["short_by"]) == Decimal("10")

    # 30 + 10, never more than is there.
    assert _figures(db, widget.id, shelf.id) == (
        Decimal("40"),
        Decimal("40"),
        Decimal("0"),
    )


def test_reserved_never_exceeds_on_hand_however_many_ask(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 5)
    for _ in range(4):
        picking = _delivery(
            client, inventory_admin_headers, widget.id, 5, shelf, customer
        )
        _act(client, inventory_admin_headers, picking["id"], "confirm")

    on_hand, reserved, available = _figures(db, widget.id, shelf.id)
    assert reserved == Decimal("5")
    assert available == Decimal("0")
    assert reserved <= on_hand


def test_confirming_an_empty_delivery_is_refused(
    client, db, shelf, customer, inventory_admin_headers
):
    resp = client.post(
        "/inventory/deliveries",
        json=with_counterparty(
            {
                "location_id": str(shelf.id),
                "partner_id": str(customer.id),
                "moves": [],
            }
        ),
        headers=inventory_admin_headers,
    )
    picking = resp.json()
    assert (
        _act(client, inventory_admin_headers, picking["id"], "confirm").status_code
        == 422
    )


# ── Letting go ────────────────────────────────────────────────────────────────


def test_validating_turns_the_hold_into_a_real_reduction(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, delivery["id"], "confirm")

    resp = client.post(
        f"/inventory/deliveries/{delivery['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    # On hand drops; nothing is left held.
    assert _figures(db, widget.id, shelf.id) == (
        Decimal("30"),
        Decimal("0"),
        Decimal("30"),
    )


def test_a_confirmed_delivery_is_not_blocked_by_its_own_hold(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """The guard compares against available. Without releasing first, a
    delivery holding everything would be refused its own stock."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 10)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, delivery["id"], "confirm")
    assert _figures(db, widget.id, shelf.id)[2] == Decimal("0")

    resp = client.post(
        f"/inventory/deliveries/{delivery['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text


def test_cancelling_gives_the_stock_back(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, delivery["id"], "confirm")

    assert (
        _act(client, inventory_admin_headers, delivery["id"], "cancel").status_code
        == 200
    )
    assert _figures(db, widget.id, shelf.id) == (
        Decimal("40"),
        Decimal("0"),
        Decimal("40"),
    )


def test_deleting_a_draft_gives_the_stock_back(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """Or the quant keeps a reservation whose owner no longer exists, and
    nothing can ever give it back."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, delivery["id"], "confirm")

    assert (
        client.delete(
            f"/inventory/deliveries/{delivery['id']}", headers=inventory_admin_headers
        ).status_code
        == 204
    )
    assert _figures(db, widget.id, shelf.id)[1] == Decimal("0")


def test_unreserve_frees_it_without_cancelling(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, delivery["id"], "confirm")

    resp = _act(client, inventory_admin_headers, delivery["id"], "unreserve")
    assert resp.status_code == 200, resp.text
    # Back to draft: a confirmed delivery holding nothing would claim a promise
    # it is not keeping.
    assert resp.json()["state"] == "draft"
    assert _figures(db, widget.id, shelf.id)[1] == Decimal("0")


def test_reducing_a_line_gives_the_difference_back(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, delivery["id"], "confirm")
    assert _figures(db, widget.id, shelf.id)[1] == Decimal("10")

    line_id = delivery["moves"][0]["move_lines"][0]["id"]
    resp = client.patch(
        f"/inventory/deliveries/{delivery['id']}/lines/{line_id}",
        json={"qty_done": "4"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert _figures(db, widget.id, shelf.id) == (
        Decimal("40"),
        Decimal("4"),
        Decimal("36"),
    )


def test_deleting_a_line_gives_its_share_back(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """The line's own figure is the only record of what it took. Delete it
    without releasing and the hold is stranded with no owner, for good."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    move_id = delivery["moves"][0]["id"]
    resp = client.post(
        f"/inventory/deliveries/{delivery['id']}/moves/{move_id}/lines",
        json={"qty_done": "6"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    _act(client, inventory_admin_headers, delivery["id"], "confirm")
    assert _figures(db, widget.id, shelf.id)[1] == Decimal("16")

    extra = next(
        line["id"]
        for line in resp.json()["moves"][0]["move_lines"]
        if Decimal(line["qty_done"]) == Decimal("6")
    )
    resp = client.delete(
        f"/inventory/deliveries/{delivery['id']}/lines/{extra}",
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert _figures(db, widget.id, shelf.id)[1] == Decimal("10")


def test_adding_a_line_to_a_confirmed_delivery_holds_for_it(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, delivery["id"], "confirm")

    move_id = delivery["moves"][0]["id"]
    resp = client.post(
        f"/inventory/deliveries/{delivery['id']}/moves/{move_id}/lines",
        json={"qty_done": "5"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert _figures(db, widget.id, shelf.id)[1] == Decimal("15")


# ── Check availability ────────────────────────────────────────────────────────


def test_check_availability_picks_up_stock_that_has_since_arrived(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 6)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    first = _act(client, inventory_admin_headers, delivery["id"], "confirm")
    assert first.json()["fully_reserved"] is False

    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 20)

    resp = _act(client, inventory_admin_headers, delivery["id"], "check-availability")
    assert resp.status_code == 200, resp.text
    assert resp.json()["fully_reserved"] is True
    assert _figures(db, widget.id, shelf.id)[1] == Decimal("10")


def test_checking_repeatedly_does_not_accumulate(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """It releases before it takes, so it converges rather than stacking."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, delivery["id"], "confirm")
    for _ in range(3):
        _act(client, inventory_admin_headers, delivery["id"], "check-availability")

    assert _figures(db, widget.id, shelf.id)[1] == Decimal("10")


def test_check_availability_before_confirming_is_refused(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    resp = _act(client, inventory_admin_headers, delivery["id"], "check-availability")
    assert resp.status_code == 409, resp.text


# ── The prune rule ────────────────────────────────────────────────────────────


def test_a_row_holding_a_reservation_survives_at_zero(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """Pruning it would take the reservation with it, and the delivery holding
    it would silently own nothing."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 5)
    delivery = _delivery(client, inventory_admin_headers, widget.id, 5, shelf, customer)
    _act(client, inventory_admin_headers, delivery["id"], "confirm")

    quant = _quant(db, widget.id, shelf.id)
    assert quant is not None
    assert quant.quantity == Decimal("5")
    assert quant.reserved_quantity == Decimal("5")


# ── Receipts and transfers are untouched ──────────────────────────────────────


def test_a_receipt_reserves_nothing(client, db, widget, shelf, inventory_admin_headers):
    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "location_dest_id": str(shelf.id),
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "10"}],
            }
        ),
        headers=inventory_admin_headers,
    )
    picking = resp.json()
    assert (
        client.post(
            f"/inventory/receipts/{picking['id']}/validate",
            json={},
            headers=inventory_admin_headers,
        ).status_code
        == 200
    )
    assert _figures(db, widget.id, shelf.id) == (
        Decimal("10"),
        Decimal("0"),
        Decimal("10"),
    )


def test_an_untracked_product_reserves_nothing_and_is_not_blocked(
    client, db, seeded_company, uom, shelf, customer, inventory_admin_headers
):
    category = ProductCategory(
        company_id=seeded_company.id, name=f"Cat {uuid.uuid4().hex[:6]}"
    )
    db.add(category)
    db.flush()
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"P{uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=False,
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

    delivery = _delivery(
        client, inventory_admin_headers, variant.id, 3, shelf, customer
    )
    resp = _act(client, inventory_admin_headers, delivery["id"], "confirm")
    assert resp.status_code == 200, resp.text
    assert resp.json()["fully_reserved"] is True


# ── The state it makes reachable ──────────────────────────────────────────────


def test_confirm_makes_the_confirmed_state_real(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """`confirmed` had existed since the state machine was written with nothing
    able to reach it — the same dead state `cancel` was before NAP-183."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, delivery["id"], "confirm")

    db.expire_all()
    row = db.query(StockPicking).filter_by(id=delivery["id"]).one()
    assert row.state == PickingState.confirmed
    assert all(m.state == PickingState.confirmed for m in row.moves)


# ── Tenancy ───────────────────────────────────────────────────────────────────


def test_another_tenant_cannot_confirm(
    client, db, widget, shelf, customer, inventory_admin_headers, other_tenant_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    assert (
        _act(client, other_tenant_headers, delivery["id"], "confirm").status_code == 404
    )


# ── Recounting below what is promised ─────────────────────────────────────────


def test_recounting_below_the_hold_shrinks_the_hold(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """The count is the truth. Without this the database's own
    `reserved <= quantity` check fires and the operator gets an opaque 500."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, delivery["id"], "confirm")

    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 5)

    assert _figures(db, widget.id, shelf.id) == (
        Decimal("5"),
        Decimal("5"),
        Decimal("0"),
    )


def test_the_newest_promise_gives_way_first(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """Someone has to lose the stock; the last person told they could have it
    is the fair choice, and the only ordering that leaves older commitments
    alone."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 30)
    first = _delivery(client, inventory_admin_headers, widget.id, 10, shelf, customer)
    _act(client, inventory_admin_headers, first["id"], "confirm")
    second = _delivery(client, inventory_admin_headers, widget.id, 10, shelf, customer)
    _act(client, inventory_admin_headers, second["id"], "confirm")

    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 12)

    db.expire_all()
    held = {
        p["name"]: sum(
            Decimal(line["reserved_qty"]) for m in p["moves"] for line in [m]
        )
        for p in (
            client.get(
                f"/inventory/deliveries/{pid}", headers=inventory_admin_headers
            ).json()
            for pid in (first["id"], second["id"])
        )
    }
    assert list(held.values()) == [Decimal("10"), Decimal("2")]
    assert _figures(db, widget.id, shelf.id)[1] == Decimal("12")


def test_lines_stay_in_step_with_the_quant_after_a_trim(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """Trim the quant without trimming the lines and the next release strands
    the difference on the shelf, held by nobody."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, delivery["id"], "confirm")
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 4)

    assert (
        _act(client, inventory_admin_headers, delivery["id"], "cancel").status_code
        == 200
    )
    assert _figures(db, widget.id, shelf.id) == (
        Decimal("4"),
        Decimal("0"),
        Decimal("4"),
    )


def test_emptying_a_shelf_releases_everything_held_on_it(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 10)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, delivery["id"], "confirm")

    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 0)
    assert _figures(db, widget.id, shelf.id) == (
        Decimal("0"),
        Decimal("0"),
        Decimal("0"),
    )


# ── The lock ──────────────────────────────────────────────────────────────────


def test_reserving_takes_the_quant_row_lock(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """Reserving is a read — "how much is free?" — feeding a write derived from
    it, the exact shape that produced three silent wrong-number bugs in
    NAP-179. Unlocked, two deliveries both see the same free stock and both
    take it, and the pair together promise more than exists.

    Pinned by the lock rather than by threads: a threaded test would pass most
    runs on timing alone and prove nothing.
    """
    from .test_stock_correctness import _first_select_is_locked, captured_sql

    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )

    with captured_sql() as statements:
        resp = _act(client, inventory_admin_headers, delivery["id"], "confirm")
    assert resp.status_code == 200, resp.text

    assert _first_select_is_locked(statements, "stock_quants"), (
        "the free-stock read is what decides how much to hold, so IT must be "
        "the locked read — otherwise two confirmations straddle each other's "
        "commit and together reserve more than is on the shelf (NAP-189)"
    )


# ── The guard compares against available ──────────────────────────────────────


def test_one_delivery_cannot_validate_what_another_is_holding(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """The sharpest form of the whole feature. On hand says 40; 30 of it is
    already promised, so a second delivery for 20 cannot ship — and it finds
    out now rather than after someone has been told the goods are theirs."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    first = _delivery(client, inventory_admin_headers, widget.id, 30, shelf, customer)
    _act(client, inventory_admin_headers, first["id"], "confirm")

    second = _delivery(client, inventory_admin_headers, widget.id, 20, shelf, customer)
    resp = client.post(
        f"/inventory/deliveries/{second['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    # The message quotes what is takeable, not what is physically there —
    # "40 on hand" would send the operator looking for a shelf they can see is
    # full.
    assert "Only 10" in resp.text

    assert _figures(db, widget.id, shelf.id) == (
        Decimal("40"),
        Decimal("30"),
        Decimal("10"),
    )


def test_an_unconfirmed_delivery_holds_nothing_and_blocks_nobody(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """A draft is not a promise. Holding stock for one would let anybody freeze
    a shelf by starting a document and walking away."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    _delivery(client, inventory_admin_headers, widget.id, 30, shelf, customer)

    second = _delivery(client, inventory_admin_headers, widget.id, 40, shelf, customer)
    resp = client.post(
        f"/inventory/deliveries/{second['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text


# ── Who is holding this shelf (NAP-196) ───────────────────────────────────────


def _holders(client, headers, quant_id):
    resp = client.get(f"/inventory/quants/{quant_id}/reservations", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_a_quant_names_the_documents_holding_it(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """The gap this closes: `reserved_quantity` was a total with no story. The
    shelf said 140 held and nobody could ask by whom — which matters most when
    deciding whether a promise can be broken."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 100)
    first = _delivery(client, inventory_admin_headers, widget.id, 30, shelf, customer)
    _act(client, inventory_admin_headers, first["id"], "confirm")

    quant = _quant(db, widget.id, shelf.id)
    holders = _holders(client, inventory_admin_headers, quant.id)

    assert len(holders) == 1
    assert holders[0]["picking_name"] == first["name"]
    assert Decimal(holders[0]["quantity"]) == Decimal("30")
    assert holders[0]["state"] == "confirmed"
    assert holders[0]["partner_name"] == customer.name


def test_the_newest_promise_is_listed_first(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """Matching the order a recount trims them in — the last promise made is the
    first to give way, so the top of this list is what a shortfall takes from."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 100)
    older = _delivery(client, inventory_admin_headers, widget.id, 20, shelf, customer)
    _act(client, inventory_admin_headers, older["id"], "confirm")
    newer = _delivery(client, inventory_admin_headers, widget.id, 30, shelf, customer)
    _act(client, inventory_admin_headers, newer["id"], "confirm")

    holders = _holders(
        client, inventory_admin_headers, _quant(db, widget.id, shelf.id).id
    )
    assert [h["picking_name"] for h in holders] == [newer["name"], older["name"]]


def test_the_figures_add_up_to_the_quant(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """The whole point of the screen: the sum has to be the number the shelf
    shows, or it explains nothing."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 100)
    for qty in (15, 25):
        picking = _delivery(
            client, inventory_admin_headers, widget.id, qty, shelf, customer
        )
        _act(client, inventory_admin_headers, picking["id"], "confirm")

    quant = _quant(db, widget.id, shelf.id)
    holders = _holders(client, inventory_admin_headers, quant.id)

    total = sum(Decimal(h["quantity"]) for h in holders)
    assert total == quant.reserved_quantity == Decimal("40")


def test_a_draft_holds_nothing_and_is_not_listed(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """A draft has promised nothing, so it belongs nowhere near this list."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 100)
    confirmed = _delivery(
        client, inventory_admin_headers, widget.id, 10, shelf, customer
    )
    _act(client, inventory_admin_headers, confirmed["id"], "confirm")
    _delivery(client, inventory_admin_headers, widget.id, 50, shelf, customer)

    holders = _holders(
        client, inventory_admin_headers, _quant(db, widget.id, shelf.id).id
    )
    assert [h["picking_name"] for h in holders] == [confirmed["name"]]


def test_releasing_takes_a_document_off_the_list(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 100)
    picking = _delivery(client, inventory_admin_headers, widget.id, 10, shelf, customer)
    _act(client, inventory_admin_headers, picking["id"], "confirm")
    quant_id = _quant(db, widget.id, shelf.id).id
    assert len(_holders(client, inventory_admin_headers, quant_id)) == 1

    _act(client, inventory_admin_headers, picking["id"], "unreserve")

    assert _holders(client, inventory_admin_headers, quant_id) == []


def test_another_tenants_quant_is_a_404(client, inventory_admin_headers):
    resp = client.get(
        f"/inventory/quants/{uuid.uuid4()}/reservations",
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 404, resp.text


def test_a_delivery_reports_what_each_line_holds(
    client, db, widget, shelf, customer, inventory_admin_headers
):
    """The figure the screen draws its Reserved column from.

    `reserved_qty` had been on the line schema since reservations shipped and
    was never filled by the response builder, so it fell back to its default of
    zero. The move carried the right total and the line reported none — a
    delivery plainly holding stock showed a dash, and the operator had to leave
    for Inventory Adjustments to find out otherwise.
    """
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 140)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 100, shelf, customer
    )
    body = _act(client, inventory_admin_headers, delivery["id"], "confirm").json()

    picking = body.get("picking", body)
    move = picking["moves"][0]
    assert Decimal(move["reserved_qty"]) == Decimal("100"), "the move's total"

    line = move["move_lines"][0]
    assert Decimal(line["reserved_qty"]) == Decimal("100"), "and the line's own"


def test_an_unconfirmed_line_reports_nothing_held(
    client, widget, shelf, customer, inventory_admin_headers
):
    """Zero is the honest answer on a draft, and it has to be a real zero rather
    than a field nobody filled in — the screen tells the two apart."""
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 140)
    delivery = _delivery(
        client, inventory_admin_headers, widget.id, 100, shelf, customer
    )

    line = delivery["moves"][0]["move_lines"][0]
    assert Decimal(line["reserved_qty"]) == Decimal("0")
