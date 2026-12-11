"""An animal's health records, entered from Veterinary Care.

Body temperature, blood collection, worming, vaccinations, TB testing, faecal
results, procedures, supplementation, veterinary treatment, notable events,
birth records, cage movements, physical exams and dental records are the
animal's colony record: Test Management's tables, read on the animal's page
there. Staff asked to enter them here, where the care request is, instead of
filing the request and then retyping its outcome under a tab of the test
system (user feedback, 2026-11-18).

Nothing is stored twice. Every read and write below goes through Test
Management's own services, so its validation, its audit trail, its due dates
and its reports are the ones that apply. What this module adds is who may do
it (the veterinary verbs, not Test Management's) and, when a record is entered
from a case, the link between the two (`vet_case_records`).

The link lives on this side on purpose: a foreign key from a `tms_*` table to
`vet_cases` would make Test Management depend on this module, and the
dependency runs one way.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from uuid import UUID

from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel as PydanticModel
from pydantic import ValidationError
from sqlalchemy.orm import Session

from ..models import OPEN_CASE_STATES, VetCase, VetCaseAnimal, VetCaseRecord
from . import notifications as notify
from .animals import get_animal
from .cases import Actor, get_case, visible_query
from .common import invalid, not_found


@dataclass(frozen=True)
class RecordKind:
    """One kind of record, and Test Management's four operations on it."""

    key: str
    label: str
    create_schema: type[PydanticModel]
    update_schema: type[PydanticModel]
    list: Callable
    create: Callable
    update: Callable
    delete: Callable


@lru_cache(maxsize=1)
def kinds() -> dict[str, RecordKind]:
    """Keyed by the path segment Test Management uses for the same records,
    so a kind has one name across both modules."""
    from api.v1.test_management import health, schemas
    from api.v1.test_management import records as tms_records
    from api.v1.test_management import services as tms

    out: dict[str, RecordKind] = {}

    def add(kind: RecordKind) -> None:
        out[kind.key] = kind

    add(
        RecordKind(
            key="temperatures",
            label="Body temperature",
            create_schema=schemas.TemperatureCreate,
            update_schema=schemas.TemperatureUpdate,
            list=tms.list_temperatures,
            create=tms.create_temperature,
            update=tms.update_temperature,
            delete=tms.delete_temperature,
        )
    )
    add(
        RecordKind(
            key="blood-work",
            label="Blood collection",
            create_schema=schemas.BloodWorkCreate,
            update_schema=schemas.BloodWorkUpdate,
            list=health.list_blood_work,
            create=health.create_blood_work,
            update=health.update_blood_work,
            delete=health.delete_blood_work,
        )
    )
    add(
        RecordKind(
            key="vaccinations",
            label="Vaccination",
            create_schema=schemas.VaccinationCreate,
            update_schema=schemas.VaccinationUpdate,
            list=health.list_vaccinations,
            create=health.create_vaccination,
            update=health.update_vaccination,
            delete=health.delete_vaccination,
        )
    )
    add(
        RecordKind(
            key="physical-exams",
            label="Physical exam",
            create_schema=schemas.PhysicalExamCreate,
            update_schema=schemas.PhysicalExamUpdate,
            list=health.list_physical_exams,
            create=health.create_physical_exam,
            update=health.update_physical_exam,
            delete=health.delete_physical_exam,
        )
    )
    add(
        RecordKind(
            key="dental-records",
            label="Dental record",
            create_schema=schemas.DentalRecordCreate,
            update_schema=schemas.DentalRecordUpdate,
            list=health.list_dental_records,
            # The one create that records no person.
            create=lambda db, animal_id, data, *, company_id, user_id=None: (
                health.create_dental_record(db, animal_id, data, company_id=company_id)
            ),
            update=health.update_dental_record,
            delete=health.delete_dental_record,
        )
    )

    # The nine that share one implementation there (records.py).
    def from_spec(spec) -> RecordKind:
        return RecordKind(
            key=spec.path,
            label=spec.label,
            create_schema=spec.create_schema,
            update_schema=spec.update_schema,
            list=lambda db, animal_id, *, company_id: tms_records.list_records(
                db, spec, animal_id, company_id=company_id
            ),
            create=lambda db, animal_id, data, *, company_id, user_id=None: (
                tms_records.create_record(
                    db, spec, animal_id, data, company_id=company_id, user_id=user_id
                )
            ),
            update=lambda db,
            animal_id,
            record_id,
            data,
            *,
            company_id,
            actor_id=None: (
                tms_records.update_record(
                    db,
                    spec,
                    animal_id,
                    record_id,
                    data,
                    company_id=company_id,
                    actor_id=actor_id,
                )
            ),
            delete=lambda db, animal_id, record_id, *, company_id, actor_id=None: (
                tms_records.delete_record(
                    db,
                    spec,
                    animal_id,
                    record_id,
                    company_id=company_id,
                    actor_id=actor_id,
                )
            ),
        )

    for spec in tms_records.SPECS.values():
        add(from_spec(spec))
    return out


def get_kind(key: str) -> RecordKind:
    """A kind this deployment keeps: one switched off in the environment
    (`test_management/record_types.py`) is as good as unknown here."""
    from api.v1.test_management.record_types import is_enabled

    kind = kinds().get(key)
    if kind is None or not is_enabled(key):
        raise not_found("Record type")
    return kind


def record_types(db: Session, animal_id: UUID, *, company_id: UUID) -> list[str]:
    from api.v1.test_management.record_types import record_types_for

    get_animal(db, animal_id, company_id=company_id)
    return record_types_for(db, animal_id, company_id=company_id)


def _validated(schema: type[PydanticModel], body: dict) -> PydanticModel:
    """The body against Test Management's own schema for the kind, refused
    the way a typed route would refuse it: per field, in plain words."""
    try:
        return schema.model_validate(body)
    except ValidationError as exc:
        raise RequestValidationError(
            [{**error, "loc": ("body", *error["loc"])} for error in exc.errors()]
        ) from exc


def _dump(row) -> dict:
    return row.model_dump(mode="json") if isinstance(row, PydanticModel) else dict(row)


def _case_refs(
    db: Session, kind: str, record_ids: list, *, company_id: UUID, actor: Actor
) -> dict[str, dict]:
    """record id → the case it was entered from, for cases this user may see."""
    if not record_ids:
        return {}
    visible = visible_query(db, company_id=company_id, actor=actor).subquery()
    rows = (
        db.query(VetCaseRecord.record_id, visible.c.id, visible.c.number)
        .join(visible, visible.c.id == VetCaseRecord.case_id)
        .filter(
            VetCaseRecord.company_id == company_id,
            VetCaseRecord.kind == kind,
            VetCaseRecord.record_id.in_(record_ids),
        )
        .all()
    )
    return {
        str(record_id): {"id": str(case_id), "number": number}
        for record_id, case_id, number in rows
    }


def list_records(
    db: Session, animal_id: UUID, kind_key: str, *, company_id: UUID, actor: Actor
) -> list[dict]:
    kind = get_kind(kind_key)
    get_animal(db, animal_id, company_id=company_id)
    rows = [_dump(r) for r in kind.list(db, animal_id, company_id=company_id)]
    cases = _case_refs(
        db, kind.key, [r["id"] for r in rows], company_id=company_id, actor=actor
    )
    for row in rows:
        row["case"] = cases.get(str(row["id"]))
    return rows


def _case_for(
    db: Session, case_id: UUID, animal_id: UUID, *, company_id: UUID, actor: Actor
) -> VetCase:
    """The case a record is being entered from: one this user may see, still
    open, and about this animal."""
    case = get_case(db, case_id, company_id=company_id, actor=actor)
    if case.state not in OPEN_CASE_STATES:
        raise invalid(
            f"Case {case.number} is {case.state.value.replace('_', ' ')}, so nothing "
            "more can be recorded from it."
        )
    on_case = (
        db.query(VetCaseAnimal.id)
        .filter(
            VetCaseAnimal.case_id == case.id, VetCaseAnimal.test_system_id == animal_id
        )
        .first()
    )
    if on_case is None:
        raise invalid(f"That animal is not on case {case.number}.")
    return case


def create_record(
    db: Session,
    animal_id: UUID,
    kind_key: str,
    body: dict,
    *,
    company_id: UUID,
    actor: Actor,
    case_id: UUID | None = None,
) -> dict:
    kind = get_kind(kind_key)
    animal = get_animal(db, animal_id, company_id=company_id)
    case = (
        _case_for(db, case_id, animal_id, company_id=company_id, actor=actor)
        if case_id is not None
        else None
    )
    data = _validated(kind.create_schema, body)
    created = _dump(
        kind.create(db, animal_id, data, company_id=company_id, user_id=actor.user_id)
    )
    created["case"] = None
    if case is not None:
        db.add(
            VetCaseRecord(
                company_id=company_id,
                case_id=case.id,
                test_system_id=animal_id,
                kind=kind.key,
                record_id=UUID(str(created["id"])),
            )
        )
        db.commit()
        created["case"] = {"id": str(case.id), "number": case.number}
        notify.post_note(
            db,
            res_model=VetCase.__chatter_model__,
            res_id=case.id,
            company_id=company_id,
            actor_id=actor.user_id,
            body=f"{kind.label} recorded for {animal.name}.",
        )
    return created


def update_record(
    db: Session,
    animal_id: UUID,
    kind_key: str,
    record_id: UUID,
    body: dict,
    *,
    company_id: UUID,
    actor: Actor,
) -> dict:
    kind = get_kind(kind_key)
    get_animal(db, animal_id, company_id=company_id)
    data = _validated(kind.update_schema, body)
    updated = _dump(
        kind.update(
            db,
            animal_id,
            record_id,
            data,
            company_id=company_id,
            actor_id=actor.user_id,
        )
    )
    updated["case"] = _case_refs(
        db, kind.key, [record_id], company_id=company_id, actor=actor
    ).get(str(record_id))
    return updated


def delete_record(
    db: Session,
    animal_id: UUID,
    kind_key: str,
    record_id: UUID,
    *,
    company_id: UUID,
    actor: Actor,
) -> None:
    kind = get_kind(kind_key)
    animal = get_animal(db, animal_id, company_id=company_id)
    links = (
        db.query(VetCaseRecord)
        .filter(
            VetCaseRecord.company_id == company_id,
            VetCaseRecord.kind == kind.key,
            VetCaseRecord.record_id == record_id,
        )
        .all()
    )
    case_ids = [link.case_id for link in links]
    kind.delete(db, animal_id, record_id, company_id=company_id, actor_id=actor.user_id)
    for link in links:
        db.delete(link)
    db.commit()
    for case_id in case_ids:
        notify.post_note(
            db,
            res_model=VetCase.__chatter_model__,
            res_id=case_id,
            company_id=company_id,
            actor_id=actor.user_id,
            body=f"{kind.label} for {animal.name} deleted.",
        )


def review_physical_exam(
    db: Session, animal_id: UUID, exam_id: UUID, *, company_id: UUID, actor: Actor
) -> dict:
    """Countersign a physical exam. Test Management's rule stands: nobody
    reviews their own exam, whatever they hold."""
    from api.v1.test_management import health

    get_animal(db, animal_id, company_id=company_id)
    reviewed = _dump(
        health.review_physical_exam(
            db, animal_id, exam_id, company_id=company_id, reviewer_id=actor.user_id
        )
    )
    reviewed["case"] = _case_refs(
        db, "physical-exams", [exam_id], company_id=company_id, actor=actor
    ).get(str(exam_id))
    return reviewed
