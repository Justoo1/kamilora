"""Draining Stock Input and Stock Output (NAP-141 / S4).

NAP-140 made stock movements post to two *clearing* accounts:

    Stock Input    goods received, not yet invoiced
    Stock Output   goods delivered, not yet invoiced

Both are temporary by construction. They should rise when goods move and fall
back to zero when the paperwork catches up. Nothing made them fall, which is
what this file fixes: a vendor bill settles Input, a customer invoice settles
Output.

**Why a quantity and not a foreign key.** One bill can cover several receipts,
and one receipt can be billed across several bills as goods are invoiced
piecemeal. A link that could only mean "all of it" would drop Stock Input
straight to zero the moment any bill mentioned the receipt. So a settlement
carries how much it covers, and a move is settled when its settlements add up
to what it moved.

**Why the price difference matters.** The bill price is often not the cost the
receipt capitalised — that's ordinary, not an error. The gap posts to its own
account rather than adjusting stock valuation, because the goods may already
have been sold: rewriting their value now would change a cost of sale that has
already been reported. The variance belongs in the period the bill arrived.

**What is deliberately not here.** Matching a bill to a receipt is a human
choosing the receipt. There is no purchase order module and a receipt's
``origin`` is free text, so there is nothing to match against automatically —
three-way matching is a separate story, and pretending otherwise would just be
guesswork with someone's ledger.
"""

import enum
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

_ZERO = Decimal("0")


def _move(db: Session, company_id: UUID, move_id: UUID):
    from .models import StockMove

    move = db.query(StockMove).filter_by(id=move_id, company_id=company_id).first()
    if move is None:
        # Also the answer for another tenant's move — it doesn't exist here.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Stock move not found"
        )
    return move


def settled_quantity(db: Session, move_id: UUID, *, exclude_line_id=None) -> Decimal:
    """How much of a move has already been settled by other document lines.

    ``exclude_line_id`` leaves the line currently being edited out of the sum,
    so re-saving a bill doesn't count its own existing settlement as competing
    with itself.
    """
    from sqlalchemy import func

    from api.v1.accounting.models import StockSettlement

    query = db.query(func.coalesce(func.sum(StockSettlement.quantity), 0)).filter(
        StockSettlement.stock_move_id == move_id
    )
    if exclude_line_id is not None:
        query = query.filter(StockSettlement.invoice_line_id != exclude_line_id)
    return Decimal(str(query.scalar() or 0))


def settled_quantities(db: Session, move_ids: list[UUID]) -> dict[UUID, Decimal]:
    """``settled_quantity`` for many moves in one grouped query."""
    if not move_ids:
        return {}
    from sqlalchemy import func

    from api.v1.accounting.models import StockSettlement

    rows = (
        db.query(
            StockSettlement.stock_move_id,
            func.coalesce(func.sum(StockSettlement.quantity), 0),
        )
        .filter(StockSettlement.stock_move_id.in_(move_ids))
        .group_by(StockSettlement.stock_move_id)
        .all()
    )
    return {move_id: Decimal(str(total or 0)) for move_id, total in rows}


def _nets_against(picking) -> UUID:
    """The transfer a line nets with: a direct return of a receipt or delivery
    nets with the transfer it returns; anything else only with itself."""
    original = picking.return_of
    if original is not None and original.return_of_id is None:
        return original.id
    return picking.id


def netted_quantities(moves, settled: dict) -> dict[UUID, Decimal]:
    """How much of each line its own return cancels, before any paperwork.

    A receipt sent back before the vendor billed it needs neither a bill nor a
    credit note for what went back: the return takes it straight off what is
    still to bill, and Stock Input is already square. Only what goes back
    after billing is left for a credit note. A delivery and its customer return
    the same way, with invoices.

    Per transfer and product, the smaller of what the original has unsettled
    and what its returns have not had credited is netted off both sides,
    oldest line first. Billing before or after the return lands in the same
    place, so the order things happened in does not matter.
    """
    groups: dict[tuple, tuple[list, list]] = {}
    for move in moves:
        picking = move.picking
        if picking is None:
            continue
        anchor = _nets_against(picking)
        forward, returns = groups.setdefault((anchor, move.product_id), ([], []))
        (returns if anchor != picking.id else forward).append(move)

    def open_qty(move) -> Decimal:
        return max(move.quantity_done - settled.get(move.id, _ZERO), _ZERO)

    netted: dict[UUID, Decimal] = {}
    for forward, returns in groups.values():
        if not forward or not returns:
            continue
        amount = min(
            sum((open_qty(m) for m in forward), _ZERO),
            sum((open_qty(m) for m in returns), _ZERO),
        )
        for side in (forward, returns):
            left = amount
            for move in sorted(side, key=lambda m: (m.picking.name or "", str(m.id))):
                take = min(open_qty(move), left)
                if take > 0:
                    netted[move.id] = take
                    left -= take
    return netted


def _netting_group(db: Session, company_id: UUID, move) -> list:
    """The lines a move nets with: its transfer's and that transfer's returns',
    for the same product."""
    from sqlalchemy import or_

    from .models import PickingState, StockMove, StockPicking

    if move.picking is None:
        return [move]
    anchor = _nets_against(move.picking)
    return (
        db.query(StockMove)
        .join(StockPicking, StockPicking.id == StockMove.picking_id)
        .filter(
            StockMove.company_id == company_id,
            StockMove.product_id == move.product_id,
            StockMove.state == PickingState.done,
            or_(StockPicking.id == anchor, StockPicking.return_of_id == anchor),
        )
        .all()
    )


def assert_settleable(
    db: Session,
    company_id: UUID,
    move_id: UUID,
    quantity: Decimal,
    *,
    exclude_line_id=None,
    credit_note: bool = False,
) -> None:
    """Refuse to settle more of a move than actually moved.

    Over-billing is the failure this guards: without it, Stock Input would go
    negative and the reconciliation report would show a balance nobody could
    explain. The message names the transfer, because "you have over-billed
    something" is not an actionable thing to tell someone.
    """
    move = _move(db, company_id, move_id)
    from .valuation_posting import clearing_side, transfer_rule

    side = clearing_side(transfer_rule(move.picking, move)) if move.picking else None
    is_return = side is not None and side[1] < 0
    if is_return and not credit_note:
        # A return reverses a receipt or delivery, so what it leaves in Stock
        # Input or Output is owed back to us — a credit note settles it, not
        # another bill or invoice.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"{move.picking.name} is a return. A credit note settles it, not "
                "a bill or an invoice."
            ),
        )
    if credit_note and not is_return:
        # And the other way round: a credit note gives back what a return sent
        # back. A receipt or delivery is settled by the bill or invoice for it.
        label = move.picking.name if move.picking is not None else "This movement"
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"{label} is not a return. A credit note settles returns; link "
                "this one from a bill or an invoice."
            ),
        )
    quantity = Decimal(str(quantity or 0))
    if quantity <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A settled quantity must be greater than zero.",
        )

    moved = move.quantity_done
    already = settled_quantity(db, move_id, exclude_line_id=exclude_line_id)
    # What a return cancelled before any paperwork is no longer there to bill
    # (or, for the return, to credit) — see ``netted_quantities``.
    group = _netting_group(db, company_id, move)
    settled = settled_quantities(db, [m.id for m in group])
    settled[move.id] = already
    netted = netted_quantities(group, settled).get(move.id, _ZERO)
    remaining = moved - already - netted
    if quantity > remaining:
        label = move.picking.name if move.picking is not None else "this movement"
        why = ""
        if netted > 0:
            why = (
                f" {netted} went back before the original was billed or "
                "invoiced, so it needs no credit note."
                if is_return
                else f" {netted} was returned before being billed or invoiced, "
                "so it is no longer there to settle."
            )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"{label} has {remaining} of "
                f"{move.product.default_code or 'this product'} left to settle, "
                f"but {quantity} was entered.{why} Reduce the quantity or pick "
                "another transfer."
            ),
        )


def capitalised_cost(move) -> Decimal:
    """What one unit of this move was actually booked into stock at.

    Read off the move rather than the product, deliberately: the product's cost
    may have moved on since — a moving average almost certainly has — and the
    balance sitting in Stock Input is the figure that was posted at the time.
    Settling against today's cost would leave a residue that no bill could ever
    clear.

    A return is the exception that proves it: it keeps the original line's
    price for reference, but it posted at what the stock was carried at when it
    went back. What it put into Stock Input or Output is its posted value, so
    that is what a credit note clears.
    """
    picking = move.picking
    done = move.quantity_done
    if (
        picking is not None
        and picking.return_of_id is not None
        and move.valuation_amount is not None
        and done > 0
    ):
        return abs(Decimal(str(move.valuation_amount))) / done
    return Decimal(str(move.unit_cost or 0))


def settlement_postings(db: Session, line, *, vendor: bool) -> dict:
    """Work out what a document line's settlements do to the ledger.

    Returns ``{"clearing": {account_id: amount}, "variance": Decimal,
    "variance_account_id": UUID | None, "settled_value": Decimal}``.

    ``clearing`` is what to take out of Stock Input (a bill) or Stock Output (an
    invoice). ``variance`` is the difference between what the document charges
    and what was capitalised — positive when the bill is dearer than the cost
    booked at receipt.
    """
    from .valuation_posting import is_valued

    clearing: dict[UUID, Decimal] = {}
    variance_account_id = None
    settled_value = _ZERO
    settled_qty = _ZERO

    for settlement in line.settlements:
        move = settlement.stock_move
        variant = move.product
        # A product whose category never enabled valuation created no Input or
        # Output to clear, and an untracked one has no quants at all. Either
        # way the line posts exactly as it does today.
        if not is_valued(variant):
            continue

        category = variant.template.category
        account_field = (
            "stock_input_account_id" if vendor else "stock_output_account_id"
        )
        account_id = getattr(category, account_field, None)
        if account_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Product category '{category.name}' has stock valuation on "
                    f"but no {'Stock Input' if vendor else 'Stock Output'} "
                    "account set, so this document cannot settle it."
                ),
            )

        qty = Decimal(str(settlement.quantity or 0))
        value = qty * capitalised_cost(move)
        clearing[account_id] = clearing.get(account_id, _ZERO) + value
        settled_value += value
        settled_qty += qty
        variance_account_id = (
            category.stock_price_difference_account_id or variance_account_id
        )

    if settled_qty <= 0:
        return {
            "clearing": {},
            "variance": _ZERO,
            "variance_account_id": None,
            "settled_value": _ZERO,
        }

    # What the document charges for the settled portion. The line's own price
    # is per unit, so only the settled quantity counts — a line can cover more
    # than it settles (part stock, part something else).
    unit_price = Decimal(str(line.price_unit or 0))
    discount = Decimal(str(line.discount or 0))
    charged = settled_qty * unit_price * (Decimal("1") - discount / Decimal("100"))

    return {
        "clearing": clearing,
        "variance": charged - settled_value,
        "variance_account_id": variance_account_id,
        "settled_value": settled_value,
    }


def outstanding_rows(
    db: Session,
    company_id: UUID,
    *,
    partner_id: UUID | None = None,
    kind: str | None = None,
) -> list[dict]:
    """Every movement that still has quantity waiting on paperwork.

    Shared by the reconciliation report (which wants both sides) and the
    document pickers (which want one partner's, on one side). Keeping it in one
    place means the picker can never offer something the report doesn't list.

    Receipts and deliveries only. An internal transfer is not a movement waiting
    on paperwork — it has no clearing balance and no counterparty (NAP-160).
    """
    from datetime import UTC, datetime

    from api.v1.products.services import _variant_display_name

    from .models import PickingState, PickingTypeCode, StockMove, StockPicking
    from .valuation_posting import clearing_side, is_valued, transfer_rule

    # Only the two directions that cross the company boundary have a clearing
    # balance to report. An internal transfer posts no journal entry at all
    # (NAP-140), so it puts nothing into Stock Input or Stock Output and there
    # is no counterparty to raise paperwork against — listing one would be
    # outstanding value that no bill or invoice could ever settle (NAP-160).
    #
    # Which side a line lands on is read from the account it actually posted
    # to (``clearing_side``), not from the picking's direction. A return
    # reverses its original, so a vendor return — an outgoing picking — sits in
    # Stock Input as a credit the vendor owes, and a customer return in Stock
    # Output; both count against their side's total rather than inflating the
    # other one.
    codes = [PickingTypeCode.incoming, PickingTypeCode.outgoing]

    query = (
        db.query(StockMove)
        .join(StockPicking, StockPicking.id == StockMove.picking_id)
        .filter(
            StockMove.company_id == company_id,
            StockMove.state == PickingState.done,
            StockPicking.picking_type_code.in_(codes),
            # Stock issued to a study or a room is consumed, not sold (NAP-213).
            # It rides on an ordinary outgoing picking so that reservations,
            # posting and the Deliveries board all work unchanged. It posts
            # straight to expense (and its returns straight back), so it leaves
            # nothing in Stock Output for an invoice to clear — filtered here
            # as well, so no consumed line can ever show as awaiting one
            # (NAP-160). An issue naming neither (an item request issued from
            # stock to the Consumption location) is left out below instead:
            # its rule is CONSUMED (consumption.is_consumed), which leaves
            # nothing in a clearing account.
            StockMove.study_id.is_(None),
            StockMove.room_id.is_(None),
        )
    )
    if partner_id is not None:
        query = query.filter(StockPicking.partner_id == partner_id)

    # Everything a row reads, loaded once for the lot. Each of these used to be
    # a lazy load per movement — the picking, its partner, the product, its
    # template and category, the lines — plus a settled-quantity query each:
    # 2,700 queries and three seconds for 180 lines on a real-sized tenant.
    from sqlalchemy.orm import joinedload, selectinload

    from api.v1.products.models import ProductTemplate, ProductVariant

    moves = query.options(
        joinedload(StockMove.picking).joinedload(StockPicking.partner),
        # What a return reverses decides its side, so it is read for every row.
        joinedload(StockMove.picking).joinedload(StockPicking.return_of),
        joinedload(StockMove.product)
        .joinedload(ProductVariant.template)
        .joinedload(ProductTemplate.category),
        selectinload(StockMove.move_lines),
    ).all()
    settled_by_move = settled_quantities(db, [m.id for m in moves])
    # A return and the transfer it returns cancel each other out before any
    # paperwork; both lines show only what is genuinely left to bill or credit.
    netted_by_move = netted_quantities(moves, settled_by_move)

    now = datetime.now(UTC)
    rows = []
    for move in moves:
        if not is_valued(move.product):
            continue
        moved = move.quantity_done
        if moved <= 0:
            continue
        picking = move.picking
        side = clearing_side(transfer_rule(picking, move))
        if side is None:
            continue
        row_kind, sign = side
        if kind is not None and row_kind != kind:
            continue
        settled = settled_by_move.get(move.id, Decimal("0"))
        outstanding = moved - settled - netted_by_move.get(move.id, _ZERO)
        if outstanding <= 0:
            continue

        done_at = picking.date_done
        cost = capitalised_cost(move)

        rows.append(
            {
                "stock_move_id": move.id,
                "picking_id": picking.id,
                "picking_name": picking.name,
                "kind": row_kind,
                # A return is owed back to us, so it counts against its side.
                "is_return": sign < 0,
                "partner_id": picking.partner_id,
                "partner_name": picking.partner.name if picking.partner else None,
                "product_id": move.product_id,
                "product_name": _variant_display_name(
                    move.product.template, move.product
                ),
                "quantity_moved": moved,
                "quantity_settled": settled,
                "quantity_outstanding": sign * outstanding,
                "unit_cost": cost,
                "value_outstanding": sign * outstanding * cost,
                "date_done": done_at,
                "age_days": (now - done_at).days if done_at is not None else None,
            }
        )
    return rows


def settleable_moves(
    db: Session, company_id: UUID, *, partner_id: UUID, kind: str, returns: bool = False
) -> list[dict]:
    """What a bill or invoice for this partner could settle.

    Oldest first: the balance that has been waiting longest is the one someone
    is most likely chasing.
    """
    rows = [
        row
        for row in outstanding_rows(db, company_id, partner_id=partner_id, kind=kind)
        # Returns for a credit note, everything else for a bill or invoice —
        # each is settled only by the document that undoes it.
        if row["is_return"] == returns
    ]
    rows.sort(key=lambda r: (-(r["age_days"] or 0), r["picking_name"]))
    return rows


def reconciliation_report(db: Session, company_id: UUID) -> dict:
    """What is still sitting in Stock Input and Stock Output, and whose it is.

    One row per unsettled movement: how much moved, how much has been billed or
    invoiced, and what the remainder is worth. Grouped by partner, because the
    first question anyone asks of a clearing balance is "who is this owed
    to / from" — which is exactly what NAP-138's partner on the transfer made
    answerable.

    Age is counted from the date the goods actually moved, not the document
    date. A receipt validated in March that is still unbilled in June is three
    months old regardless of when anyone got round to raising the paperwork.
    """
    rows = outstanding_rows(db, company_id)
    rows.sort(key=lambda r: (r["kind"], r["partner_name"] or "", -(r["age_days"] or 0)))

    input_total = sum(
        (r["value_outstanding"] for r in rows if r["kind"] == "input"), _ZERO
    )
    output_total = sum(
        (r["value_outstanding"] for r in rows if r["kind"] == "output"), _ZERO
    )

    by_partner: dict = {}
    for row in rows:
        key = (row["partner_id"], row["partner_name"] or "No partner")
        bucket = by_partner.setdefault(
            key, {"input_value": _ZERO, "output_value": _ZERO}
        )
        bucket[f"{row['kind']}_value"] += row["value_outstanding"]

    return {
        "lines": rows,
        "by_partner": [
            {
                "partner_id": partner_id,
                "partner_name": name,
                "input_value": totals["input_value"],
                "output_value": totals["output_value"],
            }
            for (partner_id, name), totals in sorted(
                by_partner.items(), key=lambda item: item[0][1]
            )
        ],
        "input_total": input_total,
        "output_total": output_total,
    }


class ReconciliationKind(str, enum.Enum):
    """The two clearing accounts: goods received and not yet billed, and goods
    delivered and not yet invoiced."""

    input = "input"
    output = "output"


class ReconciliationSort(str, enum.Enum):
    """How the lines can be ordered. Oldest first is the default: an old
    balance is the one somebody is most likely chasing."""

    age = "age"
    value = "value"
    partner = "partner"
    transfer = "transfer"


def reconciliation_rows(
    db: Session,
    company_id: UUID,
    *,
    kind: str | None = None,
    q: str | None = None,
    partner_id: UUID | None = None,
    no_partner: bool = False,
    min_age_days: int | None = None,
) -> list[dict]:
    """The outstanding lines, narrowed by the screen's filters.

    Every view of the page — both sides and the partner summary — is this one
    set, so the figures on each agree with the others. Filtered in Python
    because "outstanding" is itself computed from the settlements, but over a
    handful of queries whatever the count (see ``outstanding_rows``).
    """
    rows = outstanding_rows(db, company_id, partner_id=partner_id, kind=kind)
    if no_partner:
        rows = [r for r in rows if r["partner_id"] is None]
    if q and q.strip():
        needle = q.strip().casefold()
        rows = [
            r
            for r in rows
            if any(
                needle in (r[field] or "").casefold()
                for field in ("picking_name", "product_name", "partner_name")
            )
        ]
    if min_age_days is not None:
        rows = [r for r in rows if (r["age_days"] or 0) >= min_age_days]
    return rows


_SORT_KEYS = {
    ReconciliationSort.age: lambda r: (-(r["age_days"] or 0), r["picking_name"]),
    ReconciliationSort.value: lambda r: (-r["value_outstanding"], r["picking_name"]),
    # Lines with no partner last, not first.
    ReconciliationSort.partner: lambda r: (
        r["partner_name"] is None,
        (r["partner_name"] or "").casefold(),
        -(r["age_days"] or 0),
    ),
    ReconciliationSort.transfer: lambda r: (r["picking_name"], r["product_name"]),
}


def sort_reconciliation_rows(rows: list[dict], sort: ReconciliationSort) -> list[dict]:
    return sorted(rows, key=_SORT_KEYS[sort])


def reconciliation_summary(rows: list[dict]) -> dict:
    """Both sides' totals and line counts, over the rows given."""
    out = {
        "input_total": _ZERO,
        "output_total": _ZERO,
        "input_lines": 0,
        "output_lines": 0,
    }
    for row in rows:
        out[f"{row['kind']}_total"] += row["value_outstanding"]
        out[f"{row['kind']}_lines"] += 1
    return out


def reconciliation_partners(rows: list[dict]) -> list[dict]:
    """Who the outstanding value is owed to or by, largest balance first.

    Largest first because that is the question the summary answers — who is
    the most to chase — and a name order put a partner owing ten times the rest
    halfway down the list.
    """
    by_partner: dict = {}
    for row in rows:
        key = row["partner_id"]
        bucket = by_partner.setdefault(
            key,
            {
                "partner_id": key,
                "partner_name": row["partner_name"] or "No partner",
                "input_value": _ZERO,
                "output_value": _ZERO,
                "input_lines": 0,
                "output_lines": 0,
                "oldest_age_days": None,
            },
        )
        bucket[f"{row['kind']}_value"] += row["value_outstanding"]
        bucket[f"{row['kind']}_lines"] += 1
        age = row["age_days"]
        if age is not None and (
            bucket["oldest_age_days"] is None or age > bucket["oldest_age_days"]
        ):
            bucket["oldest_age_days"] = age
    return sorted(
        by_partner.values(),
        key=lambda p: (-(p["input_value"] + p["output_value"]), p["partner_name"]),
    )


def replace_settlements(
    db: Session, company_id: UUID, line, links: list, *, credit_note: bool = False
) -> None:
    """Set a line's settlements to exactly ``links``.

    ``links`` is a list of objects with ``stock_move_id`` and ``quantity``.
    Replacing rather than merging keeps the edit path honest: what the caller
    sends is what the line covers, with no leftovers from a previous save.
    ``credit_note`` says which kind of movement the line may settle: returns
    for a credit note, receipts and deliveries for a bill or invoice.
    """
    from api.v1.accounting.models import StockSettlement

    line.settlements.clear()
    db.flush()

    for link in links or []:
        assert_settleable(
            db,
            company_id,
            link.stock_move_id,
            link.quantity,
            exclude_line_id=line.id,
            credit_note=credit_note,
        )
        db.add(
            StockSettlement(
                company_id=company_id,
                invoice_line_id=line.id,
                stock_move_id=link.stock_move_id,
                quantity=link.quantity,
            )
        )
    db.flush()
