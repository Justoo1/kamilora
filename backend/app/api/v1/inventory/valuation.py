"""Stock valuation configuration — cost method and the ledger accounts (NAP-139 / S2).

This file is *only* configuration. It decides what stock will post against
once NAP-140 starts posting; it posts nothing itself. Splitting the two is
deliberate — finance can review the account mapping before a single entry
reaches the books.

Two ideas carry it:

1. **The accounts hang off the category, not the product.** Odoo's placement.
   One setting covers a whole family of products instead of being retyped per
   item, and a product moved between categories simply follows its new one.
2. **Valuation is off until someone turns it on.** Off is the default at the
   column level, so a tenant that never opens this screen behaves exactly as it
   did before — that's the property that makes this safe to land mid-epic.

Where the money lands, once NAP-140 exists:

    Stock Valuation   asset      what's on the shelf right now
    Stock Input       clearing   goods received, not yet invoiced
    Stock Output      clearing   goods delivered, not yet invoiced
    Stock Expense     expense    cost of goods sold

The two clearing accounts are meant to drain back to zero; NAP-141 is what
drains them.

Four questions this story is expected to answer outright, so NAP-140 doesn't
have to guess:

* **Turning valuation on for a category whose products already hold stock.**
  It applies to subsequent moves only. History is never rewritten — bringing
  existing stock onto the balance sheet is an opening entry, which is a finance
  decision rather than a side effect of a checkbox.
* **A product whose cost is 0.** Allowed. Nothing here objects, and NAP-140
  must post nothing at all rather than a zero-value entry that clutters the
  ledger.
* **A product moved to a different category.** It follows its new category
  immediately, so subsequent moves use the new category's accounts. Entries
  already posted under the old category stand — same rule as above.
* **Untracked products** (``is_storable = false``). Never valued. They produce
  no quants, so there is no quantity to put a price against.
"""

from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit

from .schemas import (
    CategoryValuationResponse,
    CategoryValuationUpdate,
    ValuationAccountOption,
)

# The account columns, in the order the screen shows them. Named once so the
# resolve/apply loops can't drift apart.
ACCOUNT_FIELDS = (
    "stock_valuation_account_id",
    "stock_input_account_id",
    "stock_output_account_id",
    "stock_expense_account_id",
    # NAP-141 — optional per category; falls back to the seeded 5050.
    "stock_price_difference_account_id",
)


def list_valuation_accounts(
    db: Session, company_id: UUID
) -> list[ValuationAccountOption]:
    """The tenant's chart, flattened for the pickers.

    Archived accounts are left out: they are not somewhere new postings should
    be aimed. One already set on a category keeps working — the FK holds the
    reference regardless of what this list offers.
    """
    from api.v1.accounting.models import Account

    rows = (
        db.query(Account)
        .filter(Account.company_id == company_id, Account.is_active.is_(True))
        .order_by(Account.code)
        .all()
    )
    return [
        ValuationAccountOption(
            id=row.id,
            code=row.code,
            name=row.name,
            type=row.type.value if hasattr(row.type, "value") else str(row.type),
        )
        for row in rows
    ]


def _category(db: Session, company_id: UUID, category_id: UUID):
    from api.v1.products.models import ProductCategory

    category = (
        db.query(ProductCategory)
        .filter_by(id=category_id, company_id=company_id)
        .first()
    )
    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Product category not found"
        )
    return category


def _assert_account_is_ours(db: Session, company_id: UUID, account_id: UUID) -> None:
    """An account from another tenant simply doesn't exist here."""
    from api.v1.accounting.models import Account

    exists = (
        db.query(Account.id)
        .filter(Account.id == account_id, Account.company_id == company_id)
        .first()
    )
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        )


def _response(category) -> CategoryValuationResponse:
    return CategoryValuationResponse(
        id=category.id,
        name=category.name,
        complete_name=category.complete_name,
        stock_valuation=category.stock_valuation,
        **{field: getattr(category, field) for field in ACCOUNT_FIELDS},
    )


def list_valuation_categories(
    db: Session, company_id: UUID
) -> list[CategoryValuationResponse]:
    from api.v1.products.models import ProductCategory

    rows = (
        db.query(ProductCategory)
        .filter(ProductCategory.company_id == company_id)
        .order_by(ProductCategory.complete_name, ProductCategory.name)
        .all()
    )
    return [_response(row) for row in rows]


def get_valuation_category(
    db: Session, company_id: UUID, category_id: UUID
) -> CategoryValuationResponse:
    return _response(_category(db, company_id, category_id))


def valuation_report(
    db: Session, company_id: UUID, *, category_ids: list[UUID] | None = None
):
    """What's on the shelf, in money, and whether the ledger agrees.

    Two numbers arrived at independently: on-hand quantity × current cost, and
    the balance of the Stock Valuation account. They should match. The gap is
    the single most useful figure here, so it is computed and shown rather than
    left for someone to work out.

    Only valued categories are counted. Including unvalued stock would
    guarantee a difference and make the number meaningless — those goods have
    quantity but were never given a place in the ledger.

    ``category_ids`` narrows the lines to those categories **and everything
    beneath them** (NAP-214). Subtree rather than exact match, with no toggle,
    because that is already what "this category" means here: the Products count
    on the category screen is a subtree count, and a filter that disagreed with
    the number people click would be a lie on arrival. A parent category
    usually holds nothing directly, so exact-matching one would return zero and
    read as broken.

    ``total_value``, ``account_balance`` and ``difference`` always read the
    whole company: the account balance is the ledger's own figure and cannot be
    sliced. With a filter on, ``selection_*`` carries the same reconciliation
    for just those categories — the stock value of the lines on screen against
    what those products' movements posted to the valuation account, read from
    each move's ``valuation_amount`` (see ``_selection_reconciliation``).
    """
    from sqlalchemy import func

    from api.v1.accounting.models import AccountMoveLine
    from api.v1.products.services import _variant_display_name

    from .models import LocationUsage, StockLocation, StockQuant
    from .schemas import (
        ValuationReport,
        ValuationReportCategory,
        ValuationReportLine,
    )

    quants = (
        db.query(StockQuant)
        .join(StockLocation, StockLocation.id == StockQuant.location_id)
        .filter(
            StockQuant.company_id == company_id,
            StockLocation.usage == LocationUsage.internal,
        )
        .all()
    )

    # Expand each chosen category to its subtree, company-scoped on the way in
    # so another tenant's id resolves to nothing rather than to their products.
    # Reuses the walker `product_count` already uses rather than adding a
    # second one — two tree walkers are two things to keep in step.
    wanted: set[UUID] | None = None
    if category_ids:
        from api.v1.products.models import ProductCategory
        from api.v1.products.services import _descendant_category_ids

        wanted = set()
        for categ_id in category_ids:
            cat = (
                db.query(ProductCategory)
                .filter_by(id=categ_id, company_id=company_id)
                .first()
            )
            if cat is not None:
                wanted.update(_descendant_category_ids(db, cat))

    # Several shelves hold the same product; the report is by product, so fold
    # the locations away first.
    positions: dict[UUID, dict] = {}
    valuation_accounts: set[UUID] = set()

    for quant in quants:
        variant = quant.product
        template = variant.template if variant is not None else None
        category = template.category if template is not None else None
        if category is None or not category.stock_valuation:
            continue
        if category.stock_valuation_account_id:
            valuation_accounts.add(category.stock_valuation_account_id)

        row = positions.setdefault(
            variant.id,
            {
                "product_name": _variant_display_name(template, variant),
                "category_id": category.id,
                "category_name": category.complete_name or category.name,
                "quantity": Decimal("0"),
                "unit_cost": Decimal(str(variant.standard_price or 0)),
            },
        )
        row["quantity"] += Decimal(str(quant.quantity or 0))

    all_lines = [
        ValuationReportLine(
            product_id=product_id,
            product_name=row["product_name"],
            category_id=row["category_id"],
            category_name=row["category_name"],
            quantity=row["quantity"],
            unit_cost=row["unit_cost"],
            value=row["quantity"] * row["unit_cost"],
        )
        for product_id, row in positions.items()
    ]
    all_lines.sort(key=lambda line: (line.category_name or "", line.product_name))

    # The company's whole valued position, filter or no filter. This is the
    # half of the reconciliation that has to face the Stock Valuation account
    # balance, and that account is one number for the company — slicing it by
    # category would report a difference that is pure arithmetic.
    total = sum((line.value for line in all_lines), Decimal("0"))

    lines = (
        all_lines
        if wanted is None
        else [line for line in all_lines if line.category_id in wanted]
    )
    # What the lines on screen add up to. Equal to `total` when nothing is
    # filtered, which is why the UI only shows it when a filter is on.
    selection = sum((line.value for line in lines), Decimal("0"))

    by_category: dict[tuple, Decimal] = {}
    for line in lines:
        key = (line.category_id, line.category_name or "Uncategorised")
        by_category[key] = by_category.get(key, Decimal("0")) + line.value

    # Debits minus credits on the valuation account(s) — an asset, so a debit
    # balance is stock held.
    balance = Decimal("0")
    if valuation_accounts:
        debit, credit = (
            db.query(
                func.coalesce(func.sum(AccountMoveLine.debit), 0),
                func.coalesce(func.sum(AccountMoveLine.credit), 0),
            )
            .filter(
                AccountMoveLine.company_id == company_id,
                AccountMoveLine.account_id.in_(valuation_accounts),
            )
            .one()
        )
        balance = Decimal(str(debit or 0)) - Decimal(str(credit or 0))

    return ValuationReport(
        lines=lines,
        by_category=[
            ValuationReportCategory(
                category_id=category_id, category_name=name, value=value
            )
            for (category_id, name), value in sorted(
                by_category.items(), key=lambda item: item[0][1]
            )
        ],
        total_value=total,
        selection_value=selection,
        account_balance=balance,
        difference=total - balance,
        # One valuation account across the valued categories means the balance
        # is directly comparable. Several means it isn't a like-for-like sum,
        # and saying so is better than printing a difference that looks alarming
        # but only reflects how the accounts were split up.
        reconcilable=len(valuation_accounts) <= 1,
        **(
            _selection_reconciliation(db, company_id, wanted, selection)
            if wanted is not None
            else {}
        ),
    )


def _selection_reconciliation(
    db: Session, company_id: UUID, wanted: set[UUID], selection: Decimal
) -> dict:
    """The ledger side for just the filtered categories, and its difference.

    Summed from each posted movement's ``valuation_amount`` — what it did to the
    Stock Valuation account — for products in the selection. A journal entry
    lumps a transfer's products into one line per account, so this is the
    only way to read one category's share of the account without guessing.

    Older movements on entries that mixed categories carry no figure — the
    backfill could not divide them from the ledger — and are counted instead,
    so the screen can say the filtered account is incomplete rather than
    present that as a real difference.
    """
    from sqlalchemy import func

    from api.v1.products.models import ProductTemplate, ProductVariant

    from .models import StockMove

    in_selection = (
        db.query(StockMove)
        .join(ProductVariant, ProductVariant.id == StockMove.product_id)
        .join(ProductTemplate, ProductTemplate.id == ProductVariant.product_tmpl_id)
        .filter(
            StockMove.company_id == company_id,
            ProductTemplate.categ_id.in_(wanted),
        )
    )
    balance = in_selection.with_entities(
        func.coalesce(func.sum(StockMove.valuation_amount), 0)
    ).scalar()
    unsplit = in_selection.filter(
        StockMove.account_move_id.isnot(None),
        StockMove.valuation_amount.is_(None),
    ).count()
    balance = Decimal(str(balance or 0))
    return {
        "selection_account_balance": balance,
        "selection_difference": selection - balance,
        "selection_unsplit_moves": unsplit,
    }


def update_valuation_category(
    db: Session, company_id: UUID, category_id: UUID, data: CategoryValuationUpdate
) -> CategoryValuationResponse:
    """Set the toggle and the accounts.

    Turning valuation on is not retroactive and deliberately so: it changes
    what *subsequent* moves post, and stock already on the shelf keeps whatever
    history it has. Rewriting closed periods because someone ticked a checkbox
    is not a thing an accounting system should do — an opening entry is the
    correct way to bring existing stock onto the balance sheet, and that's a
    finance decision, not a side effect of this endpoint.
    """
    category = _category(db, company_id, category_id)

    changes = data.model_dump(exclude_unset=True)
    for field in ACCOUNT_FIELDS:
        # Only validate what was actually sent, and only when it isn't a clear.
        if changes.get(field) is not None:
            _assert_account_is_ours(db, company_id, changes[field])

    for key, value in changes.items():
        setattr(category, key, value)

    # Turning valuation on has to fill the accounts, exactly as the products
    # route does. Two write paths for one column, and only one of them
    # backfilling, is how a category ends up Automated with a null Stock
    # Valuation account — a state that looks fine on every configuration screen
    # and then refuses the first receipt anyone validates, naming a category the
    # operator never touched.
    if category.stock_valuation:
        from api.v1.products.services import resolve_default_valuation_accounts

        for field, account_id in resolve_default_valuation_accounts(
            db, company_id
        ).items():
            if getattr(category, field, None) is None and account_id is not None:
                setattr(category, field, account_id)

    safe_commit(db)
    db.refresh(category)
    return _response(category)
