"""Chemical Inventory — CRUD, numbering, barcode, archive, bulk delete.

One service module (not a package, unlike Substance Tracker): this module has
no custody/usage log to split out, just the chemical register and its five
pick-lists.
"""

from __future__ import annotations

from datetime import UTC, datetime
from datetime import date as date_type
from typing import TypeVar
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Query, Session, selectinload

from api.v1.chatter.models import MessageType
from api.v1.chatter.schemas import MessageCreate
from api.v1.chatter.services import post_message
from api.v1.maintenance.models import MtEquipment
from api.v1.products.models import UoM
from api.v1.substance_tracker.domain.barcode import generate_barcode
from api.v1.substance_tracker.models import ReferenceDomain
from api.v1.substance_tracker.services import reference_values as st_reference_service
from core.db import safe_commit, safe_flush
from core.model import BaseModel

from . import chatter_log
from .models import (
    ChemContainer,
    ChemFate,
    Chemical,
    ChemicalStorageOptionLink,
    ChemNumberCounter,
    ChemReceiptCondition,
    ChemStorageCondition,
    ChemStorageOption,
)

ENTITY = "chem_chemical"

#: How many times to re-roll a colliding barcode before giving up. Same bound
#: and reasoning as Substance Tracker's own `_BARCODE_ATTEMPTS`.
_BARCODE_ATTEMPTS = 5

T = TypeVar("T", bound=BaseModel)


# ── Company scoping ──────────────────────────────────────────────────────────


def scoped(db: Session, model: type[T], company_id: UUID) -> Query[T]:
    return db.query(model).filter(model.company_id == company_id)


def get_or_404(
    db: Session,
    model: type[T],
    record_id: UUID,
    company_id: UUID,
    *,
    label: str | None = None,
) -> T:
    record = scoped(db, model, company_id).filter(model.id == record_id).first()
    if record is None:
        name = label or model.__name__
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": f"{name} not found"},
        )
    return record


# ── Lookups: one generic CRUD, five routes ──────────────────────────────────
#
# All five tables are `name` (+ Container's two extra text fields), unique
# per company. Controllers pass their own model/schema; the logic underneath
# is identical, so it lives once here rather than five times.


def list_lookup(db: Session, model: type[T], *, company_id: UUID) -> list[T]:
    return scoped(db, model, company_id).order_by(model.name).all()


def create_lookup(db: Session, model: type[T], data, *, company_id: UUID) -> T:
    record = model(company_id=company_id, **data.model_dump())
    db.add(record)
    safe_commit(db)
    db.refresh(record)
    return record


def update_lookup(
    db: Session, model: type[T], record_id: UUID, data, *, company_id: UUID
) -> T:
    record = get_or_404(db, model, record_id, company_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(record, field, value)
    safe_commit(db)
    db.refresh(record)
    return record


def delete_lookup(
    db: Session, model: type[T], record_id: UUID, *, company_id: UUID
) -> None:
    """Hard-delete a pick-list entry.

    Every FK into these tables is RESTRICT or SET NULL, so a value a chemical
    still uses either blocks the delete (409, via `safe_commit`) or is
    quietly cleared — matching Substance Tracker's own lookup-delete
    behaviour exactly.
    """
    record = get_or_404(db, model, record_id, company_id)
    db.delete(record)
    safe_commit(db)


def bulk_delete_lookup(
    db: Session, model: type[T], ids: list[UUID], *, company_id: UUID
) -> int:
    """All-or-nothing, same rule as the chemical register's own bulk delete."""
    records = scoped(db, model, company_id).filter(model.id.in_(ids)).all()
    missing = set(ids) - {r.id for r in records}
    if missing:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "not_found",
                "message": f"{len(missing)} of the selected rows no longer exist",
            },
        )
    for record in records:
        db.delete(record)
    safe_commit(db)
    return len(records)


# ── Container (the one lookup with its own extra fields) ───────────────────

#: Unlike the other four pick-lists, a container carries a real weight --
#: so unlike `create_lookup`/`update_lookup`, its FK needs validating before
#: the generic write.


def create_container(db: Session, data, *, company_id: UUID) -> ChemContainer:
    if data.container_weight_unit_id is not None:
        get_or_404(
            db,
            UoM,
            data.container_weight_unit_id,
            company_id,
            label="Container weight unit",
        )
    return create_lookup(db, ChemContainer, data, company_id=company_id)


def update_container(
    db: Session, record_id: UUID, data, *, company_id: UUID
) -> ChemContainer:
    payload = data.model_dump(exclude_unset=True)
    if (
        "container_weight_unit_id" in payload
        and payload["container_weight_unit_id"] is not None
    ):
        get_or_404(
            db,
            UoM,
            payload["container_weight_unit_id"],
            company_id,
            label="Container weight unit",
        )
    return update_lookup(db, ChemContainer, record_id, data, company_id=company_id)


# ── Chemical number ──────────────────────────────────────────────────────────


def _next_daily_counter(db: Session, *, company_id: UUID, day: date_type) -> int:
    """Draw and increment today's counter, row-locked.

    Mirrors `sequences/services.py::_find_or_create_date_range`'s own
    insert-then-recover-from-the-race shape for a brand-new day's first row:
    optimistic insert inside a savepoint, and on the unique-constraint
    collision, re-query and lock what the other transaction just created.
    """
    row = db.execute(
        text(
            "SELECT id, last_number FROM chem_number_counters "
            "WHERE company_id = :company_id AND day = :day FOR UPDATE"
        ),
        {"company_id": company_id, "day": day},
    ).first()

    if row is None:
        try:
            with db.begin_nested():
                counter = ChemNumberCounter(
                    company_id=company_id, day=day, last_number=1
                )
                db.add(counter)
                db.flush()
            return 1
        except IntegrityError:
            row = db.execute(
                text(
                    "SELECT id, last_number FROM chem_number_counters "
                    "WHERE company_id = :company_id AND day = :day FOR UPDATE"
                ),
                {"company_id": company_id, "day": day},
            ).one()

    next_value = row.last_number + 1
    db.execute(
        text("UPDATE chem_number_counters SET last_number = :n WHERE id = :id"),
        {"n": next_value, "id": row.id},
    )
    db.flush()
    return next_value


def _format_chemical_number(day: date_type, counter: int) -> str:
    """``C{YYMMDD} - {NN}``, e.g. ``C260224 - 03``. A counter past 99 widens
    rather than wraps — a long number is cosmetic, a duplicate is not."""
    return f"C{day:%y%m%d} - {counter:02d}"


def _next_chemical_number(db: Session, *, company_id: UUID) -> str:
    today = date_type.today()
    counter = _next_daily_counter(db, company_id=company_id, day=today)
    return _format_chemical_number(today, counter)


# ── Barcode ──────────────────────────────────────────────────────────────────


def _validate_barcode_unique(
    db: Session, *, company_id: UUID, barcode: str, exclude_id: UUID | None = None
) -> None:
    query = scoped(db, Chemical, company_id).filter(Chemical.barcode == barcode)
    if exclude_id is not None:
        query = query.filter(Chemical.id != exclude_id)
    if query.first() is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "chemical.barcode_taken",
                "message": f"Barcode {barcode!r} already belongs to another chemical.",
            },
        )


def _unique_barcode(db: Session, *, company_id: UUID) -> str:
    for _ in range(_BARCODE_ATTEMPTS):
        candidate = generate_barcode()
        taken = (
            scoped(db, Chemical, company_id)
            .filter(Chemical.barcode == candidate)
            .first()
        )
        if taken is None:
            return candidate
    raise HTTPException(
        status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail={
            "code": "chemical.barcode_exhausted",
            "message": f"could not find an unused barcode in {_BARCODE_ATTEMPTS} attempts",
        },
    )


def _resolve_barcode(db: Session, *, company_id: UUID, requested: str | None) -> str:
    """A caller-chosen barcode, trimmed and checked; a generated one if none
    was given. On update, Odoo's own `write` only fills a barcode in when the
    record has none — mirrored by callers only invoking this when the current
    value is blank, never to replace an existing one (see `update_chemical`)."""
    if requested:
        code = requested.strip()
        if code:
            _validate_barcode_unique(db, company_id=company_id, barcode=code)
            return code
    return _unique_barcode(db, company_id=company_id)


# ── Reference validation ─────────────────────────────────────────────────────

#: Real convertible units of mass/volume go straight to `products.UoM`, the
#: one table every module keeps those in — folded into the same
#: `(field, model, label)` shape as the plain lookup fields below, since both
#: are just "fetch this row in this tenant or 404."
_LOOKUP_FIELDS: tuple[tuple[str, type[BaseModel], str], ...] = (
    ("fate_id", ChemFate, "Fate"),
    ("storage_condition_id", ChemStorageCondition, "Storage condition"),
    ("receipt_condition_id", ChemReceiptCondition, "Receipt condition"),
    ("container_id", ChemContainer, "Container"),
    ("amount_received_unit_id", UoM, "Amount unit"),
    (
        "chemical_and_container_weight_unit_id",
        UoM,
        "Chemical and container weight unit",
    ),
    ("balance_used_equipment_id", MtEquipment, "Balance used"),
)

#: `storage_location_id` points into Substance Tracker's shared
#: `st_reference_value` table — reused rather than duplicated, the one
#: lookup Odoo itself shares between the two modules.
_SHARED_REFERENCE_FIELDS: tuple[tuple[str, ReferenceDomain, str], ...] = (
    ("storage_location_id", ReferenceDomain.storage_location, "Storage location"),
)


def _validate_references(db: Session, *, company_id: UUID, values: dict) -> None:
    for field, model, label in _LOOKUP_FIELDS:
        if field in values and values[field] is not None:
            get_or_404(db, model, values[field], company_id, label=label)
    for field, domain, label in _SHARED_REFERENCE_FIELDS:
        if field in values and values[field] is not None:
            st_reference_service.assert_in_domain(
                db,
                company_id=company_id,
                value_id=values[field],
                domain=domain,
                label=label,
            )


def _set_storage_options(
    db: Session, chemical: Chemical, option_ids: list[UUID], *, company_id: UUID
) -> None:
    for option_id in option_ids:
        get_or_404(db, ChemStorageOption, option_id, company_id, label="Storage option")
    chemical.storage_options = [
        ChemicalStorageOptionLink(company_id=company_id, option_id=option_id)
        for option_id in dict.fromkeys(option_ids)
    ]


def _storage_option_names(
    db: Session, option_ids: list[UUID], company_id: UUID
) -> list[str]:
    """Names for a chemical's storage options, in the given order -- used only
    to word the before/after note `_set_storage_options` itself can't write,
    since by the time it runs the "before" list is already gone."""
    if not option_ids:
        return []
    name_by_id = {
        row.id: row.name
        for row in scoped(db, ChemStorageOption, company_id)
        .filter(ChemStorageOption.id.in_(option_ids))
        .all()
    }
    return [name_by_id.get(option_id, str(option_id)) for option_id in option_ids]


# ── Chemicals: CRUD ──────────────────────────────────────────────────────────


def _with_children(db: Session, company_id: UUID):
    return scoped(db, Chemical, company_id).options(
        selectinload(Chemical.storage_options)
    )


def get_chemical(db: Session, chemical_id: UUID, *, company_id: UUID) -> Chemical:
    record = _with_children(db, company_id).filter(Chemical.id == chemical_id).first()
    if record is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Chemical not found"},
        )
    return record


#: Sortable columns for `list_chemicals`, keyed by the frontend's field name.
#: A `sort` value of `"-name"` means descending; an unrecognized key falls
#: back to the default (`date_received`), matching `products`' own
#: `sort`-param convention (products/services.py's `product_templates_query`).
CHEMICAL_SORT_COLUMNS = {
    "name": Chemical.name,
    "chemical_number": Chemical.chemical_number,
    "date_received": Chemical.date_received,
    "created_at": Chemical.created_at,
    "expiration_date": Chemical.expiration_date,
    "department": Chemical.department,
    "amount_received": Chemical.amount_received,
    "active": Chemical.active,
}


def list_chemicals(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    active: bool | None = None,
    sort: str | None = None,
) -> list[Chemical]:
    query = _with_children(db, company_id)
    if active is not None:
        query = query.filter(Chemical.active.is_(active))
    if q:
        needle = f"%{q.strip()}%"
        query = query.filter(
            Chemical.chemical_number.ilike(needle)
            | Chemical.name.ilike(needle)
            | Chemical.barcode.ilike(needle)
        )

    # No `sort` at all keeps the original default: newest received first.
    key = (sort or "date_received").lstrip("-")
    descending = sort is None or sort.startswith("-")
    column = CHEMICAL_SORT_COLUMNS.get(key, Chemical.date_received)
    direction = column.desc() if descending else column.asc()
    # `Chemical.id` is the deterministic tie-breaker: without one, two rows
    # sharing a sort value (e.g. department) can swap positions across a page
    # boundary, duplicating or hiding a row depending on how the DB happens
    # to order ties that run.
    return query.order_by(direction.nulls_last(), Chemical.id).all()


def create_chemical(
    db: Session, data, *, company_id: UUID, actor_id: UUID | None = None
) -> Chemical:
    payload = data.model_dump(exclude_unset=True)
    option_ids = payload.pop("storage_option_ids", []) or []
    requested_barcode = payload.pop("barcode", None)

    _validate_references(db, company_id=company_id, values=payload)

    chemical = Chemical(
        company_id=company_id,
        chemical_number=_next_chemical_number(db, company_id=company_id),
        barcode=_resolve_barcode(
            db, company_id=company_id, requested=requested_barcode
        ),
        **payload,
    )
    _set_storage_options(db, chemical, option_ids, company_id=company_id)

    db.add(chemical)
    safe_flush(db)

    # A create is not a column change, so Chatter's automatic
    # __chatter_track__ listener can't see it — the thread's first line is
    # otherwise whatever gets edited later, with no record of when (or by
    # whom) the chemical was first booked in. The date is spelled out in the
    # body itself rather than left to the note's own timestamp, which the UI
    # only ever shows relative ("3 days ago") and which a printed or
    # exported audit trail would otherwise lose entirely.
    post_message(
        db,
        res_model=Chemical.__chatter_model__,
        res_id=chemical.id,
        company_id=company_id,
        author_id=actor_id,
        data=MessageCreate(
            body=(
                f"Chemical {chemical.chemical_number} ({chemical.name}) created."
                f"\nDate: {datetime.now(UTC).date().isoformat()}"
            ),
            is_internal=True,
            message_type=MessageType.note,
        ),
        auto_follow=False,
    )

    safe_commit(db)
    db.refresh(chemical)
    return chemical


def update_chemical(
    db: Session,
    chemical_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> Chemical:
    chemical = get_chemical(db, chemical_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)

    expected_version = payload.pop("expected_version", None)
    if expected_version is not None and chemical.version != expected_version:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "chemical.version_conflict",
                "message": (
                    "This chemical was changed by someone else while you were "
                    "editing. Reload and reapply your changes."
                ),
                "your_version": expected_version,
                "current_version": chemical.version,
            },
        )

    option_ids = payload.pop("storage_option_ids", None)
    if "storage_option_ids" in data.model_fields_set and not option_ids:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "chemical.storage_options_required",
                "message": "A chemical needs at least one storage option.",
            },
        )

    for field in ("storage_condition_id", "storage_location_id"):
        if field in payload and payload[field] is None:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "chemical.required_field_missing",
                    "message": f"{field} is required and cannot be cleared.",
                },
            )

    if "barcode" in payload:
        code = (payload["barcode"] or "").strip()
        if not code:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "chemical.barcode_required",
                    "message": "Barcode cannot be blank.",
                },
            )
        _validate_barcode_unique(
            db, company_id=company_id, barcode=code, exclude_id=chemical.id
        )
        payload["barcode"] = code

    _validate_references(db, company_id=company_id, values=payload)

    changes: dict[str, tuple[object, object]] = {}
    for field, new in payload.items():
        old = getattr(chemical, field)
        if old != new:
            changes[field] = (old, new)
            setattr(chemical, field, new)

    if option_ids is not None:
        old_names = _storage_option_names(
            db, [link.option_id for link in chemical.storage_options], company_id
        )
        _set_storage_options(db, chemical, option_ids, company_id=company_id)
        new_names = _storage_option_names(
            db, list(dict.fromkeys(option_ids)), company_id
        )
        chatter_log.log_storage_options_change(
            db,
            company_id=company_id,
            res_id=chemical.id,
            actor_id=actor_id,
            old_names=old_names,
            new_names=new_names,
        )

    if changes or option_ids is not None:
        chemical.version += 1

    safe_commit(db)
    db.refresh(chemical)
    return chemical


def delete_chemical(
    db: Session, chemical_id: UUID, *, company_id: UUID, actor_id: UUID | None = None
) -> None:
    chemical = get_chemical(db, chemical_id, company_id=company_id)
    chatter_log.log_deletion(
        db,
        company_id=company_id,
        res_id=chemical.id,
        actor_id=actor_id,
        what=f"Chemical {chemical.chemical_number} ({chemical.name})",
    )
    db.delete(chemical)
    safe_commit(db)


def bulk_delete_chemicals(
    db: Session, ids: list[UUID], *, company_id: UUID, actor_id: UUID | None = None
) -> int:
    """All-or-nothing, matching every other bulk delete in this app: a
    partial success would leave the caller guessing which half of their
    selection is actually gone."""
    chemicals = _with_children(db, company_id).filter(Chemical.id.in_(ids)).all()
    missing = set(ids) - {c.id for c in chemicals}
    if missing:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "chemical.not_found",
                "message": f"{len(missing)} of the selected chemicals no longer exist",
            },
        )
    for chemical in chemicals:
        chatter_log.log_deletion(
            db,
            company_id=company_id,
            res_id=chemical.id,
            actor_id=actor_id,
            what=f"Chemical {chemical.chemical_number} ({chemical.name})",
        )
        db.delete(chemical)
    safe_commit(db)
    return len(chemicals)


def _set_active(
    db: Session, chemical_id: UUID, *, company_id: UUID, active: bool
) -> Chemical:
    chemical = get_chemical(db, chemical_id, company_id=company_id)
    if chemical.active != active:
        chemical.active = active
        chemical.version += 1
        safe_commit(db)
        db.refresh(chemical)
    return chemical


def archive_chemical(db: Session, chemical_id: UUID, *, company_id: UUID) -> Chemical:
    return _set_active(db, chemical_id, company_id=company_id, active=False)


def unarchive_chemical(db: Session, chemical_id: UUID, *, company_id: UUID) -> Chemical:
    return _set_active(db, chemical_id, company_id=company_id, active=True)


__all__ = [
    "archive_chemical",
    "bulk_delete_chemicals",
    "bulk_delete_lookup",
    "create_chemical",
    "create_lookup",
    "delete_chemical",
    "delete_lookup",
    "get_chemical",
    "list_chemicals",
    "list_lookup",
    "unarchive_chemical",
    "update_chemical",
    "update_lookup",
]
