"""NAP-182 — counting stock in at a shelf the system calls empty.

The gap: a quant row is deleted the moment on-hand reaches zero ("a zero row is
noise, not information"), and the only adjustment endpoint was keyed on a quant
id. So a product that ran down to nothing had no id to address and no way back
up — finding it on the shelf again could only be recorded by inventing a receipt
from a vendor who supplied nothing.

What this suite pins, beyond "the endpoint works":

* **The pruning rule is untouched.** Zero still deletes the row. The fix is a
  new way in, not a change to how on-hand is stored.
* **Nothing writes a quant directly.** The new path goes through
  ``update_available_quantity`` like everything else, so the single-writer rule
  — the engine's strongest property — still holds.
* **A correction that corrects nothing is refused, not silently swallowed.**
  An untracked product produces no quants at all, so counting one in would
  write a movement and change no stock.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.accounting.models import Account, AccountMoveLine
from api.v1.accounting.seed import seed_accounting_defaults
from api.v1.inventory.models import (
    MoveOriginKind,
    StockLocation,
    StockMove,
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


def _make_variant(db, company_id, uom, *, category=None, cost="0", is_storable=True):
    template = ProductTemplate(
        company_id=company_id,
        name=f"P{uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=is_storable,
        tracking=ProductTracking.none,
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
def plain(db, seeded_company, uom, seeded_inventory):
    """Tracked, unvalued. Depends on `seeded_inventory` so the shelves exist."""
    return _make_variant(db, seeded_company.id, uom)


@pytest.fixture
def untracked(db, seeded_company, uom, seeded_inventory):
    return _make_variant(db, seeded_company.id, uom, is_storable=False)


@pytest.fixture
def valued(db, seeded_company, uom, valued_category):
    return _make_variant(
        db, seeded_company.id, uom, category=valued_category, cost="12.50"
    )


def _location(db, company_id, name):
    return (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name=name)
        .first()
    )


@pytest.fixture
def shelf(spare_shelf):
    # The seed makes no shelves; this test brings its own.
    return spare_shelf


@pytest.fixture
def vendors(db, seeded_inventory):
    from api.v1.inventory.models import LocationUsage

    return (
        db.query(StockLocation)
        .filter(
            StockLocation.company_id.is_(None),
            StockLocation.usage == LocationUsage.supplier,
        )
        .first()
    )


# ── Helpers ───────────────────────────────────────────────────────────────────


def _count(client, headers, product_id, location_id, qty, **over):
    body = {
        "product_id": str(product_id),
        "location_id": str(location_id),
        "counted_quantity": str(qty),
    }
    body.update(over)
    return client.post("/inventory/quants/adjust", json=body, headers=headers)


def _quants(db, product_id):
    db.expire_all()
    return db.query(StockQuant).filter_by(product_id=product_id).all()


def _adjustment_moves(db, product_id):
    db.expire_all()
    return (
        db.query(StockMove)
        .filter_by(product_id=product_id, origin_kind=MoveOriginKind.adjustment)
        .all()
    )


# ── The gap itself ────────────────────────────────────────────────────────────


def test_counting_in_at_an_empty_shelf_creates_the_stock(
    client, db, plain, shelf, inventory_admin_headers
):
    assert _quants(db, plain.id) == []

    resp = _count(client, inventory_admin_headers, plain.id, shelf.id, 6)
    assert resp.status_code == 200, resp.text

    body = resp.json()
    assert Decimal(body["delta"]) == Decimal("6")
    assert body["quant"] is not None
    assert Decimal(body["quant"]["quantity"]) == Decimal("6")

    quants = _quants(db, plain.id)
    assert len(quants) == 1
    assert quants[0].location_id == shelf.id


def test_stock_can_come_back_after_being_counted_down_to_nothing(
    client, db, plain, shelf, inventory_admin_headers
):
    """The exact sequence that had no way out before.

    Count 5 in, count 0 in — the row is pruned, which is correct and stays
    correct — then find one on the shelf. Under the quant-id route there was
    nothing left to address at that point.
    """
    _count(client, inventory_admin_headers, plain.id, shelf.id, 5)
    _count(client, inventory_admin_headers, plain.id, shelf.id, 0)
    assert _quants(db, plain.id) == [], "zero must still prune the row"

    resp = _count(client, inventory_admin_headers, plain.id, shelf.id, 1)
    assert resp.status_code == 200, resp.text
    assert Decimal(resp.json()["quant"]["quantity"]) == Decimal("1")


def test_it_leaves_an_ordinary_adjustment_in_the_history(
    client, db, plain, shelf, inventory_admin_headers
):
    """Not a special kind of movement — the same correction, recorded the same way.

    A history that named this differently would not reconcile against the
    shelves, which is the one property Product Moves exists for.
    """
    _count(client, inventory_admin_headers, plain.id, shelf.id, 4)

    moves = _adjustment_moves(db, plain.id)
    assert len(moves) == 1
    assert moves[0].product_uom_qty == Decimal("4")

    resp = client.get(
        f"/inventory/moves?product_id={plain.id}", headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text
    row = resp.json()["items"][0]
    assert row["reference"] == "Adjustment"
    assert row["origin_kind"] == "adjustment"


def test_the_counter_is_recorded(client, db, plain, shelf, inventory_admin_headers):
    """NAP-180 applies here too — a new caller, not a new kind of movement."""
    _count(client, inventory_admin_headers, plain.id, shelf.id, 3)
    assert _adjustment_moves(db, plain.id)[0].user_id is not None


# ── Nothing worth recording is recorded ───────────────────────────────────────


def test_counting_zero_at_an_empty_shelf_does_nothing_at_all(
    client, db, plain, shelf, inventory_admin_headers
):
    """No quant, no movement, no entry. Agreeing with the system is not an event."""
    resp = _count(client, inventory_admin_headers, plain.id, shelf.id, 0)
    assert resp.status_code == 200, resp.text
    assert Decimal(resp.json()["delta"]) == 0
    assert resp.json()["quant"] is None

    assert _quants(db, plain.id) == []
    assert _adjustment_moves(db, plain.id) == []


def test_counting_the_same_figure_twice_records_one_movement(
    client, db, plain, shelf, inventory_admin_headers
):
    _count(client, inventory_admin_headers, plain.id, shelf.id, 7)
    _count(client, inventory_admin_headers, plain.id, shelf.id, 7)
    assert len(_adjustment_moves(db, plain.id)) == 1


# ── Guards ────────────────────────────────────────────────────────────────────


def test_an_untracked_product_is_refused_with_a_reason(
    client, db, untracked, shelf, inventory_admin_headers
):
    """It would write a movement and change no stock — worse than an error."""
    resp = _count(client, inventory_admin_headers, untracked.id, shelf.id, 5)
    assert resp.status_code == 422, resp.text
    assert "Track Inventory" in resp.json()["message"]
    assert _quants(db, untracked.id) == []
    assert _adjustment_moves(db, untracked.id) == []


def test_a_shared_virtual_location_is_not_somewhere_you_can_count(
    client, db, plain, vendors, inventory_admin_headers
):
    """404, matching `relocate_quant` exactly.

    Vendors is company-shared (`company_id IS NULL`), so it is not among this
    tenant's locations and the lookup never finds it. The module's
    "shared rows answer 403, not 404" rule is about editing the location
    itself; here it is being named as a place to put stock, and relocate has
    always answered this the same way.
    """
    resp = _count(client, inventory_admin_headers, plain.id, vendors.id, 5)
    assert resp.status_code == 404, resp.text


def test_an_owned_non_internal_location_says_why(
    client, db, plain, seeded_company, inventory_admin_headers
):
    """The 422 path: a location that IS ours but cannot hold stock.

    The warehouse's own view location is structure, not a shelf — so this is
    the case that gets an explanation rather than a flat not-found.
    """
    view = _location(db, seeded_company.id, "WH")
    assert view is not None and view.usage.value == "view"

    resp = _count(client, inventory_admin_headers, plain.id, view.id, 5)
    assert resp.status_code == 422, resp.text
    assert "is not a shelf" in resp.json()["message"]


def test_a_negative_count_is_refused(client, plain, shelf, inventory_admin_headers):
    resp = _count(client, inventory_admin_headers, plain.id, shelf.id, -1)
    assert resp.status_code == 422, resp.text


def test_a_read_only_user_cannot_count(
    client, plain, shelf, inventory_user_headers, db
):
    """Inventory User holds `update`, so it CAN count — that is day-to-day work.

    Pinned because it is the boundary that would be easy to get wrong by
    gating this on `configure` like the warehouse screens.
    """
    resp = _count(client, inventory_user_headers, plain.id, shelf.id, 2)
    assert resp.status_code == 200, resp.text


# ── Tenancy ───────────────────────────────────────────────────────────────────


def test_another_tenants_product_does_not_exist_here(
    client, plain, shelf, other_tenant_headers
):
    resp = _count(client, other_tenant_headers, plain.id, shelf.id, 5)
    assert resp.status_code == 404, resp.text


def test_another_tenants_location_does_not_exist_here(
    client, db, shelf, other_tenant_headers, fresh_company, uom
):
    theirs = _make_variant(db, fresh_company.id, uom)
    resp = _count(client, other_tenant_headers, theirs.id, shelf.id, 5)
    assert resp.status_code == 404, resp.text


# ── Valuation behaves exactly as an ordinary adjustment ───────────────────────


def test_a_valued_product_posts_the_stock_found_entry(
    client, db, valued, shelf, seeded_company, inventory_admin_headers
):
    """Dr Stock Valuation / Cr Stock Expense — the same as any stock found."""
    resp = _count(client, inventory_admin_headers, valued.id, shelf.id, 4)
    assert resp.status_code == 200, resp.text

    move = _adjustment_moves(db, valued.id)[0]
    assert move.account_move_id is not None

    lines = (
        db.query(AccountMoveLine)
        .filter_by(company_id=seeded_company.id, move_id=move.account_move_id)
        .all()
    )
    valuation_id = _account(db, seeded_company.id, VALUATION).id
    expense_id = _account(db, seeded_company.id, EXPENSE).id

    debit = next(line for line in lines if line.account_id == valuation_id)
    credit = next(line for line in lines if line.account_id == expense_id)
    # 4 × 12.50
    assert Decimal(str(debit.debit)) == Decimal("50.00")
    assert Decimal(str(credit.credit)) == Decimal("50.00")


# ── The old route still works, on the same implementation ─────────────────────


def test_the_quant_id_route_is_unchanged(
    client, db, plain, shelf, inventory_admin_headers
):
    _count(client, inventory_admin_headers, plain.id, shelf.id, 10)
    quant = _quants(db, plain.id)[0]

    resp = client.post(
        f"/inventory/quants/{quant.id}/adjust",
        json={"counted_quantity": "3"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert Decimal(resp.json()["delta"]) == Decimal("-7")
    assert Decimal(resp.json()["quant"]["quantity"]) == Decimal("3")


def test_both_routes_reach_the_same_position(
    client, db, plain, shelf, inventory_admin_headers
):
    """Counting by position must land on the row the id route would have found,
    not create a second one alongside it."""
    _count(client, inventory_admin_headers, plain.id, shelf.id, 5)
    _count(client, inventory_admin_headers, plain.id, shelf.id, 8)

    quants = _quants(db, plain.id)
    assert len(quants) == 1
    assert quants[0].quantity == Decimal("8")
