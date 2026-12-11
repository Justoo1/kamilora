"""NAP-180 — every stock movement records who caused it.

The engine already recorded *what* moved, *where* from and to, *when*, and
*why*. The one audit question it could not answer was *who*.

Two things this suite is really pinning, beyond "the column is populated":

* **The name lands at the moment stock moves, not when the document is typed.**
  A transfer drafted by one person and validated by another must name the
  second. A draft, a backorder that has not been validated yet, and a cancelled
  move must all name nobody, because none of them has changed any stock.
* **The name is written in the same breath as the state change.** If the two
  could land separately, a movement could exist with no author, which is the
  exact gap this story closes.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import (
    MoveOriginKind,
    PickingState,
    StockLocation,
    StockMove,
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
from api.v1.users.models import User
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
def plain(db, seeded_company, uom, seeded_inventory):
    """Tracked, unvalued — enough to move stock with no accounting in the way.

    Depends on `seeded_inventory` for the same reason the correctness suite's
    fixture does: without it there is no operation type and every transfer
    endpoint 422s before reaching what is under test.
    """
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
def stock_location(db, seeded_company, seeded_inventory):
    return (
        db.query(StockLocation)
        .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
        .first()
    )


@pytest.fixture
def shelf_two(spare_shelf):
    """Somewhere to relocate stock TO. Made rather than looked up: the seed
    made one demo shelf (it now makes none), so "WH/Stock/Shelf 2" resolved to None."""
    return spare_shelf


def _identified_admin(client, db, company):
    """An Inventory Admin whose `User` row we hold, so we can assert on the id.

    The shared `inventory_admin_headers` fixture hands back only headers, and
    this suite's whole point is *which* person is recorded.
    """
    from .conftest import _login, _make_role_user

    creds = _make_role_user(
        client, db, company, groups=[("inventory", "Inventory Admin")]
    )
    user = db.query(User).filter(User.email == creds["email"]).first()
    return _login(client, creds), user


@pytest.fixture
def alice(client, db, seeded_company):
    return _identified_admin(client, db, seeded_company)


@pytest.fixture
def bob(client, db, seeded_company):
    return _identified_admin(client, db, seeded_company)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _line(product_id, qty):
    return {"product_id": str(product_id), "product_uom_qty": str(qty)}


def _receipt(client, headers, moves):
    resp = client.post(
        "/inventory/receipts", json=with_counterparty({"moves": moves}), headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _validate(client, headers, kind, picking_id, **body):
    return client.post(
        f"/inventory/{kind}/{picking_id}/validate", json=body, headers=headers
    )


def _moves_of(db, picking_id):
    db.expire_all()
    return db.query(StockMove).filter_by(picking_id=picking_id).all()


def _quant_of(client, headers, product_id):
    resp = client.get(f"/inventory/quants?product_id={product_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert items, "expected the product to be on hand"
    return items[0]


# ── Transfers: the name lands at validate, not at draft ───────────────────────


def test_a_draft_move_names_nobody(client, db, plain, alice):
    """Nothing has moved yet, so a name here would claim something untrue."""
    headers, _ = alice
    picking = _receipt(client, headers, [_line(plain.id, 5)])

    moves = _moves_of(db, picking["id"])
    assert moves and all(m.state == PickingState.draft for m in moves)
    assert all(m.user_id is None for m in moves)


def test_validating_stamps_the_validating_user(client, db, plain, alice):
    headers, user = alice
    picking = _receipt(client, headers, [_line(plain.id, 5)])

    assert _validate(client, headers, "receipts", picking["id"]).status_code == 200

    moves = _moves_of(db, picking["id"])
    assert moves and all(m.state == PickingState.done for m in moves)
    assert all(m.user_id == user.id for m in moves)


def test_the_validator_is_recorded_not_the_author(client, db, plain, alice, bob):
    """The whole reason this is not just `StockPicking.user_id`.

    Alice raises the receipt, Bob validates it. Bob moved the stock, so Bob is
    the answer — while Responsible stays with Alice, which is a different
    question and deliberately a different field.
    """
    alice_headers, alice_user = alice
    bob_headers, bob_user = bob

    picking = _receipt(client, alice_headers, [_line(plain.id, 4)])
    assert picking["user_id"] == str(alice_user.id), "Responsible should be the author"

    assert _validate(client, bob_headers, "receipts", picking["id"]).status_code == 200

    moves = _moves_of(db, picking["id"])
    assert all(m.user_id == bob_user.id for m in moves)

    db.expire_all()
    from api.v1.inventory.models import StockPicking

    reloaded = db.query(StockPicking).filter_by(id=picking["id"]).one()
    assert reloaded.user_id == alice_user.id, "Responsible must not be overwritten"


def test_every_move_on_a_multi_line_transfer_is_stamped(
    client, db, plain, uom, seeded_company, alice
):
    headers, user = alice
    second = ProductVariant(
        company_id=seeded_company.id,
        product_tmpl_id=plain.product_tmpl_id,
        active=True,
        standard_price=Decimal("0"),
    )
    db.add(second)
    db.commit()

    picking = _receipt(client, headers, [_line(plain.id, 3), _line(second.id, 7)])
    assert _validate(client, headers, "receipts", picking["id"]).status_code == 200

    moves = _moves_of(db, picking["id"])
    assert len(moves) == 2
    assert all(m.user_id == user.id for m in moves)


# ── Backorders take their own name, later ─────────────────────────────────────


def test_a_backorder_names_nobody_until_it_is_itself_validated(
    client, db, plain, alice, bob
):
    """The backorder's goods have not arrived. Nobody has moved them yet.

    Copying the validating user onto the backorder would name someone for a
    movement that has not happened — and would be the wrong person once it
    does, since a backorder is routinely received by whoever is on shift then.
    """
    alice_headers, alice_user = alice
    bob_headers, bob_user = bob

    picking = _receipt(client, alice_headers, [_line(plain.id, 10)])
    line = picking["moves"][0]["move_lines"][0]
    client.patch(
        f"/inventory/receipts/{picking['id']}/lines/{line['id']}",
        json={"qty_done": "4"},
        headers=alice_headers,
    )

    resp = _validate(
        client, alice_headers, "receipts", picking["id"], create_backorder=True
    )
    assert resp.status_code == 200, resp.text
    backorder_id = resp.json()["backorder"]["id"]

    assert all(m.user_id == alice_user.id for m in _moves_of(db, picking["id"]))
    assert all(m.user_id is None for m in _moves_of(db, backorder_id))

    assert _validate(client, bob_headers, "receipts", backorder_id).status_code == 200
    assert all(m.user_id == bob_user.id for m in _moves_of(db, backorder_id))


# ── Corrections stamp on creation, because that is when they take effect ──────


def test_an_adjustment_records_who_counted(client, db, plain, alice, bob):
    alice_headers, _ = alice
    bob_headers, bob_user = bob

    picking = _receipt(client, alice_headers, [_line(plain.id, 10)])
    _validate(client, alice_headers, "receipts", picking["id"])
    quant = _quant_of(client, alice_headers, plain.id)

    resp = client.post(
        f"/inventory/quants/{quant['id']}/adjust",
        json={"counted_quantity": "7"},
        headers=bob_headers,
    )
    assert resp.status_code == 200, resp.text

    db.expire_all()
    move = (
        db.query(StockMove)
        .filter_by(origin_kind=MoveOriginKind.adjustment, product_id=plain.id)
        .one()
    )
    assert move.user_id == bob_user.id


def test_a_relocation_records_who_moved_it(client, db, plain, shelf_two, alice, bob):
    alice_headers, _ = alice
    bob_headers, bob_user = bob

    picking = _receipt(client, alice_headers, [_line(plain.id, 6)])
    _validate(client, alice_headers, "receipts", picking["id"])
    quant = _quant_of(client, alice_headers, plain.id)

    resp = client.post(
        f"/inventory/quants/{quant['id']}/relocate",
        json={"location_dest_id": str(shelf_two.id), "quantity": "2"},
        headers=bob_headers,
    )
    assert resp.status_code == 200, resp.text

    db.expire_all()
    move = (
        db.query(StockMove)
        .filter_by(origin_kind=MoveOriginKind.relocation, product_id=plain.id)
        .one()
    )
    assert move.user_id == bob_user.id


# ── The report ────────────────────────────────────────────────────────────────


def test_product_moves_shows_who_did_it(client, db, plain, alice):
    headers, user = alice
    picking = _receipt(client, headers, [_line(plain.id, 5)])
    _validate(client, headers, "receipts", picking["id"])

    resp = client.get(f"/inventory/moves?product_id={plain.id}", headers=headers)
    assert resp.status_code == 200, resp.text
    rows = resp.json()["items"]
    assert rows

    row = rows[0]
    assert row["user_id"] == str(user.id)
    # Falls back to the email when no profile name is set, the same rule the
    # transfer boards use for Responsible.
    assert row["user_name"] == user.email


def test_a_movement_with_no_recorded_user_reports_blank(client, db, plain, alice):
    """Every row written before this story has no author, and that is honest.

    The report must render them, not fail on them — dropping historical rows
    would break the one property Product Moves exists for: reconciling against
    the shelves.
    """
    headers, _ = alice
    picking = _receipt(client, headers, [_line(plain.id, 5)])
    _validate(client, headers, "receipts", picking["id"])

    db.expire_all()
    for move in _moves_of(db, picking["id"]):
        move.user_id = None
    db.commit()

    resp = client.get(f"/inventory/moves?product_id={plain.id}", headers=headers)
    assert resp.status_code == 200, resp.text
    row = resp.json()["items"][0]
    assert row["user_id"] is None
    assert row["user_name"] is None


# ── The transfer document reports it too, separately from Responsible ─────────


def test_the_transfer_reports_who_validated_it(client, plain, alice, bob):
    alice_headers, alice_user = alice
    bob_headers, bob_user = bob

    picking = _receipt(client, alice_headers, [_line(plain.id, 5)])
    resp = client.get(f"/inventory/receipts/{picking['id']}", headers=alice_headers)
    assert resp.json()["validated_by_id"] is None, "nothing validated yet"

    _validate(client, bob_headers, "receipts", picking["id"])

    body = client.get(
        f"/inventory/receipts/{picking['id']}", headers=alice_headers
    ).json()
    # Two different people, two different fields — this is the whole reason
    # Validated By is not just a relabelling of Responsible.
    assert body["validated_by_id"] == str(bob_user.id)
    assert body["validated_by_name"] == bob_user.email
    assert body["user_id"] == str(alice_user.id)


def test_an_unvalidated_transfer_names_nobody_as_validator(client, plain, alice):
    headers, _ = alice
    picking = _receipt(client, headers, [_line(plain.id, 5)])

    body = client.get(f"/inventory/receipts/{picking['id']}", headers=headers).json()
    assert body["validated_by_id"] is None
    assert body["validated_by_name"] is None


# ── The history outlives the person ───────────────────────────────────────────


def test_deleting_the_user_clears_the_name_and_keeps_the_movement(
    client, db, plain, alice, bob
):
    """`ondelete=SET NULL`, and the reason for it.

    RESTRICT would mean nobody who ever validated a transfer could be removed;
    CASCADE would delete the stock history along with them, which would leave
    on-hand unexplainable. Clearing the name is the only option that keeps the
    ledger intact.
    """
    alice_headers, _ = alice
    bob_headers, bob_user = bob

    picking = _receipt(client, alice_headers, [_line(plain.id, 5)])
    _validate(client, bob_headers, "receipts", picking["id"])

    move_ids = [m.id for m in _moves_of(db, picking["id"])]
    assert move_ids

    db.query(User).filter(User.id == bob_user.id).delete()
    db.commit()
    db.expire_all()

    surviving = db.query(StockMove).filter(StockMove.id.in_(move_ids)).all()
    assert len(surviving) == len(move_ids), "history must survive the person"
    assert all(m.user_id is None for m in surviving)
    assert all(m.state == PickingState.done for m in surviving)


# ── Tenancy ───────────────────────────────────────────────────────────────────


def test_another_tenant_cannot_see_the_movement(
    client, db, plain, alice, other_tenant_headers
):
    headers, _ = alice
    picking = _receipt(client, headers, [_line(plain.id, 5)])
    _validate(client, headers, "receipts", picking["id"])

    resp = client.get(
        f"/inventory/moves?product_id={plain.id}", headers=other_tenant_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []
