"""Receipts — incoming pickings, moves and Validate (NAP-133 / S4).

Follows the walkthrough: a receipt arrives, the operator confirms what turned
up and where it goes, hits Validate, and on-hand changes to match. When less
arrived than was ordered they're asked about a backorder.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import (
    PickingState,
    StockLocation,
    StockPicking,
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


@pytest.fixture
def varnish(db, seeded_company, uom, seeded_inventory):
    return _variant(db, seeded_company.id, uom, name=f"Varnish {uuid.uuid4().hex[:4]}")


@pytest.fixture
def screws(db, seeded_company, uom, seeded_inventory):
    return _variant(
        db,
        seeded_company.id,
        uom,
        name=f"Screws {uuid.uuid4().hex[:4]}",
        is_storable=False,
    )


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
def shelf3(spare_shelf):
    """A shelf to redirect a receipt line onto. Made rather than looked up: the
    seed made one demo shelf (it now makes none), so "WH/Stock/Shelf 3" resolved to None."""
    return spare_shelf


def _create_receipt(client, headers, product_id, qty, **extra):
    payload = {
        "origin": "PO-TEST",
        "moves": [{"product_id": str(product_id), "product_uom_qty": str(qty)}],
        **extra,
    }
    resp = client.post(
        "/inventory/receipts", json=with_counterparty(payload), headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _validate(client, headers, picking_id, **body):
    return client.post(
        f"/inventory/receipts/{picking_id}/validate", json=body, headers=headers
    )


def _set_line(client, headers, picking, line_index=0, **changes):
    line = picking["moves"][0]["move_lines"][line_index]
    resp = client.patch(
        f"/inventory/receipts/{picking['id']}/lines/{line['id']}",
        json=changes,
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


# ── Creating ──────────────────────────────────────────────────────────────────


def test_receipt_gets_a_sequenced_reference(client, inventory_admin_headers, varnish):
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    assert receipt["name"].startswith("WH/IN/")
    assert receipt["state"] == "draft"
    assert receipt["picking_type_code"] == "incoming"


def test_references_increment(client, inventory_admin_headers, varnish):
    first = _create_receipt(client, inventory_admin_headers, varnish.id, 1)
    second = _create_receipt(client, inventory_admin_headers, varnish.id, 1)
    assert first["name"] != second["name"]


def test_receipt_defaults_source_to_vendors_and_dest_to_stock(
    client, inventory_admin_headers, varnish, stock_loc
):
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    assert receipt["location_name"] == "Vendors"
    assert receipt["location_dest_id"] == str(stock_loc.id)


def test_move_line_is_prefilled_with_the_demand(
    client, inventory_admin_headers, varnish
):
    """The common case is "everything arrived", so the operator only edits the
    line when reality disagrees."""
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    move = receipt["moves"][0]
    assert Decimal(move["product_uom_qty"]) == Decimal("5")
    assert Decimal(move["quantity_done"]) == Decimal("5")
    assert len(move["move_lines"]) == 1


def test_origin_is_free_text(client, inventory_admin_headers, varnish):
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    assert receipt["origin"] == "PO-TEST"


def test_scheduled_date_accepts_a_plain_date(client, inventory_admin_headers, varnish):
    """The form's date input sends "YYYY-MM-DD"; it lands as midnight that day."""
    receipt = _create_receipt(
        client, inventory_admin_headers, varnish.id, 5, scheduled_date="2026-08-20"
    )
    assert receipt["scheduled_date"].startswith("2026-08-20T00:00:00")


# ── Validate: the happy path ──────────────────────────────────────────────────


def test_validate_stocks_the_goods(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    """AC — 5 units to WH/Stock, validate, on-hand goes up by 5."""
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)

    resp = _validate(client, inventory_admin_headers, receipt["id"])
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["status"] == "done"
    assert body["picking"]["state"] == "done"
    assert body["picking"]["date_done"] is not None

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("5")


def test_validate_respects_an_edited_destination(
    client, db, inventory_admin_headers, varnish, stock_loc, shelf3
):
    """AC — change the destination to another shelf and the quant lands there."""
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    _set_line(
        client,
        inventory_admin_headers,
        receipt,
        location_dest_id=str(shelf3.id),
    )

    resp = _validate(client, inventory_admin_headers, receipt["id"])
    assert resp.status_code == 200, resp.text

    db.expire_all()
    assert get_available_quantity(db, varnish, shelf3) == Decimal("5")
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("0")


def test_moves_go_done_and_state_is_derived(client, inventory_admin_headers, varnish):
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 3)
    body = _validate(client, inventory_admin_headers, receipt["id"]).json()

    assert body["picking"]["state"] == "done"
    assert all(m["state"] == "done" for m in body["picking"]["moves"])


def test_over_receipt_is_allowed(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    """Edge case — more arrived than was ordered; on-hand reflects reality."""
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    _set_line(client, inventory_admin_headers, receipt, qty_done="7")

    resp = _validate(client, inventory_admin_headers, receipt["id"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "done"

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("7")


def test_untracked_product_completes_without_a_quant(
    client, db, inventory_admin_headers, screws, stock_loc
):
    """AC — receiving screws completes the move but creates no quant."""
    receipt = _create_receipt(client, inventory_admin_headers, screws.id, 50)

    resp = _validate(client, inventory_admin_headers, receipt["id"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["picking"]["state"] == "done"

    db.expire_all()
    assert get_available_quantity(db, screws, stock_loc) == Decimal("0")


def _someone_else(db, not_this_id):
    """Another active user of this tenant — the two role fixtures each mint one,
    so requesting both gives us a second party to hand work to."""
    from api.v1.users.models import User

    return next(
        u
        for u in db.query(User).filter(User.email.like("inv_%")).all()
        if str(u.id) != str(not_this_id) and u.active
    )


# ── Validate: backorders ──────────────────────────────────────────────────────


def test_short_receipt_asks_before_doing_anything(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    """Nothing is committed until the caller answers the backorder question."""
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    _set_line(client, inventory_admin_headers, receipt, qty_done="4")

    resp = _validate(client, inventory_admin_headers, receipt["id"])
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["status"] == "backorder_required"
    assert Decimal(body["shortfall"][0]["missing"]) == Decimal("1")

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("0")
    picking = db.query(StockPicking).filter_by(id=receipt["id"]).first()
    assert picking.state == PickingState.draft


def test_create_backorder_opens_a_draft_for_the_shortfall(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    """AC — 5 ordered, 4 received, Create Backorder → new draft for 1."""
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    _set_line(client, inventory_admin_headers, receipt, qty_done="4")

    body = _validate(
        client, inventory_admin_headers, receipt["id"], create_backorder=True
    ).json()

    assert body["status"] == "done"
    assert body["backorder"] is not None
    assert body["backorder"]["state"] == "draft"
    assert body["backorder"]["backorder_id"] == receipt["id"]

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("4")

    backorder = db.query(StockPicking).filter_by(id=body["backorder"]["id"]).first()
    assert len(backorder.moves) == 1
    assert backorder.moves[0].product_uom_qty == Decimal("1")


def test_a_backorder_inherits_the_responsible_party(
    client, db, inventory_admin_headers, inventory_user_headers, varnish
):
    """Whoever is answerable for the receipt is answerable for what didn't come.

    Regression: the backorder copied origin, partner, locations and the
    scheduled date but not ``user_id``, so every backorder opened with no
    Responsible at all — the one header field the create form goes out of its way
    to default. That left the picker showing "Nobody" beside a list of unrelated
    accounts, on the one transfer a walkthrough leaves open.
    """
    # Whoever the caller is, hand the receipt to somebody else — so inheriting
    # cannot be confused with defaulting to the validating user.
    caller = _create_receipt(client, inventory_admin_headers, varnish.id, 1)
    other = _someone_else(db, caller["user_id"])
    receipt = _create_receipt(
        client, inventory_admin_headers, varnish.id, 5, user_id=str(other.id)
    )
    assert receipt["user_id"] == str(other.id) != caller["user_id"]

    _set_line(client, inventory_admin_headers, receipt, qty_done="4")
    body = _validate(
        client, inventory_admin_headers, receipt["id"], create_backorder=True
    ).json()

    # Named explicitly rather than defaulted, so this cannot pass by accident:
    # the validating caller is a different user from the responsible one.
    assert body["backorder"]["user_id"] == str(other.id)
    assert body["backorder"]["user_name"] == other.email


def test_no_backorder_completes_with_what_arrived(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    """AC — same short receipt, No Backorder → done with 4, nothing created."""
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    _set_line(client, inventory_admin_headers, receipt, qty_done="4")

    body = _validate(
        client, inventory_admin_headers, receipt["id"], create_backorder=False
    ).json()

    assert body["status"] == "done"
    assert body["backorder"] is None

    db.expire_all()
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("4")
    assert db.query(StockPicking).filter_by(backorder_id=receipt["id"]).first() is None


def test_backorder_of_a_backorder_chains(
    client, db, inventory_admin_headers, varnish, stock_loc
):
    """Edge case — still short on the second go; the chain walks back."""
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 10)
    _set_line(client, inventory_admin_headers, receipt, qty_done="6")
    first = _validate(
        client, inventory_admin_headers, receipt["id"], create_backorder=True
    ).json()

    backorder_id = first["backorder"]["id"]
    backorder = client.get(
        f"/inventory/receipts/{backorder_id}", headers=inventory_admin_headers
    ).json()
    _set_line(client, inventory_admin_headers, backorder, qty_done="3")

    second = _validate(
        client, inventory_admin_headers, backorder_id, create_backorder=True
    ).json()

    assert second["backorder"]["backorder_id"] == backorder_id
    db.expire_all()
    # 6 + 3 received; 1 still outstanding on the second backorder.
    assert get_available_quantity(db, varnish, stock_loc) == Decimal("9")


# ── Validate: guards ──────────────────────────────────────────────────────────


def test_validating_twice_is_rejected(client, inventory_admin_headers, varnish):
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    _validate(client, inventory_admin_headers, receipt["id"])

    again = _validate(client, inventory_admin_headers, receipt["id"])
    assert again.status_code == 409, again.text


def test_validating_with_nothing_received_is_blocked(
    client, inventory_admin_headers, varnish
):
    """Edge case — qty_done zeroed everywhere means nothing actually arrived."""
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    _set_line(client, inventory_admin_headers, receipt, qty_done="0")

    resp = _validate(client, inventory_admin_headers, receipt["id"])
    assert resp.status_code == 422, resp.text


def test_validating_an_empty_receipt_is_blocked(
    client, inventory_admin_headers, varnish
):
    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty({"moves": []}),
        headers=inventory_admin_headers,
    )
    receipt = resp.json()

    validated = _validate(client, inventory_admin_headers, receipt["id"])
    assert validated.status_code == 422, validated.text


def test_non_internal_destination_is_rejected(
    client, db, inventory_admin_headers, varnish, seeded_inventory
):
    """Edge case — stock can't be stored at a virtual endpoint."""
    from api.v1.inventory.models import LocationUsage

    customers = (
        db.query(StockLocation)
        .filter(
            StockLocation.company_id.is_(None),
            StockLocation.usage == LocationUsage.customer,
        )
        .first()
    )
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    line = receipt["moves"][0]["move_lines"][0]

    resp = client.patch(
        f"/inventory/receipts/{receipt['id']}/lines/{line['id']}",
        json={"location_dest_id": str(customers.id)},
        headers=inventory_admin_headers,
    )
    assert resp.status_code in (404, 422), resp.text


def test_a_validated_receipt_cannot_be_edited(client, inventory_admin_headers, varnish):
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    _validate(client, inventory_admin_headers, receipt["id"])

    resp = client.patch(
        f"/inventory/receipts/{receipt['id']}",
        json={"origin": "changed"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 409, resp.text


def test_negative_demand_is_rejected(client, inventory_admin_headers, varnish):
    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {"moves": [{"product_id": str(varnish.id), "product_uom_qty": "-3"}]}
        ),
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text


def test_negative_unit_cost_is_rejected(client, inventory_admin_headers, varnish):
    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(varnish.id),
                        "product_uom_qty": "3",
                        "unit_cost": "-1",
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "Unit cost cannot be negative." in resp.text

    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    line = receipt["moves"][0]["move_lines"][0]
    resp = client.patch(
        f"/inventory/receipts/{receipt['id']}/lines/{line['id']}",
        json={"unit_cost": "-1"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text


# ── Listing & tenancy ─────────────────────────────────────────────────────────


def test_receipts_board_lists_drafts(client, inventory_admin_headers, varnish):
    _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    resp = client.get(
        "/inventory/receipts?size=100&state=draft", headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"]
    assert all(r["state"] == "draft" for r in resp.json()["items"])


def test_cross_tenant_receipt_is_404(
    client, inventory_admin_headers, other_tenant_headers, varnish
):
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    resp = client.get(
        f"/inventory/receipts/{receipt['id']}", headers=other_tenant_headers
    )
    assert resp.status_code == 404, resp.text


def test_cross_tenant_validate_is_404(
    client, inventory_admin_headers, other_tenant_headers, varnish
):
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    resp = _validate(client, other_tenant_headers, receipt["id"])
    assert resp.status_code == 404, resp.text


def test_operator_tier_can_receive_but_not_delete(
    client, inventory_user_headers, varnish
):
    """An Inventory User runs the warehouse day to day without reshaping it."""
    receipt = _create_receipt(client, inventory_user_headers, varnish.id, 5)
    validated = _validate(client, inventory_user_headers, receipt["id"])
    assert validated.status_code == 200, validated.text

    deleted = client.delete(
        f"/inventory/receipts/{receipt['id']}", headers=inventory_user_headers
    )
    assert deleted.status_code == 403, deleted.text


# ── Forecast integration ──────────────────────────────────────────────────────


def test_open_receipt_shows_as_incoming_on_the_product(
    client, db, inventory_admin_headers, varnish
):
    """A draft receipt is stock promised but not landed: forecast rises, on-hand
    doesn't."""
    from api.v1.products.services import stock_quantities

    _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    db.expire_all()
    template = db.query(ProductTemplate).filter_by(id=varnish.product_tmpl_id).first()

    qty = stock_quantities(db, template)
    assert qty["qty_available"] == Decimal("0")
    assert qty["incoming_qty"] == Decimal("5")
    assert qty["virtual_available"] == Decimal("5")


def test_incoming_clears_once_the_receipt_is_validated(
    client, db, inventory_admin_headers, varnish
):
    from api.v1.products.services import stock_quantities

    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 5)
    _validate(client, inventory_admin_headers, receipt["id"])

    db.expire_all()
    template = db.query(ProductTemplate).filter_by(id=varnish.product_tmpl_id).first()
    qty = stock_quantities(db, template)

    assert qty["qty_available"] == Decimal("5")
    assert qty["incoming_qty"] == Decimal("0")
    assert qty["virtual_available"] == Decimal("5")


# ── Responsible (Odoo's user_id) ──────────────────────────────────────────────


def test_responsible_defaults_to_whoever_created_it(
    client, db, inventory_admin_headers, varnish
):
    """Odoo's `user_id … default=lambda self: self.env.user`. The everyday case
    is that the person entering the receipt is the person answerable for it, so
    that is the answer the form opens on rather than an empty field."""
    from api.v1.users.models import User

    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 3)

    assert receipt["user_id"] is not None
    creator = db.query(User).filter_by(id=receipt["user_id"]).one()
    # The fixture logs in as the user it just made, so the responsible party is
    # that account — matched on email rather than id to say why it is right.
    assert creator.email.startswith("inv_")
    assert receipt["user_name"] == creator.email


def test_responsible_can_be_named_explicitly(
    client, db, inventory_admin_headers, inventory_user_headers, varnish
):
    """A supervisor opening a document on an operator's behalf."""
    caller = _create_receipt(client, inventory_admin_headers, varnish.id, 1)
    other = _someone_else(db, caller["user_id"])

    receipt = _create_receipt(
        client, inventory_admin_headers, varnish.id, 1, user_id=str(other.id)
    )
    assert receipt["user_id"] == str(other.id)


def test_responsible_can_be_reassigned(
    client, db, inventory_admin_headers, inventory_user_headers, varnish
):
    receipt = _create_receipt(client, inventory_admin_headers, varnish.id, 1)
    other = _someone_else(db, receipt["user_id"])

    resp = client.patch(
        f"/inventory/receipts/{receipt['id']}",
        json={"user_id": str(other.id)},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["user_id"] == str(other.id)


def test_an_unknown_responsible_is_refused(client, inventory_admin_headers, varnish):
    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "user_id": str(uuid.uuid4()),
                "moves": [{"product_id": str(varnish.id), "product_uom_qty": "1"}],
            }
        ),
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 404, resp.text
