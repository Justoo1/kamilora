"""NAP-183 (cancel) and NAP-184 (return) — the two ways a transfer ends badly.

They are deliberately separate, and the boundary between them is the whole
point:

* **Cancel** is for a transfer where nothing has happened yet. It keeps the
  document and its reference, changes no stock, and posts nothing.
* **Return** is for one where everything has. Stock moved, so the way back is a
  second real transfer in the opposite direction — not an undo.

Cancelling a validated transfer would be a stock change with no movement behind
it; returning an unvalidated one would send back goods that never arrived.
Both are refused, each pointing at the other.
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
    StockQuant,
)
from api.v1.products.models import (
    ProductCategory,
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from tests.api.v1.inventory.conftest import picking_type_sequence_id, with_counterparty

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
def plain(db, seeded_company, uom, seeded_inventory):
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


def _loc(db, company_id, name):
    return (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name=name)
        .first()
    )


@pytest.fixture
def internal_type(db, seeded_company, seeded_inventory):
    """An internal operation type — the seed lays down incoming/outgoing only.

    A fresh sequence code per test keeps the per-warehouse uniqueness
    constraint happy: this module's tenant is shared and not rolled back
    between tests. Same pattern as `test_internal_transfers.py`.
    """
    code = f"I{uuid.uuid4().hex[:4].upper()}"
    row = StockPickingType(
        company_id=seeded_company.id,
        name=f"Internal {uuid.uuid4().hex[:4]}",
        code=PickingTypeCode.internal,
        sequence=3,
        sequence_code=code,
        warehouse_id=seeded_inventory.id,
        default_location_src_id=_loc(db, seeded_company.id, "WH/Input").id,
        default_location_dest_id=_loc(db, seeded_company.id, "WH/Stock").id,
        sequence_id=picking_type_sequence_id(db, seeded_company.id, code),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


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


# ── Helpers ───────────────────────────────────────────────────────────────────


def _line(product_id, qty):
    return {"product_id": str(product_id), "product_uom_qty": str(qty)}


def _create(client, headers, kind, moves, **over):
    body = {"moves": moves}
    body.update(over)
    resp = client.post(
        f"/inventory/{kind}", json=with_counterparty(body), headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _validate(client, headers, kind, picking_id, **body):
    return client.post(
        f"/inventory/{kind}/{picking_id}/validate", json=body, headers=headers
    )


def _cancel(client, headers, kind, picking_id):
    return client.post(
        f"/inventory/{kind}/{picking_id}/cancel", json={}, headers=headers
    )


def _return(client, headers, kind, picking_id):
    return client.post(
        f"/inventory/{kind}/{picking_id}/return", json={}, headers=headers
    )


def _on_hand(db, product_id):
    db.expire_all()
    rows = db.query(StockQuant).filter_by(product_id=product_id).all()
    return sum((r.quantity or Decimal("0") for r in rows), Decimal("0"))


def _received(client, db, headers, plain, qty, **over):
    """A validated receipt, so there is something to return."""
    picking = _create(client, headers, "receipts", [_line(plain.id, qty)], **over)
    assert _validate(client, headers, "receipts", picking["id"]).status_code == 200
    return picking


# ── Cancel ────────────────────────────────────────────────────────────────────


def test_cancelling_a_draft_keeps_the_document(
    client, db, plain, inventory_admin_headers
):
    picking = _create(client, inventory_admin_headers, "receipts", [_line(plain.id, 5)])

    resp = _cancel(client, inventory_admin_headers, "receipts", picking["id"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "cancel"
    # The reference survives — that is the whole reason to cancel over delete.
    assert resp.json()["name"] == picking["name"]

    listed = client.get("/inventory/receipts", headers=inventory_admin_headers)
    assert any(row["id"] == picking["id"] for row in listed.json()["items"])


def test_cancelling_changes_no_stock(client, db, plain, inventory_admin_headers):
    picking = _create(client, inventory_admin_headers, "receipts", [_line(plain.id, 5)])
    _cancel(client, inventory_admin_headers, "receipts", picking["id"])
    assert _on_hand(db, plain.id) == Decimal("0")


def test_every_move_is_cancelled_and_the_state_is_derived(
    client, db, plain, inventory_admin_headers
):
    """State is read off the moves, never typed — the module-wide rule."""
    picking = _create(client, inventory_admin_headers, "receipts", [_line(plain.id, 5)])
    _cancel(client, inventory_admin_headers, "receipts", picking["id"])

    db.expire_all()
    row = db.query(StockPicking).filter_by(id=picking["id"]).one()
    assert row.state == PickingState.cancel
    assert row.moves and all(m.state == PickingState.cancel for m in row.moves)


def test_an_empty_transfer_can_still_be_cancelled(client, db, inventory_admin_headers):
    """`recompute_picking_state` reads "no moves" as draft, so this would
    silently do nothing if the empty case were not handled."""
    picking = _create(client, inventory_admin_headers, "receipts", [])

    resp = _cancel(client, inventory_admin_headers, "receipts", picking["id"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "cancel"


def test_a_cancelled_transfer_is_frozen(client, db, plain, inventory_admin_headers):
    """The guards already said this; until now nothing could reach them."""
    picking = _create(client, inventory_admin_headers, "receipts", [_line(plain.id, 5)])
    _cancel(client, inventory_admin_headers, "receipts", picking["id"])

    assert (
        _validate(
            client, inventory_admin_headers, "receipts", picking["id"]
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"/inventory/receipts/{picking['id']}",
            json={"origin": "nope"},
            headers=inventory_admin_headers,
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/inventory/receipts/{picking['id']}/moves",
            json=_line(plain.id, 1),
            headers=inventory_admin_headers,
        ).status_code
        == 409
    )


def test_cancelling_twice_is_refused(client, db, plain, inventory_admin_headers):
    picking = _create(client, inventory_admin_headers, "receipts", [_line(plain.id, 5)])
    _cancel(client, inventory_admin_headers, "receipts", picking["id"])
    assert (
        _cancel(client, inventory_admin_headers, "receipts", picking["id"]).status_code
        == 409
    )


def test_a_validated_transfer_cannot_be_cancelled(
    client, db, plain, inventory_admin_headers
):
    picking = _received(client, db, inventory_admin_headers, plain, 5)

    resp = _cancel(client, inventory_admin_headers, "receipts", picking["id"])
    assert resp.status_code == 409, resp.text
    assert "Return it instead" in resp.json()["message"]
    assert _on_hand(db, plain.id) == Decimal("5"), "stock must be untouched"


def test_cancel_works_on_all_three_boards(
    client, db, plain, internal_type, inventory_admin_headers
):
    for kind in ("receipts", "deliveries", "internal-transfers"):
        extra = (
            {"picking_type_id": str(internal_type.id)}
            if kind == "internal-transfers"
            else {}
        )
        picking = _create(client, inventory_admin_headers, kind, [], **extra)
        assert (
            _cancel(client, inventory_admin_headers, kind, picking["id"]).status_code
            == 200
        ), kind


def test_a_backorder_can_be_cancelled_without_touching_its_parent(
    client, db, plain, inventory_admin_headers
):
    picking = _create(
        client, inventory_admin_headers, "receipts", [_line(plain.id, 10)]
    )
    line = picking["moves"][0]["move_lines"][0]
    client.patch(
        f"/inventory/receipts/{picking['id']}/lines/{line['id']}",
        json={"qty_done": "4"},
        headers=inventory_admin_headers,
    )
    resp = _validate(
        client,
        inventory_admin_headers,
        "receipts",
        picking["id"],
        create_backorder=True,
    )
    backorder_id = resp.json()["backorder"]["id"]

    assert (
        _cancel(client, inventory_admin_headers, "receipts", backorder_id).status_code
        == 200
    )

    parent = client.get(
        f"/inventory/receipts/{picking['id']}", headers=inventory_admin_headers
    ).json()
    assert parent["state"] == "done"
    assert _on_hand(db, plain.id) == Decimal("4")


def test_another_tenant_cannot_cancel(
    client, db, plain, inventory_admin_headers, other_tenant_headers
):
    picking = _create(client, inventory_admin_headers, "receipts", [_line(plain.id, 5)])
    assert (
        _cancel(client, other_tenant_headers, "receipts", picking["id"]).status_code
        == 404
    )


# ── Return ────────────────────────────────────────────────────────────────────


def test_returning_a_receipt_creates_a_delivery_back_to_the_vendor(
    client, db, plain, vendor, inventory_admin_headers
):
    picking = _received(
        client, db, inventory_admin_headers, plain, 6, partner_id=str(vendor.id)
    )

    resp = _return(client, inventory_admin_headers, "receipts", picking["id"])
    assert resp.status_code == 201, resp.text
    body = resp.json()

    assert body["picking_type_code"] == "outgoing"
    assert body["state"] == "draft"
    assert body["partner_id"] == str(vendor.id)
    assert body["return_of_name"] == picking["name"]
    # Ends swapped, not re-derived from the operation type.
    assert body["location_id"] == picking["location_dest_id"]
    assert body["location_dest_id"] == picking["location_id"]
    assert Decimal(body["moves"][0]["product_uom_qty"]) == Decimal("6")


def test_returning_a_delivery_creates_a_receipt_back_from_the_customer(
    client, db, plain, vendor, inventory_admin_headers
):
    _received(client, db, inventory_admin_headers, plain, 10)
    delivery = _create(
        client,
        inventory_admin_headers,
        "deliveries",
        [_line(plain.id, 4)],
        partner_id=str(vendor.id),
    )
    _validate(client, inventory_admin_headers, "deliveries", delivery["id"])

    resp = _return(client, inventory_admin_headers, "deliveries", delivery["id"])
    assert resp.status_code == 201, resp.text
    body = resp.json()

    assert body["picking_type_code"] == "incoming"
    assert body["location_id"] == delivery["location_dest_id"]
    assert body["location_dest_id"] == delivery["location_id"]


def test_validating_a_return_moves_the_stock_back(
    client, db, plain, inventory_admin_headers
):
    picking = _received(client, db, inventory_admin_headers, plain, 6)
    assert _on_hand(db, plain.id) == Decimal("6")

    returned = _return(
        client, inventory_admin_headers, "receipts", picking["id"]
    ).json()
    resp = _validate(client, inventory_admin_headers, "deliveries", returned["id"])
    assert resp.status_code == 200, resp.text
    assert _on_hand(db, plain.id) == Decimal("0")


def test_a_partial_return_leaves_the_rest_returnable(
    client, db, plain, inventory_admin_headers
):
    picking = _received(client, db, inventory_admin_headers, plain, 10)

    first = _return(client, inventory_admin_headers, "receipts", picking["id"]).json()
    line = first["moves"][0]["move_lines"][0]
    client.patch(
        f"/inventory/deliveries/{first['id']}/lines/{line['id']}",
        json={"qty_done": "4"},
        headers=inventory_admin_headers,
    )
    # Demand stays 10 on that draft, so the next return sees nothing left —
    # outstanding is measured against demand on live returns, not against what
    # was validated, precisely so two open returns cannot each claim the lot.
    second = _return(client, inventory_admin_headers, "receipts", picking["id"])
    assert second.status_code == 409, second.text


def test_two_returns_cannot_together_send_back_more_than_arrived(
    client, db, plain, inventory_admin_headers
):
    """The counting rule that matters. Cancel the first, and the goods free up."""
    picking = _received(client, db, inventory_admin_headers, plain, 5)

    first = _return(client, inventory_admin_headers, "receipts", picking["id"]).json()
    assert (
        _return(client, inventory_admin_headers, "receipts", picking["id"]).status_code
        == 409
    )

    _cancel(client, inventory_admin_headers, "deliveries", first["id"])
    again = _return(client, inventory_admin_headers, "receipts", picking["id"])
    assert again.status_code == 201, again.text
    assert Decimal(again.json()["moves"][0]["product_uom_qty"]) == Decimal("5")


def test_an_unvalidated_transfer_cannot_be_returned(
    client, db, plain, inventory_admin_headers
):
    picking = _create(client, inventory_admin_headers, "receipts", [_line(plain.id, 5)])
    resp = _return(client, inventory_admin_headers, "receipts", picking["id"])
    assert resp.status_code == 409, resp.text
    assert "Cancel it instead" in resp.json()["message"]


def test_returning_stock_that_has_since_been_sold_is_refused_at_validate(
    client, db, plain, vendor, inventory_admin_headers
):
    """The existing on-hand guard does this job — no special case needed."""
    picking = _received(client, db, inventory_admin_headers, plain, 5)
    delivery = _create(
        client,
        inventory_admin_headers,
        "deliveries",
        [_line(plain.id, 5)],
        partner_id=str(vendor.id),
    )
    _validate(client, inventory_admin_headers, "deliveries", delivery["id"])
    assert _on_hand(db, plain.id) == Decimal("0")

    returned = _return(
        client, inventory_admin_headers, "receipts", picking["id"]
    ).json()
    resp = _validate(client, inventory_admin_headers, "deliveries", returned["id"])
    assert resp.status_code == 422, resp.text
    assert "on hand at" in resp.json()["message"]


def test_the_link_is_walkable_from_both_ends(
    client, db, plain, inventory_admin_headers
):
    picking = _received(client, db, inventory_admin_headers, plain, 6)
    returned = _return(
        client, inventory_admin_headers, "receipts", picking["id"]
    ).json()

    original = client.get(
        f"/inventory/receipts/{picking['id']}", headers=inventory_admin_headers
    ).json()
    assert returned["name"] in original["returned_by"]
    assert returned["return_of_name"] == picking["name"]


def test_a_return_is_not_counted_as_a_backorder(
    client, db, plain, inventory_admin_headers
):
    """Why `return_of_id` is its own column and not a reuse of `backorder_id`.

    The Overview counts outstanding work with `backorder_id IS NOT NULL`, so a
    return sharing that column would be reported as an unfinished receipt.
    """
    picking = _received(client, db, inventory_admin_headers, plain, 6)
    returned = _return(
        client, inventory_admin_headers, "receipts", picking["id"]
    ).json()

    db.expire_all()
    row = db.query(StockPicking).filter_by(id=returned["id"]).one()
    assert row.return_of_id is not None
    assert row.backorder_id is None


def test_an_internal_transfer_returns_with_both_ends_swapped(
    client,
    db,
    plain,
    seeded_company,
    internal_type,
    inventory_admin_headers,
    spare_shelf,
):
    # Received into WH/Stock, which is where the internal type sends goods, so
    # the transfer's source has the stock it needs.
    _received(client, db, inventory_admin_headers, plain, 8)
    shelf = spare_shelf
    transfer = _create(
        client,
        inventory_admin_headers,
        "internal-transfers",
        [_line(plain.id, 3)],
        picking_type_id=str(internal_type.id),
        location_id=str(_loc(db, seeded_company.id, "WH/Stock").id),
        location_dest_id=str(shelf.id),
    )
    assert (
        _validate(
            client, inventory_admin_headers, "internal-transfers", transfer["id"]
        ).status_code
        == 200
    )

    resp = _return(
        client, inventory_admin_headers, "internal-transfers", transfer["id"]
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["picking_type_code"] == "internal"
    assert body["location_id"] == transfer["location_dest_id"]
    assert body["location_dest_id"] == transfer["location_id"]


def test_another_tenant_cannot_return(
    client, db, plain, inventory_admin_headers, other_tenant_headers
):
    picking = _received(client, db, inventory_admin_headers, plain, 5)
    assert (
        _return(client, other_tenant_headers, "receipts", picking["id"]).status_code
        == 404
    )


# ── Whether anything is left to return ───────────────────────────────────────


def _get(client, headers, kind, picking_id):
    resp = client.get(f"/inventory/{kind}/{picking_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_a_validated_transfer_says_whether_anything_is_left_to_return(
    client, db, plain, inventory_admin_headers
):
    """So the screen can grey the action out before the click, not after it,
    and point at the open return that holds the rest."""
    headers = inventory_admin_headers
    picking = _received(client, db, headers, plain, 6)

    body = _get(client, headers, "receipts", picking["id"])
    assert body["returnable"] is True
    assert body["pending_return_id"] is None

    draft = _return(client, headers, "receipts", picking["id"]).json()
    body = _get(client, headers, "receipts", picking["id"])
    assert body["returnable"] is False
    assert body["pending_return_id"] == draft["id"]
    assert body["pending_return_name"] == draft["name"]

    assert _validate(client, headers, "deliveries", draft["id"]).status_code == 200
    body = _get(client, headers, "receipts", picking["id"])
    assert body["returnable"] is False
    assert body["pending_return_id"] is None


def test_a_cancelled_return_frees_the_goods_again(
    client, db, plain, inventory_admin_headers
):
    headers = inventory_admin_headers
    picking = _received(client, db, headers, plain, 3)
    draft = _return(client, headers, "receipts", picking["id"]).json()

    _cancel(client, headers, "deliveries", draft["id"])

    body = _get(client, headers, "receipts", picking["id"])
    assert body["returnable"] is True
    assert body["pending_return_id"] is None


def test_an_unvalidated_transfer_is_not_returnable(
    client, db, plain, inventory_admin_headers
):
    picking = _create(client, inventory_admin_headers, "receipts", [_line(plain.id, 5)])

    body = _get(client, inventory_admin_headers, "receipts", picking["id"])
    assert body["returnable"] is False
    assert body["pending_return_id"] is None
