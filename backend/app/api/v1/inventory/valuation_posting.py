"""Posting stock movements to the ledger (NAP-140 / S3).

NAP-139 decided *where* stock posts. This decides *when* and *how much*, and
actually writes the entry — through accounting's own
``create_manual_journal_entry``, so there is one ledger and no hand-built rows.

The whole rule set:

    Receipt validated        Dr Stock Valuation   Cr Stock Input
    Delivery validated       Dr Stock Output      Cr Stock Valuation
    Issue to a study / room  Dr Stock Expense     Cr Stock Valuation
    A return                 the original's rule, debit and credit swapped
    Adjustment — found       Dr Stock Valuation   Cr Stock Expense
    Adjustment — written off Dr Stock Expense     Cr Stock Valuation
    Relocation               nothing

An issue to a study or a room is consumption, not a sale: no invoice will ever
come to move it out of Stock Output, so it goes straight to expense. A return
reverses what it returns — a vendor return goes back through Stock Input, where
the vendor's credit note settles it, and a customer return back through Stock
Output — rather than booking the forward rule of its own direction, which put a
vendor return into Stock Output to wait for a customer invoice that never comes.

Both Input and Output are *clearing* accounts — "goods here, no bill yet" and
"goods gone, no invoice yet" — and both are meant to drain back to zero. What
drains them is NAP-141: a vendor bill settles Input, and a customer invoice
moves Output on to cost of goods sold.

That is why a delivery books Stock Output rather than COGS directly. Cost of
goods sold belongs against the revenue that earned it, and the revenue arrives
with the invoice, not with the van. Posting COGS at delivery would recognise
the cost in whichever period the goods happened to leave, and would leave Stock
Output permanently at zero — an account on the configuration screen that
nothing ever touched.

A relocation is internal→internal: the same goods on a different shelf. Total
value is unchanged, so an entry would be noise at best and a lie at worst.

Four things never post, and each is a silent no-op rather than an error:

* a category with valuation off — the NAP-139 safety property;
* an untracked product — no quants, so no quantity to value;
* a zero-value move — a zero-amount entry is clutter, not information;
* a relocation.

A category with valuation *on* but a required account missing is different: it
is a misconfiguration, not a decision, and guessing an account would put real
money somewhere arbitrary. That raises, and because posting runs inside the
move's transaction the whole validation rolls back with it.

**Which cost is used, and why it isn't always the price paid.** Every entry
posts at the cost the stock is actually *carried* at, because that is the only
rule under which the valuation account and the on-hand value can agree — and
the report exists to show they agree.

* Under ``average``, the receipt's ``unit_cost`` is exactly what the new
  average absorbs, so the entry uses it and the two sides stay equal.
* Under ``standard``, stock is carried at the standard price by definition. A
  receipt entered at a different price is a genuine event — a purchase price
  variance — but it has nowhere to go in this cut, so the entry follows the
  standard price and the difference is simply not booked. Posting the price
  paid instead would put value in the valuation account that no quantity backs,
  and the report would show a discrepancy that no count could ever clear.
  **NAP-141 is where that variance lands**, once the price-difference account
  it introduces exists.

A delivery or adjustment posts at the product's cost at that moment — the cost
method's answer. So a cost that changed between receipt and delivery means the
delivery books the newer figure.
"""

from datetime import date as date_type
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

_ZERO = Decimal("0")

# Which account takes the debit and which the credit, per event. The strings
# are ProductCategory column names — NAP-139 put the accounts on the category.
RECEIPT = ("stock_valuation_account_id", "stock_input_account_id")
# Not COGS: the cost is recognised when the invoice is (NAP-141). Until then it
# waits in Stock Output.
DELIVERY = ("stock_output_account_id", "stock_valuation_account_id")
# What NAP-141 posts when the invoice lands: the cost finally reaches the P&L.
INVOICED = ("stock_expense_account_id", "stock_output_account_id")
ADJUSTMENT_FOUND = ("stock_valuation_account_id", "stock_expense_account_id")
ADJUSTMENT_LOST = ("stock_expense_account_id", "stock_valuation_account_id")
# Stock issued to a study or a room is used up (NAP-213). Nothing will ever be
# invoiced for it, so it is expensed when it leaves the shelf.
CONSUMED = ("stock_expense_account_id", "stock_valuation_account_id")


def swapped(rule: tuple[str, str]) -> tuple[str, str]:
    """The same two accounts the other way round — what undoes ``rule``."""
    return rule[1], rule[0]


def transfer_rule(picking, move) -> tuple[str, str] | None:
    """The accounts one line of a validated transfer posts to, or None.

    A return reverses the transfer it returns, so it takes that transfer's rule
    swapped — following the chain, because a return can itself be returned. The
    return's own line carries the original's study or room, so the line passed
    down is the right one to ask about consumption. An internal transfer posts
    nothing: the same goods on a different shelf are worth the same.
    """
    from .models import PickingTypeCode

    if picking.return_of is not None:
        base = transfer_rule(picking.return_of, move)
        return swapped(base) if base is not None else None
    if picking.picking_type_code == PickingTypeCode.incoming:
        return RECEIPT
    if picking.picking_type_code == PickingTypeCode.outgoing:
        from .consumption import is_consumed

        return CONSUMED if is_consumed(move) else DELIVERY
    return None


def clearing_side(rule: tuple[str, str] | None) -> tuple[str, int] | None:
    """Which clearing account a rule leaves a balance in, and which way.

    ``("input", +1)`` is goods received and not yet billed; ``("input", -1)`` is
    goods sent back to a vendor and not yet credited. Likewise for output. None
    for a rule that touches neither — consumption and adjustments go straight to
    expense and leave nothing for paperwork to settle.
    """
    if rule is None:
        return None
    debit_field, credit_field = rule
    if credit_field == "stock_input_account_id":
        return "input", 1
    if debit_field == "stock_input_account_id":
        return "input", -1
    if debit_field == "stock_output_account_id":
        return "output", 1
    if credit_field == "stock_output_account_id":
        return "output", -1
    return None


def valuation_effect(rule: tuple[str, str], value) -> Decimal:
    """What booking ``value`` under ``rule`` does to the Stock Valuation
    account: + when it is the debit side, − when it is the credit side, 0 when
    the rule never touches it (INVOICED). Stamped on each move as
    ``valuation_amount`` so the account can be read per product."""
    value = Decimal(str(value or 0))
    debit_field, credit_field = rule
    if debit_field == "stock_valuation_account_id":
        return value
    if credit_field == "stock_valuation_account_id":
        return -value
    return _ZERO


_ACCOUNT_LABELS = {
    "stock_valuation_account_id": "Stock Valuation",
    "stock_input_account_id": "Stock Input",
    "stock_output_account_id": "Stock Output",
    "stock_expense_account_id": "Stock Expense",
}


def _stock_journal(db: Session, company_id: UUID):
    """The journal stock entries land in.

    Kept out of the sales and purchase journals so finance can read either one
    without wading through a warehouse's worth of movements.
    """
    from api.v1.accounting.models import Journal

    journal = db.query(Journal).filter_by(company_id=company_id, code="STJ").first()
    if journal is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "This company has no Inventory Valuation journal, so stock "
                "valuation cannot post. Restart the application to seed it, or "
                "create a journal with code STJ."
            ),
        )
    return journal


def _category_of(variant):
    template = variant.template
    return template.category if template is not None else None


def is_valued(variant) -> bool:
    """Does a movement of this product post anything at all?

    Untracked products are excluded before the category is even consulted:
    ``is_storable = false`` means no quants exist, so there is no quantity to
    put a price against.
    """
    from api.v1.products.services import is_inventory_tracked

    template = variant.template
    if template is None or not is_inventory_tracked(template):
        return False
    category = _category_of(variant)
    return bool(category is not None and category.stock_valuation)


def _account_id(variant, field: str) -> UUID:
    category = _category_of(variant)
    account_id = getattr(category, field, None)
    if account_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Product category '{category.name}' has stock valuation turned "
                f"on but no {_ACCOUNT_LABELS[field]} account set. Set it under "
                "Inventory → Products → Product Categories, or switch that "
                "category's Inventory Valuation to Manual."
            ),
        )
    return account_id


def unit_cost_now(variant) -> Decimal:
    """The product's cost at this instant — the cost method's current answer."""
    return Decimal(str(variant.standard_price or 0))


def receipt_posting_cost(variant, move) -> Decimal:
    """What a receipt actually capitalises per unit.

    Under ``average`` that's the price paid, because the average has just
    absorbed it. Under ``standard`` it's the standard price, because that is
    what the stock is carried at — see the module docstring for why posting the
    price paid instead would leave the report permanently out of balance.
    """
    from api.v1.products.models import CostMethod

    template = variant.template
    if template is not None and template.cost_method == CostMethod.average:
        return Decimal(str(move.unit_cost or 0))
    return unit_cost_now(variant)


def on_hand_total(db: Session, variant) -> Decimal:
    """Everything on the shelf, across every internal location.

    The moving average is a property of the product, not of a shelf, so it has
    to be computed against the whole position rather than one location's quant.
    """
    from sqlalchemy import func

    from .models import LocationUsage, StockLocation, StockQuant

    total = (
        db.query(func.coalesce(func.sum(StockQuant.quantity), 0))
        .join(StockLocation, StockLocation.id == StockQuant.location_id)
        .filter(
            StockQuant.product_id == variant.id,
            StockLocation.usage == LocationUsage.internal,
        )
        .scalar()
    )
    return Decimal(str(total or 0))


def recalculate_average_cost(
    db: Session, variant, *, received_qty: Decimal, received_cost: Decimal
) -> Decimal:
    """Fold a receipt into the running average, and store it.

    ``new = (on_hand × old_cost + received × received_cost) / (on_hand + received)``

    Only products on ``average`` are touched; ``standard`` means a figure only a
    human changes, and quietly rewriting it would defeat the point of choosing
    it.

    Two positions are treated as "start again from this receipt" rather than
    averaged: nothing on hand, and a negative position (which a delivery
    validated against stock that was never booked in can produce). Averaging
    against zero divides by zero; averaging against a negative produces a cost
    with no meaning.
    """
    from api.v1.products.models import CostMethod

    template = variant.template
    if template is None or template.cost_method != CostMethod.average:
        return unit_cost_now(variant)

    received_qty = Decimal(str(received_qty or 0))
    received_cost = Decimal(str(received_cost or 0))
    if received_qty <= 0:
        return unit_cost_now(variant)

    # Before this receipt lands — callers run this ahead of the quant update.
    current_qty = on_hand_total(db, variant)
    if current_qty <= 0:
        new_cost = received_cost
    else:
        total_value = (
            current_qty * unit_cost_now(variant) + received_qty * received_cost
        )
        new_cost = total_value / (current_qty + received_qty)

    variant.standard_price = new_cost
    db.flush()
    return new_cost


def _line_label(ref: str, variant, quantity: Decimal, value: Decimal) -> str:
    """ "WH/IN/00012 · [GLV-M] Nitrile Gloves M · 20 × 4.50" — enough to read a
    ledger line without opening the transfer it came from."""
    from api.v1.products.services import _variant_display_name

    label = f"{ref} · {_variant_display_name(variant.template, variant)}"
    if quantity > 0:
        unit = (value / quantity).quantize(Decimal("0.01"))
        label += f" · {format(quantity.normalize(), 'f')} × {unit}"
    # The column holds 255; a long product name must not refuse the posting.
    return label[:255]


def post_stock_entry(
    db: Session,
    company_id: UUID,
    *,
    entries: list[tuple],
    ref: str,
    entry_date: date_type | None = None,
    partner_id: UUID | None = None,
) -> object | None:
    """Write one journal entry covering every valued movement handed in.

    ``entries`` is a list of ``(variant, rule, value, quantity)``, where ``rule``
    is one of the module-level pairs (RECEIPT, DELIVERY, CONSUMED, ADJUSTMENT_*,
    or a return's swapped rule) and ``value`` is the positive amount to book.

    One entry per transfer, and in it one debit and one credit line per product
    — never one entry per line. A product that appears twice under the same
    rule (two batches on one receipt, say) is still one pair, summed. Each line
    says which transfer, which product and how many at what cost, so the ledger
    reads product by product rather than as one lump per account.

    Numbered from the Inventory Valuation journal's own sequence (STJ/2026/…),
    not the shared MISC one, so a stock entry is recognisable by its number.

    ``partner_id`` is who the goods came from or went to, taken from the
    transfer. Without it the entry lands in the ledger with an empty contact:
    it shows a dash in the list, and filtering Journal Entries by the vendor
    you just received from returns nothing, which reads as "the posting never
    happened". An adjustment passes None on purpose — a count correction has
    nobody on the other side of it.

    Returns the AccountMove, or None when nothing was worth posting.
    """
    from api.v1.accounting.schemas import JournalEntryCreate, JournalEntryLineCreate
    from api.v1.accounting.services import create_manual_journal_entry

    pairs: dict[tuple, list] = {}
    for variant, rule, value, quantity in entries:
        value = Decimal(str(value or 0))
        # Zero-value moves post nothing rather than a zero-amount entry. A
        # product whose cost was never set lands here, which is deliberate:
        # it is not an error, there is simply nothing to say yet.
        if value <= 0 or not is_valued(variant):
            continue
        pair = pairs.setdefault((variant.id, rule), [variant, rule, _ZERO, _ZERO])
        pair[2] += value
        pair[3] += Decimal(str(quantity or 0))

    if not pairs:
        return None

    journal = _stock_journal(db, company_id)
    lines = []
    for variant, rule, value, quantity in pairs.values():
        debit_field, credit_field = rule
        label = _line_label(ref, variant, quantity, value)
        lines.append(
            JournalEntryLineCreate(
                account_id=_account_id(variant, debit_field),
                name=label,
                debit=value,
                partner_id=partner_id,
            )
        )
        lines.append(
            JournalEntryLineCreate(
                account_id=_account_id(variant, credit_field),
                name=label,
                credit=value,
                partner_id=partner_id,
            )
        )

    return create_manual_journal_entry(
        db,
        JournalEntryCreate(
            journal_id=journal.id,
            date=entry_date or date_type.today(),
            ref=ref,
            lines=lines,
        ),
        company_id=company_id,
        sequence_code="stj",
    )
