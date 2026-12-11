"""Health records — vaccinations, physical exams, dental, blood work.

Split from `services.py` because it answers a different question: `services.py`
owns the animal and its configuration, this owns what was done to the animal.

Two rules live here rather than in the schemas, because neither is expressible
as a field constraint:

* A vaccination's `next_due_on` is recomputed from (`given_on`,
  `interval_count`, `interval_unit`) on every write of any of them. It is the
  one derived value this module stores, because the due-date report and the
  nightly digest both filter and sort on it.
* A physical exam freezes when it is reviewed, and the examiner may not be the
  reviewer. Odoo's `mark_reveiwed` wrote the current uid unconditionally, so
  anyone could countersign their own work.
"""

from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import FieldValueError, check_date_order, field_error

from . import audit, derived
from .models import (
    BloodWork,
    DentalRecord,
    IntervalUnit,
    PhysicalExam,
    PhysicalExamFinding,
    Vaccination,
)
from .schemas import (
    EXAM_FIELDS,
    BloodWorkCreate,
    BloodWorkResponse,
    BloodWorkUpdate,
    DentalRecordCreate,
    DentalRecordResponse,
    DentalRecordUpdate,
    ExamFindingResponse,
    PhysicalExamCreate,
    PhysicalExamResponse,
    PhysicalExamUpdate,
    VaccinationCreate,
    VaccinationResponse,
    VaccinationUpdate,
    VaccineRef,
)
from .services import (
    LEGACY_VACCINE_NAMES,
    _conflict,
    _invalid,
    _named,
    _not_found,
    _resolve_exam_part,
    _resolve_user,
    _user_ref,
    applicable_vaccines_for,
    check_not_before_birth,
    get_test_system,
    resolve_vaccine,
    vaccine_for_legacy_type,
)


def _child(db: Session, model, row_id: UUID, test_system_id: UUID, company_id: UUID):
    """Fetch one child row, scoped to both its parent and the tenant.

    Both filters matter. Without the tenant one it is a cross-tenant read;
    without the parent one, a row id from animal A can be edited through
    animal B's URL, which quietly files a weight against the wrong animal.
    """
    row = (
        db.query(model)
        .filter(
            model.id == row_id,
            model.company_id == company_id,
            model.test_system_id == test_system_id,
        )
        .first()
    )
    if row is None:
        _not_found(model.__name__)
    return row


# ── Vaccinations ─────────────────────────────────────────────────────────────


def _vaccination_response(row: Vaccination) -> VaccinationResponse:
    if row.vaccine is not None:
        vaccine = VaccineRef(id=row.vaccine.id, name=row.vaccine.name)
    elif row.vaccine_type is not None:
        # Filed under one of the addon's two types and never linked.
        vaccine = VaccineRef(name=LEGACY_VACCINE_NAMES[row.vaccine_type])
    else:
        vaccine = None
    return VaccinationResponse(
        id=row.id,
        test_system_id=row.test_system_id,
        vaccine=vaccine,
        vaccine_type=row.vaccine_type,
        given_on=row.given_on,
        interval_count=row.interval_count,
        interval_unit=row.interval_unit,
        next_due_on=row.next_due_on,
        administered_by=_user_ref(row.administered_by),
        comment=row.comment,
    )


def list_vaccinations(
    db: Session, test_system_id: UUID, *, company_id: UUID
) -> list[VaccinationResponse]:
    get_test_system(db, test_system_id, company_id=company_id)
    rows = (
        db.query(Vaccination)
        .filter(
            Vaccination.company_id == company_id,
            Vaccination.test_system_id == test_system_id,
        )
        .order_by(Vaccination.given_on.desc(), Vaccination.created_at.desc())
        .all()
    )
    return [_vaccination_response(r) for r in rows]


def _check_vaccine_applies(
    db: Session, test_system, vaccine_type, *, company_id: UUID
) -> None:
    """Refuse a vaccine this species is not given.

    The addon hid the Rabies tab for anything that was not a dog, cat or ferret
    and left the model open, so a rabies dose recorded on a macaque by any
    other route produced a due date that would nag forever on an animal nobody
    will ever vaccinate. Refused rather than flagged: this is a typo, not a
    judgement call, and the cost of the typo is a permanent entry on the due
    board.

    A species policy narrows the addon's two vaccines only; one added to the
    list since has no type and is never refused here.
    """
    if vaccine_type is None:
        return
    allowed = applicable_vaccines_for(db, test_system.species_id, company_id=company_id)
    if allowed is None:
        # Nobody has narrowed this species. Everything applies.
        return
    if vaccine_type.value not in allowed:
        species_name = test_system.species.name if test_system.species else "species"
        _invalid(
            f"{species_name} is not given the "
            f"{vaccine_type.value.replace('_', '/')} vaccine. "
            "Change which vaccines apply to it under Species Policies if that "
            "is wrong."
        )


def _resolve_vaccine(
    db: Session, vaccine_id: UUID | None, vaccine_type, *, company_id: UUID
):
    """The catalogue row a write names: by id, or by one of the addon's two
    types (which still gets its row, so the list shows a name)."""
    if vaccine_id is not None:
        return resolve_vaccine(db, vaccine_id, company_id=company_id)
    if vaccine_type is not None:
        return vaccine_for_legacy_type(db, vaccine_type, company_id=company_id)
    return None


def _check_due_after_given(given_on: date, next_due_on: date | None) -> None:
    try:
        check_date_order(
            given_on,
            next_due_on,
            start_label="Date",
            end_label="Next due date",
            end_field="next_due_on",
        )
    except FieldValueError as exc:
        raise field_error("next_due_on", str(exc)) from exc


def create_vaccination(
    db: Session,
    test_system_id: UUID,
    data: VaccinationCreate,
    *,
    company_id: UUID,
    user_id: UUID | None = None,
) -> VaccinationResponse:
    test_system = get_test_system(db, test_system_id, company_id=company_id)
    check_not_before_birth(db, test_system, data.given_on, company_id=company_id)
    vaccine = _resolve_vaccine(
        db, data.vaccine_id, data.vaccine_type, company_id=company_id
    )
    if vaccine is None:
        # Enforced here and not only by the form (Nii, 2026-11-18): a
        # vaccination that does not say which vaccine is the gap staff
        # reported, whatever screen or script it comes from.
        raise field_error("vaccine_id", "Vaccine is required.")
    vaccine_type = vaccine.legacy_type
    _check_vaccine_applies(db, test_system, vaccine_type, company_id=company_id)
    if data.administered_by_id is not None:
        _resolve_user(db, data.administered_by_id, company_id=company_id)

    # The date the form gives; else worked out from an interval, the older
    # way; else none: a one-off has nothing coming due.
    next_due_on = data.next_due_on
    interval_count = interval_unit = None
    if next_due_on is None and data.interval_count is not None:
        interval_count = data.interval_count
        interval_unit = data.interval_unit or IntervalUnit.days
        next_due_on = derived.add_interval(data.given_on, interval_count, interval_unit)
    _check_due_after_given(data.given_on, next_due_on)

    row = Vaccination(
        company_id=company_id,
        test_system_id=test_system_id,
        vaccine_id=vaccine.id,
        vaccine_type=vaccine_type,
        given_on=data.given_on,
        interval_count=interval_count,
        interval_unit=interval_unit,
        next_due_on=next_due_on,
        administered_by_id=data.administered_by_id or user_id,
        comment=data.comment,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return _vaccination_response(row)


def update_vaccination(
    db: Session,
    test_system_id: UUID,
    vaccination_id: UUID,
    data: VaccinationUpdate,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> VaccinationResponse:
    test_system = get_test_system(db, test_system_id, company_id=company_id)
    row = _child(db, Vaccination, vaccination_id, test_system_id, company_id)
    provided = data.model_dump(exclude_unset=True)
    check_not_before_birth(
        db, row.test_system, provided.get("given_on"), company_id=company_id
    )

    before = audit.snapshot(row)
    if provided.get("vaccine_id") is not None or provided.get("vaccine_type"):
        vaccine = _resolve_vaccine(
            db,
            provided.get("vaccine_id"),
            provided.get("vaccine_type"),
            company_id=company_id,
        )
        _check_vaccine_applies(
            db, test_system, vaccine.legacy_type, company_id=company_id
        )
        row.vaccine_id = vaccine.id
        row.vaccine_type = vaccine.legacy_type
    elif "vaccine_id" in provided:
        # Sent empty: a vaccination always says which vaccine.
        raise field_error("vaccine_id", "Vaccine is required.")
    if "administered_by_id" in provided:
        if provided["administered_by_id"] is not None:
            _resolve_user(db, provided["administered_by_id"], company_id=company_id)
        row.administered_by_id = provided["administered_by_id"]
    for name in ("given_on", "comment"):
        if name in provided and (name != "given_on" or provided[name] is not None):
            setattr(row, name, provided[name])

    if "next_due_on" in provided:
        # Entered, or cleared: either way the interval it was once worked out
        # from no longer says anything about it.
        row.next_due_on = provided["next_due_on"]
        row.interval_count = None
        row.interval_unit = None
    elif {"interval_count", "interval_unit"} & provided.keys():
        row.interval_count = provided.get("interval_count", row.interval_count)
        row.interval_unit = provided.get("interval_unit", row.interval_unit)
        if row.interval_count is not None:
            row.interval_unit = row.interval_unit or IntervalUnit.days
            row.next_due_on = derived.add_interval(
                row.given_on, row.interval_count, row.interval_unit
            )
    elif "given_on" in provided and row.interval_count is not None:
        # The date moved under a due date that was worked out from it.
        row.next_due_on = derived.add_interval(
            row.given_on, row.interval_count, row.interval_unit
        )
    _check_due_after_given(row.given_on, row.next_due_on)

    safe_commit(db)
    db.refresh(row)
    audit.log_update(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Vaccination",
        before=before,
        row=row,
    )
    return _vaccination_response(row)


def delete_vaccination(
    db: Session,
    test_system_id: UUID,
    vaccination_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> None:
    get_test_system(db, test_system_id, company_id=company_id)
    row = _child(db, Vaccination, vaccination_id, test_system_id, company_id)
    before = audit.snapshot(row)
    db.delete(row)
    safe_commit(db)
    audit.log_delete(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Vaccination",
        before=before,
    )


# ── Physical exams ───────────────────────────────────────────────────────────


def _exam_response(row: PhysicalExam) -> PhysicalExamResponse:
    return PhysicalExamResponse(
        id=row.id,
        test_system_id=row.test_system_id,
        examined_on=row.examined_on,
        examiner=_user_ref(row.examiner),
        assisted_by=_user_ref(row.assisted_by),
        reviewed_by=_user_ref(row.reviewed_by),
        reviewed_on=row.reviewed_on,
        comment=row.comment,
        **{field: getattr(row, field) for field in EXAM_FIELDS},
        findings=[
            ExamFindingResponse(
                id=f.id,
                part_id=f.part_id,
                part=_named(f.part),
                appearance=f.appearance,
                description=f.description,
            )
            for f in sorted(
                row.findings, key=lambda f: (f.part.sequence if f.part else 0)
            )
        ],
        is_reviewed=row.reviewed_by_id is not None,
    )


def list_physical_exams(
    db: Session, test_system_id: UUID, *, company_id: UUID
) -> list[PhysicalExamResponse]:
    get_test_system(db, test_system_id, company_id=company_id)
    rows = (
        db.query(PhysicalExam)
        .filter(
            PhysicalExam.company_id == company_id,
            PhysicalExam.test_system_id == test_system_id,
        )
        .order_by(PhysicalExam.examined_on.desc(), PhysicalExam.created_at.desc())
        .all()
    )
    return [_exam_response(r) for r in rows]


def _write_findings(
    db: Session, exam: PhysicalExam, findings, *, company_id: UUID
) -> None:
    """Replace the exam's findings wholesale.

    One finding per body part is a database constraint, so a payload naming the
    same part twice is refused here with a sentence rather than by the unique
    index with "a conflicting record already exists".
    """
    seen: set[UUID] = set()
    for item in findings:
        if item.part_id in seen:
            _invalid("Each body part may appear only once in an exam.")
        seen.add(item.part_id)
        _resolve_exam_part(db, item.part_id, company_id=company_id)

    exam.findings.clear()
    db.flush()
    for item in findings:
        exam.findings.append(
            PhysicalExamFinding(
                company_id=company_id,
                part_id=item.part_id,
                appearance=item.appearance,
                description=item.description,
            )
        )


def create_physical_exam(
    db: Session,
    test_system_id: UUID,
    data: PhysicalExamCreate,
    *,
    company_id: UUID,
    user_id: UUID | None = None,
) -> PhysicalExamResponse:
    test_system = get_test_system(db, test_system_id, company_id=company_id)
    check_not_before_birth(db, test_system, data.examined_on, company_id=company_id)
    if data.assisted_by_id is not None:
        _resolve_user(db, data.assisted_by_id, company_id=company_id)
    if data.examiner_id is not None:
        _resolve_user(db, data.examiner_id, company_id=company_id)

    exam = PhysicalExam(
        company_id=company_id,
        test_system_id=test_system_id,
        examined_on=data.examined_on,
        # The picked examiner, else the person recording it.
        examiner_id=data.examiner_id or user_id,
        assisted_by_id=data.assisted_by_id,
        comment=data.comment,
        **{field: getattr(data, field) for field in EXAM_FIELDS},
    )
    db.add(exam)
    db.flush()
    _write_findings(db, exam, data.findings, company_id=company_id)
    safe_commit(db)
    db.refresh(exam)
    return _exam_response(exam)


def update_physical_exam(
    db: Session,
    test_system_id: UUID,
    exam_id: UUID,
    data: PhysicalExamUpdate,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> PhysicalExamResponse:
    get_test_system(db, test_system_id, company_id=company_id)
    exam = _child(db, PhysicalExam, exam_id, test_system_id, company_id)
    check_not_before_birth(
        db,
        exam.test_system,
        data.model_dump(exclude_unset=True).get("examined_on"),
        company_id=company_id,
    )

    before = audit.snapshot(exam)
    if exam.reviewed_by_id is not None:
        # A countersignature attests to what the exam said at the moment it was
        # signed. Editing it afterwards would leave the reviewer's name against
        # findings they never saw.
        _conflict(
            "That exam has been reviewed and can no longer be edited. "
            "Record a new exam instead."
        )

    provided = data.model_dump(exclude_unset=True)
    if provided.get("assisted_by_id") is not None:
        _resolve_user(db, provided["assisted_by_id"], company_id=company_id)
    if provided.get("examiner_id") is not None:
        _resolve_user(db, provided["examiner_id"], company_id=company_id)

    findings = provided.pop("findings", None)
    for field, value in provided.items():
        setattr(exam, field, value)
    if findings is not None:
        _write_findings(db, exam, data.findings, company_id=company_id)

    safe_commit(db)
    db.refresh(exam)
    audit.log_update(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Physical exam",
        before=before,
        row=exam,
    )
    return _exam_response(exam)


def review_physical_exam(
    db: Session,
    test_system_id: UUID,
    exam_id: UUID,
    *,
    company_id: UUID,
    reviewer_id: UUID,
    on: date | None = None,
) -> PhysicalExamResponse:
    """Countersign an exam.

    Holding `review_exam` is necessary and not sufficient: the examiner cannot
    review their own work whatever role they hold. Separation of duties is the
    whole point of the verb, and a rule that any role can sidestep is not one.
    """
    get_test_system(db, test_system_id, company_id=company_id)
    exam = _child(db, PhysicalExam, exam_id, test_system_id, company_id)

    if exam.reviewed_by_id is not None:
        _conflict("That exam has already been reviewed.")
    if exam.examiner_id is not None and exam.examiner_id == reviewer_id:
        _conflict("An exam must be reviewed by somebody other than its examiner.")

    exam.reviewed_by_id = reviewer_id
    exam.reviewed_on = on or date.today()
    safe_commit(db)
    db.refresh(exam)
    return _exam_response(exam)


def delete_physical_exam(
    db: Session,
    test_system_id: UUID,
    exam_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> None:
    get_test_system(db, test_system_id, company_id=company_id)
    exam = _child(db, PhysicalExam, exam_id, test_system_id, company_id)
    before = audit.snapshot(exam)
    db.delete(exam)
    safe_commit(db)
    audit.log_delete(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Physical exam",
        before=before,
    )


# ── Dental records ───────────────────────────────────────────────────────────


def list_dental_records(
    db: Session, test_system_id: UUID, *, company_id: UUID
) -> list[DentalRecordResponse]:
    get_test_system(db, test_system_id, company_id=company_id)
    rows = (
        db.query(DentalRecord)
        .filter(
            DentalRecord.company_id == company_id,
            DentalRecord.test_system_id == test_system_id,
        )
        .order_by(DentalRecord.created_at.desc())
        .all()
    )
    return [DentalRecordResponse.model_validate(r) for r in rows]


def create_dental_record(
    db: Session, test_system_id: UUID, data: DentalRecordCreate, *, company_id: UUID
) -> DentalRecordResponse:
    test_system = get_test_system(db, test_system_id, company_id=company_id)
    check_not_before_birth(db, test_system, data.recorded_on, company_id=company_id)
    row = DentalRecord(
        company_id=company_id, test_system_id=test_system_id, **data.model_dump()
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return DentalRecordResponse.model_validate(row)


def update_dental_record(
    db: Session,
    test_system_id: UUID,
    record_id: UUID,
    data: DentalRecordUpdate,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> DentalRecordResponse:
    get_test_system(db, test_system_id, company_id=company_id)
    row = _child(db, DentalRecord, record_id, test_system_id, company_id)
    check_not_before_birth(
        db,
        row.test_system,
        data.model_dump(exclude_unset=True).get("recorded_on"),
        company_id=company_id,
    )
    before = audit.snapshot(row)
    provided = data.model_dump(exclude_unset=True)
    for field, value in provided.items():
        setattr(row, field, value)
    safe_commit(db)
    db.refresh(row)
    audit.log_update(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Dental record",
        before=before,
        row=row,
    )
    return DentalRecordResponse.model_validate(row)


def delete_dental_record(
    db: Session,
    test_system_id: UUID,
    record_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> None:
    get_test_system(db, test_system_id, company_id=company_id)
    row = _child(db, DentalRecord, record_id, test_system_id, company_id)
    before = audit.snapshot(row)
    db.delete(row)
    safe_commit(db)
    audit.log_delete(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Dental record",
        before=before,
    )


# ── Blood work ───────────────────────────────────────────────────────────────


def _blood_response(row: BloodWork) -> BloodWorkResponse:
    return BloodWorkResponse(
        id=row.id,
        test_system_id=row.test_system_id,
        drawn_on=row.drawn_on,
        quantity_ml=row.quantity_ml,
        vein_used=row.vein_used,
        purpose=row.purpose,
        comment=row.comment,
        drawn_by=_user_ref(row.drawn_by),
    )


def list_blood_work(
    db: Session, test_system_id: UUID, *, company_id: UUID
) -> list[BloodWorkResponse]:
    get_test_system(db, test_system_id, company_id=company_id)
    rows = (
        db.query(BloodWork)
        .filter(
            BloodWork.company_id == company_id,
            BloodWork.test_system_id == test_system_id,
        )
        .order_by(BloodWork.drawn_on.desc(), BloodWork.created_at.desc())
        .all()
    )
    return [_blood_response(r) for r in rows]


def create_blood_work(
    db: Session,
    test_system_id: UUID,
    data: BloodWorkCreate,
    *,
    company_id: UUID,
    user_id: UUID | None = None,
) -> BloodWorkResponse:
    test_system = get_test_system(db, test_system_id, company_id=company_id)
    check_not_before_birth(db, test_system, data.drawn_on, company_id=company_id)
    row = BloodWork(
        company_id=company_id,
        test_system_id=test_system_id,
        drawn_by_id=user_id,
        **data.model_dump(),
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return _blood_response(row)


def update_blood_work(
    db: Session,
    test_system_id: UUID,
    record_id: UUID,
    data: BloodWorkUpdate,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> BloodWorkResponse:
    get_test_system(db, test_system_id, company_id=company_id)
    row = _child(db, BloodWork, record_id, test_system_id, company_id)
    check_not_before_birth(
        db,
        row.test_system,
        data.model_dump(exclude_unset=True).get("drawn_on"),
        company_id=company_id,
    )
    before = audit.snapshot(row)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    safe_commit(db)
    db.refresh(row)
    audit.log_update(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Blood collection",
        before=before,
        row=row,
    )
    return _blood_response(row)


def delete_blood_work(
    db: Session,
    test_system_id: UUID,
    record_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> None:
    get_test_system(db, test_system_id, company_id=company_id)
    row = _child(db, BloodWork, record_id, test_system_id, company_id)
    before = audit.snapshot(row)
    db.delete(row)
    safe_commit(db)
    audit.log_delete(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Blood collection",
        before=before,
    )
