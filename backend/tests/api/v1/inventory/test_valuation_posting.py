"""Stock movements hitting the books (NAP-140 / S3).

Every acceptance criterion in the story, plus the two properties the whole
feature rests on: a tenant that never enabled valuation is untouched, and a
posting failure takes the stock change down with it.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.accounting.models import Account, AccountMove, AccountMoveLine
from api.v1.accounting.seed import seed_accounting_defaults
from api.v1.inventory.models import PickingState, StockMove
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
    """A category with valuation on and every account wired up."""
    seed_accounting_defaults(db)
    row = ProductCategory(
        company_id=seeded_company.id,
        name=f"Valued {uuid.uuid4().hex[:6]}",
        stock_valuation=True,
        stock_valuation_account_id=_account(db, seeded_company.id, VALUATION).id,
        stock_input_account_id=_account(db, seeded_company.id, INPUT).id,
        stock_output_account_id=_account(db, seeded_company.id, "1230").id,
        stock_expense_account_id=_account(db, seeded_company.id, EXPENSE).id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def plain_category(db, seeded_company):
    """Valuation off — the default, and the safety property."""
    row = ProductCategory(
        company_id=seeded_company.id, name=f"Plain {uuid.uuid4().hex[:6]}"
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _product(
    db,
    company_id,
    uom,
    category,
    *,
    cost="10",
    cost_method=CostMethod.standard,
    is_storable=True,
):
    template = ProductTemplate(
        company_id=company_id,
        name=f"P {uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=is_storable,
        tracking=ProductTracking.none,
        cost_method=cost_method,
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
        standard_price=Decimal(cost),
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def widget(db, seeded_company, uom, valued_category):
    return _product(db, seeded_company.id, uom, valued_category)


def _receipt(client, headers, product_id, qty, **extra):
    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [{"product_id": str(product_id), "product_uom_qty": str(qty)}],
                **extra,
            }
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _validate(client, headers, kind, picking_id, **body):
    return client.post(
        f"/inventory/{kind}/{picking_id}/validate", json=body, headers=headers
    )


def _entry_lines(db, entry_id):
    """{account code: (debit, credit)} for one entry, summed per account.

    Summed because an entry carries one pair of lines per product, so an
    account can appear on several lines of the same entry.
    """
    rows = (
        db.query(AccountMoveLine, Account)
        .join(Account, Account.id == AccountMoveLine.account_id)
        .filter(AccountMoveLine.move_id == entry_id)
        .all()
    )
    totals: dict[str, tuple[Decimal, Decimal]] = {}
    for line, account in rows:
        debit, credit = totals.get(account.code, (Decimal("0"), Decimal("0")))
        totals[account.code] = (
            debit + Decimal(str(line.debit)),
            credit + Decimal(str(line.credit)),
        )
    return totals


def _stock_on_hand(client, headers, product_id):
    resp = client.get(f"/inventory/quants?product_id={product_id}", headers=headers)
    return sum(Decimal(r["quantity"]) for r in resp.json()["items"])


# ── The entries ──────────────────────────────────────────────────────────────


def test_receipt_posts_valuation_against_input(
    client, db, inventory_admin_headers, widget
):
    """AC — 5 of a product costing 10 posts 50: Dr Valuation, Cr Input."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    assert resp.status_code == 200, resp.text

    entry_id = resp.json()["picking"]["account_move_id"]
    assert entry_id is not None

    lines = _entry_lines(db, uuid.UUID(entry_id))
    assert lines[VALUATION] == (Decimal("50"), Decimal("0"))
    assert lines[INPUT] == (Decimal("0"), Decimal("50"))


def test_delivery_posts_output_against_valuation(
    client, db, inventory_admin_headers, widget
):
    """Delivering 2 of a product costing 10 posts 20: Dr Output, Cr Valuation.

    Not COGS. The cost belongs against the revenue that earned it, and that
    arrives with the invoice (NAP-141) — until then it waits in Stock Output.
    NAP-140 originally booked COGS here, which left Output permanently at zero
    and nothing for an invoice to settle.
    """
    stocked = _receipt(client, inventory_admin_headers, widget.id, 5)
    _validate(client, inventory_admin_headers, "receipts", stocked["id"])

    delivery = client.post(
        "/inventory/deliveries",
        json=with_counterparty(
            {"moves": [{"product_id": str(widget.id), "product_uom_qty": "2"}]}
        ),
        headers=inventory_admin_headers,
    ).json()
    resp = _validate(client, inventory_admin_headers, "deliveries", delivery["id"])
    assert resp.status_code == 200, resp.text

    lines = _entry_lines(db, uuid.UUID(resp.json()["picking"]["account_move_id"]))
    assert lines[OUTPUT] == (Decimal("20"), Decimal("0"))
    assert lines[VALUATION] == (Decimal("0"), Decimal("20"))
    # Cost of goods sold is not touched until the invoice posts.
    assert EXPENSE not in lines


def test_every_entry_balances(client, db, inventory_admin_headers, widget):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 7)
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    lines = _entry_lines(db, uuid.UUID(resp.json()["picking"]["account_move_id"]))
    debits = sum(d for d, _ in lines.values())
    credits = sum(c for _, c in lines.values())
    assert debits == credits


def test_a_multi_line_transfer_posts_one_entry(
    client, db, seeded_company, uom, valued_category, inventory_admin_headers
):
    """NFR — one entry for the transfer, with one debit and one credit line per
    product, each saying what it is, never one entry per line."""
    first = _product(db, seeded_company.id, uom, valued_category, cost="10")
    second = _product(db, seeded_company.id, uom, valued_category, cost="4")

    before = db.query(AccountMove).count()
    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {"product_id": str(first.id), "product_uom_qty": "2"},
                    {"product_id": str(second.id), "product_uom_qty": "5"},
                ]
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    assert resp.status_code == 200, resp.text

    assert db.query(AccountMove).count() == before + 1
    entry_id = uuid.UUID(resp.json()["picking"]["account_move_id"])
    # 2×10 + 5×4 = 40 on each side.
    lines = _entry_lines(db, entry_id)
    assert lines[VALUATION] == (Decimal("40"), Decimal("0"))
    assert lines[INPUT] == (Decimal("0"), Decimal("40"))

    rows = db.query(AccountMoveLine).filter_by(move_id=entry_id).all()
    assert len(rows) == 4
    labels = sorted({row.name for row in rows})
    assert len(labels) == 2
    assert all(label.startswith(f"{receipt['name']} · ") for label in labels)
    assert sorted(label.rsplit(" · ", 1)[1] for label in labels) == [
        "2 × 10.00",
        "5 × 4.00",
    ]


# ── Adjustments and relocations ──────────────────────────────────────────────


def _quant_id(client, headers, product_id):
    resp = client.get(f"/inventory/quants?product_id={product_id}", headers=headers)
    return resp.json()["items"][0]["id"]


def _entry_created_by(db, before_ids):
    """The entry this action posted, found by id rather than by timestamp.

    `order_by(created_at.desc()).first()` looked equivalent and is not: entries
    created in the same instant tie, and the winner is then whatever the planner
    returns. It picked a neighbouring test's entry once the suite grew enough to
    make ties likely.
    """
    after = {row.id for row in db.query(AccountMove).all()}
    new = after - before_ids
    assert len(new) == 1, f"expected exactly one new entry, got {len(new)}"
    return db.query(AccountMove).filter_by(id=new.pop()).one()


def test_stock_found_posts_valuation_against_expense(
    client, db, inventory_admin_headers, widget
):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    quant_id = _quant_id(client, inventory_admin_headers, widget.id)

    before_ids = {row.id for row in db.query(AccountMove).all()}
    resp = client.post(
        f"/inventory/quants/{quant_id}/adjust",
        json={"counted_quantity": "8"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    entry = _entry_created_by(db, before_ids)
    lines = _entry_lines(db, entry.id)
    # Found 3 more at 10.
    assert lines[VALUATION] == (Decimal("30"), Decimal("0"))
    assert lines[EXPENSE] == (Decimal("0"), Decimal("30"))


def test_stock_written_off_posts_the_other_way(
    client, db, inventory_admin_headers, widget
):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    quant_id = _quant_id(client, inventory_admin_headers, widget.id)

    before_ids = {row.id for row in db.query(AccountMove).all()}
    client.post(
        f"/inventory/quants/{quant_id}/adjust",
        json={"counted_quantity": "3"},
        headers=inventory_admin_headers,
    )

    entry = _entry_created_by(db, before_ids)
    lines = _entry_lines(db, entry.id)
    # Lost 2 at 10.
    assert lines[EXPENSE] == (Decimal("20"), Decimal("0"))
    assert lines[VALUATION] == (Decimal("0"), Decimal("20"))


def test_relocation_posts_nothing(
    client, db, seeded_company, inventory_admin_headers, widget, spare_shelf
):
    """AC — same goods, different shelf. Total value unchanged."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    quant_id = _quant_id(client, inventory_admin_headers, widget.id)

    shelf = spare_shelf
    before = db.query(AccountMove).count()

    resp = client.post(
        f"/inventory/quants/{quant_id}/relocate",
        json={"location_dest_id": str(shelf.id), "quantity": "2"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert db.query(AccountMove).count() == before


def test_counting_what_you_expected_posts_nothing(
    client, db, inventory_admin_headers, widget
):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    quant_id = _quant_id(client, inventory_admin_headers, widget.id)

    before = db.query(AccountMove).count()
    client.post(
        f"/inventory/quants/{quant_id}/adjust",
        json={"counted_quantity": "5"},
        headers=inventory_admin_headers,
    )
    assert db.query(AccountMove).count() == before


# ── The no-op paths ──────────────────────────────────────────────────────────


def test_valuation_off_posts_nothing_and_still_moves_stock(
    client, db, seeded_company, uom, plain_category, inventory_admin_headers
):
    """AC — valuation off: no entry, and stock behaves exactly as before."""
    product = _product(db, seeded_company.id, uom, plain_category)
    before = db.query(AccountMove).count()

    receipt = _receipt(client, inventory_admin_headers, product.id, 5)
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "done"
    assert resp.json()["picking"]["account_move_id"] is None
    assert db.query(AccountMove).count() == before
    assert _stock_on_hand(client, inventory_admin_headers, product.id) == Decimal("5")


def test_untracked_products_never_post(
    client, db, seeded_company, uom, valued_category, inventory_admin_headers
):
    """AC — no quants means nothing to value, even on a valued category."""
    screws = _product(db, seeded_company.id, uom, valued_category, is_storable=False)
    before = db.query(AccountMove).count()

    receipt = _receipt(client, inventory_admin_headers, screws.id, 100)
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    assert resp.status_code == 200, resp.text
    assert db.query(AccountMove).count() == before


def test_a_zero_cost_product_posts_nothing(
    client, db, seeded_company, uom, valued_category, inventory_admin_headers
):
    """AC — a zero-value move posts nothing rather than a zero-amount entry."""
    free = _product(db, seeded_company.id, uom, valued_category, cost="0")
    before = db.query(AccountMove).count()

    receipt = _receipt(client, inventory_admin_headers, free.id, 5)
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    assert resp.status_code == 200, resp.text
    assert db.query(AccountMove).count() == before
    # The goods still arrived; only the money is absent.
    assert _stock_on_hand(client, inventory_admin_headers, free.id) == Decimal("5")


# ── Transactionality ─────────────────────────────────────────────────────────


def test_a_posting_failure_rolls_the_whole_validation_back(
    client, db, seeded_company, uom, inventory_admin_headers, valued_category
):
    """AC — accounting fails mid-post: on-hand unchanged, transfer still draft.

    Valuation is on but the Stock Input account is missing, which is a
    misconfiguration rather than a decision. Posting refuses instead of guessing
    an account, and because it runs inside the move's transaction the goods do
    not arrive either.
    """
    valued_category.stock_input_account_id = None
    db.commit()

    product = _product(db, seeded_company.id, uom, valued_category)
    receipt = _receipt(client, inventory_admin_headers, product.id, 5)

    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    assert resp.status_code == 422, resp.text
    assert "Stock Input" in resp.json()["message"]

    db.expire_all()
    assert _stock_on_hand(client, inventory_admin_headers, product.id) == Decimal("0")
    reloaded = client.get(
        f"/inventory/receipts/{receipt['id']}", headers=inventory_admin_headers
    ).json()
    assert reloaded["state"] == PickingState.draft.value
    assert reloaded["account_move_id"] is None


def test_a_failed_adjustment_leaves_on_hand_alone(
    client, db, seeded_company, uom, inventory_admin_headers, valued_category
):
    """The same guarantee on the adjustment path, which has no explicit
    rollback of its own — it relies on the request's session being closed
    without a commit, and that is worth proving rather than assuming."""
    product = _product(db, seeded_company.id, uom, valued_category)
    receipt = _receipt(client, inventory_admin_headers, product.id, 5)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    quant_id = _quant_id(client, inventory_admin_headers, product.id)

    # Break the configuration only now, so the receipt above could still post.
    valued_category.stock_expense_account_id = None
    db.commit()

    before = db.query(AccountMove).count()
    resp = client.post(
        f"/inventory/quants/{quant_id}/adjust",
        json={"counted_quantity": "9"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text

    db.expire_all()
    assert _stock_on_hand(client, inventory_admin_headers, product.id) == Decimal("5")
    assert db.query(AccountMove).count() == before


# ── Costing ──────────────────────────────────────────────────────────────────


def test_average_costing_capitalises_the_price_paid(
    client, db, seeded_company, uom, valued_category, inventory_admin_headers
):
    """Under `average`, the price paid is what the average absorbs and posts."""
    product = _product(
        db,
        seeded_company.id,
        uom,
        valued_category,
        cost="0",
        cost_method=CostMethod.average,
    )
    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(product.id),
                        "product_uom_qty": "4",
                        "unit_cost": "12.50",
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    ).json()

    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    lines = _entry_lines(db, uuid.UUID(resp.json()["picking"]["account_move_id"]))
    assert lines[VALUATION] == (Decimal("50"), Decimal("0"))  # 4 × 12.50


def test_standard_costing_posts_the_standard_price_not_the_price_paid(
    client, db, seeded_company, uom, valued_category, inventory_admin_headers
):
    """Under `standard`, stock is carried at the standard price by definition.

    Receiving at a different price is a purchase price variance — a real event
    with nowhere to go until NAP-141 adds the price-difference account. Posting
    the price paid instead would put value in the valuation account that no
    quantity backs, leaving the report permanently and unfixably out of balance.
    """
    product = _product(db, seeded_company.id, uom, valued_category, cost="10")
    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(product.id),
                        "product_uom_qty": "5",
                        "unit_cost": "99",
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    ).json()

    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    lines = _entry_lines(db, uuid.UUID(resp.json()["picking"]["account_move_id"]))
    assert lines[VALUATION] == (Decimal("50"), Decimal("0"))  # 5 × 10, not 5 × 99


def test_the_report_stays_reconciled_after_an_off_price_receipt(
    client, db, seeded_company, uom, valued_category, inventory_admin_headers
):
    """The property the rule above exists to protect."""
    product = _product(db, seeded_company.id, uom, valued_category, cost="10")
    before = _report(client, inventory_admin_headers)

    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(product.id),
                        "product_uom_qty": "5",
                        "unit_cost": "99",
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    after = _report(client, inventory_admin_headers)
    assert Decimal(after["difference"]) == Decimal(before["difference"])


def test_moving_average_recalculates_on_receipt(
    client, db, seeded_company, uom, valued_category, inventory_admin_headers
):
    """10 units at 10, then 10 at 20, averages to 15."""
    product = _product(
        db,
        seeded_company.id,
        uom,
        valued_category,
        cost="10",
        cost_method=CostMethod.average,
    )
    first = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(product.id),
                        "product_uom_qty": "10",
                        "unit_cost": "10",
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    _validate(client, inventory_admin_headers, "receipts", first["id"])

    second = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(product.id),
                        "product_uom_qty": "10",
                        "unit_cost": "20",
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    _validate(client, inventory_admin_headers, "receipts", second["id"])

    db.refresh(product)
    assert Decimal(str(product.standard_price)) == Decimal("15")


def test_moving_average_from_a_zero_position_takes_the_receipt_cost(
    client, db, seeded_company, uom, valued_category, inventory_admin_headers
):
    """Edge case — no divide-by-zero when nothing is on hand."""
    product = _product(
        db,
        seeded_company.id,
        uom,
        valued_category,
        cost="0",
        cost_method=CostMethod.average,
    )
    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(product.id),
                        "product_uom_qty": "5",
                        "unit_cost": "7",
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    assert resp.status_code == 200, resp.text

    db.refresh(product)
    assert Decimal(str(product.standard_price)) == Decimal("7")


def test_standard_costing_is_never_rewritten_by_a_receipt(
    client, db, seeded_company, uom, valued_category, inventory_admin_headers
):
    """`standard` means a figure only a human changes."""
    product = _product(db, seeded_company.id, uom, valued_category, cost="10")
    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(product.id),
                        "product_uom_qty": "5",
                        "unit_cost": "99",
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    db.refresh(product)
    assert Decimal(str(product.standard_price)) == Decimal("10")


# ── Backorders and over-receipt ──────────────────────────────────────────────


def test_backorder_and_original_post_independently(
    client, db, inventory_admin_headers, widget
):
    """Edge case — each posts for what it actually moved."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 10)
    line = receipt["moves"][0]["move_lines"][0]
    client.patch(
        f"/inventory/receipts/{receipt['id']}/lines/{line['id']}",
        json={"qty_done": "4"},
        headers=inventory_admin_headers,
    )

    first = _validate(
        client,
        inventory_admin_headers,
        "receipts",
        receipt["id"],
        create_backorder=True,
    )
    assert first.status_code == 200, first.text
    lines = _entry_lines(db, uuid.UUID(first.json()["picking"]["account_move_id"]))
    assert lines[VALUATION] == (Decimal("40"), Decimal("0"))  # 4 × 10, not 10 × 10

    backorder_id = first.json()["backorder"]["id"]
    second = _validate(client, inventory_admin_headers, "receipts", backorder_id)
    assert second.status_code == 200, second.text
    lines = _entry_lines(db, uuid.UUID(second.json()["picking"]["account_move_id"]))
    assert lines[VALUATION] == (Decimal("60"), Decimal("0"))  # the remaining 6


def test_over_receipt_posts_what_actually_arrived(
    client, db, inventory_admin_headers, widget
):
    """Edge case — done > demand posts the done quantity."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    line = receipt["moves"][0]["move_lines"][0]
    client.patch(
        f"/inventory/receipts/{receipt['id']}/lines/{line['id']}",
        json={"qty_done": "8"},
        headers=inventory_admin_headers,
    )

    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    lines = _entry_lines(db, uuid.UUID(resp.json()["picking"]["account_move_id"]))
    assert lines[VALUATION] == (Decimal("80"), Decimal("0"))


# ── Audit trail ──────────────────────────────────────────────────────────────


def test_the_entry_is_navigable_from_the_transfer_and_back(
    client, db, inventory_admin_headers, widget
):
    """AC — from an entry, reach the transfer that caused it."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 3)
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    entry_id = uuid.UUID(resp.json()["picking"]["account_move_id"])

    # Transfer → entry.
    assert resp.json()["picking"]["account_move_name"] is not None

    # Entry → transfer.
    moves = db.query(StockMove).filter_by(account_move_id=entry_id).all()
    assert moves
    assert {m.picking_id for m in moves} == {uuid.UUID(receipt["id"])}


def test_deleting_a_draft_transfer_leaves_nothing_to_reverse(
    client, db, inventory_admin_headers, widget
):
    """Edge case — a transfer that never posted has no entry behind it."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 3)
    before = db.query(AccountMove).count()

    resp = client.delete(
        f"/inventory/receipts/{receipt['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 204, resp.text
    assert db.query(AccountMove).count() == before


# ── The report ───────────────────────────────────────────────────────────────


def _report(client, headers):
    return client.get("/inventory/valuation/report", headers=headers).json()


def test_report_reconciles_to_the_valuation_account(
    client, inventory_admin_headers, widget
):
    """AC — the report's total matches the Stock Valuation account balance.

    Measured as a delta: the report covers the whole tenant, and this suite
    shares one, so absolute totals depend on whatever else has been received.
    The property under test is that both sides move together and the gap stays
    closed — which is exactly what reconciliation means.
    """
    before = _report(client, inventory_admin_headers)
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    after = _report(client, inventory_admin_headers)

    assert Decimal(after["total_value"]) - Decimal(before["total_value"]) == Decimal(
        "50"
    )
    assert Decimal(after["account_balance"]) - Decimal(
        before["account_balance"]
    ) == Decimal("50")
    assert Decimal(after["difference"]) == Decimal("0")
    assert after["reconcilable"] is True


def test_report_breaks_down_by_product_and_category(
    client, inventory_admin_headers, widget, valued_category
):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 4)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    report = client.get(
        "/inventory/valuation/report", headers=inventory_admin_headers
    ).json()

    line = next(r for r in report["lines"] if r["product_id"] == str(widget.id))
    assert Decimal(line["quantity"]) == Decimal("4")
    assert Decimal(line["value"]) == Decimal("40")

    category = next(
        r for r in report["by_category"] if r["category_id"] == str(valued_category.id)
    )
    assert Decimal(category["value"]) == Decimal("40")


def test_report_surfaces_a_discrepancy_rather_than_hiding_it(
    client, db, inventory_admin_headers, widget
):
    """The gap is the most useful number here, so it must be visible."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    before = _report(client, inventory_admin_headers)

    # Someone re-costs the product after the fact — the ledger still holds the
    # figure that was posted, so the two legitimately disagree.
    widget.standard_price = Decimal("12")
    db.commit()

    after = _report(client, inventory_admin_headers)
    # 5 units re-costed from 10 to 12: stock is worth 10 more, the ledger is
    # unchanged, and the report says so instead of quietly reconciling.
    assert Decimal(after["total_value"]) - Decimal(before["total_value"]) == Decimal(
        "10"
    )
    assert Decimal(after["account_balance"]) == Decimal(before["account_balance"])
    assert Decimal(after["difference"]) - Decimal(before["difference"]) == Decimal("10")


def test_report_ignores_categories_that_are_not_valued(
    client, db, seeded_company, uom, plain_category, inventory_admin_headers
):
    """Unvalued stock has quantity but no place in the ledger, so counting it
    would guarantee a difference and make the number meaningless."""
    product = _product(db, seeded_company.id, uom, plain_category, cost="10")
    receipt = _receipt(client, inventory_admin_headers, product.id, 5)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    report = client.get(
        "/inventory/valuation/report", headers=inventory_admin_headers
    ).json()
    assert all(r["product_id"] != str(product.id) for r in report["lines"])


# ── Who the entry is with ────────────────────────────────────────────────────
#
# Reported from a manual run: the entry posted, but Journal Entries showed a
# dash under the contact column, and filtering the list by the vendor just
# received from returned nothing at all. From the operator's side that reads as
# "the posting never happened" — the entry is there and unfindable, which is
# worse than missing.


def _partner(db, company_id, name):
    from api.v1.partners.models import Partner

    row = Partner(company_id=company_id, name=name, is_vendor=True)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_a_receipt_entry_names_the_vendor(
    client, db, seeded_company, inventory_admin_headers, widget
):
    vendor = _partner(db, seeded_company.id, f"Vendor {uuid.uuid4().hex[:6]}")
    receipt = _receipt(
        client, inventory_admin_headers, widget.id, 5, partner_id=str(vendor.id)
    )
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    assert resp.status_code == 200, resp.text

    entry = (
        db.query(AccountMove)
        .filter_by(id=uuid.UUID(resp.json()["picking"]["account_move_id"]))
        .first()
    )

    assert entry.partner_id == vendor.id


def test_the_lines_carry_the_vendor_too(
    client, db, seeded_company, inventory_admin_headers, widget
):
    """Not just the header. Filtering Journal Entries by partner matches on the
    lines, so a header-only partner still returns nothing — which is the bug
    exactly as it was reported."""
    vendor = _partner(db, seeded_company.id, f"Vendor {uuid.uuid4().hex[:6]}")
    receipt = _receipt(
        client, inventory_admin_headers, widget.id, 5, partner_id=str(vendor.id)
    )
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    lines = (
        db.query(AccountMoveLine)
        .filter_by(move_id=uuid.UUID(resp.json()["picking"]["account_move_id"]))
        .all()
    )

    assert lines
    assert all(line.partner_id == vendor.id for line in lines)


def test_filtering_journal_entries_by_the_vendor_finds_it(
    client, db, seeded_company, inventory_admin_headers, widget
):
    """The end-to-end shape of the complaint: receive from a vendor, then ask
    the ledger for that vendor's entries."""
    vendor = _partner(db, seeded_company.id, f"Vendor {uuid.uuid4().hex[:6]}")
    receipt = _receipt(
        client, inventory_admin_headers, widget.id, 5, partner_id=str(vendor.id)
    )
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    entry_id = resp.json()["picking"]["account_move_id"]

    listed = client.get(
        f"/accounting/journal-entries?partner_id={vendor.id}",
        headers=inventory_admin_headers,
    )

    assert listed.status_code == 200, listed.text
    assert entry_id in [row["id"] for row in listed.json()["items"]]


def test_an_adjustment_has_nobody_on_the_other_side(
    client, db, seeded_company, inventory_admin_headers, widget
):
    """A count correction is not a transaction with anyone. Inventing a partner
    for it would put the last vendor's name on somebody's stocktake."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    before = {m.id for m in db.query(AccountMove.id).all()}
    quant = client.get(
        f"/inventory/quants?product_id={widget.id}", headers=inventory_admin_headers
    ).json()["items"][0]
    client.post(
        f"/inventory/quants/{quant['id']}/adjust",
        json={"counted_quantity": "3"},
        headers=inventory_admin_headers,
    )

    entry = _entry_created_by(db, before)
    assert entry is not None
    assert entry.partner_id is None


# ── Each move's share of the valuation account, and the filtered report ─────
# A journal entry sums a transfer's products into one line per account, so the
# account alone cannot say what one category holds. Each posted move records
# its signed effect on the account (valuation_amount), and the report's
# filtered reconciliation is read from those.


def _second_valued_category(db, seeded_company):
    row = ProductCategory(
        company_id=seeded_company.id,
        name=f"Valued B {uuid.uuid4().hex[:6]}",
        stock_valuation=True,
        stock_valuation_account_id=_account(db, seeded_company.id, VALUATION).id,
        stock_input_account_id=_account(db, seeded_company.id, INPUT).id,
        stock_output_account_id=_account(db, seeded_company.id, "1230").id,
        stock_expense_account_id=_account(db, seeded_company.id, EXPENSE).id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _moves_of(db, product_id):
    db.expire_all()
    return db.query(StockMove).filter_by(product_id=product_id).all()


def test_each_posted_move_records_its_signed_share(
    client, db, inventory_admin_headers, widget
):
    """+ in, − out, at the cost posted: receipt 5×10, delivery 2×10, found 1×10."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    delivery = client.post(
        "/inventory/deliveries",
        json=with_counterparty(
            {"moves": [{"product_id": str(widget.id), "product_uom_qty": "2"}]}
        ),
        headers=inventory_admin_headers,
    ).json()
    _validate(client, inventory_admin_headers, "deliveries", delivery["id"])
    quant_id = _quant_id(client, inventory_admin_headers, widget.id)
    client.post(
        f"/inventory/quants/{quant_id}/adjust",
        json={"counted_quantity": "4"},
        headers=inventory_admin_headers,
    )

    amounts = sorted(m.valuation_amount for m in _moves_of(db, widget.id))
    assert amounts == [Decimal("-20"), Decimal("10"), Decimal("50")]


def test_a_relocation_records_no_share(
    client, db, inventory_admin_headers, widget, spare_shelf
):
    """Posts nothing, so it has nothing to say about the account."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    before = {m.id for m in _moves_of(db, widget.id)}
    quant_id = _quant_id(client, inventory_admin_headers, widget.id)

    resp = client.post(
        f"/inventory/quants/{quant_id}/relocate",
        json={"location_dest_id": str(spare_shelf.id), "quantity": "2"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    new = [m for m in _moves_of(db, widget.id) if m.id not in before]
    assert new and all(m.valuation_amount is None for m in new)


def test_the_filtered_report_reconciles_each_category_on_its_own(
    client, db, seeded_company, uom, valued_category, inventory_admin_headers
):
    """One receipt, two categories, one journal line per account — and still a
    per-category ledger figure that matches each category's stock value."""
    other_category = _second_valued_category(db, seeded_company)
    a = _product(db, seeded_company.id, uom, valued_category, cost="10")
    b = _product(db, seeded_company.id, uom, other_category, cost="4")
    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {"product_id": str(a.id), "product_uom_qty": "3"},
                    {"product_id": str(b.id), "product_uom_qty": "5"},
                ]
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])

    for category, expected in ((valued_category, "30"), (other_category, "20")):
        report = client.get(
            f"/inventory/valuation/report?category_id={category.id}",
            headers=inventory_admin_headers,
        ).json()
        assert Decimal(report["selection_value"]) == Decimal(expected)
        assert Decimal(report["selection_account_balance"]) == Decimal(expected)
        assert Decimal(report["selection_difference"]) == 0
        assert report["selection_unsplit_moves"] == 0

    both = client.get(
        f"/inventory/valuation/report?category_id={valued_category.id}"
        f"&category_id={other_category.id}",
        headers=inventory_admin_headers,
    ).json()
    assert Decimal(both["selection_account_balance"]) == Decimal("50")


def test_unfiltered_report_carries_no_selection_figures(
    client, inventory_admin_headers, widget
):
    report = _report(client, inventory_admin_headers)
    assert report["selection_account_balance"] is None
    assert report["selection_difference"] is None


def test_moves_posted_before_the_split_are_counted_not_guessed(
    client, db, inventory_admin_headers, widget, valued_category
):
    """A move posted before valuation_amount existed has no share to add. The
    report says how many, rather than presenting the gap as a difference."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    for move in _moves_of(db, widget.id):
        move.valuation_amount = None  # as a pre-migration move would be
    db.commit()

    report = client.get(
        f"/inventory/valuation/report?category_id={valued_category.id}",
        headers=inventory_admin_headers,
    ).json()
    assert report["selection_unsplit_moves"] == 1
    assert Decimal(report["selection_account_balance"]) == 0
    assert Decimal(report["selection_difference"]) == Decimal("50")


# ── Backfill of moves posted before valuation_amount (migration i9k1m3h5j7f8) ─


def _run_backfill(db):
    import importlib.util
    from pathlib import Path

    from sqlalchemy import text

    path = next(
        Path(__file__)
        .resolve()
        .parents[4]
        .glob("app/alembic/versions/i9k1m3h5j7f8_*.py")
    )
    spec = importlib.util.spec_from_file_location("backfill_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    db.execute(text(module._BACKFILL))
    db.commit()


def test_backfill_recovers_a_single_category_entry_exactly(
    client, db, seeded_company, uom, valued_category, inventory_admin_headers
):
    """Two products of one category on one receipt: the entry's Stock
    Valuation line is that category's share, so the backfill is exact."""
    a = _product(db, seeded_company.id, uom, valued_category, cost="10")
    b = _product(db, seeded_company.id, uom, valued_category, cost="4")
    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {"product_id": str(a.id), "product_uom_qty": "3"},
                    {"product_id": str(b.id), "product_uom_qty": "5"},
                ]
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    moves = _moves_of(db, a.id) + _moves_of(db, b.id)
    for move in moves:
        move.valuation_amount = None  # as before the migration
    db.commit()

    _run_backfill(db)

    moves = _moves_of(db, a.id) + _moves_of(db, b.id)
    assert all(m.valuation_amount is not None for m in moves)
    assert sum(m.valuation_amount for m in moves) == Decimal("50")


def test_backfill_leaves_a_mixed_category_entry_for_the_report_to_count(
    client, db, seeded_company, uom, valued_category, inventory_admin_headers
):
    """Two categories on one entry cannot be split from the ledger without
    guessing each one's cost, so the backfill leaves them null."""
    other_category = _second_valued_category(db, seeded_company)
    a = _product(db, seeded_company.id, uom, valued_category, cost="10")
    b = _product(db, seeded_company.id, uom, other_category, cost="4")
    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {"product_id": str(a.id), "product_uom_qty": "3"},
                    {"product_id": str(b.id), "product_uom_qty": "5"},
                ]
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    for move in _moves_of(db, a.id) + _moves_of(db, b.id):
        move.valuation_amount = None
    db.commit()

    _run_backfill(db)

    assert all(
        m.valuation_amount is None for m in _moves_of(db, a.id) + _moves_of(db, b.id)
    )


# ── The Inventory Valuation journal ──────────────────────────────────────────


def _entry(db, picking_response):
    return db.get(AccountMove, uuid.UUID(picking_response["account_move_id"]))


def test_a_stock_entry_is_numbered_in_the_inventory_valuation_journal(
    client, db, widget, inventory_admin_headers
):
    """STJ/2026/00001, like BILL/2026/…: a stock entry reads as one by its
    number, rather than as one more MISC entry."""
    import re
    from datetime import date

    from api.v1.accounting.models import Journal

    receipt = _receipt(client, inventory_admin_headers, widget.id, 3)
    resp = _validate(client, inventory_admin_headers, "receipts", receipt["id"])
    assert resp.status_code == 200, resp.text

    entry = _entry(db, resp.json()["picking"])
    assert re.fullmatch(rf"STJ/{date.today().year}/\d{{5}}", entry.name), entry.name
    journal = db.get(Journal, entry.journal_id)
    assert (journal.code, journal.name) == ("STJ", "Inventory Valuation")


def test_a_manual_journal_entry_still_takes_a_misc_number(
    db, seeded_company, valued_category
):
    """Only stock postings draw from STJ; nothing else changes numbering."""
    from datetime import date

    from api.v1.accounting.models import Journal
    from api.v1.accounting.schemas import JournalEntryCreate, JournalEntryLineCreate
    from api.v1.accounting.services import create_manual_journal_entry

    cid = seeded_company.id
    journal = db.query(Journal).filter_by(company_id=cid, code="STJ").one()
    entry = create_manual_journal_entry(
        db,
        JournalEntryCreate(
            journal_id=journal.id,
            date=date.today(),
            lines=[
                JournalEntryLineCreate(
                    account_id=_account(db, cid, VALUATION).id, debit=Decimal("1")
                ),
                JournalEntryLineCreate(
                    account_id=_account(db, cid, EXPENSE).id, credit=Decimal("1")
                ),
            ],
        ),
        company_id=cid,
    )
    db.commit()
    assert entry.name.startswith("MISC"), entry.name


# ── Issues to a study or room, and returns ───────────────────────────────────


def _room(db, company_id):
    from api.v1.facility.models import Floor, Room

    floor = Floor(company_id=company_id, name=f"Floor {uuid.uuid4().hex[:4]}")
    db.add(floor)
    db.flush()
    room = Room(
        company_id=company_id,
        name=f"Room {uuid.uuid4().hex[:4]}",
        floor_id=floor.id,
        capacity=4,
    )
    db.add(room)
    db.commit()
    return room


def _received(client, headers, product, qty):
    receipt = _receipt(client, headers, product.id, qty)
    resp = _validate(client, headers, "receipts", receipt["id"])
    assert resp.status_code == 200, resp.text
    return resp.json()["picking"]


def _delivered(client, headers, product, qty, **move_extra):
    created = client.post(
        "/inventory/deliveries",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(product.id),
                        "product_uom_qty": str(qty),
                        **move_extra,
                    }
                ]
            }
        ),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    resp = _validate(client, headers, "deliveries", created.json()["id"])
    assert resp.status_code == 200, resp.text
    return resp.json()["picking"]


def _returned(client, headers, kind, picking_id):
    """Raise the return of a validated transfer and validate it."""
    created = client.post(
        f"/inventory/{kind}/{picking_id}/return", json={}, headers=headers
    )
    assert created.status_code == 201, created.text
    back = "deliveries" if kind == "receipts" else "receipts"
    resp = _validate(client, headers, back, created.json()["id"])
    assert resp.status_code == 200, resp.text
    return resp.json()["picking"]


def test_an_issue_to_a_room_is_expensed_not_parked_in_stock_output(
    client, db, seeded_company, widget, inventory_admin_headers
):
    """No invoice will ever clear a room's consumption out of Stock Output."""
    headers = inventory_admin_headers
    _received(client, headers, widget, 5)
    room = _room(db, seeded_company.id)

    issue = _delivered(client, headers, widget, 2, room_id=str(room.id))

    lines = _entry_lines(db, _entry(db, issue).id)
    assert lines[EXPENSE] == (Decimal("20"), Decimal("0"))
    assert lines[VALUATION] == (Decimal("0"), Decimal("20"))
    assert OUTPUT not in lines


def _issued_for_nobody(client, db, seeded_company, headers, product, qty):
    """An issue whose line lands on the Consumption location naming no study
    or room — what Supply Ordering opens for an item request with no study
    (supply_ordering/stock_link.py). The API only reaches Consumption through
    an attribution, so the line is raised for a room and the room taken off."""
    room = _room(db, seeded_company.id)
    created = client.post(
        "/inventory/deliveries",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(product.id),
                        "product_uom_qty": str(qty),
                        "room_id": str(room.id),
                    }
                ]
            }
        ),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    move = db.get(StockMove, uuid.UUID(created.json()["moves"][0]["id"]))
    move.room_id = None
    db.commit()
    return created.json()["id"]


def test_stock_issued_to_the_consumption_location_for_nobody_is_expensed(
    client, db, seeded_company, widget, inventory_admin_headers
):
    """Used up is where the goods went, not only who they were for: without
    it the gloves the lab takes for itself would wait in Stock Output for a
    customer invoice that never comes."""
    headers = inventory_admin_headers
    _received(client, headers, widget, 5)
    picking_id = _issued_for_nobody(client, db, seeded_company, headers, widget, 2)

    resp = _validate(client, headers, "deliveries", picking_id)
    assert resp.status_code == 200, resp.text
    lines = _entry_lines(db, _entry(db, resp.json()["picking"]).id)
    assert lines[EXPENSE] == (Decimal("20"), Decimal("0"))
    assert lines[VALUATION] == (Decimal("0"), Decimal("20"))
    assert OUTPUT not in lines

    # And it comes back the same way: returned from Consumption, not Customers.
    back = _returned(client, headers, "deliveries", picking_id)
    lines = _entry_lines(db, _entry(db, back).id)
    assert lines[VALUATION] == (Decimal("20"), Decimal("0"))
    assert lines[EXPENSE] == (Decimal("0"), Decimal("20"))


def test_a_vendor_return_reverses_the_receipt_through_stock_input(
    client, db, widget, inventory_admin_headers
):
    headers = inventory_admin_headers
    receipt = _received(client, headers, widget, 4)

    back = _returned(client, headers, "receipts", receipt["id"])

    lines = _entry_lines(db, _entry(db, back).id)
    assert lines[INPUT] == (Decimal("40"), Decimal("0"))
    assert lines[VALUATION] == (Decimal("0"), Decimal("40"))
    assert OUTPUT not in lines


def test_a_customer_return_reverses_the_delivery_through_stock_output(
    client, db, widget, inventory_admin_headers
):
    headers = inventory_admin_headers
    _received(client, headers, widget, 5)
    delivery = _delivered(client, headers, widget, 3)

    back = _returned(client, headers, "deliveries", delivery["id"])

    lines = _entry_lines(db, _entry(db, back).id)
    assert lines[VALUATION] == (Decimal("30"), Decimal("0"))
    assert lines[OUTPUT] == (Decimal("0"), Decimal("30"))
    assert INPUT not in lines


def test_stock_brought_back_from_a_room_reverses_the_expense(
    client, db, seeded_company, widget, inventory_admin_headers
):
    headers = inventory_admin_headers
    _received(client, headers, widget, 5)
    room = _room(db, seeded_company.id)
    issue = _delivered(client, headers, widget, 2, room_id=str(room.id))

    back = _returned(client, headers, "deliveries", issue["id"])

    lines = _entry_lines(db, _entry(db, back).id)
    assert lines[VALUATION] == (Decimal("20"), Decimal("0"))
    assert lines[EXPENSE] == (Decimal("0"), Decimal("20"))


def test_a_vendor_return_before_any_bill_leaves_nothing_outstanding(
    client, db, seeded_company, widget, inventory_admin_headers
):
    """Returned before any bill: Stock Input is back at zero, so neither the
    receipt nor its return is waiting on paperwork — the return simply came
    off what was still to bill."""
    from api.v1.inventory.settlement import outstanding_rows

    headers = inventory_admin_headers
    receipt = _received(client, headers, widget, 4)
    back = _returned(client, headers, "receipts", receipt["id"])

    listed = {str(row["picking_id"]) for row in outstanding_rows(db, seeded_company.id)}
    assert receipt["id"] not in listed
    assert back["id"] not in listed


def test_a_part_return_before_billing_leaves_only_the_rest_to_bill(
    client, db, seeded_company, widget, inventory_admin_headers
):
    from api.v1.inventory.settlement import outstanding_rows

    headers = inventory_admin_headers
    receipt = _received(client, headers, widget, 10)
    created = client.post(
        f"/inventory/receipts/{receipt['id']}/return", json={}, headers=headers
    ).json()
    line = created["moves"][0]["move_lines"][0]
    client.patch(
        f"/inventory/deliveries/{created['id']}/moves/{created['moves'][0]['id']}",
        json={"product_uom_qty": "3"},
        headers=headers,
    )
    client.patch(
        f"/inventory/deliveries/{created['id']}/lines/{line['id']}",
        json={"qty_done": "3"},
        headers=headers,
    )
    assert _validate(client, headers, "deliveries", created["id"]).status_code == 200

    rows = {
        str(row["picking_id"]): row
        for row in outstanding_rows(db, seeded_company.id)
        if str(row["picking_id"]) in (receipt["id"], created["id"])
    }
    assert set(rows) == {receipt["id"]}
    assert rows[receipt["id"]]["quantity_outstanding"] == Decimal("7")
    assert rows[receipt["id"]]["value_outstanding"] == Decimal("70")


def test_a_bill_cannot_settle_a_return(
    client, db, seeded_company, widget, inventory_admin_headers
):
    """What a return leaves is owed back to us: a credit note settles it."""
    from fastapi import HTTPException

    from api.v1.inventory.settlement import assert_settleable

    headers = inventory_admin_headers
    receipt = _received(client, headers, widget, 4)
    back = _returned(client, headers, "receipts", receipt["id"])
    return_move_id = uuid.UUID(back["moves"][0]["id"])

    with pytest.raises(HTTPException) as refused:
        assert_settleable(db, seeded_company.id, return_move_id, Decimal("1"))
    assert refused.value.status_code == 422
    assert "is a return. A credit note settles it" in refused.value.detail
