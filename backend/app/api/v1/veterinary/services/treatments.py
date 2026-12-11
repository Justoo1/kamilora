"""Treatment plans and the dose administration record (MAR).

A plan generates one `VetTreatmentDose` per scheduled slot over a rolling
window (`GENERATION_WINDOW_HOURS`); the hourly sweep marks a slot `missed`
once it is `MISSED_AFTER` late and tells the case's assignee. PRN plans are
never pre-generated — a PRN dose is recorded when it is given.

Each new plan also writes one row into the animal's own
`tms_veterinary_treatments`, so test_management's Records tab stays the
animal's complete treatment history.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import field_error

from ..models import (
    OPEN_CASE_STATES,
    DoseStatus,
    PlanStatus,
    TreatmentFrequency,
    VetCase,
    VetTreatmentDose,
    VetTreatmentPlan,
)
from ..schemas import (
    BoardDose,
    DoseRecord,
    DoseResponse,
    NamedRef,
    PrnDose,
    TreatmentDiscontinue,
    TreatmentPlanCreate,
    TreatmentPlanResponse,
    TreatmentPlanUpdate,
)
from . import notifications as notify
from .cases import RES_MODEL, Actor, get_case
from .common import (
    company_tz,
    get_scoped,
    ilike_any,
    not_future,
    now,
    user_label,
    user_ref,
)

GENERATION_WINDOW_HOURS = 48
MISSED_AFTER = timedelta(hours=2)

DEFAULT_TIMES: dict[TreatmentFrequency, list[str]] = {
    TreatmentFrequency.once: ["08:00"],
    TreatmentFrequency.sid: ["08:00"],
    TreatmentFrequency.bid: ["08:00", "18:00"],
    TreatmentFrequency.tid: ["08:00", "13:00", "18:00"],
    TreatmentFrequency.qid: ["07:00", "11:00", "15:00", "19:00"],
    TreatmentFrequency.q_hours: ["08:00"],
    TreatmentFrequency.prn: [],
}

EXPECTED_COUNT = {
    TreatmentFrequency.sid: 1,
    TreatmentFrequency.bid: 2,
    TreatmentFrequency.tid: 3,
    TreatmentFrequency.qid: 4,
}

FREQUENCY_LABEL = {
    TreatmentFrequency.once: "Once",
    TreatmentFrequency.sid: "SID (once daily)",
    TreatmentFrequency.bid: "BID (twice daily)",
    TreatmentFrequency.tid: "TID (three times daily)",
    TreatmentFrequency.qid: "QID (four times daily)",
    TreatmentFrequency.q_hours: "Every N hours",
    TreatmentFrequency.prn: "PRN (as needed)",
}


def _times(plan: VetTreatmentPlan) -> list[time]:
    raw = (
        plan.dose_times.split(",") if plan.dose_times else DEFAULT_TIMES[plan.frequency]
    )
    return [time.fromisoformat(t) for t in raw if t]


def slots(
    plan: VetTreatmentPlan, tz, window_start: datetime, window_end: datetime
) -> list[datetime]:
    """Every scheduled administration of `plan` inside the window, as UTC."""
    if plan.frequency == TreatmentFrequency.prn or plan.status != PlanStatus.active:
        return []
    times = _times(plan) or [time(8, 0)]
    last_day = plan.end_date or (window_end.astimezone(tz).date() + timedelta(days=1))
    out: list[datetime] = []

    # Never schedule before the plan existed: a plan written at 15:00 has no
    # 08:00 dose to miss today. A one-off whose time has already passed is
    # due now.
    floor = plan.created_at or window_start

    if plan.frequency == TreatmentFrequency.once:
        moment = datetime.combine(plan.start_date, times[0], tzinfo=tz)
        out = [max(moment, floor)]
    elif plan.frequency == TreatmentFrequency.q_hours:
        step = timedelta(hours=plan.interval_hours or 24)
        moment = datetime.combine(plan.start_date, times[0], tzinfo=tz)
        end = datetime.combine(last_day, time.max, tzinfo=tz)
        while moment <= end and moment <= window_end:
            out.append(moment)
            moment += step
    else:
        day = max(
            plan.start_date, window_start.astimezone(tz).date() - timedelta(days=1)
        )
        while (
            day <= last_day and datetime.combine(day, time.min, tzinfo=tz) <= window_end
        ):
            for t in times:
                out.append(datetime.combine(day, t, tzinfo=tz))
            day += timedelta(days=1)

    return [m for m in out if m >= floor and window_start <= m <= window_end]


def generate_doses(
    db: Session,
    plan: VetTreatmentPlan,
    *,
    tz,
    start: datetime | None = None,
    hours: int = GENERATION_WINDOW_HOURS,
) -> int:
    """Insert missing slots; idempotent on (plan, due_at)."""
    window_start = start or datetime.combine(plan.start_date, time.min, tzinfo=tz)
    window_end = now() + timedelta(hours=hours)
    created = 0
    for due_at in slots(plan, tz, window_start, window_end):
        result = db.execute(
            insert(VetTreatmentDose)
            .values(
                company_id=plan.company_id,
                plan_id=plan.id,
                test_system_id=plan.test_system_id,
                due_at=due_at,
                status=DoseStatus.due,
            )
            .on_conflict_do_nothing(constraint="uq_vet_dose_slot")
        )
        created += result.rowcount or 0
    return created


def _dose_response(dose: VetTreatmentDose, at: datetime) -> DoseResponse:
    return DoseResponse(
        id=dose.id,
        plan_id=dose.plan_id,
        due_at=dose.due_at,
        status=dose.status,
        given_at=dose.given_at,
        given_by=user_ref(dose.given_by),
        actual_dose=dose.actual_dose,
        note=dose.note,
        is_overdue=dose.status == DoseStatus.due and dose.due_at < at,
    )


def _plan_response(
    db: Session, plan: VetTreatmentPlan, case: VetCase
) -> TreatmentPlanResponse:
    counts = dict(
        db.query(VetTreatmentDose.status, func.count(VetTreatmentDose.id))
        .filter(VetTreatmentDose.plan_id == plan.id)
        .group_by(VetTreatmentDose.status)
        .all()
    )
    animal = plan.test_system
    return TreatmentPlanResponse(
        id=plan.id,
        case_id=plan.case_id,
        case_number=case.number,
        animal=NamedRef(id=animal.id, name=animal.name),
        drug_name=plan.drug_name,
        substance_id=plan.substance_id,
        dose=plan.dose,
        dose_unit=plan.dose_unit,
        route=plan.route,
        frequency=plan.frequency,
        interval_hours=plan.interval_hours,
        dose_times=[t.strftime("%H:%M") for t in _times(plan)],
        start_date=plan.start_date,
        end_date=plan.end_date,
        instructions=plan.instructions,
        prescribed_by=user_ref(plan.prescribed_by),
        status=plan.status,
        discontinued_reason=plan.discontinued_reason,
        doses_given=int(counts.get(DoseStatus.given, 0)),
        doses_missed=int(counts.get(DoseStatus.missed, 0)),
        doses_total=int(sum(counts.values())),
        created_at=plan.created_at,
    )


def list_plans(
    db: Session, case_id: UUID, *, company_id: UUID, actor: Actor
) -> list[TreatmentPlanResponse]:
    case = get_case(db, case_id, company_id=company_id, actor=actor)
    plans = (
        db.query(VetTreatmentPlan)
        .filter(
            VetTreatmentPlan.company_id == company_id,
            VetTreatmentPlan.case_id == case_id,
        )
        .order_by(VetTreatmentPlan.status, VetTreatmentPlan.start_date.desc())
        .all()
    )
    return [_plan_response(db, p, case) for p in plans]


def list_plan_doses(
    db: Session, plan_id: UUID, *, company_id: UUID, actor: Actor
) -> list[DoseResponse]:
    plan = get_scoped(
        db, VetTreatmentPlan, plan_id, company_id=company_id, label="Treatment plan"
    )
    get_case(db, plan.case_id, company_id=company_id, actor=actor)
    at = now()
    return [_dose_response(d, at) for d in plan.doses]


def _dose_description(plan: VetTreatmentPlan) -> str:
    parts = [plan.drug_name]
    if plan.dose is not None:
        parts.append(f"{plan.dose.normalize():f} {plan.dose_unit or ''}".strip())
    parts.append(plan.route.value.upper())
    return " ".join(parts)


def _mirror_into_colony_record(
    db: Session, plan: VetTreatmentPlan, case: VetCase, *, actor_id: UUID
) -> None:
    from api.v1.test_management.records import SPECS, create_record
    from api.v1.test_management.schemas import VeterinaryTreatmentCreate

    frequency = FREQUENCY_LABEL[plan.frequency]
    if plan.frequency == TreatmentFrequency.q_hours:
        frequency = f"Every {plan.interval_hours} h"
    if plan.end_date:
        frequency += f", until {plan.end_date:%d %b %Y}"
    created = create_record(
        db,
        SPECS["veterinary-treatments"],
        plan.test_system_id,
        VeterinaryTreatmentCreate(
            treated_on=plan.start_date,
            prescribed=_dose_description(plan)[:255],
            frequency=frequency[:255],
            reason=case.diagnosis or case.title or case.description,
            comment=f"Veterinary case {case.number}",
        ),
        company_id=case.company_id,
        user_id=actor_id,
    )
    plan.mirror_treatment_id = created.id


def _notify_study_director(
    db: Session, plan: VetTreatmentPlan, case: VetCase, *, actor_id: UUID
) -> None:
    """A treatment on a study animal can affect the study's data. The Study
    Director needs to know the day it starts, not at the audit."""
    from .animals import active_studies
    from .config import get_settings

    if not get_settings(db, company_id=case.company_id).notify_study_director:
        return
    study = active_studies(db, [plan.test_system_id], company_id=case.company_id).get(
        plan.test_system_id
    )
    if study is None or not study.study_director_id:
        return
    animal = plan.test_system
    label = f"{study.study_number or study.title}"
    notify.post_note(
        db,
        res_model=RES_MODEL,
        res_id=case.id,
        company_id=case.company_id,
        actor_id=actor_id,
        body=f"Study Director notified: {animal.name} is on study {label}.",
        mention_ids=[study.study_director_id],
    )
    notify.send_emails(
        db,
        company_id=case.company_id,
        user_ids=[study.study_director_id],
        subject=f"Treatment started on study animal {animal.name} ({label})",
        build_html=lambda name: notify.render_email(
            heading=f"Treatment on a study animal: {animal.name}",
            greeting=name,
            intro=f"A veterinary treatment has started on an animal assigned to study {label}. "
            "Please assess any impact on the study.",
            rows=[
                ("Animal", animal.name),
                ("Study", label),
                ("Case", case.number),
                ("Treatment", _dose_description(plan)),
                ("Frequency", FREQUENCY_LABEL[plan.frequency]),
                ("Start", plan.start_date.strftime("%d %b %Y")),
                ("Prescribed by", user_label(plan.prescribed_by) or "—"),
            ],
            sections=[("Reason", case.diagnosis or case.description)],
            link=notify.case_url(case.id),
        ),
    )


def create_plan(
    db: Session,
    case_id: UUID,
    data: TreatmentPlanCreate,
    *,
    company_id: UUID,
    actor: Actor,
) -> TreatmentPlanResponse:
    case = get_case(db, case_id, company_id=company_id, actor=actor)
    if case.state not in OPEN_CASE_STATES:
        raise HTTPException(
            status_code=409, detail="Treatments can only be prescribed on an open case."
        )
    if data.test_system_id not in {link.test_system_id for link in case.animal_links}:
        raise field_error("test_system_id", "That animal is not on this case.")
    if data.frequency == TreatmentFrequency.q_hours and not data.interval_hours:
        raise field_error(
            "interval_hours", "Every-N-hours treatments need an interval."
        )
    if data.substance_id:
        from api.v1.substance_tracker.models import Substance

        get_scoped(
            db, Substance, data.substance_id, company_id=company_id, label="Medicine"
        )

    times = data.dose_times or DEFAULT_TIMES[data.frequency]
    expected = EXPECTED_COUNT.get(data.frequency)
    if expected and data.dose_times and len(times) != expected:
        raise field_error(
            "dose_times",
            f"{FREQUENCY_LABEL[data.frequency]} needs {expected} dose time"
            f"{'s' if expected > 1 else ''}.",
        )

    plan = VetTreatmentPlan(
        company_id=company_id,
        case_id=case.id,
        test_system_id=data.test_system_id,
        drug_name=data.drug_name.strip(),
        substance_id=data.substance_id,
        dose=data.dose,
        dose_unit=data.dose_unit,
        route=data.route,
        frequency=data.frequency,
        interval_hours=data.interval_hours
        if data.frequency == TreatmentFrequency.q_hours
        else None,
        dose_times=",".join(times) or None,
        start_date=data.start_date,
        end_date=(
            data.start_date
            if data.frequency == TreatmentFrequency.once
            else data.end_date
        ),
        instructions=data.instructions,
        prescribed_by_id=actor.user_id,
        status=PlanStatus.active,
    )
    db.add(plan)
    db.flush()
    db.refresh(plan)
    _mirror_into_colony_record(db, plan, case, actor_id=actor.user_id)
    tz = company_tz(db, company_id)
    generate_doses(db, plan, tz=tz)
    safe_commit(db)
    db.refresh(plan)

    notify.post_note(
        db,
        res_model=RES_MODEL,
        res_id=case.id,
        company_id=company_id,
        actor_id=actor.user_id,
        body=f"Prescribed {_dose_description(plan)}, {FREQUENCY_LABEL[plan.frequency]}, "
        f"for {plan.test_system.name} from {plan.start_date:%d %b %Y}.",
    )
    _notify_study_director(db, plan, case, actor_id=actor.user_id)
    return _plan_response(db, plan, case)


def update_plan(
    db: Session,
    plan_id: UUID,
    data: TreatmentPlanUpdate,
    *,
    company_id: UUID,
    actor: Actor,
) -> TreatmentPlanResponse:
    plan = get_scoped(
        db, VetTreatmentPlan, plan_id, company_id=company_id, label="Treatment plan"
    )
    case = get_case(db, plan.case_id, company_id=company_id, actor=actor)
    if plan.status != PlanStatus.active:
        raise HTTPException(
            status_code=409, detail="Only an active plan can be changed."
        )
    values = data.model_dump(exclude_unset=True)
    # Compare the merged values, not just the payload (CB-01).
    end_date = values.get("end_date", plan.end_date)
    if end_date is not None and end_date < plan.start_date:
        raise field_error("end_date", "End date must be on or after Start date.")
    dose = values.get("dose", plan.dose)
    unit = values.get("dose_unit", plan.dose_unit)
    if dose is not None and not unit:
        raise field_error("dose_unit", "Give the unit for this dose.")

    labels = {
        "dose": "Dose",
        "dose_unit": "Unit",
        "end_date": "End date",
        "instructions": "Instructions",
    }
    changes: list[str] = []
    for key, value in values.items():
        old = getattr(plan, key)
        if old == value:
            continue
        changes.append(f"{labels[key]}: {_shown(key, old)} → {_shown(key, value)}")
        setattr(plan, key, value)
    if "end_date" in values and plan.end_date:
        # Slots past the new end date that were never given go away.
        tz = company_tz(db, company_id)
        cutoff = datetime.combine(
            plan.end_date + timedelta(days=1), time.min, tzinfo=tz
        )
        db.query(VetTreatmentDose).filter(
            VetTreatmentDose.plan_id == plan.id,
            VetTreatmentDose.status == DoseStatus.due,
            VetTreatmentDose.due_at >= cutoff,
        ).delete(synchronize_session=False)
    safe_commit(db)
    db.refresh(plan)
    if changes:
        # The plan has no thread of its own; its case's timeline is where a
        # prescription change is read (CB-24: readable old → new).
        notify.post_note(
            db,
            res_model=RES_MODEL,
            res_id=case.id,
            company_id=company_id,
            actor_id=actor.user_id,
            body=f"Changed {plan.drug_name} for {plan.test_system.name} — "
            + "; ".join(changes)
            + ".",
        )
    return _plan_response(db, plan, case)


def _shown(key: str, value) -> str:
    if value is None or value == "":
        return "—"
    if key == "end_date":
        return f"{value:%d %b %Y}"
    if key == "dose":
        return f"{Decimal(value).normalize():f}"
    return str(value)


def discontinue_plan(
    db: Session,
    plan_id: UUID,
    data: TreatmentDiscontinue,
    *,
    company_id: UUID,
    actor: Actor,
) -> TreatmentPlanResponse:
    plan = get_scoped(
        db, VetTreatmentPlan, plan_id, company_id=company_id, label="Treatment plan"
    )
    case = get_case(db, plan.case_id, company_id=company_id, actor=actor)
    if plan.status != PlanStatus.active:
        raise HTTPException(status_code=409, detail="This plan is not active.")
    moment = now()
    plan.status = PlanStatus.discontinued
    plan.discontinued_reason = data.reason.strip()
    plan.discontinued_at = moment
    db.query(VetTreatmentDose).filter(
        VetTreatmentDose.plan_id == plan.id,
        VetTreatmentDose.status == DoseStatus.due,
        VetTreatmentDose.due_at > moment,
    ).delete(synchronize_session=False)
    safe_commit(db)
    db.refresh(plan)
    notify.post_note(
        db,
        res_model=RES_MODEL,
        res_id=case.id,
        company_id=company_id,
        actor_id=actor.user_id,
        body=f"Discontinued {plan.drug_name} for {plan.test_system.name}: {plan.discontinued_reason}",
    )
    return _plan_response(db, plan, case)


def record_dose(
    db: Session, dose_id: UUID, data: DoseRecord, *, company_id: UUID, actor: Actor
) -> DoseResponse:
    dose = get_scoped(
        db, VetTreatmentDose, dose_id, company_id=company_id, label="Dose"
    )
    plan = dose.plan
    not_future(
        db, data.given_at, company_id=company_id, label="Given at", field="given_at"
    )
    undone: str | None = None
    if data.status == DoseStatus.due:
        if dose.status == DoseStatus.due:
            return _dose_response(dose, now())
        # Undo: only the person who recorded it, within the hour.
        if dose.given_by_id != actor.user_id or (
            dose.given_at and now() - dose.given_at > timedelta(hours=1)
        ):
            raise HTTPException(
                status_code=409,
                detail="A recorded dose can only be undone by whoever recorded it, within an hour.",
            )
        undone = (
            f"Undid the '{dose.status.value}' record of {plan.drug_name} for "
            f"{plan.test_system.name} due {dose.due_at:%d %b %Y %H:%M} UTC"
            + (f" (note was: {dose.note})" if dose.note else "")
            + "."
        )
        dose.status = DoseStatus.due
        dose.given_at = None
        dose.given_by_id = None
        dose.actual_dose = None
        dose.note = None
    else:
        if dose.status not in (DoseStatus.due, DoseStatus.missed):
            raise HTTPException(
                status_code=409, detail="This dose has already been recorded."
            )
        if (
            data.status in (DoseStatus.skipped, DoseStatus.refused)
            and not (data.note or "").strip()
        ):
            raise field_error("note", "Say why the dose was not given.")
        dose.status = data.status
        dose.given_at = data.given_at or now()
        dose.given_by_id = actor.user_id
        dose.actual_dose = data.actual_dose if data.status == DoseStatus.given else None
        if data.status == DoseStatus.given and dose.actual_dose is None:
            dose.actual_dose = plan.dose
        dose.note = (data.note or "").strip() or None
    safe_commit(db)
    db.refresh(dose)
    if undone:
        # Undo erases who gave it and when; the MAR row can't keep that, so
        # the case timeline does.
        notify.post_note(
            db,
            res_model=RES_MODEL,
            res_id=plan.case_id,
            company_id=company_id,
            actor_id=actor.user_id,
            body=undone,
        )
    return _dose_response(dose, now())


def record_prn(
    db: Session, plan_id: UUID, data: PrnDose, *, company_id: UUID, actor: Actor
) -> DoseResponse:
    plan = get_scoped(
        db, VetTreatmentPlan, plan_id, company_id=company_id, label="Treatment plan"
    )
    get_case(db, plan.case_id, company_id=company_id, actor=actor)
    if plan.status != PlanStatus.active:
        raise HTTPException(status_code=409, detail="This plan is not active.")
    not_future(
        db, data.given_at, company_id=company_id, label="Given at", field="given_at"
    )
    given_at = data.given_at or now()
    dose = VetTreatmentDose(
        company_id=company_id,
        plan_id=plan.id,
        test_system_id=plan.test_system_id,
        due_at=given_at,
        status=DoseStatus.given,
        given_at=given_at,
        given_by_id=actor.user_id,
        actual_dose=data.actual_dose or plan.dose,
        note=(data.note or "").strip() or None,
    )
    db.add(dose)
    safe_commit(db)
    db.refresh(dose)
    return _dose_response(dose, now())


def board(
    db: Session,
    *,
    company_id: UUID,
    day: date,
    room_id: UUID | None = None,
    status: DoseStatus | None = None,
    q: str | None = None,
) -> list[BoardDose]:
    """The day's MAR: every dose due that local day, grouped client-side by
    room and animal."""
    from api.v1.facility.models import Room
    from api.v1.test_management.models import Location, TestSystem

    tz = company_tz(db, company_id)
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = start + timedelta(days=1)

    # Make sure today's slots exist even if the beat job has not run yet.
    if start <= now() < end + timedelta(days=1):
        active = (
            db.query(VetTreatmentPlan)
            .filter(
                VetTreatmentPlan.company_id == company_id,
                VetTreatmentPlan.status == PlanStatus.active,
                VetTreatmentPlan.frequency != TreatmentFrequency.prn,
            )
            .all()
        )
        if active:
            for plan in active:
                generate_doses(db, plan, tz=tz, start=start)
            safe_commit(db)

    query = (
        db.query(
            VetTreatmentDose, VetTreatmentPlan, VetCase, TestSystem, Location, Room
        )
        .join(VetTreatmentPlan, VetTreatmentPlan.id == VetTreatmentDose.plan_id)
        .join(VetCase, VetCase.id == VetTreatmentPlan.case_id)
        .join(TestSystem, TestSystem.id == VetTreatmentDose.test_system_id)
        .outerjoin(Location, Location.id == TestSystem.location_id)
        .outerjoin(Room, Room.id == Location.room_id)
        .filter(
            VetTreatmentDose.company_id == company_id,
            VetTreatmentDose.due_at >= start,
            VetTreatmentDose.due_at < end,
        )
    )
    if room_id:
        query = query.filter(Location.room_id == room_id)
    if status:
        query = query.filter(VetTreatmentDose.status == status)
    match = ilike_any(q, TestSystem.name, VetTreatmentPlan.drug_name, VetCase.number)
    if match is not None:
        query = query.filter(match)
    at = now()
    out: list[BoardDose] = []
    for dose, plan, case, animal, location, room in query.order_by(
        VetTreatmentDose.due_at, TestSystem.name
    ):
        base = _dose_response(dose, at)
        out.append(
            BoardDose(
                **base.model_dump(),
                drug_name=plan.drug_name,
                dose=plan.dose,
                dose_unit=plan.dose_unit,
                route=plan.route,
                instructions=plan.instructions,
                animal=NamedRef(id=animal.id, name=animal.name),
                location=location.name if location else None,
                room=NamedRef(id=room.id, name=room.name) if room else None,
                case_id=case.id,
                case_number=case.number,
            )
        )
    return out


# ── Sweeps ───────────────────────────────────────────────────────────────


def generate_all(db: Session, *, company_id: UUID) -> int:
    tz = company_tz(db, company_id)
    plans = (
        db.query(VetTreatmentPlan)
        .filter(
            VetTreatmentPlan.company_id == company_id,
            VetTreatmentPlan.status == PlanStatus.active,
            VetTreatmentPlan.frequency != TreatmentFrequency.prn,
        )
        .all()
    )
    created = 0
    today_local = now().astimezone(tz).date()
    for plan in plans:
        if plan.end_date and plan.end_date < today_local:
            # Past its course and nothing left to give: the plan is done.
            pending = (
                db.query(VetTreatmentDose.id)
                .filter(
                    VetTreatmentDose.plan_id == plan.id,
                    VetTreatmentDose.status == DoseStatus.due,
                )
                .first()
            )
            if pending is None:
                plan.status = PlanStatus.completed
            continue
        created += generate_doses(
            db, plan, tz=tz, start=datetime.combine(today_local, time.min, tzinfo=tz)
        )
    safe_commit(db)
    return created


def missed_dose_sweep(db: Session, *, company_id: UUID) -> int:
    cutoff = now() - MISSED_AFTER
    doses = (
        db.query(VetTreatmentDose)
        .filter(
            VetTreatmentDose.company_id == company_id,
            VetTreatmentDose.status == DoseStatus.due,
            VetTreatmentDose.due_at < cutoff,
        )
        .all()
    )
    by_case: dict[UUID, list[VetTreatmentDose]] = {}
    for dose in doses:
        dose.status = DoseStatus.missed
        by_case.setdefault(dose.plan.case_id, []).append(dose)
    safe_commit(db)

    for case_id, missed in by_case.items():
        case = db.query(VetCase).filter(VetCase.id == case_id).first()
        if case is None:
            continue
        lines = ", ".join(
            f"{d.plan.drug_name} for {d.plan.test_system.name} at {d.due_at:%H:%M} UTC"
            for d in missed[:5]
        )
        notify.post_note(
            db,
            res_model=RES_MODEL,
            res_id=case.id,
            company_id=company_id,
            actor_id=None,
            body=f"Missed dose{'s' if len(missed) > 1 else ''}: {lines}.",
            mention_ids=[case.assigned_to_id] if case.assigned_to_id else [],
        )
    return len(doses)
