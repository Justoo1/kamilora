"""The nine health-record types that share one shape.

Worming, TB tests, faecal results, procedures, supplementation, veterinary
treatment, births, cage movements and notable events are all the same thing
structurally: a dated line belonging to one animal, created from a modal,
listed newest first, editable and deletable.

They are **nine tables** (see models.py — each carries fields the others have
no use for) but **one implementation**. Written out nine times, the tenancy
check, the parent check and the ordering would be nine places for one of them
to be forgotten; that is exactly how a cross-tenant read gets shipped in the
one record type nobody wrote a test for.

The schemas stay explicit per type — they are the contract, and the routes
below are registered with the real response model so the OpenAPI surface names
every field. Only the behaviour behind them is shared.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

from pydantic import BaseModel as PydanticModel
from sqlalchemy.orm import Session

from core.db import safe_commit

from . import audit, derived, models, schemas
from .services import (
    _invalid,
    _named,
    _not_found,
    _resolve_location,
    _user_ref,
    check_not_before_birth,
    get_test_system,
)


@dataclass(frozen=True)
class RecordSpec:
    """One record type, described once."""

    # URL segment: /test-systems/{id}/<path>
    path: str
    label: str
    model: type
    create_schema: type[PydanticModel]
    update_schema: type[PydanticModel]
    response_schema: type[PydanticModel]
    # Newest first, by this column then created_at.
    date_field: str
    # Column set from the acting user on create, if the record records a person.
    actor_field: str | None = None
    # Columns holding a tms_locations id, validated against the caller's company.
    location_fields: tuple[str, ...] = ()
    # Extra response keys the generic builder cannot infer.
    extra: Callable[[object], dict] | None = field(default=None, compare=False)
    # Child rows written with the record. Takes (db, row, provided) and pops
    # what it owns out of `provided` before the generic setattr pass.
    children: Callable[[Session, object, dict, UUID], None] | None = field(
        default=None, compare=False
    )
    # Columns holding a catalogue id, validated against the caller's company:
    # (field, model).
    catalogue_fields: tuple[tuple[str, type], ...] = ()
    # A cage movement: it starts from the animal's location, and the latest
    # one by date decides where the animal is.
    moves_location: bool = False


def _worming_extra(row) -> dict:
    """Next due, derived. Blank when no duration was given — a worming with no
    stated cover is a fact, not a schedule."""
    if row.duration_count is None or row.duration_unit is None:
        return {"next_due_on": None}
    return {
        "next_due_on": derived.add_interval(
            row.wormed_on, row.duration_count, row.duration_unit
        )
    }


def _tb_extra(row) -> dict:
    return {
        "readings": [
            schemas.TbReadingResponse(
                id=r.id, hours=r.hours, observation=r.observation, grading=r.grading
            )
            for r in row.readings
        ]
    }


def _write_tb_readings(db: Session, row, provided: dict, company_id: UUID) -> None:
    """Replace the readings when they are sent; leave them when they are not."""
    if "readings" not in provided:
        return
    readings = provided.pop("readings")
    if readings is None:
        return
    for existing in list(row.readings):
        db.delete(existing)
    row.readings = [
        models.TbReading(
            company_id=company_id,
            hours=r["hours"],
            observation=r.get("observation"),
            grading=r.get("grading"),
            sequence=i,
        )
        for i, r in enumerate(readings)
    ]


def _procedure_extra(row) -> dict:
    """The catalogue name when one is picked, else what was typed."""
    ref = row.procedure_type_ref
    return {"procedure_type": ref.name if ref is not None else row.procedure_type}


SPECS: dict[str, RecordSpec] = {
    "wormings": RecordSpec(
        path="wormings",
        label="Worming",
        model=models.Worming,
        create_schema=schemas.WormingCreate,
        update_schema=schemas.WormingUpdate,
        response_schema=schemas.WormingResponse,
        date_field="wormed_on",
        actor_field="performed_by_id",
        extra=_worming_extra,
    ),
    "tb-tests": RecordSpec(
        path="tb-tests",
        label="TB test",
        model=models.TbTest,
        create_schema=schemas.TbTestCreate,
        update_schema=schemas.TbTestUpdate,
        response_schema=schemas.TbTestResponse,
        date_field="tested_on",
        actor_field="performed_by_id",
        extra=_tb_extra,
        children=_write_tb_readings,
    ),
    "fecal-tests": RecordSpec(
        path="fecal-tests",
        label="Faecal test",
        model=models.FecalTest,
        create_schema=schemas.FecalTestCreate,
        update_schema=schemas.FecalTestUpdate,
        response_schema=schemas.FecalTestResponse,
        date_field="tested_on",
    ),
    "procedures": RecordSpec(
        path="procedures",
        label="Procedure",
        model=models.AnimalProcedure,
        create_schema=schemas.ProcedureCreate,
        update_schema=schemas.ProcedureUpdate,
        response_schema=schemas.ProcedureResponse,
        date_field="performed_on",
        actor_field="performed_by_id",
        extra=_procedure_extra,
        catalogue_fields=(("procedure_type_id", models.ProcedureType),),
    ),
    "supplementations": RecordSpec(
        path="supplementations",
        label="Supplementation",
        model=models.Supplementation,
        create_schema=schemas.SupplementationCreate,
        update_schema=schemas.SupplementationUpdate,
        response_schema=schemas.SupplementationResponse,
        date_field="given_on",
    ),
    "veterinary-treatments": RecordSpec(
        path="veterinary-treatments",
        label="Veterinary treatment",
        model=models.VeterinaryTreatment,
        create_schema=schemas.VeterinaryTreatmentCreate,
        update_schema=schemas.VeterinaryTreatmentUpdate,
        response_schema=schemas.VeterinaryTreatmentResponse,
        date_field="treated_on",
        actor_field="treated_by_id",
    ),
    "birth-records": RecordSpec(
        path="birth-records",
        label="Birth record",
        model=models.BirthRecord,
        create_schema=schemas.BirthRecordCreate,
        update_schema=schemas.BirthRecordUpdate,
        response_schema=schemas.BirthRecordResponse,
        date_field="born_on",
    ),
    "cage-movements": RecordSpec(
        path="cage-movements",
        label="Cage movement",
        model=models.CageMovement,
        create_schema=schemas.CageMovementCreate,
        update_schema=schemas.CageMovementUpdate,
        response_schema=schemas.CageMovementResponse,
        date_field="moved_on",
        location_fields=("move_from_id", "move_to_id"),
        moves_location=True,
    ),
    "notable-events": RecordSpec(
        path="notable-events",
        label="Notable event",
        model=models.NotableEvent,
        create_schema=schemas.NotableEventCreate,
        update_schema=schemas.NotableEventUpdate,
        response_schema=schemas.NotableEventResponse,
        date_field="occurred_on",
        actor_field="recorded_by_id",
    ),
}


# ── Response building ────────────────────────────────────────────────────────

# Relationship attributes rendered as a person rather than an id.
_PERSON_FIELDS = (
    "performed_by",
    "treated_by",
    "recorded_by",
    "drawn_by",
    "checked_by",
)
# Relationship attributes rendered as {id, name}.
_NAMED_FIELDS = ("move_from", "move_to")


def _build(spec: RecordSpec, row) -> PydanticModel:
    """Shape one row for its response schema.

    Driven by the schema's own field list rather than the model's, so a column
    the response deliberately does not carry stays uncarried.
    """
    payload: dict = {}
    for name in spec.response_schema.model_fields:
        if name in _PERSON_FIELDS:
            payload[name] = _user_ref(getattr(row, name, None))
        elif name in _NAMED_FIELDS:
            payload[name] = _named(getattr(row, name, None))
        elif hasattr(row, name):
            payload[name] = getattr(row, name)
    if spec.extra is not None:
        payload.update(spec.extra(row))
    return spec.response_schema(**payload)


# ── The four operations ──────────────────────────────────────────────────────


def _get_row(
    db: Session, spec: RecordSpec, row_id: UUID, test_system_id: UUID, company_id: UUID
):
    """Scoped to BOTH the tenant and the parent animal.

    Both filters matter. Without the tenant one it is a cross-tenant read;
    without the parent one, a row id from animal A can be edited through animal
    B's URL, which files a record against the wrong animal.
    """
    row = (
        db.query(spec.model)
        .filter(
            spec.model.id == row_id,
            spec.model.company_id == company_id,
            spec.model.test_system_id == test_system_id,
        )
        .first()
    )
    if row is None:
        _not_found(spec.label)
    return row


def _check_locations(
    db: Session, spec: RecordSpec, values: dict, *, company_id: UUID
) -> None:
    for name in spec.location_fields:
        if values.get(name) is not None:
            _resolve_location(db, values[name], company_id=company_id)
    for name, model in spec.catalogue_fields:
        if values.get(name) is not None:
            found = (
                db.query(model)
                .filter(model.id == values[name], model.company_id == company_id)
                .first()
            )
            if found is None:
                _not_found(model.__name__)


def list_records(
    db: Session, spec: RecordSpec, test_system_id: UUID, *, company_id: UUID
) -> list[PydanticModel]:
    get_test_system(db, test_system_id, company_id=company_id)
    date_column = getattr(spec.model, spec.date_field)
    rows = (
        db.query(spec.model)
        .filter(
            spec.model.company_id == company_id,
            spec.model.test_system_id == test_system_id,
        )
        .order_by(date_column.desc(), spec.model.created_at.desc())
        .all()
    )
    return [_build(spec, row) for row in rows]


def create_record(
    db: Session,
    spec: RecordSpec,
    test_system_id: UUID,
    data: PydanticModel,
    *,
    company_id: UUID,
    user_id: UUID | None = None,
) -> PydanticModel:
    test_system = get_test_system(db, test_system_id, company_id=company_id)
    values = data.model_dump()
    check_not_before_birth(
        db, test_system, values.get(spec.date_field), company_id=company_id
    )
    _check_locations(db, spec, values, company_id=company_id)

    if spec.actor_field is not None:
        # A form that names who did it (TB testing's Performed By) is taken at
        # its word; otherwise it was whoever is recording it.
        values[spec.actor_field] = values.get(spec.actor_field) or user_id

    if spec.moves_location:
        values["move_from_id"] = test_system.location_id
        if (
            values.get("move_to_id") is not None
            and values["move_to_id"] == test_system.location_id
        ):
            _invalid(f"{test_system.name} is already at {test_system.location.name}.")

    children = values.pop("readings", None) if spec.children is not None else None
    row = spec.model(company_id=company_id, test_system_id=test_system_id, **values)
    db.add(row)
    if spec.children is not None:
        spec.children(db, row, {"readings": children}, company_id)
    safe_commit(db)
    db.refresh(row)
    if spec.moves_location and _is_latest_move(db, row):
        test_system.location_id = row.move_to_id
        safe_commit(db)
    return _build(spec, row)


def update_record(
    db: Session,
    spec: RecordSpec,
    test_system_id: UUID,
    row_id: UUID,
    data: PydanticModel,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> PydanticModel:
    get_test_system(db, test_system_id, company_id=company_id)
    row = _get_row(db, spec, row_id, test_system_id, company_id)

    provided = data.model_dump(exclude_unset=True)
    if spec.moves_location:
        # Where it was moved from is history, not something to retype.
        provided.pop("move_from_id", None)
    _check_locations(db, spec, provided, company_id=company_id)
    check_not_before_birth(
        db,
        get_test_system(db, test_system_id, company_id=company_id),
        provided.get(spec.date_field),
        company_id=company_id,
    )
    before = audit.snapshot(row)
    if spec.children is not None:
        spec.children(db, row, provided, company_id)
    for name, value in provided.items():
        setattr(row, name, value)

    safe_commit(db)
    db.refresh(row)
    if spec.moves_location and _is_latest_move(db, row):
        row.test_system.location_id = row.move_to_id
        safe_commit(db)
    audit.log_update(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label=spec.label,
        before=before,
        row=row,
    )
    return _build(spec, row)


def delete_record(
    db: Session,
    spec: RecordSpec,
    test_system_id: UUID,
    row_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> None:
    get_test_system(db, test_system_id, company_id=company_id)
    row = _get_row(db, spec, row_id, test_system_id, company_id)
    before = audit.snapshot(row)
    was_latest = spec.moves_location and _is_latest_move(db, row)
    moved_from = getattr(row, "move_from_id", None)
    test_system = row.test_system
    db.delete(row)
    safe_commit(db)
    if was_latest:
        # The animal goes back to where the movement before left it, or to
        # where this one started when it was the only one.
        latest = _latest_move(db, test_system.id, company_id=company_id)
        test_system.location_id = latest.move_to_id if latest else moved_from
        safe_commit(db)
    audit.log_delete(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label=spec.label,
        before=before,
    )


def _latest_move(db: Session, test_system_id: UUID, *, company_id: UUID):
    return (
        db.query(models.CageMovement)
        .filter(
            models.CageMovement.company_id == company_id,
            models.CageMovement.test_system_id == test_system_id,
        )
        .order_by(
            models.CageMovement.moved_on.desc(),
            models.CageMovement.created_at.desc(),
        )
        .first()
    )


def _is_latest_move(db: Session, row) -> bool:
    """Whether this movement is the one that decides where the animal is:
    the latest by date. A backdated one is history and moves nothing."""
    latest = _latest_move(db, row.test_system_id, company_id=row.company_id)
    return latest is not None and latest.id == row.id


def count_blood_collections(
    db: Session, *, company_id: UUID, test_system_id: UUID
) -> int:
    """How many times this animal has been bled.

    Counted from the rows, like times dosed — a header figure nobody has to
    remember to maintain.
    """
    from sqlalchemy import func

    return (
        db.query(func.count(models.BloodWork.id))
        .filter(
            models.BloodWork.company_id == company_id,
            models.BloodWork.test_system_id == test_system_id,
        )
        .scalar()
        or 0
    )
