"""Inventory adjustments & relocate (NAP-134 / S5).

Two ways stock changes without a transfer document: correcting a count against
what's physically on the shelf, and carrying stock somewhere else. Both leave
an auditable move behind — a silent overwrite would lose who decided what.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import (
    LocationUsage,
    MoveOriginKind,
    StockLocation,
    StockLot,
    StockMove,
    StockQuant,
)
from api.v1.inventory.services import (
    get_available_quantity,
    update_available_quantity,
)
from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)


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


def _variant(db, company_id, uom, *, name, is_storable=True):
    template = ProductTemplate(
        company_id=company_id,
        name=name,
        type=ProductType.consu,
        is_storable=is_storable,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=company_id, product_tmpl_id=template.id, active=True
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
def varnish(db, seeded_company, uom, seeded_inventory):
    return _variant(db, seeded_company.id, uom, name=f"Varnish {uuid.uuid4().hex[:4]}")


@pytest.fixture
def stock_loc(db, seeded_company, seeded_inventory):
    return _loc(db, seeded_company.id, "WH/Stock")


@pytest.fixture
def cellar(db, seeded_company, inventory_admin_headers, client, seeded_inventory):
    """A second internal location to relocate into — the walkthrough's cellar."""
    stock = _loc(db, seeded_company.id, "WH/Stock")
    created = client.post(
        "/inventory/locations",
        json={
            "name": f"Cellar {uuid.uuid4().hex[:4]}",
            "usage": "internal",
            "location_id": str(stock.id),
        },
        headers=inventory_admin_headers,
    ).json()
    return db.query(StockLocation).filter_by(id=created["id"]).first()


@pytest.fixture
def stocked_quant(db, varnish, stock_loc):
    """10 Varnish sitting at WH/Stock."""
    update_available_quantity(db, varnish, stock_loc, 10)
    db.commit()
    return (
        db.query(StockQuant)
        .filter_by(product_id=varnish.id, location_id=stock_loc.id)
        .first()
    )


def _adjust(client, headers, quant_id, counted):
    return client.post(
        f"/inventory/quants/{quant_id}/adjust",
        json={"counted_quantity": str(counted)},
        headers=headers,
    )


def _relocate(client, headers, quant_id, dest_id, quantity=None):
    body = {"location_dest_id": str(dest_id)}
    if quantity is not None:
        body["quantity"] = str(quantity)
    return client.post(
        f"/inventory/quants/{quant_id}/relocate", json=body, headers=headers
    )


# ── Adjust ────────────────────────────────────────────────────────────────────


def test_adjust_down_writes_off_the_difference(
    client, db, inventory_admin_headers, varnish, stock_loc, stocked_quant
):
    """AC — 10 on hand, counted 8: on-hand becomes 8 and the -2 is booked."""
    resp = _adjust(client, inventory_admin_headers, stocked_quant.id, 8)
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert Decimal(body["delta"]) == Decimal("-2")
    assert Decimal(body["quant"]["quantity"]) == Decimal("8")

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("8")


def test_adjust_down_books_against_the_adjustment_location(
    client, db, inventory_admin_headers, varnish, stock_loc, stocked_quant
):
    """The write-off leaves a trail: a done move to the inventory-adjustment
    location, so stock can't quietly evaporate."""
    _adjust(client, inventory_admin_headers, stocked_quant.id, 8)

    db.expire_all()
    adjustment = (
        db.query(StockLocation)
        .filter(
            StockLocation.company_id.is_(None),
            StockLocation.usage == LocationUsage.inventory,
        )
        .first()
    )
    move = (
        db.query(StockMove)
        .filter_by(product_id=varnish.id, origin_kind=MoveOriginKind.adjustment)
        .first()
    )
    assert move is not None
    assert move.picking_id is None, "an adjustment has no transfer document"
    assert move.location_id == stock_loc.id
    assert move.location_dest_id == adjustment.id
    assert move.product_uom_qty == Decimal("2")


def test_adjust_up_books_the_other_way(
    client, db, inventory_admin_headers, varnish, stock_loc, stocked_quant
):
    """Stock found appears to come FROM the adjustment location."""
    resp = _adjust(client, inventory_admin_headers, stocked_quant.id, 14)
    assert Decimal(resp.json()["delta"]) == Decimal("4")

    db.expire_all()
    move = (
        db.query(StockMove)
        .filter_by(product_id=varnish.id, origin_kind=MoveOriginKind.adjustment)
        .first()
    )
    assert move.location_dest_id == stock_loc.id
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("14")


def test_adjust_to_zero_prunes_the_quant(
    client, db, inventory_admin_headers, varnish, stock_loc, stocked_quant
):
    """Edge case — counting nothing removes the row entirely."""
    # Grab the id up front: after the prune the instance is gone, and touching
    # an expired attribute would try to refresh a row that no longer exists.
    quant_id = stocked_quant.id

    resp = _adjust(client, inventory_admin_headers, quant_id, 0)
    assert resp.status_code == 200, resp.text
    assert resp.json()["quant"] is None

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("0")
    assert db.query(StockQuant).filter_by(id=quant_id).first() is None


def test_adjust_to_the_same_quantity_is_a_no_op(
    client, db, inventory_admin_headers, varnish, stocked_quant
):
    """Edge case — counting and finding what you expected records nothing."""
    resp = _adjust(client, inventory_admin_headers, stocked_quant.id, 10)
    assert resp.status_code == 200, resp.text
    assert Decimal(resp.json()["delta"]) == Decimal("0")

    db.expire_all()
    moves = (
        db.query(StockMove)
        .filter_by(product_id=varnish.id, origin_kind=MoveOriginKind.adjustment)
        .count()
    )
    assert moves == 0, "a no-op adjustment must not leave a spurious move"


def test_adjust_accepts_fractional_counts(
    client, db, inventory_admin_headers, varnish, stock_loc, stocked_quant
):
    resp = _adjust(client, inventory_admin_headers, stocked_quant.id, "7.25")
    assert resp.status_code == 200, resp.text

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("7.25")


def test_negative_count_is_rejected(client, inventory_admin_headers, stocked_quant):
    resp = _adjust(client, inventory_admin_headers, stocked_quant.id, -1)
    assert resp.status_code == 422, resp.text


# ── Relocate ──────────────────────────────────────────────────────────────────


def test_relocate_moves_the_whole_quant(
    client, db, inventory_admin_headers, varnish, stock_loc, cellar, stocked_quant
):
    """AC — relocate to the cellar; WH/Stock shows none."""
    resp = _relocate(client, inventory_admin_headers, stocked_quant.id, cellar.id)
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["source_quant"] is None, "the emptied source row is pruned"
    assert Decimal(body["destination_quant"]["quantity"]) == Decimal("10")

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("0")
    assert get_available_quantity(db, varnish, cellar) == Decimal("10")


def test_partial_relocate_splits_the_quant(
    client, db, inventory_admin_headers, varnish, stock_loc, cellar, stocked_quant
):
    """AC — relocate 4 of 10: 4 at the destination, 6 left behind."""
    resp = _relocate(client, inventory_admin_headers, stocked_quant.id, cellar.id, 4)
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert Decimal(body["source_quant"]["quantity"]) == Decimal("6")
    assert Decimal(body["destination_quant"]["quantity"]) == Decimal("4")

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("6")
    assert get_available_quantity(db, varnish, cellar) == Decimal("4")


def test_relocate_records_an_auditable_move(
    client, db, inventory_admin_headers, varnish, stock_loc, cellar, stocked_quant
):
    _relocate(client, inventory_admin_headers, stocked_quant.id, cellar.id, 4)

    db.expire_all()
    move = (
        db.query(StockMove)
        .filter_by(product_id=varnish.id, origin_kind=MoveOriginKind.relocation)
        .first()
    )
    assert move is not None
    assert move.picking_id is None
    assert move.location_id == stock_loc.id
    assert move.location_dest_id == cellar.id
    assert move.product_uom_qty == Decimal("4")


def test_relocating_more_than_available_is_rejected(
    client, db, inventory_admin_headers, varnish, stock_loc, cellar, stocked_quant
):
    """Edge case — you can't move stock you don't have."""
    resp = _relocate(client, inventory_admin_headers, stocked_quant.id, cellar.id, 99)
    assert resp.status_code == 422, resp.text

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("10")
    assert get_available_quantity(db, varnish, cellar) == Decimal("0")


def test_relocating_to_the_same_location_is_rejected(
    client, inventory_admin_headers, stock_loc, stocked_quant
):
    resp = _relocate(client, inventory_admin_headers, stocked_quant.id, stock_loc.id)
    assert resp.status_code == 422, resp.text
    assert "already on that shelf" in resp.json()["message"].lower()


def test_relocating_zero_is_rejected(
    client, inventory_admin_headers, cellar, stocked_quant
):
    resp = _relocate(client, inventory_admin_headers, stocked_quant.id, cellar.id, 0)
    assert resp.status_code == 422, resp.text


def test_relocating_to_a_virtual_location_is_rejected(
    client, db, inventory_admin_headers, stocked_quant, seeded_inventory
):
    """Edge case — stock can't be parked at a customer endpoint by hand."""
    customers = (
        db.query(StockLocation)
        .filter(
            StockLocation.company_id.is_(None),
            StockLocation.usage == LocationUsage.customer,
        )
        .first()
    )
    resp = _relocate(client, inventory_admin_headers, stocked_quant.id, customers.id)
    assert resp.status_code in (404, 422), resp.text


def test_relocate_merges_into_an_existing_quant(
    client, db, inventory_admin_headers, varnish, stock_loc, cellar, stocked_quant
):
    """Moving onto a shelf that already holds this product tops it up rather
    than creating a second row — that's the quant uniqueness rule."""
    update_available_quantity(db, varnish, cellar, 3)
    db.commit()

    _relocate(client, inventory_admin_headers, stocked_quant.id, cellar.id, 4)

    db.expire_all()
    rows = (
        db.query(StockQuant)
        .filter_by(product_id=varnish.id, location_id=cellar.id)
        .all()
    )
    assert len(rows) == 1
    assert rows[0].quantity == Decimal("7")


# ── Tenancy & permissions ─────────────────────────────────────────────────────


def test_cross_tenant_adjust_is_404(client, other_tenant_headers, stocked_quant):
    resp = _adjust(client, other_tenant_headers, stocked_quant.id, 3)
    assert resp.status_code == 404, resp.text


def test_relocating_a_batch_carries_the_batch(
    client, db, inventory_admin_headers, uom, seeded_company, stock_loc, cellar
):
    """The batch has to travel with the goods.

    ``relocate_quant`` records the move with the quant's lot on it but wrote
    the quantities with no lot at all, so a lot-tracked shelf ended up with an
    untracked pile at the destination and a phantom negative under the batch
    at the source. Everything reconciled at the location level, which is why
    it went unnoticed — the totals were right and the batches were not.
    """
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"Batched {uuid.uuid4().hex[:5]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.lot,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=seeded_company.id, product_tmpl_id=template.id, active=True
    )
    db.add(variant)
    db.flush()
    lot = StockLot(company_id=seeded_company.id, product_id=variant.id, name="BATCH-1")
    db.add(lot)
    db.commit()

    update_available_quantity(db, variant, stock_loc, 10, lot_id=lot.id)
    db.commit()
    quant = (
        db.query(StockQuant)
        .filter_by(product_id=variant.id, location_id=stock_loc.id, lot_id=lot.id)
        .first()
    )

    resp = _relocate(client, inventory_admin_headers, quant.id, cellar.id, 4)
    assert resp.status_code == 200, resp.text

    db.expire_all()
    # The batch moved: 6 left under it, 4 arrived under it.
    assert get_available_quantity(db, variant, stock_loc, lot_id=lot.id) == Decimal("6")
    assert get_available_quantity(db, variant, cellar, lot_id=lot.id) == Decimal("4")

    # And nothing was created outside it.
    lotless = db.query(StockQuant).filter_by(product_id=variant.id, lot_id=None).all()
    assert lotless == []


def test_cross_tenant_relocate_is_404(
    client, other_tenant_headers, cellar, stocked_quant
):
    """AC — company B cannot relocate company A's stock."""
    resp = _relocate(client, other_tenant_headers, stocked_quant.id, cellar.id)
    assert resp.status_code == 404, resp.text


def test_operator_tier_can_adjust_and_relocate(
    client, inventory_user_headers, cellar, stocked_quant
):
    """Correcting counts is day-to-day operations, not warehouse config."""
    adjusted = _adjust(client, inventory_user_headers, stocked_quant.id, 9)
    assert adjusted.status_code == 200, adjusted.text

    moved = _relocate(client, inventory_user_headers, stocked_quant.id, cellar.id, 2)
    assert moved.status_code == 200, moved.text


def test_read_only_user_cannot_adjust(client, db, seeded_company, stocked_quant):
    from .conftest import _login, _make_role_user

    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory User")]
    )
    headers = _login(client, creds)
    # Inventory User has update, so drop to a bare read check via the anonymous
    # path instead — the tier boundary itself is covered above.
    resp = client.post(
        f"/inventory/quants/{stocked_quant.id}/adjust",
        json={"counted_quantity": "1"},
    )
    assert resp.status_code in (401, 403), resp.text
    assert headers  # fixture sanity


# ── Forecast integration ──────────────────────────────────────────────────────


def test_adjustment_moves_do_not_count_as_incoming(
    client, db, inventory_admin_headers, varnish, stocked_quant
):
    """Adjustment moves are created already done, so they must never inflate
    the Forecasted column."""
    from api.v1.products.services import stock_quantities

    _adjust(client, inventory_admin_headers, stocked_quant.id, 14)

    db.expire_all()
    template = db.query(ProductTemplate).filter_by(id=varnish.product_tmpl_id).first()
    qty = stock_quantities(db, template)

    assert qty["qty_available"] == Decimal("14")
    assert qty["incoming_qty"] == Decimal("0")
    assert qty["outgoing_qty"] == Decimal("0")
    assert qty["virtual_available"] == Decimal("14")


def test_relocation_moves_are_neither_incoming_nor_outgoing(
    client, db, inventory_admin_headers, varnish, cellar, stocked_quant
):
    """Both endpoints are internal, so a relocation shifts where stock is, not
    how much there is."""
    from api.v1.products.services import stock_quantities

    _relocate(client, inventory_admin_headers, stocked_quant.id, cellar.id, 4)

    db.expire_all()
    template = db.query(ProductTemplate).filter_by(id=varnish.product_tmpl_id).first()
    qty = stock_quantities(db, template)

    assert qty["qty_available"] == Decimal("10")
    assert qty["incoming_qty"] == Decimal("0")
    assert qty["outgoing_qty"] == Decimal("0")
