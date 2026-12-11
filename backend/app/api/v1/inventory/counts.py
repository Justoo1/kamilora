"""Stock counts — counting a whole location on one sheet (NAP-181).

Counting used to be one product at a time, through
``POST /inventory/quants/{quant_id}/adjust``. That is not how anyone counts a
warehouse, so counts did not get done, so on-hand drifted away from the shelves.
The engine's accuracy guarantees are only ever as good as its last count.

Three ideas carry this file:

1. **A sheet is a document, not a second way to change stock.** Applying it
   calls ``services._apply_count`` once per line — the same function an
   individual adjustment goes through. Every line therefore produces an
   ordinary auditable move against the virtual Inventory-adjustment location
   and posts the ordinary journal entry. Nothing here writes a quantity, which
   keeps the single-writer rule intact.

2. **The system quantity on a line is a snapshot.** Taken when the line is
   added, never re-read at apply time. The discrepancy a counter is shown has
   to be measured against what the system claimed *when they counted*;
   recomputing it live would quietly absorb any movement that happened during
   the count and report zero difference for stock that genuinely did not match.

   The figure actually *applied* is still computed against reality, inside
   ``_apply_count``, from the locked quant. So a shelf that moved mid-count
   still lands on the counted figure — the snapshot only governs what is
   displayed, never what is written.

3. **Apply is all-or-nothing.** Every line runs with ``commit=False`` and one
   ``safe_commit`` closes the whole sheet. Half an applied count is worse than
   none: you would have no idea which half.

**NULL is not zero.** ``counted_quantity`` NULL means the line was never
reached; 0 means it was counted and there is none there. Apply skips the first
and acts on the second. Treating them alike would write off every product a
counter simply did not get to.
"""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.sequences import services as sequences_services
from core.db import safe_commit

from .models import (
    LocationUsage,
    StockCount,
    StockCountLine,
    StockCountState,
    StockLocation,
    StockQuant,
)
from .schemas import (
    StockCountApplyResponse,
    StockCountCreate,
    StockCountLineCreate,
    StockCountLineResponse,
    StockCountLineUpdate,
    StockCountListItem,
    StockCountResponse,
)


def _not_found(label: str = "Count"):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def _conflict(message: str):
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def _invalid(message: str):
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


# ── Reference numbering ───────────────────────────────────────────────────────


def next_count_name(db: Session, company_id: UUID) -> str:
    """Allocate the next sheet reference — drawn from the sequence."""
    from .services import get_or_create_settings

    settings = get_or_create_settings(db, company_id)
    draw = sequences_services.next_by_id(
        db, settings.sequence_id, company_id=company_id
    )
    return draw.formatted


# ── Lookup ────────────────────────────────────────────────────────────────────


def _get_count(db: Session, company_id: UUID, count_id: UUID) -> StockCount:
    count = db.query(StockCount).filter_by(id=count_id, company_id=company_id).first()
    if count is None:
        _not_found()
    return count


def _assert_editable(count: StockCount) -> None:
    if count.state == StockCountState.done:
        _conflict("This count has been applied and can no longer be changed.")
    if count.state == StockCountState.cancel:
        _conflict("This count was cancelled and can no longer be changed.")


# ── Responses ─────────────────────────────────────────────────────────────────


def _line_response(line: StockCountLine) -> StockCountLineResponse:
    from api.v1.products.services import _variant_display_name

    variant = line.product
    counted = line.counted_quantity
    system = line.system_quantity or Decimal("0")
    from datetime import date as _date

    lot = line.lot
    return StockCountLineResponse(
        id=line.id,
        product_id=line.product_id,
        product_name=_variant_display_name(variant.template, variant),
        product_default_code=variant.default_code,
        lot_id=line.lot_id,
        lot_name=lot.name if lot is not None else None,
        lot_expiration_date=lot.expiration_date if lot is not None else None,
        lot_expired=bool(
            lot is not None
            and lot.expiration_date
            and lot.expiration_date < _date.today()
        ),
        system_quantity=system,
        counted_quantity=counted,
        discrepancy=None if counted is None else counted - system,
    )


def _list_item(count: StockCount) -> StockCountListItem:
    from .services import user_display_name

    lines = list(count.lines)
    return StockCountListItem(
        id=count.id,
        name=count.name,
        location_id=count.location_id,
        location_name=count.location.complete_name if count.location else None,
        state=count.state,
        user_id=count.user_id,
        user_name=user_display_name(count.created_by),
        applied_by_id=count.applied_by_id,
        applied_by_name=user_display_name(count.applied_by),
        date_done=count.date_done,
        line_count=len(lines),
        uncounted_count=sum(1 for line in lines if line.counted_quantity is None),
    )


def _response(count: StockCount) -> StockCountResponse:
    base = _list_item(count)
    lines = sorted(
        count.lines,
        key=lambda line: (
            line.product.template.name if line.product.template else "",
            str(line.product_id),
        ),
    )
    return StockCountResponse(
        **base.model_dump(), lines=[_line_response(line) for line in lines]
    )


# ── Create ────────────────────────────────────────────────────────────────────


def _countable_location(
    db: Session, company_id: UUID, location_id: UUID
) -> StockLocation:
    location = (
        db.query(StockLocation).filter_by(id=location_id, company_id=company_id).first()
    )
    if location is None:
        _not_found("Shelf")
    if location.usage != LocationUsage.internal:
        _invalid(
            f"'{location.complete_name}' is not a shelf, "
            "so there is nothing to count there."
        )
    return location


def _system_quantity(
    db: Session, product_id: UUID, location_id: UUID, lot_id: UUID | None
) -> Decimal:
    """What the system says right now — read unlocked, and that is correct.

    This is a snapshot for display, not the figure any write is derived from.
    Locking here would hold rows for as long as someone takes to walk the aisle.
    """
    query = db.query(StockQuant).filter(
        StockQuant.product_id == product_id,
        StockQuant.location_id == location_id,
    )
    query = (
        query.filter(StockQuant.lot_id == lot_id)
        if lot_id is not None
        else query.filter(StockQuant.lot_id.is_(None))
    )
    quant = query.first()
    return (quant.quantity or Decimal("0")) if quant is not None else Decimal("0")


def _add_line(
    db: Session,
    count: StockCount,
    product_id: UUID,
    lot_id: UUID | None,
    *,
    counted_quantity: Decimal | None = None,
    system_quantity: Decimal | None = None,
) -> StockCountLine | None:
    """Add one product to the sheet. Returns None if it is already on it.

    Silently skipping a duplicate rather than erroring: "add all products" and
    an explicit list routinely overlap, and refusing the whole request because
    one product appears twice would be unhelpful.
    """
    from .services import _resolve_countable_variant

    existing = next(
        (
            line
            for line in count.lines
            if line.product_id == product_id and line.lot_id == lot_id
        ),
        None,
    )
    if existing is not None:
        return None

    # Same guard the ad-hoc count uses: an untracked product has no quantity to
    # count, so it must not reach a sheet where someone would type one in.
    variant = _resolve_countable_variant(db, count.company_id, product_id)

    line = StockCountLine(
        company_id=count.company_id,
        count_id=count.id,
        product_id=variant.id,
        lot_id=lot_id,
        system_quantity=(
            system_quantity
            if system_quantity is not None
            else _system_quantity(db, variant.id, count.location_id, lot_id)
        ),
        counted_quantity=counted_quantity,
    )
    db.add(line)
    db.flush()
    return line


def create_count(
    db: Session,
    company_id: UUID,
    data: StockCountCreate,
    *,
    created_by: UUID | None = None,
) -> StockCountResponse:
    location = _countable_location(db, company_id, data.location_id)

    count = StockCount(
        company_id=company_id,
        name=next_count_name(db, company_id),
        location_id=location.id,
        state=StockCountState.draft,
        user_id=created_by,
    )
    db.add(count)
    db.flush()

    if data.add_all_products:
        # Everything the location currently holds. Scoped on the quant's own
        # company_id rather than the location's, the same reason `list_quants`
        # is: stock parked at a shared virtual location must not leak.
        for quant in (
            db.query(StockQuant)
            .filter_by(company_id=company_id, location_id=location.id)
            .all()
        ):
            _add_line(
                db,
                count,
                quant.product_id,
                quant.lot_id,
                system_quantity=quant.quantity or Decimal("0"),
            )

    for product_id in data.product_ids:
        _add_line(db, count, product_id, None)

    safe_commit(db)
    db.refresh(count)
    return _response(count)


# ── Read ──────────────────────────────────────────────────────────────────────


def counts_query(
    company_id: UUID,
    *,
    state: StockCountState | None = None,
    location_id: UUID | None = None,
):
    """Counts as a Select, newest first, so the endpoint pages them in SQL."""
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    stmt = (
        select(StockCount)
        .where(StockCount.company_id == company_id)
        .options(
            selectinload(StockCount.lines),
            selectinload(StockCount.location),
            selectinload(StockCount.created_by),
            selectinload(StockCount.applied_by),
        )
    )
    if state is not None:
        stmt = stmt.where(StockCount.state == state)
    if location_id is not None:
        stmt = stmt.where(StockCount.location_id == location_id)
    return stmt.order_by(StockCount.created_at.desc(), StockCount.id)


def count_rows(counts) -> list[StockCountListItem]:
    """The page transformer for ``counts_query``."""
    return [_list_item(row) for row in counts]


def get_count(db: Session, company_id: UUID, count_id: UUID) -> StockCountResponse:
    return _response(_get_count(db, company_id, count_id))


# ── Lines ─────────────────────────────────────────────────────────────────────


def add_count_line(
    db: Session, company_id: UUID, count_id: UUID, data: StockCountLineCreate
) -> StockCountResponse:
    """Put a product on the sheet, whether or not the location holds any.

    The second half is the point: a count sheet that could only list what the
    system already believes in could never record finding something. NAP-182
    made that expressible; this is where a counter reaches it.
    """
    count = _get_count(db, company_id, count_id)
    _assert_editable(count)

    added = _add_line(
        db,
        count,
        data.product_id,
        data.lot_id,
        counted_quantity=data.counted_quantity,
    )
    if added is None:
        _conflict("That product is already on this count.")

    safe_commit(db)
    db.refresh(count)
    return _response(count)


def update_count_line(
    db: Session,
    company_id: UUID,
    count_id: UUID,
    line_id: UUID,
    data: StockCountLineUpdate,
) -> StockCountResponse:
    count = _get_count(db, company_id, count_id)
    _assert_editable(count)

    line = db.query(StockCountLine).filter_by(id=line_id, count_id=count.id).first()
    if line is None:
        _not_found("Count line")

    changes = data.model_dump(exclude_unset=True)
    if "counted_quantity" in changes:
        # Explicit None clears the figure — that is how a counter un-counts a
        # row they typed on by mistake, and why exclude_unset matters here.
        line.counted_quantity = changes["counted_quantity"]

    safe_commit(db)
    db.refresh(count)
    return _response(count)


def delete_count_line(
    db: Session, company_id: UUID, count_id: UUID, line_id: UUID
) -> StockCountResponse:
    count = _get_count(db, company_id, count_id)
    _assert_editable(count)

    line = db.query(StockCountLine).filter_by(id=line_id, count_id=count.id).first()
    if line is None:
        _not_found("Count line")

    db.delete(line)
    db.flush()
    safe_commit(db)
    db.refresh(count)
    return _response(count)


# ── Apply & cancel ────────────────────────────────────────────────────────────


def apply_count(
    db: Session,
    company_id: UUID,
    count_id: UUID,
    *,
    acting_user_id: UUID | None = None,
) -> StockCountApplyResponse:
    """Set on-hand to the counted figures, in one transaction.

    Every counted line goes through ``services._apply_count`` with
    ``commit=False``, so the sheet either lands whole or not at all. A line
    never counted is skipped; a line counted at the figure the system already
    held changes nothing, consistent with a single adjustment treating a zero
    delta as a non-event.

    Terminal. There is no un-apply, because the movements it wrote are real —
    correcting them is another count, which is the honest record of what
    happened.
    """
    from .services import _apply_count

    count = _get_count(db, company_id, count_id)
    _assert_editable(count)

    counted = [line for line in count.lines if line.counted_quantity is not None]
    if not counted:
        _invalid(
            "Nothing has been counted yet. Enter at least one counted quantity, "
            "then apply."
        )

    location = count.location
    adjusted = 0
    try:
        for line in counted:
            _, delta = _apply_count(
                db,
                company_id,
                line.product,
                location,
                line.counted_quantity,
                lot_id=line.lot_id,
                acting_user_id=acting_user_id,
                commit=False,
            )
            if delta != 0:
                adjusted += 1

        count.state = StockCountState.done
        count.applied_by_id = acting_user_id
        count.date_done = datetime.now(UTC)
        db.flush()
        safe_commit(db)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(count)
    return StockCountApplyResponse(
        count=_response(count),
        adjusted_count=adjusted,
        skipped_count=len(count.lines) - adjusted,
    )


def cancel_count(db: Session, company_id: UUID, count_id: UUID) -> StockCountResponse:
    """Abandon the sheet, keeping it and its reference on the record."""
    count = _get_count(db, company_id, count_id)
    _assert_editable(count)

    count.state = StockCountState.cancel
    safe_commit(db)
    db.refresh(count)
    return _response(count)


def delete_count(db: Session, company_id: UUID, count_id: UUID) -> None:
    count = _get_count(db, company_id, count_id)
    if count.state == StockCountState.done:
        _conflict("An applied count cannot be deleted.")
    db.delete(count)
    safe_commit(db)
