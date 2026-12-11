"""Sequence Generator service — Odoo ir.sequence-style document numbering.

Provides transaction-safe, gap-tolerant-or-not unique number generation for documents
(purchase orders, invoices, etc.) without collisions under concurrent access.

Two implementations:
- standard: backed by native Postgres SEQUENCE for lock-free NEXTVAL() — gaps OK on rollback.
- no_gap: row-locked counter (SELECT ... FOR UPDATE NOWAIT) — no gaps even on rollback, serializes.

Supports optional date-range scoping for per-year/per-period resets.
"""

import calendar
import contextlib
import re
from datetime import date, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import (
    and_,
    func,
    select,
    text,
)
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSequence, DropSequence

from core.db import safe_flush

try:
    import psycopg.errors
except ImportError:
    psycopg = None

from .models import (
    Sequence,
    SequenceDateRange,
    SequenceImplementation,
    SequenceRestartPeriod,
)
from .schemas import (
    SequenceCreate,
    SequenceDrawResponse,
    SequenceResponse,
    SequenceUpdate,
)

# ── Pure templating (no DB) ───────────────────────────────────────────────

VALID_TOKENS = {
    "year",
    "month",
    "day",
    "y",
    "doy",
    "woy",
    "weekday",
    "h24",
    "h12",
    "min",
    "sec",
    "isoyear",
    "isoy",
    "isoweek",
    "range_year",
    "range_month",
    "range_day",
    "range_y",
    "range_doy",
    "range_woy",
    "range_weekday",
    "range_h24",
    "range_h12",
    "range_min",
    "range_sec",
    "range_isoyear",
    "range_isoy",
    "range_isoweek",
    "current_year",
    "current_month",
    "current_day",
    "current_y",
    "current_doy",
    "current_woy",
    "current_weekday",
    "current_h24",
    "current_h12",
    "current_min",
    "current_sec",
    "current_isoyear",
    "current_isoy",
    "current_isoweek",
}


def validate_template(template: str) -> None:
    """Raise ValueError if template contains unknown %(...)s placeholders."""
    pattern = r"%\(([a-z_]+)\)s"
    for match in re.finditer(pattern, template):
        token = match.group(1)
        if token not in VALID_TOKENS and not token.startswith("seq:"):
            raise ValueError(f"Unknown placeholder: %({token})s")


def interpolate_template(
    template: str,
    *,
    draw_date: date,
    range_start_date: date | None = None,
    now: datetime | None = None,
) -> str:
    """Resolve %(...)s placeholders in a template string.

    Args:
        template: Format string with %(...)s placeholders
        draw_date: Date used for main placeholders (%(year)s, %(doy)s, etc.)
        range_start_date: Date used for range_-prefixed placeholders (defaults to draw_date)
        now: Current datetime (defaults to datetime.now())

    Returns:
        Interpolated string with all placeholders resolved.
    """
    if range_start_date is None:
        range_start_date = draw_date
    if now is None:
        now = datetime.now()

    def get_tokens(dt: date) -> dict:
        iso = dt.isocalendar()
        return {
            "year": f"{dt.year:04d}",
            "month": f"{dt.month:02d}",
            "day": f"{dt.day:02d}",
            "y": f"{dt.year % 100:02d}",
            "doy": f"{dt.timetuple().tm_yday:03d}",
            "woy": f"{iso.week:02d}",
            "weekday": f"{dt.weekday()}",
            "isoyear": f"{iso.year:04d}",
            "isoy": f"{iso.year % 100:02d}",
            "isoweek": f"{iso.week:02d}",
        }

    draw_tokens = get_tokens(draw_date)
    range_tokens = get_tokens(range_start_date)
    current_tokens = get_tokens(now.date())

    result = template
    for key, value in draw_tokens.items():
        result = result.replace(f"%({key})s", value)
    for key, value in range_tokens.items():
        result = result.replace(f"%(range_{key})s", value)
    for key, value in current_tokens.items():
        result = result.replace(f"%(current_{key})s", value)

    # Also handle %(h24)s, %(h12)s, %(min)s, %(sec)s from now
    h24 = f"{now.hour:02d}"
    h12 = f"{now.hour % 12:02d}" if now.hour % 12 else "12"
    minute = f"{now.minute:02d}"
    second = f"{now.second:02d}"

    result = result.replace("%(h24)s", h24)
    result = result.replace("%(h12)s", h12)
    result = result.replace("%(min)s", minute)
    result = result.replace("%(sec)s", second)
    result = result.replace("%(range_h24)s", h24)
    result = result.replace("%(range_h12)s", h12)
    result = result.replace("%(range_min)s", minute)
    result = result.replace("%(range_sec)s", second)
    result = result.replace("%(current_h24)s", h24)
    result = result.replace("%(current_h12)s", h12)
    result = result.replace("%(current_min)s", minute)
    result = result.replace("%(current_sec)s", second)

    return result


def _zero_pad(num: int, width: int) -> str:
    """Zero-pad a number to the given width."""
    return f"{num:0{width}d}" if width > 0 else str(num)


# ── Native sequence helpers ────────────────────────────────────────────────


def _db_sequence_name(row_id: UUID, *, is_date_range: bool) -> str:
    """Generate a valid, collision-free Postgres identifier for a backing sequence."""
    prefix = "seqdr_" if is_date_range else "seq_"
    return f"{prefix}{row_id.hex}"


def _create_native_sequence(
    db: Session, name: str, *, start: int, increment: int
) -> None:
    """Create a native Postgres SEQUENCE."""
    from sqlalchemy import Sequence as PgSequence

    seq = PgSequence(name=name, start=start, increment=increment)
    db.execute(CreateSequence(seq))


def _alter_native_sequence_increment(db: Session, name: str, increment: int) -> None:
    """Alter an existing native sequence's INCREMENT BY."""
    db.execute(text(f'ALTER SEQUENCE "{name}" INCREMENT BY :incr'), {"incr": increment})


def _alter_native_sequence_restart(db: Session, name: str, restart_at: int) -> None:
    """Restart a native sequence at a given value."""
    db.execute(text(f'ALTER SEQUENCE "{name}" RESTART WITH :val'), {"val": restart_at})


def _drop_native_sequence(db: Session, name: str) -> None:
    """Drop a native Postgres SEQUENCE (RESTRICT is the default, not CASCADE)."""
    from sqlalchemy import Sequence as PgSequence

    db.execute(DropSequence(PgSequence(name=name)))


def _draw_native_nextval(db: Session, name: str) -> int:
    """Draw the next value from a native Postgres sequence."""
    return db.execute(select(func.nextval(name))).scalar_one()


def _preview_native_next(db: Session, name: str, increment: int) -> int:
    """Preview the next value without consuming it.

    Reads last_value and is_called directly from the sequence relation.
    is_called=false means the next draw returns last_value; is_called=true
    means it returns last_value + increment.
    """
    row = db.execute(text(f'SELECT last_value, is_called FROM "{name}"')).one()
    return row.last_value if not row.is_called else row.last_value + increment


# ── no_gap row-lock helper ─────────────────────────────────────────────────


def _draw_no_gap(db: Session, *, table: str, row_id: UUID, increment: int) -> int:
    """Draw and increment a no_gap counter with row-level locking (FOR UPDATE NOWAIT).

    Raises HTTPException(409) on lock contention; raises HTTPException(500) on other DB errors.
    Does NOT commit; caller must commit after all other flush operations.
    """
    try:
        row = db.execute(
            text(f"SELECT number_next FROM {table} WHERE id = :id FOR UPDATE NOWAIT"),
            {"id": row_id},
        ).one()
    except OperationalError as exc:
        sqlstate = getattr(exc.orig, "sqlstate", None)
        if sqlstate == "55P03" or (
            psycopg and isinstance(exc.orig, psycopg.errors.LockNotAvailable)
        ):
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="This sequence is being drawn from concurrently. Please retry.",
            ) from exc
        raise

    next_value = row.number_next
    db.execute(
        text(f"UPDATE {table} SET number_next = number_next + :incr WHERE id = :id"),
        {"incr": increment, "id": row_id},
    )
    db.flush()
    return next_value


# ── Date-range resolution ──────────────────────────────────────────────────


def _period_bounds(
    restart_number: SequenceRestartPeriod, target_date: date
) -> tuple[date, date]:
    """The full, unclipped [start, end] of the period containing target_date,
    for the given restart granularity. Generalises what used to be a single
    hardcoded [Jan 1, Dec 31] span (the old use_date_range=true behaviour,
    now SequenceRestartPeriod.yearly) to also cover a single day or a whole
    calendar month.
    """
    if restart_number == SequenceRestartPeriod.daily:
        return target_date, target_date
    if restart_number == SequenceRestartPeriod.monthly:
        last_day = calendar.monthrange(target_date.year, target_date.month)[1]
        return (
            date(target_date.year, target_date.month, 1),
            date(target_date.year, target_date.month, last_day),
        )
    # yearly (restart_number=false never reaches here -- callers only invoke
    # _find_or_create_date_range when restart_number != false)
    return date(target_date.year, 1, 1), date(target_date.year, 12, 31)


def _find_or_create_date_range(
    db: Session, sequence: Sequence, target_date: date
) -> SequenceDateRange:
    """Find or create a SequenceDateRange covering target_date.

    If restart_number=false, this is never called and won't work correctly.
    Creates a new range spanning the sequence's own restart period (day,
    month, or [Jan 1, Dec 31] of target_date's year) containing target_date,
    clipped to avoid overlapping existing adjacent ranges.

    Only a range that fits inside the current restart period counts as
    covering. A sequence switched from yearly to daily still has its
    [Jan 1, Dec 31] row; matching it would keep one counter running for the
    rest of the year, so the Substance Tracker's ``R261205-18`` never went
    back to ``-01`` on the next day.
    """
    period = _period_bounds(sequence.restart_number, target_date)
    period_start, period_end = period

    existing = _covering_range(db, sequence, target_date, *period)
    if existing:
        return existing

    # Clip against existing ranges to avoid overlaps
    prev_range = (
        db.query(SequenceDateRange)
        .filter(
            SequenceDateRange.sequence_id == sequence.id,
            SequenceDateRange.date_to < target_date,
        )
        .order_by(SequenceDateRange.date_to.desc())
        .first()
    )

    if prev_range and prev_range.date_to >= period_start:
        period_start = prev_range.date_to + timedelta(days=1)

    next_range = (
        db.query(SequenceDateRange)
        .filter(
            SequenceDateRange.sequence_id == sequence.id,
            SequenceDateRange.date_from > target_date,
        )
        .order_by(SequenceDateRange.date_from.asc())
        .first()
    )

    if next_range and next_range.date_from <= period_end:
        period_end = next_range.date_from - timedelta(days=1)

    # Insert with SAVEPOINT to handle race (concurrent first-draw on same new date)
    try:
        with db.begin_nested():
            new_range = SequenceDateRange(
                sequence_id=sequence.id,
                date_from=period_start,
                date_to=period_end,
                number_next=1,
            )
            db.add(new_range)
            db.flush()

            if sequence.implementation == SequenceImplementation.standard:
                name = _db_sequence_name(new_range.id, is_date_range=True)
                _create_native_sequence(
                    db, name, start=1, increment=sequence.number_increment
                )
                new_range.db_sequence_name = name
                db.flush()
    except IntegrityError:
        # Lost the race; re-query for the winning row
        winner = _covering_range(db, sequence, target_date, *period)
        if winner is None:
            raise
        return winner

    return new_range


def _covering_range(
    db: Session,
    sequence: Sequence,
    target_date: date,
    period_start: date,
    period_end: date,
) -> SequenceDateRange | None:
    """The range holding target_date's counter: it covers target_date and
    lies within the current restart period. A wider range left from an
    earlier, longer period setting covers the date too but is not this
    period's counter (see ``_find_or_create_date_range``)."""
    return (
        db.query(SequenceDateRange)
        .filter(
            and_(
                SequenceDateRange.sequence_id == sequence.id,
                SequenceDateRange.date_from <= target_date,
                SequenceDateRange.date_to >= target_date,
                SequenceDateRange.date_from >= period_start,
                SequenceDateRange.date_to <= period_end,
            ),
        )
        .order_by(SequenceDateRange.date_from.desc())
        .first()
    )


# ── Core algorithm ─────────────────────────────────────────────────────────


def _draw(
    db: Session,
    sequence: Sequence,
    draw_date: date,
    now: datetime | None = None,
    prefix: str | None = None,
) -> SequenceDrawResponse:
    """Internal: draw a number from a sequence, returning raw int and formatted string.

    ``prefix``, when given, replaces the sequence's own stored prefix for
    this one draw only -- the row's own prefix column, suffix, padding and
    counter are untouched. Validated the same way a stored prefix is
    (``validate_template``), so a caller's own typo (an unknown ``%(...)s``
    token) fails loudly here rather than leaving one unresolved in a
    printed document number.
    """
    if now is None:
        now = datetime.now()
    if prefix is not None:
        validate_template(prefix)

    # Resolve which table/row to draw from
    restarts = sequence.restart_number != SequenceRestartPeriod.false
    if restarts:
        target_range = _find_or_create_date_range(db, sequence, draw_date)
        counter_row = target_range
        counter_table = "sequence_date_ranges"
    else:
        counter_row = sequence
        counter_table = "sequences"

    # Draw based on implementation. Read from `sequence`, never `counter_row`:
    # when the sequence restarts, counter_row is a SequenceDateRange, which
    # has no `implementation` column -- the implementation belongs to the
    # sequence as a whole, and its date ranges inherit it.
    if sequence.implementation == SequenceImplementation.standard:
        if not counter_row.db_sequence_name:
            # First draw on this row; provision the native sequence
            name = _db_sequence_name(counter_row.id, is_date_range=restarts)
            _create_native_sequence(
                db,
                name,
                start=counter_row.number_next,
                increment=sequence.number_increment,
            )
            counter_row.db_sequence_name = name
            db.flush()

        raw_number = _draw_native_nextval(db, counter_row.db_sequence_name)
    else:
        # no_gap: row-locked draw
        raw_number = _draw_no_gap(
            db,
            table=counter_table,
            row_id=counter_row.id,
            increment=sequence.number_increment,
        )

    # Format the result
    range_start_date = counter_row.date_from if restarts else None

    # Insert the zero-padded number
    if sequence.padding > 0:
        padded = _zero_pad(raw_number, sequence.padding)
    else:
        padded = str(raw_number)

    formatted = (
        (sequence.prefix if prefix is None else prefix) + sequence.suffix + padded
    )
    formatted = interpolate_template(
        formatted,
        draw_date=draw_date,
        range_start_date=range_start_date,
        now=now,
    )

    return SequenceDrawResponse(number=raw_number, formatted=formatted)


def _scoped_or_404(db: Session, sequence_id: UUID, *, company_id: UUID) -> Sequence:
    """Fetch one sequence this caller may touch: its own company's, or a
    global one (``company_id IS NULL``) -- the same ``[company_id, None]``
    fallback ``next_by_code`` already resolves by. A sequence belonging to a
    *different*, specific company 404s rather than 403s, so a guessed id
    never confirms that another tenant's row exists.
    """
    sequence = (
        db.query(Sequence)
        .filter(
            Sequence.id == sequence_id,
            Sequence.company_id.in_([company_id, None]),
        )
        .first()
    )
    if sequence is None:
        raise HTTPException(status_code=404, detail="Sequence not found.")
    return sequence


def next_by_id(
    db: Session,
    sequence_id: UUID,
    *,
    company_id: UUID,
    draw_date: date | None = None,
    prefix: str | None = None,
) -> SequenceDrawResponse:
    """Draw the next number for a sequence by its ID, scoped to company.

    Args:
        db: Database session.
        sequence_id: UUID of the Sequence row.
        company_id: Company the caller belongs to.
        draw_date: Date for template interpolation (defaults to today).
        prefix: Replaces the sequence's own stored prefix for this one draw
            only (see ``_draw``'s docstring). Omit to use the row's own.

    Returns:
        SequenceDrawResponse with raw number and formatted string.

    Raises:
        HTTPException(404) if the sequence is not found or belongs to
        another company.
    """
    if draw_date is None:
        draw_date = date.today()

    sequence = _scoped_or_404(db, sequence_id, company_id=company_id)
    return _draw(db, sequence, draw_date, prefix=prefix)


def next_by_code(
    db: Session,
    company_id: UUID,
    code: str,
    *,
    draw_date: date | None = None,
    prefix: str | None = None,
) -> SequenceDrawResponse | None:
    """Draw the next number for a sequence by code, scoped to company.

    Resolves company_id IN (provided_company, NULL) preferring the specific company.
    Returns None if no sequence is found (never raises).

    Args:
        db: Database session.
        company_id: Company ID to scope the search.
        code: Code of the sequence (non-unique).
        draw_date: Date for template interpolation (defaults to today).
        prefix: Replaces the sequence's own stored prefix for this one draw
            only -- e.g. a caller that composes a per-study or per-site
            prefix itself rather than keeping one fixed prefix per code.
            See ``_draw``'s docstring. Omit to use the row's own prefix.

    Returns:
        SequenceDrawResponse with raw number and formatted string, or None if unconfigured.
    """
    if draw_date is None:
        draw_date = date.today()

    # Prefer company-specific sequence, fall back to global (company_id=NULL)
    sequence = (
        db.query(Sequence)
        .filter(
            Sequence.code == code,
            Sequence.company_id.in_([company_id, None]),
        )
        .order_by(Sequence.company_id.desc())
        .first()
    )

    if not sequence:
        return None

    return _draw(db, sequence, draw_date, prefix=prefix)


def get_sequence_with_preview(
    db: Session,
    sequence_id: UUID,
    *,
    company_id: UUID,
) -> SequenceResponse:
    """Get a sequence with non-mutating preview of the next number, scoped
    to company (see `_scoped_or_404`).

    Args:
        db: Database session.
        sequence_id: UUID of the Sequence.
        company_id: Company the caller belongs to.

    Returns:
        SequenceResponse including next_number_preview and next_number_formatted_preview.
    """
    sequence = _scoped_or_404(db, sequence_id, company_id=company_id)

    # Compute preview
    preview_number: int | None = None
    preview_formatted: str | None = None

    restarts = sequence.restart_number != SequenceRestartPeriod.false
    if sequence.active:
        try:
            if restarts:
                target_range = _find_or_create_date_range(db, sequence, date.today())
                counter_row = target_range
            else:
                counter_row = sequence

            # Same as the draw path above: the implementation lives on the
            # sequence, not on its per-period counter row.
            if sequence.implementation == SequenceImplementation.standard:
                if counter_row.db_sequence_name:
                    preview_number = _preview_native_next(
                        db, counter_row.db_sequence_name, sequence.number_increment
                    )
            else:
                preview_number = counter_row.number_next

            if preview_number is not None:
                padded = (
                    _zero_pad(preview_number, sequence.padding)
                    if sequence.padding > 0
                    else str(preview_number)
                )
                preview_formatted = interpolate_template(
                    sequence.prefix + sequence.suffix + padded,
                    draw_date=date.today(),
                    range_start_date=target_range.date_from if restarts else None,
                )
        except Exception:
            # If preview fails, just leave it None
            pass

    return SequenceResponse(
        id=sequence.id,
        name=sequence.name,
        code=sequence.code,
        implementation=sequence.implementation,
        active=sequence.active,
        prefix=sequence.prefix,
        suffix=sequence.suffix,
        number_next=sequence.number_next,
        number_increment=sequence.number_increment,
        padding=sequence.padding,
        company_id=sequence.company_id,
        restart_number=sequence.restart_number,
        next_number_preview=preview_number,
        next_number_formatted_preview=preview_formatted,
        created_at=sequence.created_at,
        updated_at=sequence.updated_at,
    )


# ── CRUD + lifecycle ───────────────────────────────────────────────────────


def create_sequence(db: Session, data: SequenceCreate) -> Sequence:
    """Create a new sequence.

    If implementation=standard, provisions a backing native Postgres sequence.
    """
    validate_template(data.prefix + data.suffix)

    sequence = Sequence(
        name=data.name,
        code=data.code,
        implementation=data.implementation,
        active=data.active,
        prefix=data.prefix,
        suffix=data.suffix,
        number_next=data.number_next,
        number_increment=data.number_increment,
        padding=data.padding,
        company_id=data.company_id,
        restart_number=data.restart_number,
    )
    db.add(sequence)
    db.flush()

    if (
        data.implementation == SequenceImplementation.standard
        and data.restart_number == SequenceRestartPeriod.false
    ):
        # Provision the backing native sequence for immediate use
        name = _db_sequence_name(sequence.id, is_date_range=False)
        _create_native_sequence(
            db, name, start=data.number_next, increment=data.number_increment
        )
        sequence.db_sequence_name = name
        db.flush()

    return sequence


def update_sequence(
    db: Session, sequence_id: UUID, data: SequenceUpdate, *, company_id: UUID
) -> Sequence:
    """Update a sequence, scoped to company (see `_scoped_or_404`).

    Handles implementation switches (standard ↔ no_gap), which may require creating/dropping
    backing native sequences. Also propagates number_increment/number_next changes to
    child date-range sequences when staying standard.
    """
    sequence = _scoped_or_404(db, sequence_id, company_id=company_id)

    # Validate template if prefix/suffix changing
    if data.prefix is not None or data.suffix is not None:
        prefix = data.prefix if data.prefix is not None else sequence.prefix
        suffix = data.suffix if data.suffix is not None else sequence.suffix
        validate_template(prefix + suffix)

    # Handle implementation switch
    old_impl = sequence.implementation
    new_impl = data.implementation if data.implementation is not None else old_impl

    if old_impl != new_impl:
        # Switching from one implementation to the other
        if new_impl == SequenceImplementation.standard:
            # Switching TO standard: create native sequence(s)
            name = _db_sequence_name(sequence.id, is_date_range=False)
            start_at = (
                data.number_next
                if data.number_next is not None
                else sequence.number_next
            )
            _create_native_sequence(
                db,
                name,
                start=start_at,
                increment=data.number_increment or sequence.number_increment,
            )
            sequence.db_sequence_name = name

            # Also provision child date ranges if applicable
            if sequence.restart_number != SequenceRestartPeriod.false:
                for child_range in sequence.date_ranges:
                    child_name = _db_sequence_name(child_range.id, is_date_range=True)
                    child_start = (
                        data.number_next
                        if data.number_next is not None
                        else child_range.number_next
                    )
                    _create_native_sequence(
                        db,
                        child_name,
                        start=child_start,
                        increment=data.number_increment or sequence.number_increment,
                    )
                    child_range.db_sequence_name = child_name
        else:
            # Switching TO no_gap: drop native sequence(s)
            if sequence.db_sequence_name:
                _drop_native_sequence(db, sequence.db_sequence_name)
                sequence.db_sequence_name = None

            if sequence.restart_number != SequenceRestartPeriod.false:
                for child_range in sequence.date_ranges:
                    if child_range.db_sequence_name:
                        _drop_native_sequence(db, child_range.db_sequence_name)
                        child_range.db_sequence_name = None

    # Apply updates
    if data.name is not None:
        sequence.name = data.name
    if data.code is not None:
        sequence.code = data.code
    if data.implementation is not None:
        sequence.implementation = data.implementation
    if data.active is not None:
        sequence.active = data.active
    if data.prefix is not None:
        sequence.prefix = data.prefix
    if data.suffix is not None:
        sequence.suffix = data.suffix
    if data.number_increment is not None:
        sequence.number_increment = data.number_increment
        # Propagate to native sequences if staying standard
        if sequence.implementation == SequenceImplementation.standard:
            if sequence.db_sequence_name:
                _alter_native_sequence_increment(
                    db, sequence.db_sequence_name, data.number_increment
                )
            if sequence.restart_number != SequenceRestartPeriod.false:
                for child_range in sequence.date_ranges:
                    if child_range.db_sequence_name:
                        _alter_native_sequence_increment(
                            db, child_range.db_sequence_name, data.number_increment
                        )
    if data.number_next is not None:
        sequence.number_next = data.number_next
        # Propagate to native sequences if staying standard
        if (
            sequence.implementation == SequenceImplementation.standard
            and sequence.db_sequence_name
        ):
            _alter_native_sequence_restart(
                db, sequence.db_sequence_name, data.number_next
            )
    if data.padding is not None:
        sequence.padding = data.padding
    if data.company_id is not None:
        sequence.company_id = data.company_id
    if data.restart_number is not None:
        sequence.restart_number = data.restart_number

    db.flush()
    return sequence


def delete_sequence(db: Session, sequence_id: UUID, *, company_id: UUID) -> None:
    """Delete a sequence and its backing native sequence(s), scoped to
    company (see `_scoped_or_404`)."""
    sequence = _scoped_or_404(db, sequence_id, company_id=company_id)

    # Drop native sequences for this sequence and all date ranges. A missing or
    # already-dropped native sequence must not block deleting the row, so the
    # failure is suppressed rather than handled.
    if sequence.db_sequence_name:
        with contextlib.suppress(Exception):
            _drop_native_sequence(db, sequence.db_sequence_name)

    for child_range in sequence.date_ranges:
        if child_range.db_sequence_name:
            with contextlib.suppress(Exception):
                _drop_native_sequence(db, child_range.db_sequence_name)

    db.delete(sequence)
    safe_flush(db)


def set_number_next(
    db: Session,
    sequence_or_range: Sequence | SequenceDateRange,
    value: int,
) -> None:
    """Administrative overwrite of a sequence counter (no draw, just set).

    Used by bulk operations like sop_tracker's recompute_all_codes.
    For standard implementation, updates the native sequence via RESTART WITH.
    For no_gap, just updates the column.
    """
    sequence_or_range.number_next = value

    if isinstance(sequence_or_range, Sequence):
        if (
            sequence_or_range.implementation == SequenceImplementation.standard
            and sequence_or_range.db_sequence_name
        ):
            _alter_native_sequence_restart(
                db, sequence_or_range.db_sequence_name, value
            )
    else:
        if (
            sequence_or_range.sequence.implementation == SequenceImplementation.standard
            and sequence_or_range.db_sequence_name
        ):
            _alter_native_sequence_restart(
                db, sequence_or_range.db_sequence_name, value
            )
    db.flush()
