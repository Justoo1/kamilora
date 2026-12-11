"""The substance registers and their chain of custody.

One service for what the legacy system split across four near-identical modules
(test substance, reagent, controlled substance, veterinary medicine). The
custody arithmetic lives in ``domain/custody.py``; this module supplies the
rows, enforces the rules that need a database, and records everything to the
substance's Chatter thread.

Three legacy behaviours are deliberately not reproduced:

* **Numbers were counted, not drawn.** Three of the four models built a daily
  counter by comparing a ``Date`` column against ``datetime.now()`` — a
  comparison that never matches — so the count was almost always zero and
  numbers collided. Here the counter comes from a locked, year-scoped sequence.
* **Barcodes were neither valid nor unique.** See ``domain/barcode.py``.
* **Remaining amount was stored and study-dependent.** It is computed on read
  here, from the usage log alone.
"""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from api.v1.maintenance.models import MtEquipment
from api.v1.products.models import UoM
from api.v1.sequences import services as sequence_services

# The history is written to Chatter, the platform's record-history
# infrastructure, exactly as Study Radar's is -- so a substance's thread reads
# the same way a study's does and both surface in the same widget. The helper
# is Study Radar's because the two modules share one convention for it; the
# dependency runs one way, as it always did.
from api.v1.study_radar.models import Study
from api.v1.study_radar.services import chatter_log
from core.db import register_constraint_message, safe_commit, safe_flush
from core.validators import (
    FieldValueError,
    check_date_order,
    company_today,
    field_error,
)

from ..domain.barcode import (
    KIND_PREFIXES,
    controlled_substance_prefix,
    generate_barcode,
    is_valid_ean13,
)
from ..domain.custody import (
    CustodyBalance,
    DeaSchedule,
    SubstanceKind,
    UsageFact,
    compute_balance,
    validate_checkout,
    validate_dea_schedule,
    validate_not_expired,
    validate_withdrawal_against_balance,
)
from ..domain.errors import DomainError
from ..models import (
    ReferenceDomain,
    Substance,
    SubstanceConcentration,
    SubstanceReferenceValue,
    SubstanceStorageOption,
    SubstanceStudyLink,
    SubstanceUsage,
)
from ._scope import get_or_404, scoped

ENTITY = "st_substance"

# Backstop for anything that slips past the checks below (CB-19) — never the
# generic "A conflicting record already exists." `create_substance` and
# `update_substance` already catch this earlier as a clean 422 field error;
# this only fires for a write path that bypasses both (e.g. a bulk import).
register_constraint_message(
    "ck_st_substance_received_before_expiry",
    "Expiration date must be on or after Date received.",
)


#: One sequence per register, so a gap in the reagent numbers does not appear
#: in the controlled-substance log — which an inspector would ask about.
SEQUENCE_CODES: dict[SubstanceKind, str] = {
    SubstanceKind.test_article: "st_test_article",
    SubstanceKind.reagent: "st_reagent",
    SubstanceKind.controlled: "st_controlled_substance",
    SubstanceKind.veterinary: "st_veterinary_medicine",
}

#: How many already-used numbers ``_next_number`` skips before giving up.
_NUMBER_DRAW_ATTEMPTS = 100

#: How many times to re-roll a colliding barcode before giving up. Collisions
#: are vanishingly rare across 10^12 bodies; the bound exists so a
#: misconfiguration fails loudly instead of spinning.
_BARCODE_ATTEMPTS = 5


def _domain_error(exc: DomainError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_hint,
        detail={"code": exc.code, "message": exc.message, **exc.details},
    )


def assert_may_handle(kind: SubstanceKind, held_permissions: frozenset[str]) -> None:
    """The controlled register needs a verb of its own, on top of the usual one.

    A narrowing check, not a replacement, so it cannot live in a route guard:
    the same endpoint serves all four registers and only learns which one it is
    dealing with from the payload or the row.

    This is the legacy ``substance_tracker_controlled_substance_manager`` group,
    kept as an add-on so a Pharmacy User can be trusted with Schedule II
    material without being made a manager to get there. In the legacy module it
    only gated editing the drug *name* list, not handling the material.
    """
    if kind is not SubstanceKind.controlled:
        return
    if "manage_controlled" not in held_permissions:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail={
                "code": "substance.controlled_forbidden",
                "message": (
                    "Handling controlled substances requires the Controlled "
                    "Substance Manager role."
                ),
            },
        )


def _with_children(db: Session, company_id: UUID):
    return scoped(db, Substance, company_id).options(
        selectinload(Substance.concentrations),
        selectinload(Substance.storage_options),
        selectinload(Substance.study_links),
    )


def get_substance(db: Session, substance_id: UUID, *, company_id: UUID) -> Substance:
    record = _with_children(db, company_id).filter(Substance.id == substance_id).first()
    if record is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Substance not found"},
        )
    return record


#: Sortable columns for `list_substances`, keyed by the frontend's field name.
#: A `sort` value of `"-name"` means descending; an unrecognized key falls
#: back to the default order, matching `chem_inventory`'s own convention
#: (`chem_inventory/services.py::CHEMICAL_SORT_COLUMNS`).
SUBSTANCE_SORT_COLUMNS = {
    "kind": Substance.kind,
    "number": Substance.number,
    "name": Substance.name,
    "dea_schedule": Substance.dea_schedule,
    "batch_lot_number": Substance.batch_lot_number,
    "catalog_number": Substance.catalog_number,
    "date_received": Substance.date_received,
    "expiration_date": Substance.expiration_date,
    "created_at": Substance.created_at,
}


def list_substances(
    db: Session,
    *,
    company_id: UUID,
    kind: SubstanceKind | None = None,
    q: str | None = None,
    study_id: UUID | None = None,
    storage_location_id: UUID | None = None,
    expiring_before: date_type | None = None,
    disposed: bool | None = None,
    include_inactive: bool = False,
    sort: str | None = None,
) -> list[Substance]:
    query = _with_children(db, company_id)

    if kind is not None:
        query = query.filter(Substance.kind == kind)
    if not include_inactive:
        query = query.filter(Substance.is_active.is_(True))
    if storage_location_id is not None:
        query = query.filter(Substance.storage_location_id == storage_location_id)
    if expiring_before is not None:
        query = query.filter(
            Substance.expiration_date.isnot(None),
            Substance.expiration_date <= expiring_before,
        )
    if disposed is not None:
        # The legacy "Substance Disposed List" filtered on `fate_id != False`.
        # A recorded fate is what makes a substance disposed of.
        query = (
            query.filter(Substance.fate_id.isnot(None))
            if disposed
            else query.filter(Substance.fate_id.is_(None))
        )
    if study_id is not None:
        query = query.filter(
            Substance.id.in_(
                select(SubstanceStudyLink.substance_id).where(
                    SubstanceStudyLink.study_id == study_id
                )
            )
        )
    if q:
        needle = f"%{q.strip()}%"
        query = query.filter(
            Substance.number.ilike(needle)
            | Substance.name.ilike(needle)
            | Substance.batch_lot_number.ilike(needle)
            | Substance.barcode.ilike(needle)
        )

    if sort:
        key = sort.lstrip("-")
        column = SUBSTANCE_SORT_COLUMNS.get(key, Substance.number)
        direction = column.desc() if sort.startswith("-") else column.asc()
        # `Substance.id` is the deterministic tie-breaker: without one, two
        # rows sharing a sort value can swap positions across a page
        # boundary, duplicating or hiding a row.
        query = query.order_by(direction.nulls_last(), Substance.id)
    else:
        # Newest received first. Substances with no date received go last,
        # newest registered first among themselves.
        query = query.order_by(
            Substance.date_received.desc().nulls_last(),
            Substance.created_at.desc(),
            Substance.id,
        )

    return query.all()


def find_by_barcode(db: Session, *, company_id: UUID, barcode: str) -> Substance | None:
    """Resolve a scan. Returns ``None`` rather than raising — an unknown
    barcode at a bench scanner is an ordinary event, not an error."""
    return (
        _with_children(db, company_id)
        .filter(Substance.barcode == barcode.strip())
        .first()
    )


# ── Numbering and barcodes ────────────────────────────────────────────────────


def _controlled_name_code(
    db: Session, *, company_id: UUID, name_ref_id: UUID | None
) -> str:
    if name_ref_id is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "substance.name_ref_required",
                "message": (
                    "a controlled substance must pick its name from the curated "
                    "list, so every DEA log entry names the drug the same way"
                ),
            },
        )
    value = get_or_404(
        db, SubstanceReferenceValue, name_ref_id, company_id, label="Substance name"
    )
    if value.domain != ReferenceDomain.controlled_substance_name.value:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "substance.name_ref_wrong_domain",
                "message": (
                    "name_ref_id must reference a 'controlled_substance_name' "
                    f"value, got '{value.domain}'"
                ),
            },
        )
    return value.code


def _next_number(
    db: Session, *, company_id: UUID, kind: SubstanceKind, name_code: str | None
) -> str:
    """``PREFIX-YY-NNNN``, drawn from the sequence alone -- no local counter
    or formatting of our own. The prefix (the drug's own code for a
    controlled substance, else the fixed ``KIND_PREFIXES`` entry) is resolved
    first, before anything is drawn, so a bad ``name_code`` never burns a
    counter value on a request that was going to fail anyway -- exactly the
    kind of gap a DEA inspection asks about. ``%(y)s`` in the override
    resolves to the 2-digit year; the sequence's own ``padding`` and
    ``restart_number`` do the rest (see ``seed.py``).
    """
    code = SEQUENCE_CODES[kind]
    try:
        prefix = (
            controlled_substance_prefix(name_code)
            if kind is SubstanceKind.controlled
            else KIND_PREFIXES[kind]
        )
    except DomainError as exc:
        raise _domain_error(exc) from exc

    # The company's day, not the server's: the number carries the date the
    # substance was registered, and a US evening is already tomorrow in UTC.
    today = company_today(db, company_id)
    # A number can already be taken when the counter restarts mid-day -- the
    # day a sequence is switched to daily, today's numbers came from the old
    # yearly counter. Skip those rather than fail every create on the unique
    # constraint (the failed draw rolls back, so a retry would draw it again).
    for _ in range(_NUMBER_DRAW_ATTEMPTS):
        draw = sequence_services.next_by_code(
            db, company_id, code, draw_date=today, prefix=f"{prefix}"
        )
        if draw is None:
            raise HTTPException(
                status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={
                    "code": "substance.sequence_missing",
                    "message": f"no '{code}' sequence is configured for this company",
                },
            )
        taken = (
            scoped(db, Substance, company_id)
            .filter(Substance.number == draw.formatted)
            .first()
        )
        if taken is None:
            return draw.formatted
    raise HTTPException(
        status_code=http_status.HTTP_409_CONFLICT,
        detail={
            "code": "substance.number_exhausted",
            "message": (
                f"The '{code}' sequence keeps drawing numbers that are already "
                "used. Check its settings in Settings → Sequences."
            ),
        },
    )


def _validate_barcode_unique(
    db: Session, *, company_id: UUID, barcode: str, exclude_id: UUID | None = None
) -> None:
    """The uniqueness a caller-chosen barcode gets checked against.

    The unique index (``uq_st_substance_barcode``) is still the real
    guarantee; this only turns a collision into a 409 with the barcode named,
    instead of a bare IntegrityError.
    """
    query = scoped(db, Substance, company_id).filter(Substance.barcode == barcode)
    if exclude_id is not None:
        query = query.filter(Substance.id != exclude_id)
    if query.first() is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "substance.barcode_taken",
                "message": f"Barcode {barcode!r} already belongs to another substance.",
            },
        )


def _resolve_barcode(db: Session, *, company_id: UUID, requested: str | None) -> str:
    """A caller-chosen barcode, trimmed and checked; a generated one if none
    was given — the same choice ``barcode`` (auto-generated if empty) made."""
    if requested:
        code = requested.strip()
        if code:
            _validate_barcode_unique(db, company_id=company_id, barcode=code)
            return code
    return _unique_barcode(db, company_id=company_id)


def _unique_barcode(db: Session, *, company_id: UUID) -> str:
    """A fresh EAN-13 nothing in this tenant already carries.

    The unique index is still the real guarantee; this only avoids handing the
    caller a 409 for something the server could have retried itself.
    """
    for _ in range(_BARCODE_ATTEMPTS):
        candidate = generate_barcode()
        taken = (
            scoped(db, Substance, company_id)
            .filter(Substance.barcode == candidate)
            .first()
        )
        if taken is None:
            return candidate
    raise HTTPException(
        status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail={
            "code": "substance.barcode_exhausted",
            "message": (
                f"could not find an unused barcode in {_BARCODE_ATTEMPTS} attempts"
            ),
        },
    )


# ── Creation and update ───────────────────────────────────────────────────────


def _validate_reference(
    db: Session,
    *,
    company_id: UUID,
    value_id: UUID | None,
    domain: ReferenceDomain,
    label: str,
) -> None:
    """Keep a pick-list field pointing at its own list.

    The cost of collapsing thirty tables into one is that nothing stops a
    storage condition being used as a container; this is where that is paid.
    """
    if value_id is None:
        return
    value = get_or_404(db, SubstanceReferenceValue, value_id, company_id, label=label)
    if value.domain != domain.value:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "substance.reference_wrong_domain",
                "message": (
                    f"{label} must reference a '{domain.value}' value, "
                    f"got '{value.domain}'"
                ),
            },
        )


_REFERENCE_FIELDS: tuple[tuple[str, ReferenceDomain, str], ...] = (
    ("container_id", ReferenceDomain.container, "Container"),
    ("receipt_condition_id", ReferenceDomain.receipt_condition, "Receipt condition"),
    ("storage_condition_id", ReferenceDomain.storage_condition, "Storage condition"),
    ("storage_location_id", ReferenceDomain.storage_location, "Storage location"),
    ("fate_id", ReferenceDomain.fate, "Fate"),
)

#: These two are real convertible units of mass/volume, so they FK into
#: `products.uoms` rather than this module's own pick-list -- see the
#: comment on `Substance.amount_received_unit_id` in `models.py`.
_UOM_FIELDS: tuple[tuple[str, str], ...] = (
    ("amount_received_unit_id", "Amount unit"),
    ("container_weight_unit_id", "Container weight unit"),
)

#: FKs into another module's own table, validated with a plain `get_or_404`
#: rather than this module's `(domain, code)` pick-list check -- the same
#: shape `chem_inventory.services._LOOKUP_FIELDS` uses for its own equipment
#: field.
_FK_FIELDS: tuple[tuple[str, type, str], ...] = (
    ("balance_used_equipment_id", MtEquipment, "Balance used"),
)


def _validate_uom(
    db: Session, *, company_id: UUID, value_id: UUID | None, label: str
) -> None:
    if value_id is None:
        return
    get_or_404(db, UoM, value_id, company_id, label=label)


def _validate_all_references(db: Session, *, company_id: UUID, values: dict) -> None:
    for field, domain, label in _REFERENCE_FIELDS:
        if field in values:
            _validate_reference(
                db,
                company_id=company_id,
                value_id=values[field],
                domain=domain,
                label=label,
            )
    for field, label in _UOM_FIELDS:
        if field in values:
            _validate_uom(
                db, company_id=company_id, value_id=values[field], label=label
            )
    for field, model, label in _FK_FIELDS:
        if field in values and values[field] is not None:
            get_or_404(db, model, values[field], company_id, label=label)


def _set_storage_options(
    db: Session, substance: Substance, option_ids: list[UUID], *, company_id: UUID
) -> None:
    for option_id in option_ids:
        _validate_reference(
            db,
            company_id=company_id,
            value_id=option_id,
            domain=ReferenceDomain.storage_option,
            label="Storage option",
        )
    substance.storage_options = [
        SubstanceStorageOption(company_id=company_id, option_id=option_id)
        for option_id in dict.fromkeys(option_ids)
    ]


def _option_labels(db: Session, option_ids) -> str:
    """Readable, stable-ordered text for a set of storage option ids — for the
    audit trail, which otherwise has no way to show this link-table field at
    all (it carries no FK the generic ``changes`` diff in ``update_substance``
    can resolve on its own)."""
    if not option_ids:
        return "—"
    labels = (
        db.query(SubstanceReferenceValue.label)
        .filter(SubstanceReferenceValue.id.in_(option_ids))
        .order_by(SubstanceReferenceValue.label)
        .all()
    )
    return ", ".join(label for (label,) in labels) or "—"


def _study_labels(db: Session, study_ids) -> str:
    """Readable, stable-ordered text for a set of study ids — same reason as
    ``_option_labels``: which studies a substance is linked to is exactly the
    kind of change a chain-of-custody audit trail should show."""
    if not study_ids:
        return "—"
    rows = (
        db.query(Study.study_number, Study.title).filter(Study.id.in_(study_ids)).all()
    )
    names = sorted(number or title or "Untitled study" for number, title in rows)
    return ", ".join(names) or "—"


def _set_study_links(
    db: Session, substance: Substance, study_ids: list[UUID], *, company_id: UUID
) -> None:
    wanted = list(dict.fromkeys(study_ids))
    for study_id in wanted:
        get_or_404(db, Study, study_id, company_id, label="Study")
    # Keep the links that stay and add only the new ones. Rebuilding the whole
    # list inserted a second row for every study kept before the old row was
    # deleted, so adding a study to a linked substance failed with 409.
    kept = [link for link in substance.study_links if link.study_id in wanted]
    have = {link.study_id for link in kept}
    substance.study_links = kept + [
        SubstanceStudyLink(company_id=company_id, study_id=study_id)
        for study_id in wanted
        if study_id not in have
    ]


def create_substance(
    db: Session, data, *, company_id: UUID, actor_id: UUID | None
) -> Substance:
    payload = data.model_dump(exclude_unset=True)
    kind = payload.pop("kind")
    option_ids = payload.pop("storage_option_ids", []) or []
    study_ids = payload.pop("study_ids", []) or []
    concentrations = payload.pop("concentrations", []) or []
    requested_barcode = payload.pop("barcode", None)

    try:
        validate_dea_schedule(kind=kind, dea_schedule=payload.get("dea_schedule"))
    except DomainError as exc:
        raise _domain_error(exc) from exc

    name_code = None
    if kind is SubstanceKind.controlled:
        name_code = _controlled_name_code(
            db, company_id=company_id, name_ref_id=payload.get("name_ref_id")
        )

    _validate_all_references(db, company_id=company_id, values=payload)

    substance = Substance(
        company_id=company_id,
        kind=kind,
        number=_next_number(db, company_id=company_id, kind=kind, name_code=name_code),
        barcode=_resolve_barcode(
            db, company_id=company_id, requested=requested_barcode
        ),
        **payload,
    )
    _set_storage_options(db, substance, option_ids, company_id=company_id)
    _set_study_links(db, substance, study_ids, company_id=company_id)
    substance.concentrations = [
        SubstanceConcentration(company_id=company_id, **c) for c in concentrations
    ]

    db.add(substance)
    safe_flush(db)

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_model=ENTITY,
        res_id=substance.id,
        actor_id=actor_id,
        what=f"{kind.value} {substance.number}",
    )
    safe_commit(db)
    db.refresh(substance)
    return substance


def update_substance(
    db: Session,
    substance_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> Substance:
    substance = get_substance(db, substance_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)

    expected_version = payload.pop("expected_version", None)
    if expected_version is not None and substance.version != expected_version:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "substance.version_conflict",
                "message": (
                    "This substance was changed by someone else while you were "
                    "editing. Reload and reapply your changes."
                ),
                "your_version": expected_version,
                "current_version": substance.version,
            },
        )

    option_ids = payload.pop("storage_option_ids", None)
    study_ids = payload.pop("study_ids", None)

    if "dea_schedule" in payload:
        try:
            validate_dea_schedule(
                kind=substance.kind, dea_schedule=payload["dea_schedule"]
            )
        except DomainError as exc:
            raise _domain_error(exc) from exc

    if "barcode" in payload:
        code = (payload["barcode"] or "").strip()
        if not code:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "substance.barcode_required",
                    "message": "Barcode cannot be blank.",
                },
            )
        _validate_barcode_unique(
            db, company_id=company_id, barcode=code, exclude_id=substance.id
        )
        payload["barcode"] = code

    _validate_all_references(db, company_id=company_id, values=payload)

    try:
        check_date_order(
            payload.get("date_received", substance.date_received),
            payload.get("expiration_date", substance.expiration_date),
            start_label="Date received",
            end_label="Expiration date",
            end_field="expiration_date",
        )
    except FieldValueError as exc:
        raise field_error(exc.field, str(exc)) from exc

    changes: dict[str, tuple[object, object]] = {}
    for field, new in payload.items():
        old = getattr(substance, field)
        if old != new:
            changes[field] = (old, new)
            setattr(substance, field, new)

    if option_ids is not None:
        old_option_ids = {link.option_id for link in substance.storage_options}
        new_option_ids = set(option_ids)
        if old_option_ids != new_option_ids:
            changes["storage_options"] = (
                _option_labels(db, old_option_ids),
                _option_labels(db, new_option_ids),
            )
        _set_storage_options(db, substance, option_ids, company_id=company_id)
    if study_ids is not None:
        old_study_ids = {link.study_id for link in substance.study_links}
        new_study_ids = set(study_ids)
        if old_study_ids != new_study_ids:
            changes["study_links"] = (
                _study_labels(db, old_study_ids),
                _study_labels(db, new_study_ids),
            )
        _set_study_links(db, substance, study_ids, company_id=company_id)

    if changes or option_ids is not None or study_ids is not None:
        substance.version += 1

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_model=ENTITY,
        res_id=substance.id,
        changes=changes,
        actor_id=actor_id,
        what=f"Substance {substance.number}",
        # Names the row behind a reference field (client, manufacturer, name,
        # fate, container, …) instead of printing its UUID. storage_options /
        # study_links aren't real columns on Substance, so this is a no-op
        # for them — they're already rendered as names in `changes` itself.
        obj=substance,
    )
    safe_commit(db)
    db.refresh(substance)
    return substance


def delete_substance(
    db: Session,
    substance_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    reason: str,
) -> None:
    """Delete a substance record entered in error.

    Retiring a real substance is done by recording its fate and final
    disposition, not by deleting it: a controlled substance that simply vanishes
    from the register is the one thing a DEA inspection will not accept.
    """
    substance = get_substance(db, substance_id, company_id=company_id)
    if substance.usages:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "substance.has_custody_history",
                "message": (
                    f"{len(substance.usages)} custody record(s) reference this "
                    "substance. Record its fate and disposition instead of "
                    "deleting it."
                ),
            },
        )

    chatter_log.log_deletion(
        db,
        company_id=company_id,
        res_model=ENTITY,
        res_id=substance.id,
        actor_id=actor_id,
        what=f"Substance {substance.number}",
        reason=reason,
    )
    db.delete(substance)
    safe_commit(db)


def bulk_delete_substances(
    db: Session,
    ids: list[UUID],
    *,
    company_id: UUID,
    actor_id: UUID | None,
    reason: str,
    held_permissions: frozenset[str],
) -> int:
    """Delete several records entered in error, in one transaction.

    All-or-nothing, matching the single-delete rule: if any id is unknown,
    any row is controlled material the caller may not handle, or any row has
    custody history, nothing is deleted. A partial success would leave the
    caller guessing which half of their selection is actually gone from a
    regulated register.
    """
    substances = _with_children(db, company_id).filter(Substance.id.in_(ids)).all()
    missing = set(ids) - {s.id for s in substances}
    if missing:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "substance.not_found",
                "message": f"{len(missing)} of the selected substances no longer exist",
            },
        )

    if any(s.kind is SubstanceKind.controlled for s in substances) and (
        "manage_controlled" not in held_permissions
    ):
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail={
                "code": "substance.controlled_forbidden",
                "message": (
                    "The selection includes controlled substances, which "
                    "require the Controlled Substance Manager role to delete."
                ),
            },
        )

    with_history = [s for s in substances if s.usages]
    if with_history:
        numbers = ", ".join(s.number for s in with_history)
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "substance.has_custody_history",
                "message": (
                    "These have custody history and cannot be deleted — "
                    f"record their fate and disposition instead: {numbers}"
                ),
            },
        )

    for substance in substances:
        chatter_log.log_deletion(
            db,
            company_id=company_id,
            res_model=ENTITY,
            res_id=substance.id,
            actor_id=actor_id,
            what=f"Substance {substance.number}",
            reason=reason,
        )
        db.delete(substance)
    safe_commit(db)
    return len(substances)


def _set_active(
    db: Session,
    substance_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    is_active: bool,
) -> Substance:
    substance = get_substance(db, substance_id, company_id=company_id)
    if substance.is_active == is_active:
        return substance
    old = substance.is_active
    substance.is_active = is_active
    substance.version += 1
    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_model=ENTITY,
        res_id=substance.id,
        changes={"is_active": (old, is_active)},
        actor_id=actor_id,
        what=f"Substance {substance.number}",
    )
    safe_commit(db)
    db.refresh(substance)
    return substance


def archive_substance(
    db: Session, substance_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> Substance:
    """Retire a substance without being able to destroy it.

    Idempotent: archiving an already-archived substance is a no-op, not an
    error — the caller's intent ("I don't want this active") is already true.
    """
    return _set_active(
        db, substance_id, company_id=company_id, actor_id=actor_id, is_active=False
    )


def unarchive_substance(
    db: Session, substance_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> Substance:
    return _set_active(
        db, substance_id, company_id=company_id, actor_id=actor_id, is_active=True
    )


# ── Chain of custody ──────────────────────────────────────────────────────────


def _usage_facts(db: Session, substance_id: UUID) -> list[UsageFact]:
    rows = (
        db.query(SubstanceUsage)
        .filter(SubstanceUsage.substance_id == substance_id)
        .all()
    )
    return [
        UsageFact(
            usage_id=row.id,
            datetime_out=row.datetime_out,
            starting_weight=row.starting_weight,
            ending_weight=row.ending_weight,
            datetime_in=row.datetime_in,
        )
        for row in rows
    ]


def balance_for(
    db: Session, substance: Substance, *, exclude_usage_id: UUID | None = None
) -> CustodyBalance:
    """Reconcile from the ledger. Never reads a study.

    ``exclude_usage_id`` lets an edit be checked against the balance as it would
    stand without the row being edited, so correcting a mistyped weight is not
    refused for overdrawing against itself.
    """
    facts = [
        fact
        for fact in _usage_facts(db, substance.id)
        if fact.usage_id != exclude_usage_id
    ]
    return compute_balance(amount_received=substance.amount_received, usages=facts)


def list_usages(
    db: Session,
    substance_id: UUID,
    *,
    company_id: UUID,
    open_only: bool = False,
) -> list[SubstanceUsage]:
    get_substance(db, substance_id, company_id=company_id)
    query = scoped(db, SubstanceUsage, company_id).filter(
        SubstanceUsage.substance_id == substance_id
    )
    if open_only:
        query = query.filter(SubstanceUsage.ending_weight.is_(None))
    return query.order_by(SubstanceUsage.datetime_out.desc()).all()


def _check_custody(
    db: Session,
    substance: Substance,
    *,
    datetime_out,
    datetime_in,
    starting_weight: Decimal,
    ending_weight: Decimal | None,
    exclude_usage_id: UUID | None = None,
) -> None:
    """Every custody rule, in one place, before anything is written."""
    try:
        validate_checkout(
            datetime_out=datetime_out,
            datetime_in=datetime_in,
            starting_weight=starting_weight,
            ending_weight=ending_weight,
        )
        if ending_weight is not None:
            validate_withdrawal_against_balance(
                balance=balance_for(db, substance, exclude_usage_id=exclude_usage_id),
                amount_removed=starting_weight - ending_weight,
            )
    except DomainError as exc:
        raise _domain_error(exc) from exc


def record_usage(
    db: Session,
    substance_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID,
) -> SubstanceUsage:
    """Check a substance out, and optionally straight back in."""
    substance = get_substance(db, substance_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    if "study_number" in payload:
        payload["study_number"] = (payload["study_number"] or "").strip() or None

    try:
        validate_not_expired(
            expiration_date=substance.expiration_date,
            today=company_today(db, company_id),
        )
    except DomainError as exc:
        raise _domain_error(exc) from exc

    if payload.get("study_id") is not None:
        study = get_or_404(db, Study, payload["study_id"], company_id, label="Study")
        # Picking a study fills its number; otherwise the typed one stands.
        if not (payload.get("study_number") or "").strip():
            payload["study_number"] = study.study_number
    if payload.get("balance_used_equipment_id") is not None:
        get_or_404(
            db,
            MtEquipment,
            payload["balance_used_equipment_id"],
            company_id,
            label="Balance used",
        )

    _check_custody(
        db,
        substance,
        datetime_out=payload["datetime_out"],
        datetime_in=payload.get("datetime_in"),
        starting_weight=payload["starting_weight"],
        ending_weight=payload.get("ending_weight"),
    )

    usage = SubstanceUsage(
        company_id=company_id,
        substance_id=substance.id,
        performed_by_user_id=actor_id,
        **payload,
    )
    db.add(usage)
    safe_flush(db)

    # To the substance's thread, not the usage row's: the chain of custody is
    # the substance's story, and a reader asks it of the container in their
    # hand.
    chatter_log.log(
        db,
        company_id=company_id,
        res_model=ENTITY,
        res_id=substance.id,
        actor_id=actor_id,
        body=(
            f"Custody: out at {usage.starting_weight}"
            + (
                f", in at {usage.ending_weight}"
                if usage.ending_weight is not None
                else " (still out)"
            )
            # The actual checkout time, not "now" — the form lets the caller
            # record when it was withdrawn rather than forcing the moment of
            # entry, and the thread's own timestamp would otherwise be the
            # only trace of it once that moment has passed (relative, "3
            # days ago", and gone entirely from a printed or exported trail).
            + f"\nDate: {chatter_log.render(usage.datetime_out)}"
        ),
    )
    safe_commit(db)
    db.refresh(usage)
    return usage


def update_usage(
    db: Session,
    substance_id: UUID,
    usage_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID,
) -> SubstanceUsage:
    """Close out a checkout, or correct one.

    Custody records are corrected, never deleted — the correction is what the
    audit trail shows. Both sides of every change are recorded.
    """
    substance = get_substance(db, substance_id, company_id=company_id)
    usage = get_or_404(db, SubstanceUsage, usage_id, company_id, label="Custody record")
    if usage.substance_id != substance.id:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "not_found",
                "message": "Custody record not found on this substance",
            },
        )

    payload = data.model_dump(exclude_unset=True)
    if "study_number" in payload:
        payload["study_number"] = (payload["study_number"] or "").strip() or None
    if payload.get("study_id") is not None:
        study = get_or_404(db, Study, payload["study_id"], company_id, label="Study")
        if not (payload.get("study_number") or "").strip():
            payload["study_number"] = study.study_number
    if payload.get("balance_used_equipment_id") is not None:
        get_or_404(
            db,
            MtEquipment,
            payload["balance_used_equipment_id"],
            company_id,
            label="Balance used",
        )

    _check_custody(
        db,
        substance,
        datetime_out=usage.datetime_out,
        datetime_in=payload.get("datetime_in", usage.datetime_in),
        starting_weight=usage.starting_weight,
        ending_weight=payload.get("ending_weight", usage.ending_weight),
        exclude_usage_id=usage.id,
    )

    changes: dict[str, tuple[object, object]] = {}
    for field, new in payload.items():
        old = getattr(usage, field)
        if old != new:
            changes[field] = (old, new)
            setattr(usage, field, new)

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_model=ENTITY,
        res_id=usage.substance_id,
        changes=changes,
        actor_id=actor_id,
        what="Custody record",
        # Names the study/equipment behind study_id/balance_used_equipment_id
        # instead of printing their UUIDs.
        obj=usage,
    )
    safe_commit(db)
    db.refresh(usage)
    return usage


# ── Labels ────────────────────────────────────────────────────────────────────


def label_for(substance: Substance, name: str | None = None) -> dict:
    """The fields the legacy barcode report printed, plus a validity flag.

    ``barcode_is_valid`` exists because migrated substances will carry the old
    generator's malformed barcodes, and a label that will not scan should be
    identifiable before it is stuck to a jar rather than after.
    """
    return {
        "substance_id": substance.id,
        "number": substance.number,
        "name": name or substance.name or substance.number,
        "barcode": substance.barcode,
        "barcode_is_valid": is_valid_ean13(substance.barcode),
        "barcode_print_size": substance.barcode_print_size,
        "batch_lot_number": substance.batch_lot_number,
        "expiration_date": substance.expiration_date,
    }


__all__ = [
    "KIND_PREFIXES",
    "assert_may_handle",
    "SEQUENCE_CODES",
    "archive_substance",
    "balance_for",
    "bulk_delete_substances",
    "create_substance",
    "delete_substance",
    "find_by_barcode",
    "get_substance",
    "label_for",
    "list_substances",
    "list_usages",
    "record_usage",
    "unarchive_substance",
    "update_substance",
    "update_usage",
    "DeaSchedule",
]
