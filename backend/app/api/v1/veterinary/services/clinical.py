"""SOAP exam notes: write, sign, amend.

A signed note is never edited. A correction is a new note pointing at the one
it corrects (`amends_id`), so an inspector reading the record sees what was
believed at the time and what changed — the same "no silent overwrite" rule
GLP applies to raw data.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.esignature import reauthenticate_pin
from core.validators import field_error

from ..models import OPEN_CASE_STATES, VetExamNote
from ..schemas import ExamNoteCreate, ExamNoteResponse, ExamNoteUpdate, NamedRef
from . import notifications as notify
from .animals import check_weight, get_animal
from .cases import RES_MODEL, Actor, get_case
from .common import get_scoped, not_future, now, user_ref

_SOAP_FIELDS = (
    "subjective",
    "objective",
    "assessment",
    "plan",
    "temperature_c",
    "heart_rate",
    "respiratory_rate",
    "weight_grams",
    "bcs_score",
)


def _response(note: VetExamNote, amended_by: list[UUID]) -> ExamNoteResponse:
    animal = note.test_system
    return ExamNoteResponse(
        id=note.id,
        case_id=note.case_id,
        test_system_id=note.test_system_id,
        exam_at=note.exam_at,
        subjective=note.subjective,
        objective=note.objective,
        assessment=note.assessment,
        plan=note.plan,
        temperature_c=note.temperature_c,
        heart_rate=note.heart_rate,
        respiratory_rate=note.respiratory_rate,
        weight_grams=note.weight_grams,
        bcs_score=note.bcs_score,
        animal=NamedRef(id=animal.id, name=animal.name) if animal else None,
        author=user_ref(note.author),
        signed_by=user_ref(note.signed_by),
        signed_at=note.signed_at,
        amends_id=note.amends_id,
        amended_by_ids=amended_by,
        weight_recorded=note.weight_id is not None,
        created_at=note.created_at,
    )


def list_notes(
    db: Session, case_id: UUID, *, company_id: UUID, actor: Actor
) -> list[ExamNoteResponse]:
    get_case(db, case_id, company_id=company_id, actor=actor)
    notes = (
        db.query(VetExamNote)
        .filter(VetExamNote.company_id == company_id, VetExamNote.case_id == case_id)
        .order_by(VetExamNote.exam_at.desc(), VetExamNote.created_at.desc())
        .all()
    )
    amended: dict[UUID, list[UUID]] = {}
    for n in notes:
        if n.amends_id:
            amended.setdefault(n.amends_id, []).append(n.id)
    return [_response(n, amended.get(n.id, [])) for n in notes]


def _check_animal_on_case(case, animal_id: UUID | None) -> None:
    if animal_id is None:
        return
    if animal_id not in {link.test_system_id for link in case.animal_links}:
        raise field_error("test_system_id", "That animal is not on this case.")


def _has_content(values: dict) -> bool:
    return any(values.get(f) not in (None, "") for f in _SOAP_FIELDS)


def _record_weight(
    db: Session, note: VetExamNote, *, company_id: UUID, actor_id: UUID
) -> None:
    """Write the exam weight into the colony record — the one place weights
    live — rather than keeping a second copy here."""
    if (
        note.weight_grams is None
        or note.test_system_id is None
        or note.weight_id is not None
    ):
        return
    from api.v1.test_management.models import Weight, WeightUnit
    from api.v1.test_management.schemas import WeightCreate
    from api.v1.test_management.services import create_weight

    weighed_on = (note.exam_at or now()).date()
    created = create_weight(
        db,
        note.test_system_id,
        WeightCreate(
            value=Decimal(note.weight_grams),
            unit=WeightUnit.grams,
            weighed_on=weighed_on,
            bcs_score=note.bcs_score,
            comment="Recorded on veterinary exam",
        ),
        company_id=company_id,
        user_id=actor_id,
    )
    weight = db.query(Weight).filter(Weight.id == created.id).first()
    note.weight_id = weight.id if weight else None


def create_note(
    db: Session,
    case_id: UUID,
    data: ExamNoteCreate,
    *,
    company_id: UUID,
    actor: Actor,
    amends: VetExamNote | None = None,
) -> ExamNoteResponse:
    case = get_case(db, case_id, company_id=company_id, actor=actor)
    if case.state not in OPEN_CASE_STATES and amends is None:
        raise HTTPException(
            status_code=409, detail="Notes can only be added to an open case."
        )
    values = data.model_dump(exclude={"sign", "pin", "confirm_weight"})
    for key in ("subjective", "objective", "assessment", "plan"):
        values[key] = (values.get(key) or "").strip() or None
    if not _has_content(values):
        raise HTTPException(
            status_code=422, detail="A note needs at least one finding."
        )
    not_future(
        db,
        values.get("exam_at"),
        company_id=company_id,
        label="Exam time",
        field="exam_at",
    )
    animal_id = values.get("test_system_id")
    if animal_id is None and len(case.animal_links) == 1:
        animal_id = case.animal_links[0].test_system_id
    _check_animal_on_case(case, animal_id)
    if values.get("weight_grams") is not None and animal_id is None:
        raise field_error("test_system_id", "Pick the animal this weight belongs to.")
    if values.get("weight_grams") is not None:
        check_weight(
            db,
            get_animal(db, animal_id, company_id=company_id),
            values["weight_grams"],
            company_id=company_id,
            confirmed=data.confirm_weight,
        )
    if data.sign:
        # Signing on save re-authenticates the author, same as sign_note().
        # Last, so a note that can't be saved never costs a PIN attempt.
        if not data.pin:
            raise field_error("pin", "Enter your signature PIN to sign.")
        reauthenticate_pin(db, actor.user_id, data.pin)

    note = VetExamNote(
        company_id=company_id,
        case_id=case.id,
        author_id=actor.user_id,
        amends_id=amends.id if amends else None,
        **{
            **values,
            "test_system_id": animal_id,
            "exam_at": values.get("exam_at") or now(),
        },
    )
    db.add(note)
    db.flush()
    if data.sign:
        note.signed_at = now()
        note.signed_by_id = actor.user_id
        _record_weight(db, note, company_id=company_id, actor_id=actor.user_id)
    safe_commit(db)
    db.refresh(note)
    notify.post_note(
        db,
        res_model=RES_MODEL,
        res_id=case.id,
        company_id=company_id,
        actor_id=actor.user_id,
        body=("Amended exam note" if amends else "Exam note added")
        + (" and signed." if data.sign else " (draft)."),
    )
    return _response(note, [])


def _get_note(
    db: Session, note_id: UUID, *, company_id: UUID, actor: Actor
) -> VetExamNote:
    note = get_scoped(
        db, VetExamNote, note_id, company_id=company_id, label="Exam note"
    )
    get_case(db, note.case_id, company_id=company_id, actor=actor)
    return note


def update_note(
    db: Session, note_id: UUID, data: ExamNoteUpdate, *, company_id: UUID, actor: Actor
) -> ExamNoteResponse:
    note = _get_note(db, note_id, company_id=company_id, actor=actor)
    if note.signed_at is not None:
        raise HTTPException(
            status_code=409, detail="A signed note cannot be edited — amend it instead."
        )
    if note.author_id != actor.user_id:
        raise HTTPException(
            status_code=403, detail="Only the author can edit a draft note."
        )
    values = data.model_dump(exclude_unset=True, exclude={"confirm_weight"})
    for key in ("subjective", "objective", "assessment", "plan"):
        if key in values:
            values[key] = (values[key] or "").strip() or None
    if "exam_at" in values:
        if values["exam_at"] is None:
            raise field_error("exam_at", "Exam time is required.")
        not_future(
            db,
            values["exam_at"],
            company_id=company_id,
            label="Exam time",
            field="exam_at",
        )
    if "test_system_id" in values:
        case = get_case(db, note.case_id, company_id=company_id, actor=actor)
        _check_animal_on_case(case, values["test_system_id"])
    # Only a weight (or animal) that changes is checked again: an unchanged
    # one already passed, or was confirmed, when the draft was saved.
    weight_before = (note.weight_grams, note.test_system_id)
    for key, value in values.items():
        setattr(note, key, value)
    if (
        note.weight_grams is not None
        and note.test_system_id is not None
        and (note.weight_grams, note.test_system_id) != weight_before
    ):
        check_weight(
            db,
            get_animal(db, note.test_system_id, company_id=company_id),
            note.weight_grams,
            company_id=company_id,
            confirmed=data.confirm_weight,
        )
    merged = {f: getattr(note, f) for f in _SOAP_FIELDS}
    if not _has_content(merged):
        raise HTTPException(
            status_code=422, detail="A note needs at least one finding."
        )
    if note.weight_grams is not None and note.test_system_id is None:
        raise field_error("test_system_id", "Pick the animal this weight belongs to.")
    safe_commit(db)
    db.refresh(note)
    return _response(note, [])


def sign_note(
    db: Session, note_id: UUID, *, company_id: UUID, actor: Actor, pin: str
) -> ExamNoteResponse:
    note = _get_note(db, note_id, company_id=company_id, actor=actor)
    if note.signed_at is not None:
        raise HTTPException(status_code=409, detail="This note is already signed.")
    if note.author_id != actor.user_id:
        raise HTTPException(
            status_code=403, detail="Only the author can sign their note."
        )
    # Re-authenticate the author with their signature PIN: signing locks the
    # note as their clinical record (21 CFR Part 11).
    reauthenticate_pin(db, actor.user_id, pin)
    note.signed_at = now()
    note.signed_by_id = actor.user_id
    _record_weight(db, note, company_id=company_id, actor_id=actor.user_id)
    safe_commit(db)
    db.refresh(note)
    notify.post_note(
        db,
        res_model=RES_MODEL,
        res_id=note.case_id,
        company_id=company_id,
        actor_id=actor.user_id,
        body="Exam note signed.",
    )
    return _response(note, [])


def amend_note(
    db: Session, note_id: UUID, data: ExamNoteCreate, *, company_id: UUID, actor: Actor
) -> ExamNoteResponse:
    original = _get_note(db, note_id, company_id=company_id, actor=actor)
    if original.signed_at is None:
        raise HTTPException(
            status_code=409, detail="A draft note is edited, not amended."
        )
    data = data.model_copy(
        update={"test_system_id": data.test_system_id or original.test_system_id}
    )
    return create_note(
        db, original.case_id, data, company_id=company_id, actor=actor, amends=original
    )


def delete_note(db: Session, note_id: UUID, *, company_id: UUID, actor: Actor) -> None:
    note = _get_note(db, note_id, company_id=company_id, actor=actor)
    if note.signed_at is not None:
        raise HTTPException(status_code=409, detail="A signed note cannot be deleted.")
    if note.author_id != actor.user_id:
        raise HTTPException(
            status_code=403, detail="Only the author can delete a draft note."
        )
    case_id = note.case_id
    written = note.exam_at
    db.delete(note)
    safe_commit(db)
    notify.post_note(
        db,
        res_model=RES_MODEL,
        res_id=case_id,
        company_id=company_id,
        actor_id=actor.user_id,
        body=f"Draft exam note of {written:%d %b %Y %H:%M} UTC deleted (never signed).",
    )
