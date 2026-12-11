"""Draining Stock Input and Stock Output (NAP-141 / S4).

The half of the cycle NAP-139 and NAP-140 deliberately left out. Goods moving
puts value into two clearing accounts; the paperwork arriving is what takes it
back out, and these tests are what prove it actually reaches zero.

Uses a platform super-admin because the flow genuinely spans two modules —
receiving stock and posting a bill — and the point here is the accounting, not
the permission matrix (which each module tests on its own).
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from api.v1.accounting.models import (
    Account,
    AccountMoveLine,
    InvoiceStatus,
    Journal,
    JournalType,
    StockSettlement,
)
from api.v1.accounting.seed import seed_accounting_defaults
from api.v1.inventory.models import (
    PickingTypeCode,
    StockLocation,
    StockPickingType,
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

VALUATION = "1210"
INPUT = "1220"
OUTPUT = "1230"
EXPENSE = "5000"
PRICE_DIFF = "5050"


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
def journals(db, seeded_company, valued_category):
    """Sales and purchase journals owned by this test file.

    Deliberately not the seeded ones: the accounting suite shares this tenant
    and creates journals of its own, so ``.first()`` can hand back one wired to
    different default accounts — which quietly lands the AR or AP leg on an
    account these tests are measuring. Owning the journals makes every delta
    here mean exactly what it says.
    """
    made = {}
    for jtype, code, debit, credit in (
        (JournalType.sales, "S141", "1100", "4000"),
        (JournalType.purchase, "P141", EXPENSE, "2000"),
    ):
        journal = Journal(
            company_id=seeded_company.id,
            name=f"NAP-141 {jtype.value}",
            # 6 hex chars, not 3: this fixture runs once per test in a file of
            # ~26, all against the same tenant, and the constraint is
            # (company_id, code). A 3-char suffix is 4096 values, which collides
            # about 8% of the time per prefix — the resulting UniqueViolation
            # poisons the session and cascades into every later test.
            # Journal.code is String(10) and the prefix is 4, so 6 is the widest
            # that fits.
            code=f"{code}{uuid.uuid4().hex[:6]}",
            type=jtype,
            default_debit_account_id=_account(db, seeded_company.id, debit).id,
            default_credit_account_id=_account(db, seeded_company.id, credit).id,
        )
        db.add(journal)
        made[jtype] = journal
    db.commit()
    return made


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


def _product(db, company_id, uom, category, *, cost="10", is_storable=True):
    template = ProductTemplate(
        company_id=company_id,
        name=f"P {uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=is_storable,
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
        standard_price=Decimal(cost),
        default_code=f"SKU{uuid.uuid4().hex[:4]}",
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def widget(db, seeded_company, uom, valued_category):
    return _product(db, seeded_company.id, uom, valued_category)


@pytest.fixture
def vendor(db, seeded_company):
    from api.v1.partners.models import Partner, PartnerType

    row = Partner(
        company_id=seeded_company.id,
        partner_type=PartnerType.company,
        name=f"Vendor {uuid.uuid4().hex[:5]}",
        is_vendor=True,
        is_customer=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _loc(db, company_id, path):
    return (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name=path)
        .first()
    )


@pytest.fixture
def input_loc(db, seeded_company, seeded_inventory):
    return _loc(db, seeded_company.id, "WH/Input")


@pytest.fixture
def internal_type(db, seeded_company, seeded_inventory, input_loc):
    """An internal operation type for the seeded warehouse, Input → Stock.

    The seed lays down incoming and outgoing types only, so an internal one is
    minted here — with a fresh sequence code per test, because this module's
    tenant is shared and not rolled back between tests and the uniqueness
    constraint is per warehouse (the NAP-157 pattern).
    """
    code = f"I{uuid.uuid4().hex[:6].upper()}"
    row = StockPickingType(
        company_id=seeded_company.id,
        name=f"Internal {uuid.uuid4().hex[:6]}",
        code=PickingTypeCode.internal,
        sequence=3,
        sequence_code=code,
        warehouse_id=seeded_inventory.id,
        default_location_src_id=input_loc.id,
        default_location_dest_id=_loc(db, seeded_company.id, "WH/Stock").id,
        sequence_id=picking_type_sequence_id(db, seeded_company.id, code),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


# ── Helpers ──────────────────────────────────────────────────────────────────


def _receive(
    client,
    headers,
    product_id,
    qty,
    *,
    cost=None,
    partner_id=None,
    location_dest_id=None,
):
    """Create and validate a receipt; return its single stock move id."""
    move = {"product_id": str(product_id), "product_uom_qty": str(qty)}
    if cost is not None:
        move["unit_cost"] = str(cost)
    body = {"moves": [move]}
    if partner_id:
        body["partner_id"] = str(partner_id)
    if location_dest_id:
        body["location_dest_id"] = str(location_dest_id)

    receipt = client.post(
        "/inventory/receipts", json=with_counterparty(body), headers=headers
    )
    assert receipt.status_code == 201, receipt.text
    picking = receipt.json()

    done = client.post(
        f"/inventory/receipts/{picking['id']}/validate", json={}, headers=headers
    )
    assert done.status_code == 200, done.text
    return done.json()["picking"]["moves"][0]["id"], picking["id"]


def _deliver(client, headers, product_id, qty, *, partner_id=None):
    body = {"moves": [{"product_id": str(product_id), "product_uom_qty": str(qty)}]}
    if partner_id:
        body["partner_id"] = str(partner_id)
    delivery = client.post(
        "/inventory/deliveries", json=with_counterparty(body), headers=headers
    )
    assert delivery.status_code == 201, delivery.text

    done = client.post(
        f"/inventory/deliveries/{delivery.json()['id']}/validate",
        json={},
        headers=headers,
    )
    assert done.status_code == 200, done.text
    return done.json()["picking"]["moves"][0]["id"]


def _bill(client, journals, headers, vendor, lines):
    journal = journals[JournalType.purchase]
    resp = client.post(
        "/accounting/bills",
        json={
            "partner_id": str(vendor.id),
            "journal_id": str(journal.id),
            "date": date.today().isoformat(),
            "lines": lines,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _post_bill(client, headers, bill_id):
    return client.post(f"/accounting/bills/{bill_id}/post", headers=headers)


def _account_balance(db, company_id, code):
    """Debits minus credits on one account."""
    from sqlalchemy import func

    account = _account(db, company_id, code)
    debit, credit = (
        db.query(
            func.coalesce(func.sum(AccountMoveLine.debit), 0),
            func.coalesce(func.sum(AccountMoveLine.credit), 0),
        )
        .filter(
            AccountMoveLine.company_id == company_id,
            AccountMoveLine.account_id == account.id,
        )
        .one()
    )
    return Decimal(str(debit)) - Decimal(str(credit))


# ── Stock Input clears ───────────────────────────────────────────────────────


def test_billing_everything_returns_stock_input_to_zero(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    """AC — receive 10 at 10 (Input 100), bill all 10 at 10, Input back to zero."""
    before = _account_balance(db, seeded_company.id, INPUT)
    move_id, _ = _receive(
        client, admin_auth_headers, widget.id, 10, cost=10, partner_id=vendor.id
    )
    assert _account_balance(db, seeded_company.id, INPUT) - before == Decimal("-100")

    bill = _bill(
        client,
        journals,
        admin_auth_headers,
        vendor,
        [
            {
                "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                "product_id": str(widget.id),
                "description": "Widgets",
                "quantity": "10",
                "price_unit": "10",
                "settlements": [{"stock_move_id": move_id, "quantity": "10"}],
            }
        ],
    )
    resp = _post_bill(client, admin_auth_headers, bill["id"])
    assert resp.status_code == 200, resp.text

    assert _account_balance(db, seeded_company.id, INPUT) == before


def test_partial_billing_leaves_the_remainder_outstanding(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    """AC — bill only 6 of 10 and 40 is left, attributed to that vendor."""
    before = _account_balance(db, seeded_company.id, INPUT)
    move_id, _ = _receive(
        client, admin_auth_headers, widget.id, 10, cost=10, partner_id=vendor.id
    )

    bill = _bill(
        client,
        journals,
        admin_auth_headers,
        vendor,
        [
            {
                "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                "product_id": str(widget.id),
                "description": "Widgets",
                "quantity": "6",
                "price_unit": "10",
                "settlements": [{"stock_move_id": move_id, "quantity": "6"}],
            }
        ],
    )
    _post_bill(client, admin_auth_headers, bill["id"])

    assert _account_balance(db, seeded_company.id, INPUT) - before == Decimal("-40")

    report = client.get(
        "/inventory/valuation/reconciliation", headers=admin_auth_headers
    ).json()
    row = next(r for r in report["lines"] if r["stock_move_id"] == move_id)
    assert Decimal(row["quantity_outstanding"]) == Decimal("4")
    assert Decimal(row["value_outstanding"]) == Decimal("40")
    assert row["partner_name"] == vendor.name
    assert row["kind"] == "input"


def test_a_receipt_can_be_billed_across_several_bills(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    """AC — settlement spans documents in either direction."""
    before = _account_balance(db, seeded_company.id, INPUT)
    move_id, _ = _receive(
        client, admin_auth_headers, widget.id, 10, cost=10, partner_id=vendor.id
    )

    for qty in ("6", "4"):
        bill = _bill(
            client,
            journals,
            admin_auth_headers,
            vendor,
            [
                {
                    "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                    "description": "Widgets",
                    "quantity": qty,
                    "price_unit": "10",
                    "settlements": [{"stock_move_id": move_id, "quantity": qty}],
                }
            ],
        )
        assert _post_bill(client, admin_auth_headers, bill["id"]).status_code == 200

    assert _account_balance(db, seeded_company.id, INPUT) == before


def test_one_bill_can_cover_two_receipts(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    """AC — both receipts' Input balances are reduced correctly."""
    before = _account_balance(db, seeded_company.id, INPUT)
    first, _ = _receive(
        client, admin_auth_headers, widget.id, 3, cost=10, partner_id=vendor.id
    )
    second, _ = _receive(
        client, admin_auth_headers, widget.id, 7, cost=10, partner_id=vendor.id
    )

    bill = _bill(
        client,
        journals,
        admin_auth_headers,
        vendor,
        [
            {
                "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                "description": "Widgets",
                "quantity": "10",
                "price_unit": "10",
                "settlements": [
                    {"stock_move_id": first, "quantity": "3"},
                    {"stock_move_id": second, "quantity": "7"},
                ],
            }
        ],
    )
    assert _post_bill(client, admin_auth_headers, bill["id"]).status_code == 200
    assert _account_balance(db, seeded_company.id, INPUT) == before


# ── Price differences ────────────────────────────────────────────────────────


def test_a_dearer_bill_posts_the_variance_and_leaves_valuation_alone(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    """AC — receipt capitalised at 10, billed at 12: the 20 goes to price
    difference and stock valuation does not move."""
    move_id, _ = _receive(
        client, admin_auth_headers, widget.id, 10, cost=10, partner_id=vendor.id
    )
    valuation_before = _account_balance(db, seeded_company.id, VALUATION)
    variance_before = _account_balance(db, seeded_company.id, PRICE_DIFF)

    bill = _bill(
        client,
        journals,
        admin_auth_headers,
        vendor,
        [
            {
                "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                "description": "Widgets",
                "quantity": "10",
                "price_unit": "12",
                "settlements": [{"stock_move_id": move_id, "quantity": "10"}],
            }
        ],
    )
    assert _post_bill(client, admin_auth_headers, bill["id"]).status_code == 200

    assert _account_balance(db, seeded_company.id, PRICE_DIFF) - variance_before == (
        Decimal("20")
    )
    # The whole point: goods already valued at 10 stay valued at 10.
    assert _account_balance(db, seeded_company.id, VALUATION) == valuation_before


def test_a_cheaper_bill_posts_a_negative_variance(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    """A credit, not a negative debit — the check constraint would reject that."""
    move_id, _ = _receive(
        client, admin_auth_headers, widget.id, 10, cost=10, partner_id=vendor.id
    )
    variance_before = _account_balance(db, seeded_company.id, PRICE_DIFF)

    bill = _bill(
        client,
        journals,
        admin_auth_headers,
        vendor,
        [
            {
                "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                "description": "Widgets",
                "quantity": "10",
                "price_unit": "8",
                "settlements": [{"stock_move_id": move_id, "quantity": "10"}],
            }
        ],
    )
    resp = _post_bill(client, admin_auth_headers, bill["id"])
    assert resp.status_code == 200, resp.text

    assert _account_balance(db, seeded_company.id, PRICE_DIFF) - variance_before == (
        Decimal("-20")
    )


# ── Stock Output clears ──────────────────────────────────────────────────────


def test_invoicing_a_delivery_moves_output_to_cost_of_sales(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    """AC — a customer invoice credits Stock Output; the cost reaches the P&L
    alongside the revenue that earned it."""
    _receive(client, admin_auth_headers, widget.id, 10, cost=10)
    move_id = _deliver(client, admin_auth_headers, widget.id, 4, partner_id=vendor.id)

    output_before = _account_balance(db, seeded_company.id, OUTPUT)
    expense_before = _account_balance(db, seeded_company.id, EXPENSE)
    assert output_before != Decimal("0")  # the delivery parked cost there

    journal = journals[JournalType.sales]
    invoice = client.post(
        "/accounting/invoices",
        json={
            "partner_id": str(vendor.id),
            "journal_id": str(journal.id),
            "date": date.today().isoformat(),
            "lines": [
                {
                    "account_id": str(_account(db, seeded_company.id, "4000").id),
                    "description": "Widgets sold",
                    "quantity": "4",
                    "price_unit": "25",
                    "settlements": [{"stock_move_id": move_id, "quantity": "4"}],
                }
            ],
        },
        headers=admin_auth_headers,
    )
    assert invoice.status_code == 201, invoice.text

    resp = client.post(
        f"/accounting/invoices/{invoice.json()['id']}/post", headers=admin_auth_headers
    )
    assert resp.status_code == 200, resp.text

    # 4 × 10 leaves Output and lands in cost of goods sold.
    assert _account_balance(db, seeded_company.id, OUTPUT) - output_before == (
        Decimal("-40")
    )
    assert _account_balance(db, seeded_company.id, EXPENSE) - expense_before == (
        Decimal("40")
    )


# ── Documents with no stock link ─────────────────────────────────────────────


def test_an_unlinked_bill_posts_exactly_as_before(
    client, db, seeded_company, admin_auth_headers, journals, vendor
):
    """AC — no stock link, no change to the entry."""
    input_before = _account_balance(db, seeded_company.id, INPUT)
    expense_before = _account_balance(db, seeded_company.id, EXPENSE)

    bill = _bill(
        client,
        journals,
        admin_auth_headers,
        vendor,
        [
            {
                "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                "description": "Consulting",
                "quantity": "1",
                "price_unit": "500",
            }
        ],
    )
    assert _post_bill(client, admin_auth_headers, bill["id"]).status_code == 200

    assert _account_balance(db, seeded_company.id, INPUT) == input_before
    assert _account_balance(db, seeded_company.id, EXPENSE) - expense_before == (
        Decimal("500")
    )


def test_a_bill_for_an_unvalued_product_posts_to_expense(
    client, db, seeded_company, uom, admin_auth_headers, journals, vendor
):
    """Edge case — the category never enabled valuation, so no Input exists."""
    plain = ProductCategory(
        company_id=seeded_company.id, name=f"Plain {uuid.uuid4().hex[:5]}"
    )
    db.add(plain)
    db.commit()
    product = _product(db, seeded_company.id, uom, plain)

    move_id, _ = _receive(client, admin_auth_headers, product.id, 5, cost=10)
    expense_before = _account_balance(db, seeded_company.id, EXPENSE)

    bill = _bill(
        client,
        journals,
        admin_auth_headers,
        vendor,
        [
            {
                "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                "description": "Unvalued goods",
                "quantity": "5",
                "price_unit": "10",
                "settlements": [{"stock_move_id": move_id, "quantity": "5"}],
            }
        ],
    )
    assert _post_bill(client, admin_auth_headers, bill["id"]).status_code == 200
    assert _account_balance(db, seeded_company.id, EXPENSE) - expense_before == (
        Decimal("50")
    )


# ── Validation ───────────────────────────────────────────────────────────────


def test_over_billing_is_blocked_and_names_the_transfer(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    """Edge case — billing more than was received is refused, usefully."""
    move_id, picking_id = _receive(client, admin_auth_headers, widget.id, 5, cost=10)

    journal = journals[JournalType.purchase]
    resp = client.post(
        "/accounting/bills",
        json={
            "partner_id": str(vendor.id),
            "journal_id": str(journal.id),
            "date": date.today().isoformat(),
            "lines": [
                {
                    "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                    "description": "Too many",
                    "quantity": "9",
                    "price_unit": "10",
                    "settlements": [{"stock_move_id": move_id, "quantity": "9"}],
                }
            ],
        },
        headers=admin_auth_headers,
    )
    assert resp.status_code == 422, resp.text
    receipt = client.get(
        f"/inventory/receipts/{picking_id}", headers=admin_auth_headers
    ).json()
    assert receipt["name"] in resp.json()["message"]


def test_a_stock_move_this_tenant_does_not_own_is_404(
    client, db, seeded_company, admin_auth_headers, journals, vendor
):
    """AC — a receipt in another tenant simply doesn't exist here.

    An id this company doesn't own is the whole test; the lookup filters on
    company_id, so a random id and another tenant's id take the same path.
    """
    journal = journals[JournalType.purchase]
    resp = client.post(
        "/accounting/bills",
        json={
            "partner_id": str(vendor.id),
            "journal_id": str(journal.id),
            "date": date.today().isoformat(),
            "lines": [
                {
                    "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                    "description": "Theirs",
                    "quantity": "1",
                    "price_unit": "10",
                    "settlements": [
                        {"stock_move_id": str(uuid.uuid4()), "quantity": "1"}
                    ],
                }
            ],
        },
        headers=admin_auth_headers,
    )
    assert resp.status_code == 404, resp.text


# ── The report ───────────────────────────────────────────────────────────────


def test_the_report_empties_once_everything_is_settled(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    """AC — fully billed means an empty report and a zero balance."""
    move_id, _ = _receive(
        client, admin_auth_headers, widget.id, 4, cost=10, partner_id=vendor.id
    )

    outstanding = client.get(
        "/inventory/valuation/reconciliation", headers=admin_auth_headers
    ).json()
    assert any(r["stock_move_id"] == move_id for r in outstanding["lines"])

    bill = _bill(
        client,
        journals,
        admin_auth_headers,
        vendor,
        [
            {
                "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                "description": "Widgets",
                "quantity": "4",
                "price_unit": "10",
                "settlements": [{"stock_move_id": move_id, "quantity": "4"}],
            }
        ],
    )
    _post_bill(client, admin_auth_headers, bill["id"])

    after = client.get(
        "/inventory/valuation/reconciliation", headers=admin_auth_headers
    ).json()
    assert all(r["stock_move_id"] != move_id for r in after["lines"])


def test_an_internal_transfer_is_never_outstanding_stock_output(
    client,
    db,
    seeded_company,
    admin_auth_headers,
    journals,
    widget,
    vendor,
    internal_type,
    input_loc,
):
    """NAP-160 — a put-away must not read as Stock Output awaiting an invoice.

    An internal transfer posts no journal entry, so it puts nothing into Stock
    Output and nothing could ever clear it. The regression classified every
    non-incoming picking as ``output``, which made each put-away add phantom
    outstanding value that no paperwork could settle and that grew with every
    transfer.

    Asserted as a delta and as the transfer's absence, not as a global zero:
    this module's tenant is shared and not rolled back between tests, so other
    tests leave genuine unsettled deliveries behind. The claim is that this
    transfer contributes nothing and that no line names it.
    """

    def report():
        resp = client.get(
            "/inventory/valuation/reconciliation", headers=admin_auth_headers
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    output_before = Decimal(report()["output_total"])

    # Receive into WH/Input, then put away to WH/Stock — the walkthrough's shape.
    move_id, _ = _receive(
        client,
        admin_auth_headers,
        widget.id,
        10,
        cost=10,
        partner_id=vendor.id,
        location_dest_id=input_loc.id,
    )

    # The receipt itself must still be listed: the filter excludes internal
    # pickings, not everything that isn't outgoing.
    opened = next(r for r in report()["lines"] if r["stock_move_id"] == move_id)
    assert opened["kind"] == "input"

    # A partner on the transfer deliberately: it is allowed (NAP-138) and it is
    # what would otherwise let the invoice picker offer the transfer too.
    created = client.post(
        "/inventory/internal-transfers",
        json={
            "picking_type_id": str(internal_type.id),
            "partner_id": str(vendor.id),
            "moves": [{"product_id": str(widget.id), "product_uom_qty": "10"}],
        },
        headers=admin_auth_headers,
    )
    assert created.status_code == 201, created.text
    transfer = created.json()

    done = client.post(
        f"/inventory/internal-transfers/{transfer['id']}/validate",
        json={},
        headers=admin_auth_headers,
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "done"
    # The premise: no entry, so no Stock Output balance to report.
    assert done.json()["picking"]["account_move_id"] is None

    # Bill the receipt in full. Stock Input is now settled, so the transfer is
    # the only movement left that the report could wrongly pick up.
    bill = _bill(
        client,
        journals,
        admin_auth_headers,
        vendor,
        [
            {
                "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                "description": "Widgets",
                "quantity": "10",
                "price_unit": "10",
                "settlements": [{"stock_move_id": move_id, "quantity": "10"}],
            }
        ],
    )
    assert _post_bill(client, admin_auth_headers, bill["id"]).status_code == 200

    after = report()
    assert Decimal(after["output_total"]) == output_before
    assert all(r["stock_move_id"] != move_id for r in after["lines"])
    assert all(r["picking_id"] != transfer["id"] for r in after["lines"])
    assert all(r["picking_name"] != transfer["name"] for r in after["lines"])

    # Same data source, so the invoice picker cannot offer it either.
    offered = client.get(
        f"/inventory/valuation/settleable?partner_id={vendor.id}&kind=output",
        headers=admin_auth_headers,
    )
    assert offered.status_code == 200, offered.text
    assert all(r["picking_id"] != transfer["id"] for r in offered.json())


def test_the_report_groups_by_partner(
    client, db, seeded_company, admin_auth_headers, widget, vendor
):
    _receive(client, admin_auth_headers, widget.id, 2, cost=10, partner_id=vendor.id)

    report = client.get(
        "/inventory/valuation/reconciliation", headers=admin_auth_headers
    ).json()
    row = next(r for r in report["by_partner"] if r["partner_name"] == vendor.name)
    assert Decimal(row["input_value"]) >= Decimal("20")


def test_settlements_are_stored_against_the_line(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    move_id, _ = _receive(client, admin_auth_headers, widget.id, 5, cost=10)
    bill = _bill(
        client,
        journals,
        admin_auth_headers,
        vendor,
        [
            {
                "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                "product_id": str(widget.id),
                "description": "Widgets",
                "quantity": "5",
                "price_unit": "10",
                "settlements": [{"stock_move_id": move_id, "quantity": "5"}],
            }
        ],
    )
    line_id = bill["lines"][0]["id"]
    rows = db.query(StockSettlement).filter_by(invoice_line_id=uuid.UUID(line_id)).all()
    assert len(rows) == 1
    assert Decimal(str(rows[0].quantity)) == Decimal("5")
    assert bill["lines"][0]["product_id"] == str(widget.id)
    assert bill["status"] == InvoiceStatus.draft.value


# ── The picker's data source ─────────────────────────────────────────────────


def test_settleable_lists_only_this_vendors_open_receipts(
    client, db, seeded_company, uom, valued_category, admin_auth_headers, vendor, widget
):
    """What the bill form offers: this partner's, this side, still outstanding."""
    from api.v1.partners.models import Partner, PartnerType

    other = Partner(
        company_id=seeded_company.id,
        partner_type=PartnerType.company,
        name=f"Other {uuid.uuid4().hex[:5]}",
        is_vendor=True,
    )
    db.add(other)
    db.commit()

    mine, _ = _receive(
        client, admin_auth_headers, widget.id, 5, cost=10, partner_id=vendor.id
    )
    theirs, _ = _receive(
        client, admin_auth_headers, widget.id, 5, cost=10, partner_id=other.id
    )

    resp = client.get(
        f"/inventory/valuation/settleable?partner_id={vendor.id}&kind=input",
        headers=admin_auth_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = {r["stock_move_id"] for r in resp.json()}
    assert mine in ids
    assert theirs not in ids


def test_settleable_drops_a_receipt_once_it_is_billed(
    client, db, seeded_company, admin_auth_headers, journals, vendor, widget
):
    """A fully settled transfer can't be offered again."""
    move_id, _ = _receive(
        client, admin_auth_headers, widget.id, 5, cost=10, partner_id=vendor.id
    )

    def offered():
        resp = client.get(
            f"/inventory/valuation/settleable?partner_id={vendor.id}&kind=input",
            headers=admin_auth_headers,
        )
        return {r["stock_move_id"] for r in resp.json()}

    assert move_id in offered()

    bill = _bill(
        client,
        journals,
        admin_auth_headers,
        vendor,
        [
            {
                "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                "description": "Widgets",
                "quantity": "5",
                "price_unit": "10",
                "settlements": [{"stock_move_id": move_id, "quantity": "5"}],
            }
        ],
    )
    _post_bill(client, admin_auth_headers, bill["id"])

    assert move_id not in offered()


def test_settleable_separates_the_two_sides(client, admin_auth_headers, vendor, widget):
    """A bill is never offered a delivery, and vice versa."""
    _receive(client, admin_auth_headers, widget.id, 6, cost=10, partner_id=vendor.id)
    _deliver(client, admin_auth_headers, widget.id, 2, partner_id=vendor.id)

    inputs = client.get(
        f"/inventory/valuation/settleable?partner_id={vendor.id}&kind=input",
        headers=admin_auth_headers,
    ).json()
    outputs = client.get(
        f"/inventory/valuation/settleable?partner_id={vendor.id}&kind=output",
        headers=admin_auth_headers,
    ).json()

    assert all(r["kind"] == "input" for r in inputs)
    assert all(r["kind"] == "output" for r in outputs)
    assert inputs and outputs


def test_stock_consumed_by_a_study_is_never_outstanding_stock_output(
    client,
    db,
    seeded_company,
    admin_auth_headers,
    journals,
    widget,
    vendor,
):
    """NAP-213 — an issue to a study must not read as an unbillable sale.

    The sibling of the internal-transfer case above, and the reason that one is
    worth re-reading. An issue rides on an ordinary *outgoing* picking so that
    reservations, ledger posting and the Deliveries board all work unchanged —
    but ``kind_of_code`` maps outgoing to "output", which means stock awaiting a
    customer invoice. Nothing is ever coming to settle consumed stock, so
    without the exclusion every study issue would add outstanding value that
    grows forever and that no paperwork can clear.

    Reverting either ``StockMove.study_id.is_(None)`` or
    ``StockMove.room_id.is_(None)`` in ``settlement.outstanding_rows`` makes
    this fail: the issued move reappears in ``lines``.

    Asserted as absence plus the presence of an ordinary delivery, not as a
    global zero — this module's tenant is shared and other tests leave genuine
    unsettled deliveries behind.
    """
    from api.v1.study_radar.models import Study

    study = Study(
        company_id=seeded_company.id,
        study_number=f"NAP-{uuid.uuid4().hex[:5]}",
        title="Toxicology, 28 day",
    )
    db.add(study)
    db.commit()
    db.refresh(study)

    def lines():
        resp = client.get(
            "/inventory/valuation/reconciliation", headers=admin_auth_headers
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["lines"]

    # Enough on the shelf for both shipments below. This tenant is shared and
    # earlier tests have drawn it down, so the stock is put there rather than
    # assumed — a delivery that cannot be filled 422s before it can be judged.
    _receive(client, admin_auth_headers, widget.id, 20, cost=10, partner_id=vendor.id)

    output_before = Decimal(
        client.get(
            "/inventory/valuation/reconciliation", headers=admin_auth_headers
        ).json()["output_total"]
    )

    # An ordinary delivery to a customer: genuinely awaiting an invoice.
    sold_move = _deliver(client, admin_auth_headers, widget.id, 4, partner_id=vendor.id)

    # The same product, same quantity, issued to a study instead.
    issued = client.post(
        "/inventory/deliveries",
        json={
            "moves": [
                {
                    "product_id": str(widget.id),
                    "product_uom_qty": "4",
                    "study_id": str(study.id),
                }
            ]
        },
        headers=admin_auth_headers,
    )
    assert issued.status_code == 201, issued.text
    issued_move = issued.json()["moves"][0]["id"]
    assert issued.json()["moves"][0]["study_id"] == str(study.id)

    done = client.post(
        f"/inventory/deliveries/{issued.json()['id']}/validate",
        json={},
        headers=admin_auth_headers,
    )
    assert done.status_code == 200, done.text

    reported = {r["stock_move_id"] for r in lines()}

    # The control. Without it, "the issue is absent" would also pass against a
    # report that had stopped listing anything at all.
    assert sold_move in reported
    assert issued_move not in reported

    # And it contributes nothing to the balance, not merely no line of its own.
    output_after = Decimal(
        client.get(
            "/inventory/valuation/reconciliation", headers=admin_auth_headers
        ).json()["output_total"]
    )
    sold_only = Decimal(
        next(r for r in lines() if r["stock_move_id"] == sold_move)["value_outstanding"]
    )
    assert output_after - output_before == sold_only


def test_stock_issued_to_consumption_for_nobody_is_never_outstanding_either(
    client, db, admin_auth_headers, journals, widget, vendor
):
    """An item request with no study is issued to the Consumption location
    naming nobody (supply_ordering/stock_link.py). Excluding only study and
    room lines would let it wait in Stock Output for an invoice forever.
    Reading consumption by attribution alone in ``transfer_rule`` (instead of
    ``consumption.is_consumed``) makes this fail."""
    from api.v1.facility.models import Floor, Room
    from api.v1.inventory.models import StockMove

    _receive(client, admin_auth_headers, widget.id, 20, cost=10, partner_id=vendor.id)
    sold_move = _deliver(client, admin_auth_headers, widget.id, 3, partner_id=vendor.id)

    floor = Floor(company_id=widget.company_id, name=f"F {uuid.uuid4().hex[:4]}")
    db.add(floor)
    db.flush()
    room = Room(
        company_id=widget.company_id,
        name=f"R {uuid.uuid4().hex[:4]}",
        floor_id=floor.id,
        capacity=2,
    )
    db.add(room)
    db.commit()
    issued = client.post(
        "/inventory/deliveries",
        json={
            "moves": [
                {
                    "product_id": str(widget.id),
                    "product_uom_qty": "3",
                    "room_id": str(room.id),
                }
            ]
        },
        headers=admin_auth_headers,
    )
    assert issued.status_code == 201, issued.text
    issued_move = issued.json()["moves"][0]["id"]
    move = db.get(StockMove, uuid.UUID(issued_move))
    move.room_id = None
    db.commit()
    done = client.post(
        f"/inventory/deliveries/{issued.json()['id']}/validate",
        json={},
        headers=admin_auth_headers,
    )
    assert done.status_code == 200, done.text

    reported = {
        r["stock_move_id"]
        for r in client.get(
            "/inventory/valuation/reconciliation", headers=admin_auth_headers
        ).json()["lines"]
    }
    assert sold_move in reported
    assert issued_move not in reported


# ── The report, paged and filtered ───────────────────────────────────────────
# The screen was one long scroll of every outstanding line on both sides, with
# nothing to search or narrow by. Each view now asks for its own page under the
# same filters, so the side, the summary, the partners and the printout agree.


def _three_receipts(client, headers, widget, vendor):
    for qty in (1, 2, 3):
        _receive(client, headers, widget.id, qty, cost=10, partner_id=vendor.id)


def _get(client, headers, url):
    resp = client.get(url, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_one_side_is_paged_and_narrowed_to_a_partner(
    client, admin_auth_headers, widget, vendor
):
    _three_receipts(client, admin_auth_headers, widget, vendor)
    base = (
        f"/inventory/valuation/reconciliation/lines?kind=input&partner_id={vendor.id}"
    )

    first = _get(client, admin_auth_headers, f"{base}&size=2&page=1")
    second = _get(client, admin_auth_headers, f"{base}&size=2&page=2")

    assert first["total"] == 3
    assert len(first["items"]) == 2 and len(second["items"]) == 1
    assert all(row["partner_id"] == str(vendor.id) for row in first["items"])
    # Nothing on the other side for this vendor.
    output = _get(
        client,
        admin_auth_headers,
        f"/inventory/valuation/reconciliation/lines?kind=output&partner_id={vendor.id}",
    )
    assert output["total"] == 0


def test_largest_value_first_when_asked(client, admin_auth_headers, widget, vendor):
    _three_receipts(client, admin_auth_headers, widget, vendor)

    page = _get(
        client,
        admin_auth_headers,
        f"/inventory/valuation/reconciliation/lines?kind=input"
        f"&partner_id={vendor.id}&sort=value",
    )

    values = [Decimal(r["value_outstanding"]) for r in page["items"]]
    assert values == [Decimal("30"), Decimal("20"), Decimal("10")]


def test_search_matches_the_partner_and_the_product(
    client, db, admin_auth_headers, widget, vendor
):
    _three_receipts(client, admin_auth_headers, widget, vendor)
    product_name = (
        db.query(ProductTemplate).filter_by(id=widget.product_tmpl_id).one().name
    )

    by_partner = _get(
        client,
        admin_auth_headers,
        f"/inventory/valuation/reconciliation/lines?kind=input&q={vendor.name}",
    )
    by_product = _get(
        client,
        admin_auth_headers,
        f"/inventory/valuation/reconciliation/lines?kind=input&q={product_name}",
    )

    assert by_partner["total"] == 3
    assert by_product["total"] == 3


def test_age_leaves_out_what_moved_today(client, admin_auth_headers, widget, vendor):
    _three_receipts(client, admin_auth_headers, widget, vendor)

    page = _get(
        client,
        admin_auth_headers,
        f"/inventory/valuation/reconciliation/lines?kind=input"
        f"&partner_id={vendor.id}&min_age_days=30",
    )

    assert page["total"] == 0


def test_the_summary_and_the_partners_follow_the_same_filters(
    client, admin_auth_headers, widget, vendor
):
    _three_receipts(client, admin_auth_headers, widget, vendor)

    summary = _get(
        client,
        admin_auth_headers,
        f"/inventory/valuation/reconciliation/summary?partner_id={vendor.id}",
    )
    partners = _get(
        client,
        admin_auth_headers,
        f"/inventory/valuation/reconciliation/partners?q={vendor.name}",
    )

    assert Decimal(summary["input_total"]) == Decimal("60")
    assert summary["input_lines"] == 3
    assert summary["output_lines"] == 0
    assert [p["partner_name"] for p in partners["items"]] == [vendor.name]
    row = partners["items"][0]
    assert Decimal(row["input_value"]) == Decimal("60")
    assert row["input_lines"] == 3
    assert row["oldest_age_days"] == 0


def test_the_printout_is_filtered_and_says_by_what(
    client, db, seeded_company, admin_auth_headers, widget, vendor
):
    from api.v1.inventory.report_contexts import reconciliation_pdf_ctx

    _three_receipts(client, admin_auth_headers, widget, vendor)

    ctx = reconciliation_pdf_ctx(
        db, company_id=seeded_company.id, kind="input", partner_id=vendor.id
    )
    resp = client.get(
        "/inventory/valuation/reconciliation/print",
        params={"kind": "input", "partner_id": str(vendor.id), "q": vendor.name},
        headers=admin_auth_headers,
    )

    assert len(ctx["items"]) == 3
    assert {f["label"]: f["value"] for f in ctx["meta"]["filters"]} == {
        "Side": "Stock Input (received, not billed)",
        "Partner": vendor.name,
    }
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/pdf")


# ── Credit notes settle returns ──────────────────────────────────────────────


def _return_all(client, headers, kind, picking_id):
    """Raise the return of a validated transfer, validate it, and give back the
    return's own stock move id."""
    created = client.post(
        f"/inventory/{kind}/{picking_id}/return", json={}, headers=headers
    )
    assert created.status_code == 201, created.text
    back = "deliveries" if kind == "receipts" else "receipts"
    done = client.post(
        f"/inventory/{back}/{created.json()['id']}/validate", json={}, headers=headers
    )
    assert done.status_code == 200, done.text
    return done.json()["picking"]["moves"][0]["id"]


def _billed(client, db, company_id, journals, headers, vendor, move_id, qty):
    """Bill a receipt line in full, so a later return has something to credit."""
    bill = _bill(
        client,
        journals,
        headers,
        vendor,
        [
            {
                "account_id": str(_account(db, company_id, EXPENSE).id),
                "description": "Widgets",
                "quantity": str(qty),
                "price_unit": "10",
                "settlements": [{"stock_move_id": move_id, "quantity": str(qty)}],
            }
        ],
    )
    assert _post_bill(client, headers, bill["id"]).status_code == 200


def test_a_return_before_the_bill_needs_no_credit_note(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    """Sent back before the vendor billed: the return came off what was still
    to bill, Stock Input is already square, and a credit note for it would
    take Input below zero — so it is refused, and says why."""
    cid = seeded_company.id
    before = _account_balance(db, cid, INPUT)
    _, receipt_id = _receive(
        client, admin_auth_headers, widget.id, 5, cost=10, partner_id=vendor.id
    )
    return_move_id = _return_all(client, admin_auth_headers, "receipts", receipt_id)
    assert _account_balance(db, cid, INPUT) == before

    cn = _credit_note(
        client,
        admin_auth_headers,
        journals[JournalType.purchase],
        vendor,
        "in_refund",
        [
            {
                "account_id": str(_account(db, cid, EXPENSE).id),
                "description": "Widgets returned",
                "quantity": "5",
                "price_unit": "10",
                "settlements": [{"stock_move_id": return_move_id, "quantity": "5"}],
            }
        ],
    )

    assert cn.status_code == 422, cn.text
    assert "went back before the original was billed or invoiced" in cn.text


def _credit_note(client, headers, journal, partner, invoice_type, lines):
    resp = client.post(
        "/accounting/credit-notes",
        json={
            "partner_id": str(partner.id),
            "journal_id": str(journal.id),
            "date": date.today().isoformat(),
            "invoice_type": invoice_type,
            "lines": lines,
        },
        headers=headers,
    )
    return resp


def _post_credit_note(client, headers, credit_note_id):
    return client.post(
        f"/accounting/credit-notes/{credit_note_id}/post", headers=headers
    )


def test_a_vendor_credit_note_clears_a_return_out_of_stock_input(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    """Received, billed, then sent back: the return leaves Stock Input owed to
    us, and the vendor's credit note for it brings Input back to zero."""
    cid = seeded_company.id
    before = _account_balance(db, cid, INPUT)
    move_id, receipt_id = _receive(
        client, admin_auth_headers, widget.id, 10, cost=10, partner_id=vendor.id
    )
    bill = _bill(
        client,
        journals,
        admin_auth_headers,
        vendor,
        [
            {
                "account_id": str(_account(db, cid, EXPENSE).id),
                "description": "Widgets",
                "quantity": "10",
                "price_unit": "10",
                "settlements": [{"stock_move_id": move_id, "quantity": "10"}],
            }
        ],
    )
    assert _post_bill(client, admin_auth_headers, bill["id"]).status_code == 200

    return_move_id = _return_all(client, admin_auth_headers, "receipts", receipt_id)
    assert _account_balance(db, cid, INPUT) - before == Decimal("100")

    cn = _credit_note(
        client,
        admin_auth_headers,
        journals[JournalType.purchase],
        vendor,
        "in_refund",
        [
            {
                "account_id": str(_account(db, cid, EXPENSE).id),
                "description": "Widgets returned",
                "quantity": "10",
                "price_unit": "10",
                "settlements": [{"stock_move_id": return_move_id, "quantity": "10"}],
            }
        ],
    )
    assert cn.status_code == 201, cn.text
    resp = _post_credit_note(client, admin_auth_headers, cn.json()["id"])
    assert resp.status_code == 200, resp.text

    assert _account_balance(db, cid, INPUT) == before


def test_a_vendor_refunding_more_than_cost_posts_the_difference(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    cid = seeded_company.id
    input_before = _account_balance(db, cid, INPUT)
    diff_before = _account_balance(db, cid, PRICE_DIFF)
    move_id, receipt_id = _receive(
        client, admin_auth_headers, widget.id, 5, cost=10, partner_id=vendor.id
    )
    _billed(client, db, cid, journals, admin_auth_headers, vendor, move_id, 5)
    return_move_id = _return_all(client, admin_auth_headers, "receipts", receipt_id)

    cn = _credit_note(
        client,
        admin_auth_headers,
        journals[JournalType.purchase],
        vendor,
        "in_refund",
        [
            {
                "account_id": str(_account(db, cid, EXPENSE).id),
                "description": "Widgets returned",
                "quantity": "5",
                "price_unit": "12",
                "settlements": [{"stock_move_id": return_move_id, "quantity": "5"}],
            }
        ],
    )
    assert cn.status_code == 201, cn.text
    assert (
        _post_credit_note(client, admin_auth_headers, cn.json()["id"]).status_code
        == 200
    )

    # Received and returned at 10, refunded at 12: Input nets out, and the 10
    # extra lands on the price-difference account as a credit.
    assert _account_balance(db, cid, INPUT) == input_before
    assert _account_balance(db, cid, PRICE_DIFF) - diff_before == Decimal("-10")


def test_a_customer_credit_note_reverses_the_cost_of_sale(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    """Sold, invoiced, brought back: the customer return parks the cost back in
    Stock Output, and the credit note takes it off cost of goods sold."""
    cid = seeded_company.id
    _receive(client, admin_auth_headers, widget.id, 10, cost=10)
    delivery = client.post(
        "/inventory/deliveries",
        json=with_counterparty(
            {
                "partner_id": str(vendor.id),
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "4"}],
            }
        ),
        headers=admin_auth_headers,
    ).json()
    done = client.post(
        f"/inventory/deliveries/{delivery['id']}/validate",
        json={},
        headers=admin_auth_headers,
    )
    assert done.status_code == 200, done.text
    delivery_move_id = done.json()["picking"]["moves"][0]["id"]

    sales = journals[JournalType.sales]
    invoice = client.post(
        "/accounting/invoices",
        json={
            "partner_id": str(vendor.id),
            "journal_id": str(sales.id),
            "date": date.today().isoformat(),
            "lines": [
                {
                    "account_id": str(_account(db, cid, "4000").id),
                    "description": "Widgets sold",
                    "quantity": "4",
                    "price_unit": "25",
                    "settlements": [
                        {"stock_move_id": delivery_move_id, "quantity": "4"}
                    ],
                }
            ],
        },
        headers=admin_auth_headers,
    )
    assert invoice.status_code == 201, invoice.text
    assert (
        client.post(
            f"/accounting/invoices/{invoice.json()['id']}/post",
            headers=admin_auth_headers,
        ).status_code
        == 200
    )

    output_before = _account_balance(db, cid, OUTPUT)
    expense_before = _account_balance(db, cid, EXPENSE)
    return_move_id = _return_all(
        client, admin_auth_headers, "deliveries", delivery["id"]
    )
    assert _account_balance(db, cid, OUTPUT) - output_before == Decimal("-40")

    cn = _credit_note(
        client,
        admin_auth_headers,
        sales,
        vendor,
        "out_refund",
        [
            {
                "account_id": str(_account(db, cid, "4000").id),
                "description": "Widgets returned",
                "quantity": "4",
                "price_unit": "25",
                "settlements": [{"stock_move_id": return_move_id, "quantity": "4"}],
            }
        ],
    )
    assert cn.status_code == 201, cn.text
    assert (
        _post_credit_note(client, admin_auth_headers, cn.json()["id"]).status_code
        == 200
    )

    assert _account_balance(db, cid, OUTPUT) == output_before
    assert _account_balance(db, cid, EXPENSE) - expense_before == Decimal("-40")


def test_a_credit_note_cannot_settle_a_receipt(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    move_id, _ = _receive(
        client, admin_auth_headers, widget.id, 3, cost=10, partner_id=vendor.id
    )

    cn = _credit_note(
        client,
        admin_auth_headers,
        journals[JournalType.purchase],
        vendor,
        "in_refund",
        [
            {
                "account_id": str(_account(db, seeded_company.id, EXPENSE).id),
                "description": "Not a return",
                "quantity": "3",
                "price_unit": "10",
                "settlements": [{"stock_move_id": move_id, "quantity": "3"}],
            }
        ],
    )

    assert cn.status_code == 422, cn.text
    assert "is not a return" in cn.text


def test_returns_are_offered_to_credit_notes_only(
    client, db, seeded_company, admin_auth_headers, journals, widget, vendor
):
    receipt_move_id, receipt_id = _receive(
        client, admin_auth_headers, widget.id, 2, cost=10, partner_id=vendor.id
    )
    _billed(
        client,
        db,
        seeded_company.id,
        journals,
        admin_auth_headers,
        vendor,
        receipt_move_id,
        2,
    )
    return_move_id = _return_all(client, admin_auth_headers, "receipts", receipt_id)

    def offered(returns):
        resp = client.get(
            f"/inventory/valuation/settleable?partner_id={vendor.id}&kind=input"
            f"&returns={'true' if returns else 'false'}",
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200, resp.text
        return {row["stock_move_id"] for row in resp.json()}

    assert return_move_id in offered(True)
    assert receipt_move_id not in offered(True)
    assert return_move_id not in offered(False)


# ── Journal entries link back to stock ───────────────────────────────────────


def test_a_stock_entry_links_back_to_its_transfer(
    client, db, admin_auth_headers, widget, vendor
):
    _, receipt_id = _receive(
        client, admin_auth_headers, widget.id, 2, cost=10, partner_id=vendor.id
    )
    receipt = client.get(
        f"/inventory/receipts/{receipt_id}", headers=admin_auth_headers
    )
    entry_id = receipt.json()["account_move_id"]

    entry = client.get(
        f"/accounting/journal-entries/{entry_id}", headers=admin_auth_headers
    )

    assert entry.status_code == 200, entry.text
    assert entry.json()["document_type"] == "receipt"
    assert entry.json()["document_id"] == receipt_id


def test_journal_entries_filter_in_and_out_of_a_journal(
    client, db, seeded_company, admin_auth_headers, widget, vendor
):
    """The list's "Inventory Valuation" type picks stock postings out by their
    journal, and "Miscellaneous" leaves them out."""
    _receive(client, admin_auth_headers, widget.id, 1, cost=10, partner_id=vendor.id)
    stj = db.query(Journal).filter_by(company_id=seeded_company.id, code="STJ").one()

    def entries(**params):
        query = "&".join(f"{k}={v}" for k, v in params.items())
        resp = client.get(
            f"/accounting/journal-entries?size=100&{query}", headers=admin_auth_headers
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["items"]

    only_stock = entries(journal_id=stj.id)
    assert only_stock
    assert {row["journal_id"] for row in only_stock} == {str(stj.id)}
    assert all(
        row["journal_id"] != str(stj.id)
        for row in entries(move_type="misc", exclude_journal_id=stj.id)
    )
