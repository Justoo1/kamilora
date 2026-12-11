"""NAP-192 — a reordering rule raises an RFQ to the vendor.

NAP-158 shipped rules as flag-only. NAP-192 turned the flag into a draft
receipt, using the vendor pricelist and `select_seller` that products already
had. Since 2026-10-20 (Nii: "items received all mostly from a purchase") the
document is a draft RFQ in Purchase; the receipt comes from the order.

What this suite is really pinning:

* **It cannot order twice.** The screen will be opened many times a day, and
  every open must not add another order. What is already on order — open RFQs
  and orders, and open receipts — is pooled per product and shelf and
  *consumed* by the rules that need it; a flat subtraction would under-order
  whenever two rules share a product.
* **One RFQ per VENDOR.** Three products from the same supplier is one order.
* **The goods land where the rule watches**, through the order and its receipt.
* **A skip is reported, not swallowed.** "Nothing happened" with no reason is
  the failure mode of every automatic ordering screen anyone has used.
* **Nothing is sent and no stock moves.**
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import literal, select

from api.v1.chatter.models import Message, MessageType
from api.v1.inventory import hooks as inventory_hooks
from api.v1.inventory.models import (
    LocationUsage,
    PickingTypeCode,
    StockLocation,
    StockPicking,
    StockQuant,
)
from api.v1.inventory.services import recompute_complete_name
from api.v1.partners.models import Partner
from api.v1.products.models import (
    ProductCategory,
    ProductSupplier,
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from api.v1.purchase import services as purchase_services
from api.v1.purchase.models import PurchaseOrder, PurchaseOrderState
from api.v1.purchase.schemas import (
    PurchaseOrderCreate,
    PurchaseOrderLineCreate,
    PurchaseOrderUpdate,
    PurchaseReceiptCreate,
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


def _make_variant(db, company_id, uom):
    category = ProductCategory(
        company_id=company_id, name=f"Cat {uuid.uuid4().hex[:6]}"
    )
    db.add(category)
    db.flush()
    template = ProductTemplate(
        company_id=company_id,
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
        company_id=company_id,
        product_tmpl_id=template.id,
        active=True,
        standard_price=Decimal("0"),
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def widget(db, seeded_company, uom, seeded_inventory):
    return _make_variant(db, seeded_company.id, uom)


@pytest.fixture
def gadget(db, seeded_company, uom, seeded_inventory):
    return _make_variant(db, seeded_company.id, uom)


def _vendor(db, company_id, name="V", is_vendor=True):
    partner = Partner(
        company_id=company_id,
        name=f"{name} {uuid.uuid4().hex[:6]}",
        is_vendor=is_vendor,
        is_customer=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


@pytest.fixture
def acme(db, seeded_company):
    return _vendor(db, seeded_company.id, "Acme")


@pytest.fixture
def bolt(db, seeded_company):
    return _vendor(db, seeded_company.id, "Bolt")


def _price(db, company_id, variant, partner, price, **kwargs):
    row = ProductSupplier(
        company_id=company_id,
        partner_id=partner.id,
        product_tmpl_id=variant.product_tmpl_id,
        price=Decimal(str(price)),
        currency="USD",
        **kwargs,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _child_of(db, company_id, parent, label="Bay"):
    """Per-test, because this tenant is shared and never rolled back."""
    row = StockLocation(
        company_id=company_id,
        name=f"{label} {uuid.uuid4().hex[:8]}",
        usage=LocationUsage.internal,
        location_id=parent.id,
    )
    db.add(row)
    recompute_complete_name(db, row)
    db.commit()
    db.refresh(row)
    return row


def _wh_stock(db, company_id):
    return (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name="WH/Stock")
        .one()
    )


@pytest.fixture
def shelf(db, seeded_company, seeded_inventory):
    return _child_of(db, seeded_company.id, _wh_stock(db, seeded_company.id), "Shelf")


@pytest.fixture
def other_shelf(db, seeded_company, seeded_inventory):
    return _child_of(db, seeded_company.id, _wh_stock(db, seeded_company.id), "Bay")


# ── Helpers ───────────────────────────────────────────────────────────────────


def _rule(client, headers, product_id, location_id, min_qty, max_qty=None):
    resp = client.post(
        "/inventory/reorder-rules",
        json={
            "product_id": str(product_id),
            "location_id": str(location_id),
            "min_qty": str(min_qty),
            **({"max_qty": str(max_qty)} if max_qty is not None else {}),
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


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


def _replenish(client, headers, rule_id=None):
    url = (
        f"/inventory/reorder-rules/{rule_id}/replenish"
        if rule_id
        else "/inventory/reorder-rules/replenish"
    )
    return client.post(url, json={}, headers=headers)


def _order(db, order_id):
    db.expire_all()
    return db.get(PurchaseOrder, uuid.UUID(str(order_id)))


def _incoming(client, headers, location_id, product_id, qty):
    """A hand-made receipt, as goods already on their way."""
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
    return resp.json()


def _rfq(db, company_id, vendor, product, qty, **line):
    """An RFQ typed in Purchase."""
    return purchase_services.create_purchase_order(
        db,
        company_id,
        PurchaseOrderCreate(
            vendor_id=vendor.id,
            date_order=date.today().isoformat(),
            lines=[
                PurchaseOrderLineCreate(
                    product_id=product.id,
                    product_qty=Decimal(str(qty)),
                    price_unit=Decimal("1"),
                    **line,
                )
            ],
        ),
    )


# ── The happy path ────────────────────────────────────────────────────────────


def test_a_rule_below_minimum_raises_a_draft_rfq_at_the_vendors_price(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    _price(db, widget.company_id, widget, acme, "7.50", delay=5)
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 100)
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)
    receipts_before = (
        db.query(StockPicking)
        .filter_by(
            company_id=widget.company_id, picking_type_code=PickingTypeCode.incoming
        )
        .count()
    )

    resp = _replenish(client, inventory_admin_headers, rule["id"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["orders"]) == 1
    assert body["skipped"] == []

    row = body["orders"][0]
    assert row["vendor_id"] == str(acme.id)
    assert row["vendor_name"] == acme.name
    assert Decimal(row["total_qty"]) == Decimal("60")

    order = _order(db, row["id"])
    # A draft RFQ, numbered, expected when the vendor's lead time says.
    assert order.state == PurchaseOrderState.draft
    assert order.name == row["name"]
    assert order.vendor_id == acme.id
    assert order.date_planned == order.date_order + timedelta(days=5)
    [line] = order.lines
    assert line.product_id == widget.id
    # Named, as a typed line is: the order form will not save one without.
    assert line.description == rule["product_name"]
    assert line.product_qty == Decimal("60")
    assert line.price_unit == Decimal("7.5")
    # No receipt: that comes from the order once it is confirmed.
    assert (
        db.query(StockPicking)
        .filter_by(
            company_id=widget.company_id, picking_type_code=PickingTypeCode.incoming
        )
        .count()
        == receipts_before
    )


def test_the_rfq_says_on_its_audit_trail_that_replenish_raised_it(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """An order has no source-document field; a buyer should not have to guess
    why an RFQ appeared."""
    _price(db, widget.company_id, widget, acme, "1")
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 12)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    order_id = uuid.UUID(body["orders"][0]["id"])
    # The note, beside the order's own "Created" entry.
    notes = [
        m.body
        for m in db.query(Message).filter_by(
            res_model="purchase.order", res_id=order_id, message_type=MessageType.note
        )
    ]
    assert notes == [
        "Raised by Replenish (Inventory → Reordering Rules): "
        f"12 × {rule['product_name']} for {shelf.complete_name}."
    ]


def test_it_tops_up_to_max_when_one_is_set(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    _price(db, widget.company_id, widget, acme, "1")
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 20, max_qty=100)
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 5)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    # Same figure the screen shows as Order, not a second calculation.
    assert Decimal(body["orders"][0]["total_qty"]) == Decimal("95")


def test_the_goods_land_where_the_rule_watches(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """A rule for Bay 3 that refilled WH/Stock would stay below minimum after
    its own receipt was validated. The RFQ line remembers the shelf, keeps it
    when a buyer edits the RFQ, and the receipt raised from the order lands
    there."""
    _price(db, widget.company_id, widget, acme, "1")
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 10)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    order_id = uuid.UUID(body["orders"][0]["id"])
    [line] = _order(db, order_id).lines
    assert line.location_dest_id == shelf.id

    # The order form sends every line back on save, with the shelf it loaded.
    loaded = purchase_services.get_purchase_order(db, widget.company_id, order_id)
    purchase_services.update_purchase_order(
        db,
        widget.company_id,
        order_id,
        PurchaseOrderUpdate(
            lines=[
                PurchaseOrderLineCreate(
                    product_id=item.product_id,
                    product_qty=Decimal("12"),
                    price_unit=item.price_unit,
                    location_dest_id=item.location_dest_id,
                )
                for item in loaded.lines
            ]
        ),
    )
    purchase_services.confirm_purchase_order(db, widget.company_id, order_id)
    receipt = purchase_services.create_receipt_from_po(
        db, widget.company_id, order_id, PurchaseReceiptCreate()
    )
    picking = db.get(StockPicking, receipt.id)
    assert [(m.location_dest_id, m.product_uom_qty) for m in picking.moves] == [
        (shelf.id, Decimal("12"))
    ]
    assert picking.purchase_order_id == order_id


def test_nothing_is_sent_and_no_stock_moves(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    _price(db, widget.company_id, widget, acme, "1")
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 50)

    before = (
        db.query(StockQuant)
        .filter_by(product_id=widget.id, location_id=shelf.id)
        .first()
    )
    assert before is None

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()

    db.expire_all()
    after = (
        db.query(StockQuant)
        .filter_by(product_id=widget.id, location_id=shelf.id)
        .first()
    )
    assert after is None
    assert _order(db, body["orders"][0]["id"]).state == PurchaseOrderState.draft


# ── Grouping ──────────────────────────────────────────────────────────────────


def test_two_rules_sharing_a_vendor_make_one_rfq_with_two_lines(
    client, db, widget, gadget, shelf, acme, inventory_admin_headers
):
    """Three products from the same supplier is one order in the real world."""
    _price(db, widget.company_id, widget, acme, "2")
    _price(db, gadget.company_id, gadget, acme, "3")
    _rule(client, inventory_admin_headers, widget.id, shelf.id, 10)
    _rule(client, inventory_admin_headers, gadget.id, shelf.id, 5)

    body = _replenish(client, inventory_admin_headers).json()
    mine = [r for r in body["orders"] if r["vendor_id"] == str(acme.id)]
    assert len(mine) == 1
    assert mine[0]["line_count"] == 2

    ordered = {
        line.product_id: line.product_qty for line in _order(db, mine[0]["id"]).lines
    }
    assert ordered[widget.id] == Decimal("10")
    assert ordered[gadget.id] == Decimal("5")


def test_two_vendors_make_two_rfqs(
    client, db, widget, gadget, shelf, acme, bolt, inventory_admin_headers
):
    _price(db, widget.company_id, widget, acme, "2")
    _price(db, gadget.company_id, gadget, bolt, "3")
    _rule(client, inventory_admin_headers, widget.id, shelf.id, 10)
    _rule(client, inventory_admin_headers, gadget.id, shelf.id, 5)

    body = _replenish(client, inventory_admin_headers).json()
    vendors = {r["vendor_id"] for r in body["orders"]}
    assert str(acme.id) in vendors
    assert str(bolt.id) in vendors


def test_the_cheapest_vendor_wins(
    client, db, widget, shelf, acme, bolt, inventory_admin_headers
):
    """`select_seller` already implements Odoo's picking order; this only
    pins that replenishment asks it rather than picking its own."""
    _price(db, widget.company_id, widget, acme, "9")
    _price(db, widget.company_id, widget, bolt, "4")
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 10)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert body["orders"][0]["vendor_id"] == str(bolt.id)
    [line] = _order(db, body["orders"][0]["id"]).lines
    assert line.price_unit == Decimal("4")


# ── Not ordering twice ────────────────────────────────────────────────────────


def test_running_it_twice_orders_nothing_the_second_time(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """The screen will be opened many times a day. Every open must not add
    another order."""
    _price(db, widget.company_id, widget, acme, "1")
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 40)

    first = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert len(first["orders"]) == 1

    second = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert second["orders"] == []
    assert len(second["skipped"]) == 1
    assert second["skipped"][0]["reason"] == "Already on order."
    assert Decimal(second["skipped"][0]["already_inbound"]) == Decimal("40")


def test_an_rfq_typed_in_purchase_counts_as_coming(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """Goods a buyer already asked for are on their way, whoever raised the RFQ."""
    _price(db, widget.company_id, widget, acme, "1")
    _rfq(db, widget.company_id, acme, widget, 30, location_dest_id=shelf.id)
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 100)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert Decimal(body["orders"][0]["total_qty"]) == Decimal("70")


def test_an_rfq_line_with_no_shelf_counts_for_the_receipts_own_shelf(
    client, db, widget, acme, inventory_admin_headers
):
    """A line naming no shelf lands where every receipt lands, WH/Stock."""
    _price(db, widget.company_id, widget, acme, "1")
    _rfq(db, widget.company_id, acme, widget, 30)
    stock = _wh_stock(db, widget.company_id)
    rule = _rule(client, inventory_admin_headers, widget.id, stock.id, 100)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert Decimal(body["orders"][0]["total_qty"]) == Decimal("70")


def test_an_order_counts_once_through_its_receipt_and_not_after_it_lands(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """Confirmed and received in part: what landed is on the shelf, the rest is
    on the backorder, and the order line itself is no longer counted, or the
    same goods would be coming twice."""
    _price(db, widget.company_id, widget, acme, "1")
    order = _rfq(db, widget.company_id, acme, widget, 30, location_dest_id=shelf.id)
    purchase_services.confirm_purchase_order(db, widget.company_id, order.id)
    receipt = purchase_services.create_receipt_from_po(
        db, widget.company_id, order.id, PurchaseReceiptCreate()
    )
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 100)

    # The receipt is open: its 30 are coming, counted once.
    row = client.get(
        f"/inventory/reorder-rules/{rule['id']}", headers=inventory_admin_headers
    ).json()
    assert Decimal(row["inbound_qty"]) == Decimal("30")

    # Validated in full: on the shelf now, nothing coming.
    picking = client.get(
        f"/inventory/receipts/{receipt.id}", headers=inventory_admin_headers
    ).json()
    resp = client.post(
        f"/inventory/receipts/{picking['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert Decimal(body["orders"][0]["total_qty"]) == Decimal("70")


def test_a_cancelled_rfq_stops_counting(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    _price(db, widget.company_id, widget, acme, "1")
    order = _rfq(db, widget.company_id, acme, widget, 30, location_dest_id=shelf.id)
    purchase_services.cancel_purchase_order(db, widget.company_id, order.id)
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 100)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert Decimal(body["orders"][0]["total_qty"]) == Decimal("100")


def test_goods_bought_for_something_else_are_not_counted(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """A line a module names as bought for something (Supply Ordering: for an
    item request, held for it on arrival) will never reach the shelf."""
    _price(db, widget.company_id, widget, acme, "1")
    order = _rfq(db, widget.company_id, acme, widget, 30, location_dest_id=shelf.id)
    line_id = order.lines[0].id
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 100)

    def provider(db, company_id):
        return select(literal(line_id))

    def coming():
        row = client.get(
            f"/inventory/reorder-rules/{rule['id']}", headers=inventory_admin_headers
        ).json()
        return Decimal(row["inbound_qty"])

    assert coming() == Decimal("30")
    inventory_hooks.on_earmarked_purchase_lines(provider)
    try:
        # On the RFQ, and then on the receipt raised from the order.
        assert coming() == Decimal("0")
        purchase_services.confirm_purchase_order(db, widget.company_id, order.id)
        purchase_services.create_receipt_from_po(
            db, widget.company_id, order.id, PurchaseReceiptCreate()
        )
        assert coming() == Decimal("0")
        body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    finally:
        inventory_hooks._earmarks.remove(provider)
    assert Decimal(body["orders"][0]["total_qty"]) == Decimal("100")
    assert coming() == Decimal("130")


def test_a_rule_already_covered_by_an_open_receipt_orders_nothing(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    _price(db, widget.company_id, widget, acme, "1")
    _incoming(client, inventory_admin_headers, shelf.id, widget.id, 40)
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 40)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert body["orders"] == []
    assert len(body["skipped"]) == 1


def test_a_partly_covered_rule_orders_only_the_rest(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    _price(db, widget.company_id, widget, acme, "1")
    _incoming(client, inventory_admin_headers, shelf.id, widget.id, 30)
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 100)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert Decimal(body["orders"][0]["total_qty"]) == Decimal("70")


def test_inbound_is_consumed_not_subtracted_twice(
    client, db, widget, shelf, other_shelf, acme, inventory_admin_headers
):
    """Two rules for the same product, 45 and 20, with 30 already inbound.

    The 30 units arrive once. They cover 30 of the first rule's 45, leaving 15
    to order, and the second rule has nothing left to draw on and orders its
    full 20. A flat subtraction would take the same 30 off both and under-order
    by 30 — the bug this test exists for.
    """
    _price(db, widget.company_id, widget, acme, "1")
    _incoming(client, inventory_admin_headers, shelf.id, widget.id, 30)
    _rule(client, inventory_admin_headers, widget.id, shelf.id, 45)
    _rule(client, inventory_admin_headers, widget.id, other_shelf.id, 20)

    body = _replenish(client, inventory_admin_headers).json()
    mine = [r for r in body["orders"] if r["vendor_id"] == str(acme.id)]
    assert len(mine) == 1
    assert Decimal(mine[0]["total_qty"]) == Decimal("35")

    # Two lines for the SAME product on one RFQ, which is legal and is the
    # point: they land on different shelves, and each rule watches its own.
    #
    # The 30 are heading for `shelf`, so only that rule can spend them — which
    # is what makes this split deterministic rather than a coin toss decided by
    # whichever location id happened to sort first.
    landing = {
        line.location_dest_id: line.product_qty
        for line in _order(db, mine[0]["id"]).lines
    }
    assert landing == {shelf.id: Decimal("15"), other_shelf.id: Decimal("20")}


def test_a_validated_receipt_stops_counting_as_inbound(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """It has landed, so it is in the on-hand figure now. Counting it as both
    would make the rule look doubly supplied."""
    _price(db, widget.company_id, widget, acme, "1")
    picking = _incoming(client, inventory_admin_headers, shelf.id, widget.id, 10)
    assert (
        client.post(
            f"/inventory/receipts/{picking['id']}/validate",
            json={},
            headers=inventory_admin_headers,
        ).status_code
        == 200
    )

    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 25)
    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    # 25 wanted, 10 on hand, nothing inbound → 15.
    assert Decimal(body["orders"][0]["total_qty"]) == Decimal("15")


def test_a_cancelled_receipt_stops_counting_as_inbound(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    _price(db, widget.company_id, widget, acme, "1")
    picking = _incoming(client, inventory_admin_headers, shelf.id, widget.id, 40)
    assert (
        client.post(
            f"/inventory/receipts/{picking['id']}/cancel",
            json={},
            headers=inventory_admin_headers,
        ).status_code
        == 200
    )

    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 40)
    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert Decimal(body["orders"][0]["total_qty"]) == Decimal("40")


def test_inbound_counts_demand_not_the_prefilled_done_figure(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """A draft receipt pre-fills done with the full demand. An operator who
    edits it down has not changed what was ordered, and replenishment must not
    react to the edit."""
    _price(db, widget.company_id, widget, acme, "1")
    picking = _incoming(client, inventory_admin_headers, shelf.id, widget.id, 30)
    line_id = picking["moves"][0]["move_lines"][0]["id"]
    client.patch(
        f"/inventory/receipts/{picking['id']}/lines/{line_id}",
        json={"qty_done": "2"},
        headers=inventory_admin_headers,
    )

    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 100)
    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    # 100 wanted, 30 still on order → 70. Not 98.
    assert Decimal(body["orders"][0]["total_qty"]) == Decimal("70")


# ── Skipping, out loud ────────────────────────────────────────────────────────


def test_a_rule_with_no_vendor_is_reported_not_silently_dropped(
    client, db, widget, shelf, inventory_admin_headers
):
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 50)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert body["orders"] == []
    assert len(body["skipped"]) == 1
    assert body["skipped"][0]["rule_id"] == rule["id"]
    assert "no vendor" in body["skipped"][0]["reason"].lower()
    assert Decimal(body["skipped"][0]["needed"]) == Decimal("50")


def test_an_expired_vendor_price_counts_as_no_vendor(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """Better to say so than to order at a price that no longer holds."""
    yesterday = date.today() - timedelta(days=1)
    _price(
        db,
        widget.company_id,
        widget,
        acme,
        "5",
        date_end=yesterday,
    )
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 50)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert body["orders"] == []
    assert "out of date" in body["skipped"][0]["reason"].lower()


def test_an_archived_vendor_counts_as_no_vendor(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    _price(db, widget.company_id, widget, acme, "5")
    acme.is_active = False
    db.commit()

    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 50)
    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert body["orders"] == []
    assert len(body["skipped"]) == 1


def test_a_price_purchase_would_refuse_is_a_skip_and_the_rest_still_order(
    client, db, widget, gadget, uom, shelf, acme, inventory_admin_headers
):
    """Purchase refuses an RFQ to a contact not marked as a vendor, and a line
    priced at zero. Either, raised, would undo every other vendor's RFQ in the
    same press; said instead, the others go ahead."""
    contact = _vendor(db, widget.company_id, "Clinic", is_vendor=False)
    _price(db, widget.company_id, widget, contact, "5")
    _price(db, gadget.company_id, gadget, acme, "0")
    other = _make_variant(db, widget.company_id, uom)
    _price(db, other.company_id, other, acme, "2")
    r1 = _rule(client, inventory_admin_headers, widget.id, shelf.id, 10)
    r2 = _rule(client, inventory_admin_headers, gadget.id, shelf.id, 10)
    r3 = _rule(client, inventory_admin_headers, other.id, shelf.id, 10)

    body = _replenish(client, inventory_admin_headers).json()
    reasons = {s["rule_id"]: s["reason"] for s in body["skipped"]}
    assert reasons[r1["id"]] == (
        f"{contact.name} is not marked as a vendor in Contacts. Tick Vendor on the "
        "contact, or pick another vendor on the product's Purchase tab."
    )
    assert reasons[r2["id"]] == (
        "The vendor's price for this product is 0. Set the price on the product's "
        "Purchase tab."
    )
    ordered = [
        line.product_id
        for row in body["orders"]
        for line in _order(db, row["id"]).lines
    ]
    assert other.id in ordered
    assert r3["id"] not in reasons


def test_a_rule_that_is_met_raises_nothing_and_is_not_even_a_skip(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """It is not a problem, so it is not news. Listing every healthy rule as a
    skip would bury the ones that need attention."""
    _price(db, widget.company_id, widget, acme, "1")
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 10)
    _stock_in(client, inventory_admin_headers, widget.id, shelf.id, 40)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert body["orders"] == []
    assert body["skipped"] == []


# ── The inbound figure on the rule itself ─────────────────────────────────────


def test_the_rule_row_reports_what_is_already_coming(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """So the screen can read "45 to order, 20 already coming" rather than
    sending someone to order stock that is on a van — or on an RFQ."""
    _incoming(client, inventory_admin_headers, shelf.id, widget.id, 20)
    _rfq(db, widget.company_id, acme, widget, 5, location_dest_id=shelf.id)
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 45)

    resp = client.get(
        f"/inventory/reorder-rules/{rule['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert Decimal(resp.json()["inbound_qty"]) == Decimal("25")
    # The Order figure stays the raw shortfall — inbound is shown beside it, not
    # folded into it, or the row would stop matching what is on the shelf.
    assert Decimal(resp.json()["suggested_order_qty"]) == Decimal("45")


# ── Permissions and tenancy ───────────────────────────────────────────────────


def test_an_operator_can_replenish_without_being_able_to_set_the_rule(
    client, db, widget, shelf, acme, inventory_admin_headers, inventory_user_headers
):
    """Setting a minimum is warehouse configuration; raising an order against
    one is ordinary operations. The person who notices the shelf is empty is
    the person who should be able to order more — and needs no Purchase right
    for a draft RFQ, which commits nothing (Nii, 2026-10-20)."""
    _price(db, widget.company_id, widget, acme, "1")
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 50)

    # The same user cannot create the rule...
    refused = client.post(
        "/inventory/reorder-rules",
        json={
            "product_id": str(widget.id),
            "location_id": str(shelf.id),
            "min_qty": "5",
        },
        headers=inventory_user_headers,
    )
    assert refused.status_code == 403

    # ...but can act on it, with no Purchase group.
    resp = _replenish(client, inventory_user_headers, rule["id"])
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["orders"]) == 1


def test_another_tenant_gets_a_404(
    client, db, widget, shelf, acme, inventory_admin_headers, other_tenant_headers
):
    _price(db, widget.company_id, widget, acme, "1")
    rule = _rule(client, inventory_admin_headers, widget.id, shelf.id, 50)

    assert _replenish(client, other_tenant_headers, rule["id"]).status_code == 404


def test_an_unknown_rule_is_a_404(client, inventory_admin_headers):
    assert (
        _replenish(client, inventory_admin_headers, str(uuid.uuid4())).status_code
        == 404
    )


def test_stock_heading_for_another_shelf_does_not_cover_this_rule(
    client, db, widget, shelf, other_shelf, acme, inventory_admin_headers
):
    """The pool is keyed by destination, and that is the whole point.

    30 units are on their way to one bay. A rule watching a DIFFERENT bay must
    not count them — it would order nothing and then still be empty when the
    receipt landed. The same holds for an RFQ line bound for the other bay.
    """
    _price(db, widget.company_id, widget, acme, "1")
    _incoming(client, inventory_admin_headers, shelf.id, widget.id, 30)
    _rfq(db, widget.company_id, acme, widget, 30, location_dest_id=shelf.id)
    rule = _rule(client, inventory_admin_headers, widget.id, other_shelf.id, 20)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert Decimal(body["orders"][0]["total_qty"]) == Decimal("20")


def test_a_parent_rule_does_count_stock_heading_for_its_own_shelf(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """Inbound rolls up the tree exactly as on-hand does. A receipt for a bay is
    stock arriving at WH/Stock too."""
    _price(db, widget.company_id, widget, acme, "1")
    _incoming(client, inventory_admin_headers, shelf.id, widget.id, 30)
    stock = _wh_stock(db, widget.company_id)
    rule = _rule(client, inventory_admin_headers, widget.id, stock.id, 100)

    body = _replenish(client, inventory_admin_headers, rule["id"]).json()
    assert Decimal(body["orders"][0]["total_qty"]) == Decimal("70")


def test_the_deeper_rule_gets_the_goods_when_two_overlap(
    client, db, widget, shelf, acme, inventory_admin_headers
):
    """A rule on WH/Stock and one on the bay beneath it both see the same
    incoming 30. The goods are physically arriving at the bay, so the bay's rule
    has the better claim — the parent must not swallow what its child is short
    of."""
    _price(db, widget.company_id, widget, acme, "1")
    _incoming(client, inventory_admin_headers, shelf.id, widget.id, 30)
    stock = _wh_stock(db, widget.company_id)
    _rule(client, inventory_admin_headers, widget.id, shelf.id, 40)
    _rule(client, inventory_admin_headers, widget.id, stock.id, 100)

    body = _replenish(client, inventory_admin_headers).json()
    mine = [r for r in body["orders"] if r["vendor_id"] == str(acme.id)]
    landing = {
        line.location_dest_id: line.product_qty
        for line in _order(db, mine[0]["id"]).lines
    }

    # Bay wants 40, takes the 30 → orders 10.
    # Parent wants 100, nothing left in the pool → orders 100.
    assert landing[shelf.id] == Decimal("10")
    assert landing[stock.id] == Decimal("100")
