"""The four correctness fixes: NAP-176, NAP-177, NAP-178, NAP-179.

Three of the four were the same mistake — a read taken outside the lock that
protects the write it feeds. The fourth (NAP-176) was a per-move calculation
that had to be per-product. All four produced a wrong number *silently*, which
is why an 8,000-line suite never caught them.

**Why there are no threaded tests here.** A race test that spawns threads against
the suite's shared session is flaky in CI, and this repo already decided against
that — see the note at the top of `sop_tracker/test_documents_concurrent_create.py`.
So each fix is pinned two ways instead, both fully deterministic:

* the **invariant** — what a caller can and cannot make happen, through the API
  or the service;
* the **lock** — by capturing the SQL a request actually emitted and looking for
  `FOR UPDATE` on the row in question. That is the part which silently regresses
  if someone simplifies a query later, and it needs no timing at all.

Between them, removing any of the three locks fails a test even though no two
requests in this file ever overlap.
"""

import uuid
from contextlib import contextmanager
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError

from api.v1.accounting.models import Account
from api.v1.accounting.seed import seed_accounting_defaults
from api.v1.inventory.models import PickingState, StockLocation, StockQuant
from api.v1.inventory.services import update_available_quantity
from api.v1.products.models import (
    CostMethod,
    ProductCategory,
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from tests.api.v1.inventory.conftest import with_counterparty

VALUATION = "1210"
INPUT = "1220"
OUTPUT = "1230"
EXPENSE = "5000"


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


def _account(db, company_id, code):
    return db.query(Account).filter_by(company_id=company_id, code=code).first()


@pytest.fixture
def valued_category(db, seeded_company, seeded_inventory):
    """Valuation on, every account wired — required for any costing to run."""
    seed_accounting_defaults(db)
    row = ProductCategory(
        company_id=seeded_company.id,
        name=f"Valued {uuid.uuid4().hex[:6]}",
        stock_valuation=True,
        stock_valuation_account_id=_account(db, seeded_company.id, VALUATION).id,
        stock_input_account_id=_account(db, seeded_company.id, INPUT).id,
        stock_output_account_id=_account(db, seeded_company.id, OUTPUT).id,
        stock_expense_account_id=_account(db, seeded_company.id, EXPENSE).id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _make_variant(
    db,
    company_id,
    uom,
    *,
    category=None,
    cost="0",
    cost_method=CostMethod.standard,
    is_storable=True,
):
    template = ProductTemplate(
        company_id=company_id,
        name=f"P{uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=is_storable,
        tracking=ProductTracking.none,
        cost_method=cost_method,
        categ_id=category.id if category is not None else None,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=company_id,
        product_tmpl_id=template.id,
        active=True,
        standard_price=Decimal(cost),
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def averaged(db, seeded_company, uom, valued_category):
    """A valued product on moving-average cost, starting from nothing."""
    return _make_variant(
        db,
        seeded_company.id,
        uom,
        category=valued_category,
        cost="0",
        cost_method=CostMethod.average,
    )


@pytest.fixture
def plain(db, seeded_company, uom, seeded_inventory):
    """Tracked, unvalued — enough to move stock around.

    Depends on `seeded_inventory` even though it needs no warehouse itself:
    without it, a test that only asks for `plain` gets no operation type and the
    transfer endpoints 422 before they reach anything this file is testing.
    `seed_inventory_defaults` seeds every company, which also covers
    `seeded_company` resolving to a different tenant than a neighbouring test's.
    """
    return _make_variant(db, seeded_company.id, uom)


@pytest.fixture
def stock_location(db, seeded_company, seeded_inventory):
    return (
        db.query(StockLocation)
        .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
        .first()
    )


# ── Helpers ───────────────────────────────────────────────────────────────────


def _receipt(client, headers, moves):
    resp = client.post(
        "/inventory/receipts", json=with_counterparty({"moves": moves}), headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _delivery(client, headers, moves):
    resp = client.post(
        "/inventory/deliveries",
        json=with_counterparty({"moves": moves}),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _line(product_id, qty, unit_cost=None):
    move = {"product_id": str(product_id), "product_uom_qty": str(qty)}
    if unit_cost is not None:
        move["unit_cost"] = str(unit_cost)
    return move


def _validate(client, headers, kind, picking_id, **body):
    return client.post(
        f"/inventory/{kind}/{picking_id}/validate", json=body, headers=headers
    )


def _cost(db, variant):
    db.expire(variant)
    return Decimal(str(variant.standard_price))


def _on_hand(client, headers, product_id):
    resp = client.get(f"/inventory/quants?product_id={product_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    return sum(Decimal(row["quantity"]) for row in resp.json()["items"])


@contextmanager
def captured_sql():
    """Collect every statement the app's engine executes inside the block.

    The TestClient runs in-process against the same engine the session fixture
    uses, so a listener here sees the request's own SQL.
    """
    from core.db import engine

    statements: list[str] = []

    def listener(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", listener)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", listener)


def _normalised(statement):
    return " ".join(statement.split()).upper()


def _locked_reads(statements, table):
    """Statements that took a row lock on ``table``."""
    return [s for s in statements if table in s and "FOR UPDATE" in _normalised(s)]


def _first_select_is_locked(statements, table):
    """Was the FIRST read of ``table`` in this request a locking one?

    Asserting merely that *some* `FOR UPDATE` on the table appeared is useless
    here: `update_available_quantity` has always locked the quant before writing
    it, so that check passes whether or not the guard ahead of it locks. What
    distinguishes a fixed call path from a broken one is the ORDER — the read
    the decision is made from has to be the locked one, not a plain SELECT that
    a later locked write makes look safe.
    """
    reads = [
        s for s in statements if table in s and _normalised(s).startswith("SELECT")
    ]
    assert reads, f"expected at least one read of {table}"
    return "FOR UPDATE" in _normalised(reads[0])


# ══ NAP-176 — the average has to absorb a receipt as one batch ════════════════


def test_two_lines_of_one_product_produce_the_weighted_average(
    client, db, inventory_admin_headers, averaged
):
    """10 @ 5 and 10 @ 15 onto an empty shelf averages to 10, not 15.

    Two moves of one product is the ordinary way to split a receipt across two
    shelves, so this is not an exotic input. Re-averaging per move read the same
    pre-receipt position twice and let the second line overwrite the first.
    """
    receipt = _receipt(
        client,
        inventory_admin_headers,
        [_line(averaged.id, 10, "5"), _line(averaged.id, 10, "15")],
    )
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    assert resp.status_code == 200, resp.text

    assert _cost(db, averaged) == Decimal("10.000000")
    assert _on_hand(client, inventory_admin_headers, averaged.id) == Decimal("20")


def test_duplicate_lines_leave_the_valuation_report_reconciled(
    client, db, inventory_admin_headers, averaged
):
    """The gap this bug opened was unclearable — the quantity was always right.

    The entry posts each move's own cost (200), so a wrong average made on-hand
    value disagree with the Stock Valuation account and no stock count could
    ever close the difference.
    """
    receipt = _receipt(
        client,
        inventory_admin_headers,
        [_line(averaged.id, 10, "5"), _line(averaged.id, 10, "15")],
    )
    assert (
        _validate(
            client, inventory_admin_headers, "receipts", receipt["id"]
        ).status_code
        == 200
    )

    report = client.get("/inventory/valuation/report", headers=inventory_admin_headers)
    assert report.status_code == 200, report.text
    body = report.json()

    line = next(r for r in body["lines"] if r["product_id"] == str(averaged.id))
    assert Decimal(line["unit_cost"]) == Decimal("10.000000")
    assert Decimal(line["value"]) == Decimal("200.000000")
    assert Decimal(body["difference"]) == Decimal("0")


def test_the_batch_folds_into_an_existing_position(
    client, db, inventory_admin_headers, averaged
):
    """A second receipt averages its whole batch against what is already held.

    10 on hand at 10, then 10 @ 20 and 10 @ 30 in one receipt: the batch is 20
    units at 25, so the new average is (10x10 + 20x25) / 30 = 20.
    """
    first = _receipt(client, inventory_admin_headers, [_line(averaged.id, 10, "10")])
    assert (
        _validate(client, inventory_admin_headers, "receipts", first["id"]).status_code
        == 200
    )
    assert _cost(db, averaged) == Decimal("10.000000")

    second = _receipt(
        client,
        inventory_admin_headers,
        [_line(averaged.id, 10, "20"), _line(averaged.id, 10, "30")],
    )
    assert (
        _validate(client, inventory_admin_headers, "receipts", second["id"]).status_code
        == 200
    )

    assert _cost(db, averaged) == Decimal("20.000000")


def test_a_single_line_receipt_is_unchanged(
    client, db, inventory_admin_headers, averaged
):
    """The common case must behave exactly as it did — folding is a no-op on one."""
    receipt = _receipt(client, inventory_admin_headers, [_line(averaged.id, 4, "7")])
    assert (
        _validate(
            client, inventory_admin_headers, "receipts", receipt["id"]
        ).status_code
        == 200
    )
    assert _cost(db, averaged) == Decimal("7.000000")


# ══ NAP-177 — Validate holds the picking row ══════════════════════════════════


def test_validate_takes_the_picking_row_lock(client, inventory_admin_headers, plain):
    """The fix itself: the state is read under `FOR UPDATE`, not before it.

    Without the lock, two Validates both saw `draft` and both applied every
    quant change — doubling on-hand and posting the entry twice.
    """
    receipt = _receipt(client, inventory_admin_headers, [_line(plain.id, 3)])

    with captured_sql() as statements:
        resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    assert resp.status_code == 200, resp.text

    assert _locked_reads(statements, "stock_pickings"), (
        "validate must read the picking FOR UPDATE — without it two concurrent "
        "validates both see draft and both apply the stock change (NAP-177)"
    )


def test_validating_twice_moves_stock_once(client, inventory_admin_headers, plain):
    receipt = _receipt(client, inventory_admin_headers, [_line(plain.id, 3)])

    first = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    assert first.status_code == 200, first.text
    second = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    assert second.status_code == 409, second.text

    assert _on_hand(client, inventory_admin_headers, plain.id) == Decimal("3")


def test_the_backorder_prompt_still_commits_nothing(
    client, db, inventory_admin_headers, plain
):
    """Stopping to ask must not be broken by the lock, and must not keep it.

    The response is built before the row lock is released, so this also proves
    nothing touches the ORM after that rollback — a lazy load there would raise.
    """
    receipt = _receipt(client, inventory_admin_headers, [_line(plain.id, 10)])
    line_id = receipt["moves"][0]["move_lines"][0]["id"]
    patched = client.patch(
        f"/inventory/receipts/{receipt['id']}/lines/{line_id}",
        json={"qty_done": "4"},
        headers=inventory_admin_headers,
    )
    assert patched.status_code == 200, patched.text

    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "backorder_required"
    assert Decimal(body["shortfall"][0]["missing"]) == Decimal("6")

    # Nothing landed, and the transfer is still readable and editable.
    assert _on_hand(client, inventory_admin_headers, plain.id) == Decimal("0")
    again = client.get(
        f"/inventory/receipts/{receipt['id']}", headers=inventory_admin_headers
    )
    assert again.status_code == 200, again.text
    assert again.json()["state"] == PickingState.draft.value


# ══ NAP-178 — on-hand never goes negative ═════════════════════════════════════


def test_availability_check_takes_the_quant_row_lock(
    client, inventory_admin_headers, plain
):
    """The guard has to lock what it checks, or two deliveries both pass it."""
    stocked = _receipt(client, inventory_admin_headers, [_line(plain.id, 5)])
    assert (
        _validate(
            client, inventory_admin_headers, "receipts", stocked["id"]
        ).status_code
        == 200
    )

    delivery = _delivery(client, inventory_admin_headers, [_line(plain.id, 5)])
    with captured_sql() as statements:
        resp = _validate(client, inventory_admin_headers, "deliveries", delivery["id"])
    assert resp.status_code == 200, resp.text

    assert _first_select_is_locked(statements, "stock_quants"), (
        "the on-hand guard makes the decision, so IT must be the locked read — "
        "otherwise the check and the decrement straddle another transaction's "
        "commit and two deliveries both pass (NAP-178)"
    )


def test_the_single_writer_refuses_to_go_negative(db, plain, stock_location):
    """Last line of defence, and the only one taken while the row is held."""
    update_available_quantity(db, plain, stock_location, 5)
    db.commit()

    with pytest.raises(HTTPException) as raised:
        update_available_quantity(db, plain, stock_location, -10)
    assert raised.value.status_code == 422
    assert "cannot be taken out of it" in raised.value.detail

    db.rollback()
    quant = (
        db.query(StockQuant)
        .filter_by(product_id=plain.id, location_id=stock_location.id)
        .first()
    )
    assert Decimal(str(quant.quantity)) == Decimal("5")


def test_decrementing_to_exactly_zero_is_still_allowed(db, plain, stock_location):
    """`>= 0`, not `> 0` — a row passes through zero on its way to being pruned."""
    update_available_quantity(db, plain, stock_location, 5)
    assert update_available_quantity(db, plain, stock_location, -5) is None
    db.commit()

    assert (
        db.query(StockQuant)
        .filter_by(product_id=plain.id, location_id=stock_location.id)
        .first()
        is None
    )


def test_the_database_itself_refuses_a_negative_quant(db, plain, stock_location):
    """The CHECK constraint, proved directly — a caller that skips every guard.

    Run inside a savepoint so the expected failure doesn't poison the shared
    session for the rest of the suite.
    """
    quant = update_available_quantity(db, plain, stock_location, 5)
    db.commit()
    quant_id = quant.id

    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            text("UPDATE stock_quants SET quantity = -1 WHERE id = :id"),
            {"id": quant_id},
        )
    db.rollback()

    survivor = db.query(StockQuant).filter_by(id=quant_id).first()
    assert Decimal(str(survivor.quantity)) == Decimal("5")


def test_delivering_more_than_on_hand_is_still_a_clear_422(
    client, inventory_admin_headers, plain
):
    """The guard keeps its useful message — the lock changed timing, not wording."""
    stocked = _receipt(client, inventory_admin_headers, [_line(plain.id, 2)])
    assert (
        _validate(
            client, inventory_admin_headers, "receipts", stocked["id"]
        ).status_code
        == 200
    )

    delivery = _delivery(client, inventory_admin_headers, [_line(plain.id, 5)])
    resp = _validate(client, inventory_admin_headers, "deliveries", delivery["id"])
    assert resp.status_code == 422, resp.text
    assert "on hand" in resp.json()["message"]
    assert _on_hand(client, inventory_admin_headers, plain.id) == Decimal("2")


# ══ NAP-179 — a counted figure is the figure ═══════════════════════════════════


def test_adjust_takes_the_quant_row_lock(
    client, db, inventory_admin_headers, plain, stock_location
):
    """Setting on-hand is absolute, but it is applied as a delta.

    So the read it derives that delta from has to be locked, or two counts each
    apply a delta computed against a level that has already moved.
    """
    update_available_quantity(db, plain, stock_location, 10)
    db.commit()
    quant = (
        db.query(StockQuant)
        .filter_by(product_id=plain.id, location_id=stock_location.id)
        .first()
    )

    with captured_sql() as statements:
        resp = client.post(
            f"/inventory/quants/{quant.id}/adjust",
            json={"counted_quantity": "8"},
            headers=inventory_admin_headers,
        )
    assert resp.status_code == 200, resp.text

    assert _first_select_is_locked(statements, "stock_quants"), (
        "adjust computes its delta from the FIRST read of the quant, so that is "
        "the read which must be locked — an unlocked one lets two counts land a "
        "figure neither counter entered (NAP-179)"
    )
    assert _on_hand(client, inventory_admin_headers, plain.id) == Decimal("8")


def test_relocate_still_refuses_to_over_move(
    client, db, inventory_admin_headers, plain, stock_location, spare_shelf
):
    """`relocate_quant` reads the level the same way, so it gets the same lock."""
    update_available_quantity(db, plain, stock_location, 3)
    db.commit()
    quant = (
        db.query(StockQuant)
        .filter_by(product_id=plain.id, location_id=stock_location.id)
        .first()
    )
    shelf = spare_shelf  # the seed makes no shelves

    resp = client.post(
        f"/inventory/quants/{quant.id}/relocate",
        json={"location_dest_id": str(shelf.id), "quantity": "5"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert _on_hand(client, inventory_admin_headers, plain.id) == Decimal("3")
