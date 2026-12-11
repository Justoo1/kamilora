"""Care cases — the ported `veterinary.care.task`: CRUD, the addon's record
rule, the workflow, and the dashboard."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy import case as sa_case
from sqlalchemy.orm import Query, Session

from core.db import safe_commit
from core.sorting import apply_sort
from core.validators import field_error

from ..domain import state_machine as sm
from ..domain.errors import DomainError
from ..models import (
    OPEN_CASE_STATES,
    CaseOutcome,
    CasePriority,
    CaseSource,
    CaseState,
    DoseStatus,
    EndpointLevel,
    ObservationStatus,
    PlanStatus,
    VetCareType,
    VetCase,
    VetCaseAnimal,
    VetEndpointScore,
    VetExamNote,
    VetObservation,
    VetTreatmentDose,
    VetTreatmentPlan,
)
from ..schemas import (
    BulkFailure,
    BulkResult,
    CaseAnimal,
    CaseCareType,
    CaseCreate,
    CaseListItem,
    CaseResponse,
    CaseTransition,
    CaseUpdate,
    CountByKey,
    DashboardResponse,
)
from . import notifications as notify
from .animals import active_studies, animal_source, resolve_animals
from .common import (
    company_today,
    from_domain,
    get_scoped,
    invalid,
    named,
    not_future,
    now,
    resolve_company_user,
    search_cond,
    study_ref,
    user_label,
    user_ref,
)

RES_MODEL = "veterinary_case"

PRIORITY_RANK = {
    CasePriority.low: 0,
    CasePriority.medium: 1,
    CasePriority.high: 2,
    CasePriority.urgent: 3,
}

PRIORITY_LABEL = {
    CasePriority.low: "Low",
    CasePriority.medium: "Medium",
    CasePriority.high: "High",
    CasePriority.urgent: "Urgent",
}


class Actor:
    """Who is acting, and what they may do — computed once per request."""

    def __init__(self, user_id: UUID, perms: set[str]):
        self.user_id = user_id
        self.perms = perms

    @property
    def read_all(self) -> bool:
        return "read_all" in self.perms

    @property
    def can_treat(self) -> bool:
        return "treat" in self.perms

    @property
    def can_configure(self) -> bool:
        return "configure" in self.perms


# ── Due date ─────────────────────────────────────────────────────────────


def default_sla_hours(priority: CasePriority) -> int:
    """The addon's fallback overdue rule: one day for urgent, seven for the
    rest."""
    return 24 if priority == CasePriority.urgent else 24 * 7


def compute_due_at(
    *,
    request_date,
    priority: CasePriority,
    care_type: VetCareType,
    expected_duration_hours: Decimal | None,
    created_at: datetime | None = None,
) -> datetime:
    """Request moment + expected duration, else the care type's SLA, else the
    addon's 1/7-day rule.

    The addon added `timedelta(hours=…)` to a *date* and compared the result
    to today's date — any duration under 24 h was a no-op, so an urgent
    four-hour job was never overdue until the next day.
    """
    moment = created_at or now()
    if request_date < moment.date():
        moment = datetime.combine(request_date, time.min, tzinfo=UTC)
    if expected_duration_hours:
        hours = float(expected_duration_hours)
    elif care_type.sla_hours:
        hours = float(care_type.sla_hours)
    else:
        hours = float(default_sla_hours(priority))
    return moment + timedelta(hours=hours)


def is_overdue(case: VetCase, at: datetime | None = None) -> bool:
    if case.state not in OPEN_CASE_STATES or case.due_at is None:
        return False
    return case.due_at < (at or now())


# ── Serialisation ────────────────────────────────────────────────────────


def _care_type(ct: VetCareType) -> CaseCareType:
    return CaseCareType(
        id=ct.id,
        name=ct.name,
        code=ct.code,
        icon=ct.icon,
        color=ct.color,
        is_clinical=ct.is_clinical,
    )


def _animals(case: VetCase) -> list[CaseAnimal]:
    out = []
    for link in case.animal_links:
        a = link.test_system
        if a is None:
            continue
        out.append(
            CaseAnimal(
                id=a.id,
                name=a.name,
                species=a.species.name if a.species else None,
                sex=a.sex.value if a.sex else None,
                location=a.location.name if a.location else None,
            )
        )
    return out


def list_item(case: VetCase, at: datetime | None = None) -> CaseListItem:
    at = at or now()
    return CaseListItem(
        id=case.id,
        number=case.number,
        title=case.title,
        description=case.description,
        care_type=_care_type(case.care_type),
        priority=case.priority,
        state=case.state,
        source=case.source,
        request_date=case.request_date,
        due_at=case.due_at,
        is_overdue=is_overdue(case, at),
        days_since_request=max((at.date() - case.request_date).days, 0),
        requested_by=user_ref(case.requested_by),
        assigned_to=user_ref(case.assigned_to),
        animals=_animals(case),
        study=study_ref(case.study),
        completed_at=case.completed_at,
        outcome=case.outcome,
    )


def _context(
    case: VetCase, actor: Actor, data: CaseTransition | None = None
) -> sm.CaseContext:
    outcome = (data.outcome if data and data.outcome else None) or case.outcome
    notes = (data.completion_notes if data and data.completion_notes else None) or (
        case.completion_notes
    )
    return sm.CaseContext(
        is_requester=case.requested_by_id == actor.user_id,
        is_assignee=case.assigned_to_id is not None
        and case.assigned_to_id == actor.user_id,
        has_assignee=case.assigned_to_id is not None,
        can_treat=actor.can_treat,
        can_configure=actor.can_configure,
        is_clinical=bool(case.care_type and case.care_type.is_clinical),
        outcome_set=outcome is not None,
        completion_notes_set=bool(notes and notes.strip()),
    )


def can_edit(case: VetCase, actor: Actor) -> bool:
    if case.state in (CaseState.completed, CaseState.cancelled):
        return False
    return actor.can_treat or actor.user_id in (
        case.requested_by_id,
        case.assigned_to_id,
    )


def response(db: Session, case: VetCase, actor: Actor) -> CaseResponse:
    base = list_item(case)
    actions = sm.available_actions(case.state, _context(case, actor))
    # "Take & start": a vet picking up a submitted case they are not (yet)
    # assigned to.
    if (
        actor.can_treat
        and case.state in (CaseState.draft, CaseState.submitted)
        and case.assigned_to_id != actor.user_id
    ):
        actions.append("take")
    primary = case.animal_links[0].test_system if case.animal_links else None
    active = (
        db.query(VetTreatmentPlan)
        .filter(
            VetTreatmentPlan.case_id == case.id,
            VetTreatmentPlan.status == PlanStatus.active,
        )
        .all()
    )
    return CaseResponse(
        **base.model_dump(),
        expected_duration_hours=case.expected_duration_hours,
        scheduled_at=case.scheduled_at,
        progress_notes=case.progress_notes,
        diagnosis=case.diagnosis,
        completion_notes=case.completion_notes,
        submitted_at=case.submitted_at,
        started_at=case.started_at,
        completed_by=user_ref(case.completed_by),
        room=named(case.room),
        animal_source=animal_source(primary),
        available_actions=actions,
        can_edit=can_edit(case, actor),
        delete_blocker=delete_blocker(db, case),
        active_treatments=[
            f"{p.drug_name} — {p.test_system.name}" for p in active if p.test_system
        ],
        created_at=case.created_at,
        updated_at=case.updated_at,
    )


# ── Queries ──────────────────────────────────────────────────────────────


def visible_query(db: Session, *, company_id: UUID, actor: Actor) -> Query:
    """The addon's record rule: a Veterinary User sees what they requested or
    were assigned; `read_all` (Veterinarian, Manager) sees everything."""
    query = db.query(VetCase).filter(VetCase.company_id == company_id)
    if not actor.read_all:
        query = query.filter(
            or_(
                VetCase.requested_by_id == actor.user_id,
                VetCase.assigned_to_id == actor.user_id,
            )
        )
    return query


def get_case(db: Session, case_id: UUID, *, company_id: UUID, actor: Actor) -> VetCase:
    case = (
        visible_query(db, company_id=company_id, actor=actor)
        .filter(VetCase.id == case_id)
        .first()
    )
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    return case


_PRIORITY_RANK_EXPR = sa_case(
    (VetCase.priority == CasePriority.urgent, 3),
    (VetCase.priority == CasePriority.high, 2),
    (VetCase.priority == CasePriority.medium, 1),
    else_=0,
)


def _case_sort_columns() -> dict:
    """Sortable columns, keyed by the list's column (CLAUDE.md "List pages
    sort by clicking a column heading"). Text sorts case-insensitively;
    priority sorts by rank and state by workflow order (the enum's declared
    order), not alphabetically. Related names (primary animal, care type,
    assignee) are correlated subqueries so the list query needs no joins."""
    from api.v1.test_management.models import TestSystem
    from api.v1.user_profiles.models import UserProfile
    from api.v1.users.models import User

    primary_animal = (
        select(func.lower(TestSystem.name))
        .join(VetCaseAnimal, VetCaseAnimal.test_system_id == TestSystem.id)
        .where(VetCaseAnimal.case_id == VetCase.id)
        .order_by(VetCaseAnimal.position)
        .limit(1)
        .scalar_subquery()
    )
    care_type_name = (
        select(func.lower(VetCareType.name))
        .where(VetCareType.id == VetCase.care_type_id)
        .scalar_subquery()
    )
    assignee_name = (
        select(func.lower(func.coalesce(UserProfile.full_name, User.email)))
        .select_from(User)
        .outerjoin(UserProfile, UserProfile.user_id == User.id)
        .where(User.id == VetCase.assigned_to_id)
        .limit(1)
        .scalar_subquery()
    )
    return {
        "number": func.lower(VetCase.number),
        "title": func.lower(VetCase.title),
        "animal": primary_animal,
        "care_type": care_type_name,
        "priority": _PRIORITY_RANK_EXPR,
        "state": VetCase.state,
        "request_date": VetCase.request_date,
        "assigned_to": assignee_name,
        "due_at": VetCase.due_at,
        "completed_at": VetCase.completed_at,
    }


def _user_filter(value: str, actor: Actor, field: str) -> UUID:
    if value == "me":
        return actor.user_id
    try:
        return UUID(value)
    except ValueError as exc:
        raise field_error(field, "Pick a user from the list.") from exc


def list_query(
    db: Session,
    *,
    company_id: UUID,
    actor: Actor,
    q: str | None = None,
    state: str | None = None,
    priority: CasePriority | None = None,
    care_type_id: UUID | None = None,
    assigned_to: str | None = None,
    requested_by: str | None = None,
    overdue: bool = False,
    unassigned: bool = False,
    animal_id: UUID | None = None,
    study_id: UUID | None = None,
    date_from=None,
    date_to=None,
    sort: str | None = None,
) -> Query:
    query = visible_query(db, company_id=company_id, actor=actor)

    if state == "open":
        query = query.filter(VetCase.state.in_(OPEN_CASE_STATES))
    elif state and state != "all":
        try:
            query = query.filter(VetCase.state == CaseState(state))
        except ValueError as exc:
            raise invalid(f"Unknown state '{state}'.") from exc
    if priority:
        query = query.filter(VetCase.priority == priority)
    if care_type_id:
        query = query.filter(VetCase.care_type_id == care_type_id)
    if assigned_to:
        query = query.filter(
            VetCase.assigned_to_id == _user_filter(assigned_to, actor, "assigned_to")
        )
    if unassigned:
        query = query.filter(VetCase.assigned_to_id.is_(None))
    if requested_by:
        query = query.filter(
            VetCase.requested_by_id == _user_filter(requested_by, actor, "requested_by")
        )
    if overdue:
        query = query.filter(
            VetCase.state.in_(OPEN_CASE_STATES),
            VetCase.due_at.isnot(None),
            VetCase.due_at < now(),
        )
    if animal_id:
        query = query.filter(
            VetCase.id.in_(
                db.query(VetCaseAnimal.case_id).filter(
                    VetCaseAnimal.test_system_id == animal_id
                )
            )
        )
    if study_id:
        query = query.filter(VetCase.study_id == study_id)
    if date_from:
        query = query.filter(VetCase.request_date >= date_from)
    if date_to:
        query = query.filter(VetCase.request_date <= date_to)
    if q and q.strip():
        from api.v1.test_management.models import TestSystem

        animal_match = (
            db.query(VetCaseAnimal.case_id)
            .join(TestSystem, TestSystem.id == VetCaseAnimal.test_system_id)
            .filter(search_cond(q, TestSystem.name, TestSystem.chip_id))
        )
        query = query.filter(
            or_(
                search_cond(q, VetCase.number, VetCase.title, VetCase.description),
                VetCase.id.in_(animal_match),
            )
        )

    # No column chosen: the addon's `_order = 'priority desc, request_date
    # desc, id desc'`.
    return apply_sort(
        query,
        sort,
        _case_sort_columns(),
        default=[_PRIORITY_RANK_EXPR.desc(), VetCase.request_date.desc()],
        tiebreak=VetCase.id.desc() if not sort else VetCase.id,
    )


# ── Mutations ────────────────────────────────────────────────────────────


def _load_care_type(
    db: Session, care_type_id: UUID, *, company_id: UUID
) -> VetCareType:
    return get_scoped(
        db, VetCareType, care_type_id, company_id=company_id, label="Care type"
    )


def _check_request_date(db: Session, value, *, company_id: UUID) -> None:
    # The Odoo constraint, measured on the company's calendar (CB-02).
    not_future(
        db, value, company_id=company_id, label="Request date", field="request_date"
    )


def _draw_number(db: Session, company_id: UUID) -> str:
    from api.v1.sequences import services as sequence_services

    draw = sequence_services.next_by_code(db, company_id, "vet_case")
    if draw is None:
        raise HTTPException(
            status_code=500,
            detail="No 'vet_case' sequence configured for this company.",
        )
    return draw.formatted


def _set_animals(db: Session, case: VetCase, animals: list) -> None:
    keep = {a.id for a in animals}
    for link in list(case.animal_links):
        if link.test_system_id not in keep:
            case.animal_links.remove(link)
    existing = {link.test_system_id: link for link in case.animal_links}
    for position, animal in enumerate(animals):
        link = existing.get(animal.id)
        if link is None:
            case.animal_links.append(
                VetCaseAnimal(
                    company_id=case.company_id,
                    test_system_id=animal.id,
                    position=position,
                    test_system=animal,
                )
            )
        else:
            link.position = position


def _sync_calendar(db: Session, case: VetCase, *, actor_id: UUID) -> None:
    """Best-effort reminder for `scheduled_at` — the addon's calendar view,
    now a real event on the assignee's calendar."""
    from api.v1.calendar.models import CalendarEvent
    from api.v1.calendar.schemas import CalendarEventUpdate
    from api.v1.calendar.services.events import create_event_for_record, update_event

    try:
        if case.scheduled_at is None or case.state not in OPEN_CASE_STATES:
            if case.calendar_event_id is not None:
                event = (
                    db.query(CalendarEvent)
                    .filter(CalendarEvent.id == case.calendar_event_id)
                    .first()
                )
                if event is not None:
                    event.is_cancelled = True
            return
        hours = float(case.expected_duration_hours or 1) or 1.0
        end_at = case.scheduled_at + timedelta(hours=hours)
        title = f"{case.number} · {case.care_type.name}"
        if case.calendar_event_id is None:
            event = create_event_for_record(
                db,
                company_id=case.company_id,
                res_model=RES_MODEL,
                res_id=case.id,
                title=title,
                description=case.description,
                start_at=case.scheduled_at,
                end_at=end_at,
                attendee_user_ids=[u for u in (case.assigned_to_id,) if u]
                or [actor_id],
                owner_id=actor_id,
            )
            case.calendar_event_id = event.id
        else:
            update_event(
                db,
                case.calendar_event_id,
                CalendarEventUpdate(
                    title=title, start_at=case.scheduled_at, end_at=end_at
                ),
                company_id=case.company_id,
                actor_user_id=actor_id,
                enforce_ownership=False,
            )
    except Exception:  # pragma: no cover - calendar is best-effort
        import logging

        logging.getLogger(__name__).exception("veterinary: calendar sync failed")


def _schedule_activity(db: Session, case: VetCase, *, actor_id: UUID) -> None:
    """Odoo's `activity_schedule('mail.mail_activity_data_todo', …)` on
    assignment: a To-do on the assignee's activity list, due when the case
    is."""
    from api.v1.chatter.models import (
        ActivityStatus,
        ChatterActivity,
        ChatterActivityType,
    )

    if case.activity_id is not None:
        activity = (
            db.query(ChatterActivity)
            .filter(ChatterActivity.id == case.activity_id)
            .first()
        )
        if activity is not None and activity.status == ActivityStatus.planned:
            activity.assignee_id = case.assigned_to_id
            activity.due_on = (case.due_at or now()).date()
            return
    todo = (
        db.query(ChatterActivityType)
        .filter(
            ChatterActivityType.company_id == case.company_id,
            func.lower(ChatterActivityType.name).in_(["to-do", "todo", "to do"]),
        )
        .first()
    )
    if todo is None or case.assigned_to_id is None:
        return
    activity = ChatterActivity(
        company_id=case.company_id,
        res_model=RES_MODEL,
        res_id=case.id,
        activity_type_id=todo.id,
        summary=f"Veterinary case assigned: {case.number}",
        note=case.title or case.description[:240],
        due_on=(case.due_at or now()).date(),
        assignee_id=case.assigned_to_id,
        created_by_id=actor_id,
        status=ActivityStatus.planned,
    )
    db.add(activity)
    db.flush()
    case.activity_id = activity.id


def _close_activity(db: Session, case: VetCase, *, actor_id: UUID, done: bool) -> None:
    from api.v1.chatter.models import ActivityStatus, ChatterActivity

    if case.activity_id is None:
        return
    activity = (
        db.query(ChatterActivity).filter(ChatterActivity.id == case.activity_id).first()
    )
    if activity is None or activity.status != ActivityStatus.planned:
        return
    if done:
        activity.status = ActivityStatus.done
        activity.done_at = now()
        activity.done_by_id = actor_id
    else:
        activity.status = ActivityStatus.cancelled
        activity.cancelled_at = now()


def _animal_names(case: VetCase) -> str:
    names = [link.test_system.name for link in case.animal_links if link.test_system]
    if len(names) > 3:
        return ", ".join(names[:3]) + f" +{len(names) - 3}"
    return ", ".join(names) or "—"


def _email_rows(case: VetCase) -> list[tuple[str, str]]:
    return [
        ("Case", case.number),
        ("Animal(s)", _animal_names(case)),
        ("Care type", case.care_type.name),
        ("Priority", PRIORITY_LABEL[case.priority]),
        ("Requested by", user_label(case.requested_by) or "—"),
        ("Request date", case.request_date.strftime("%d %b %Y")),
    ]


def notify_assigned(db: Session, case: VetCase, *, actor_id: UUID) -> None:
    if case.assigned_to_id is None:
        return
    notify.follow(
        db,
        res_model=RES_MODEL,
        res_id=case.id,
        company_id=case.company_id,
        user_ids=[case.assigned_to_id],
    )
    notify.post_note(
        db,
        res_model=RES_MODEL,
        res_id=case.id,
        company_id=case.company_id,
        actor_id=actor_id,
        body=f"Assigned to {user_label(case.assigned_to)}.",
        mention_ids=[case.assigned_to_id],
    )
    if case.assigned_to_id == actor_id:
        return
    notify.send_emails(
        db,
        company_id=case.company_id,
        user_ids=[case.assigned_to_id],
        subject=f"Veterinary case assigned: {case.number}",
        build_html=lambda name: notify.render_email(
            heading=f"Case assigned: {case.number}",
            greeting=name,
            intro="You have been assigned a veterinary care case.",
            rows=_email_rows(case),
            sections=[("Description", case.description)],
            link=notify.case_url(case.id),
        ),
    )


def _triage_recipients(db: Session, company_id: UUID) -> list[UUID]:
    from ..dependencies import users_with_permission

    return list(
        dict.fromkeys(
            users_with_permission(db, company_id, "treat")
            + users_with_permission(db, company_id, "notify")
        )
    )


def notify_submitted_unassigned(db: Session, case: VetCase, *, actor_id: UUID) -> None:
    recipients = _triage_recipients(db, case.company_id)
    urgent = case.priority == CasePriority.urgent
    notify.post_note(
        db,
        res_model=RES_MODEL,
        res_id=case.id,
        company_id=case.company_id,
        actor_id=actor_id,
        body=("URGENT — " if urgent else "")
        + "Submitted with no assignee; waiting in the triage queue.",
        mention_ids=recipients,
    )
    notify.send_emails(
        db,
        company_id=case.company_id,
        user_ids=recipients,
        subject=f"{'URGENT ' if urgent else ''}Veterinary case awaiting triage: {case.number}",
        build_html=lambda name: notify.render_email(
            heading=f"Awaiting triage: {case.number}",
            greeting=name,
            intro="A veterinary care request was submitted and needs an assignee.",
            rows=_email_rows(case),
            sections=[("Description", case.description)],
            link=notify.case_url(case.id),
        ),
    )


def notify_requester(
    db: Session, case: VetCase, *, actor_id: UUID, started: bool
) -> None:
    if case.requested_by_id is None or case.requested_by_id == actor_id:
        return
    if started:
        subject = f"Veterinary case in progress: {case.number}"
        heading = f"In progress: {case.number}"
        intro = f"{user_label(case.assigned_to) or 'A veterinarian'} has started work on your request."
        rows = _email_rows(case)[:3] + [
            ("Assigned to", user_label(case.assigned_to) or "—")
        ]
        sections: list[tuple[str, str]] = []
    else:
        subject = f"Veterinary case completed: {case.number}"
        heading = f"Completed: {case.number}"
        intro = "Your veterinary care request has been completed."
        rows = _email_rows(case)[:3] + [
            ("Completed by", user_label(case.completed_by) or "—"),
            (
                "Outcome",
                case.outcome.value.replace("_", " ").title() if case.outcome else "—",
            ),
        ]
        sections = [
            ("Diagnosis", case.diagnosis or ""),
            ("Completion notes", case.completion_notes or ""),
        ]
    notify.send_emails(
        db,
        company_id=case.company_id,
        user_ids=[case.requested_by_id],
        subject=subject,
        build_html=lambda name: notify.render_email(
            heading=heading,
            greeting=name,
            intro=intro,
            rows=rows,
            sections=sections,
            link=notify.case_url(case.id),
        ),
    )


def create_case(
    db: Session,
    data: CaseCreate,
    *,
    company_id: UUID,
    actor: Actor,
    source: CaseSource = CaseSource.manual,
) -> VetCase:
    care_type = _load_care_type(db, data.care_type_id, company_id=company_id)
    if not care_type.active:
        raise field_error("care_type_id", "This care type is no longer in use.")
    _check_request_date(db, data.request_date, company_id=company_id)
    animals = resolve_animals(db, data.animal_ids, company_id=company_id)
    assignee = resolve_company_user(db, data.assigned_to_id, company_id=company_id)
    if data.room_id:
        from api.v1.facility.models import Room

        get_scoped(db, Room, data.room_id, company_id=company_id, label="Room")
    study_id = data.study_id
    if study_id:
        from api.v1.study_radar.models import Study

        get_scoped(db, Study, study_id, company_id=company_id, label="Study")
    else:
        study = active_studies(db, [animals[0].id], company_id=company_id).get(
            animals[0].id
        )
        study_id = study.id if study else None

    room_id = data.room_id
    if room_id is None and animals[0].location is not None:
        room_id = animals[0].location.room_id

    priority = data.priority or care_type.default_priority
    request_date = data.request_date or company_today(db, company_id)
    moment = now()
    case = VetCase(
        company_id=company_id,
        number=_draw_number(db, company_id),
        title=(data.title or "").strip() or None,
        care_type_id=care_type.id,
        care_type=care_type,
        priority=priority,
        state=CaseState.draft,
        source=source,
        requested_by_id=actor.user_id,
        request_date=request_date,
        assigned_to_id=assignee.id if assignee else None,
        expected_duration_hours=data.expected_duration_hours,
        scheduled_at=data.scheduled_at,
        description=data.description,
        room_id=room_id,
        study_id=study_id,
    )
    case.due_at = compute_due_at(
        request_date=request_date,
        priority=priority,
        care_type=care_type,
        expected_duration_hours=data.expected_duration_hours,
        created_at=moment,
    )
    db.add(case)
    db.flush()
    _set_animals(db, case, animals)

    # Unassigned submissions land on the attending vet, when one is set.
    if case.assigned_to_id is None and data.submit:
        from .config import get_settings

        default_vet = get_settings(db, company_id=company_id).default_assignee_id
        if default_vet:
            case.assigned_to_id = default_vet

    if data.submit:
        case.state = CaseState.submitted
        case.submitted_at = moment
    notify.follow(
        db,
        res_model=RES_MODEL,
        res_id=case.id,
        company_id=company_id,
        user_ids=[actor.user_id],
    )
    if case.assigned_to_id:
        _schedule_activity(db, case, actor_id=actor.user_id)
    _sync_calendar(db, case, actor_id=actor.user_id)
    safe_commit(db)
    db.refresh(case)

    if case.assigned_to_id:
        notify_assigned(db, case, actor_id=actor.user_id)
    elif data.submit:
        notify_submitted_unassigned(db, case, actor_id=actor.user_id)
    if data.submit and case.priority == CasePriority.urgent and case.assigned_to_id:
        # Urgent work is everyone's business, not just the assignee's.
        notify_submitted_unassigned(db, case, actor_id=actor.user_id)
    return case


def update_case(
    db: Session, case_id: UUID, data: CaseUpdate, *, company_id: UUID, actor: Actor
) -> VetCase:
    case = get_case(db, case_id, company_id=company_id, actor=actor)
    if case.state in (CaseState.completed, CaseState.cancelled):
        # Closed records are read-only on the API, not only in the UI (CB-27).
        raise HTTPException(
            status_code=409,
            detail=f"A {case.state.value} case is read-only and can't be edited.",
        )
    if not can_edit(case, actor):
        raise HTTPException(
            status_code=403,
            detail="You can only edit a case you requested or are assigned to.",
        )
    values = data.model_dump(exclude_unset=True)
    previous_assignee = case.assigned_to_id

    if "assigned_to_id" in values and values["assigned_to_id"] != case.assigned_to_id:
        if not actor.can_treat and actor.user_id != case.requested_by_id:
            raise HTTPException(
                status_code=403, detail="Only a veterinarian can reassign this case."
            )
        resolve_company_user(db, values["assigned_to_id"], company_id=company_id)
    if values.get("care_type_id") and values["care_type_id"] != case.care_type_id:
        ct = _load_care_type(db, values["care_type_id"], company_id=company_id)
        if not ct.active:
            raise field_error("care_type_id", "This care type is no longer in use.")
        case.care_type = ct
    if "request_date" in values:
        if values["request_date"] is None:
            raise field_error("request_date", "Request date is required.")
        _check_request_date(db, values["request_date"], company_id=company_id)
    animals_change: str | None = None
    if "animal_ids" in values:
        animal_ids = values.pop("animal_ids")
        if animal_ids is None:
            raise field_error("animal_ids", "Pick at least one animal.")
        before = _animal_names(case)
        animals = resolve_animals(db, animal_ids, company_id=company_id)
        _set_animals(db, case, animals)
        after = _animal_names(case)
        if after != before:
            animals_change = f"Animals: {before} → {after}"
    if values.get("room_id"):
        from api.v1.facility.models import Room

        get_scoped(db, Room, values["room_id"], company_id=company_id, label="Room")
    if values.get("study_id"):
        from api.v1.study_radar.models import Study

        get_scoped(db, Study, values["study_id"], company_id=company_id, label="Study")
    if "description" in values:
        values["description"] = (values["description"] or "").strip()
        if not values["description"]:
            raise field_error("description", "Description is required.")
    if "title" in values:
        values["title"] = (values["title"] or "").strip() or None
    for key in ("progress_notes", "diagnosis"):
        if key in values:
            values[key] = (values[key] or "").strip() or None
    for key in ("care_type_id", "priority"):
        if key in values and values[key] is None:
            label = "Care type" if key == "care_type_id" else "Priority"
            raise field_error(key, f"{label} is required.")
    if "diagnosis" in values and not actor.can_treat:
        raise HTTPException(
            status_code=403, detail="Only a veterinarian can record a diagnosis."
        )

    for key, value in values.items():
        setattr(case, key, value)

    if {
        "request_date",
        "priority",
        "care_type_id",
        "expected_duration_hours",
    } & values.keys():
        case.due_at = compute_due_at(
            request_date=case.request_date,
            priority=case.priority,
            care_type=case.care_type,
            expected_duration_hours=case.expected_duration_hours,
            created_at=case.submitted_at or case.created_at,
        )
    assignee_changed = case.assigned_to_id != previous_assignee
    if (
        assignee_changed
        or "scheduled_at" in values
        or "expected_duration_hours" in values
    ):
        if case.assigned_to_id:
            _schedule_activity(db, case, actor_id=actor.user_id)
        else:
            _close_activity(db, case, actor_id=actor.user_id, done=False)
        _sync_calendar(db, case, actor_id=actor.user_id)
    safe_commit(db)
    db.refresh(case)
    if animals_change:
        # A relationship change isn't caught by field tracking; log it here.
        notify.post_note(
            db,
            res_model=RES_MODEL,
            res_id=case.id,
            company_id=company_id,
            actor_id=actor.user_id,
            body=animals_change,
        )
    if assignee_changed and case.assigned_to_id:
        notify_assigned(db, case, actor_id=actor.user_id)
    return case


def transition(
    db: Session, case_id: UUID, data: CaseTransition, *, company_id: UUID, actor: Actor
) -> VetCase:
    case = get_case(db, case_id, company_id=company_id, actor=actor)
    try:
        target = sm.validate_transition(
            data.action, case.state, _context(case, actor, data)
        )
    except DomainError as err:
        raise from_domain(err) from err
    # Cancelling and reopening a clinical record each need a stated reason,
    # kept on the case's timeline (CB-27/28). Checked after the actor/state
    # guards so "you may not" still wins over "say why".
    reason = (data.reason or "").strip()
    if data.action in (sm.CANCEL, sm.RESET) and not reason:
        raise field_error(
            "reason",
            "Say why the case is being cancelled."
            if data.action == sm.CANCEL
            else "Say why the case is being reopened.",
        )

    moment = now()
    stop_reason: str | None = None
    if data.action == sm.CANCEL:
        stop_reason = f"Case cancelled — {reason}"
    elif data.action == sm.COMPLETE:
        outcome = data.outcome or case.outcome
        if outcome in STOP_ON_OUTCOME:
            stop_reason = f"Case closed — {outcome.value}."
        elif data.stop_treatments:
            stop_reason = "Case completed."
    if data.action == sm.COMPLETE:
        if data.outcome is not None:
            case.outcome = data.outcome
        if data.completion_notes is not None:
            case.completion_notes = data.completion_notes.strip() or None
        if data.diagnosis is not None:
            case.diagnosis = data.diagnosis.strip() or None
        case.completed_at = moment
        case.completed_by_id = actor.user_id
        _close_activity(db, case, actor_id=actor.user_id, done=True)
    elif data.action == sm.SUBMIT:
        case.submitted_at = moment
    elif data.action == sm.START:
        case.started_at = moment
    elif data.action == sm.CANCEL:
        _close_activity(db, case, actor_id=actor.user_id, done=False)
    elif data.action == sm.RESET:
        case.completed_at = None
        case.completed_by_id = None
        case.submitted_at = None
        case.started_at = None
    case.state = target
    stopped = (
        _stop_active_treatments(db, case, reason=stop_reason, at=moment)
        if stop_reason
        else 0
    )
    _sync_calendar(db, case, actor_id=actor.user_id)
    safe_commit(db)
    db.refresh(case)
    if data.action in (sm.CANCEL, sm.RESET):
        notify.post_note(
            db,
            res_model=RES_MODEL,
            res_id=case.id,
            company_id=company_id,
            actor_id=actor.user_id,
            body=(
                "Cancelled. Reason: "
                if data.action == sm.CANCEL
                else "Reopened as draft. Reason: "
            )
            + reason,
        )
    if stopped:
        notify.post_note(
            db,
            res_model=RES_MODEL,
            res_id=case.id,
            company_id=company_id,
            actor_id=actor.user_id,
            body=f"{stopped} active treatment{'s' if stopped > 1 else ''} discontinued: {stop_reason}",
        )

    if data.action == sm.SUBMIT:
        if case.assigned_to_id:
            notify_assigned(db, case, actor_id=actor.user_id)
        else:
            notify_submitted_unassigned(db, case, actor_id=actor.user_id)
    elif data.action == sm.START:
        notify_requester(db, case, actor_id=actor.user_id, started=True)
    elif data.action == sm.COMPLETE:
        notify_requester(db, case, actor_id=actor.user_id, started=False)
    return case


#: Outcomes after which no treatment can continue — the animal is gone.
STOP_ON_OUTCOME = frozenset(
    {CaseOutcome.died, CaseOutcome.euthanized, CaseOutcome.transferred}
)


def _stop_active_treatments(
    db: Session, case: VetCase, *, reason: str, at: datetime
) -> int:
    """Discontinue the case's active plans and drop their future slots, so a
    closed case stops putting doses on the treatment board."""
    plans = (
        db.query(VetTreatmentPlan)
        .filter(
            VetTreatmentPlan.case_id == case.id,
            VetTreatmentPlan.status == PlanStatus.active,
        )
        .all()
    )
    for plan in plans:
        plan.status = PlanStatus.discontinued
        plan.discontinued_reason = reason
        plan.discontinued_at = at
        db.query(VetTreatmentDose).filter(
            VetTreatmentDose.plan_id == plan.id,
            VetTreatmentDose.status == DoseStatus.due,
            VetTreatmentDose.due_at > at,
        ).delete(synchronize_session=False)
    return len(plans)


def take(db: Session, case_id: UUID, *, company_id: UUID, actor: Actor) -> VetCase:
    """Assign to self and start, in one step."""
    if not actor.can_treat:
        raise HTTPException(
            status_code=403, detail="Only a veterinarian can take a case."
        )
    case = get_case(db, case_id, company_id=company_id, actor=actor)
    if case.state not in (CaseState.draft, CaseState.submitted):
        raise HTTPException(
            status_code=409, detail="Only a draft or submitted case can be taken."
        )
    if case.assigned_to_id != actor.user_id:
        case.assigned_to_id = actor.user_id
        _schedule_activity(db, case, actor_id=actor.user_id)
        notify.follow(
            db,
            res_model=RES_MODEL,
            res_id=case.id,
            company_id=company_id,
            user_ids=[actor.user_id],
        )
        safe_commit(db)
    return transition(
        db, case_id, CaseTransition(action=sm.START), company_id=company_id, actor=actor
    )


def bulk_assign(
    db: Session, ids: list[UUID], assignee_id: UUID, *, company_id: UUID, actor: Actor
) -> BulkResult:
    resolve_company_user(db, assignee_id, company_id=company_id)
    done: list[UUID] = []
    failed: list[BulkFailure] = []
    for case_id in ids:
        try:
            update_case(
                db,
                case_id,
                CaseUpdate(assigned_to_id=assignee_id),
                company_id=company_id,
                actor=actor,
            )
            done.append(case_id)
        except HTTPException as exc:
            db.rollback()
            failed.append(BulkFailure(id=case_id, reason=str(exc.detail)))
    return BulkResult(done_ids=done, failed=failed)


def delete_blocker(db: Session, case: VetCase) -> str | None:
    """Why this case can't be deleted, or None.

    Deleting is for a request filed by mistake. Once a case carries clinical
    record — a treatment (mirrored into the animal's colony record), a signed
    exam note, an endpoint score, a linked observation (case_id is SET NULL,
    so an unchecked delete would silently sever the triage report that opened
    it) — or has been completed, it stays; cancel it instead (CB-28, GLP: no
    silent loss of raw data)."""
    if case.state == CaseState.completed:
        return f"{case.number} is completed and part of the clinical record — it can't be deleted."
    plans = (
        db.query(func.count(VetTreatmentPlan.id))
        .filter(VetTreatmentPlan.case_id == case.id)
        .scalar()
    )
    signed = (
        db.query(func.count(VetExamNote.id))
        .filter(VetExamNote.case_id == case.id, VetExamNote.signed_at.isnot(None))
        .scalar()
    )
    scores = (
        db.query(func.count(VetEndpointScore.id))
        .filter(VetEndpointScore.case_id == case.id)
        .scalar()
    )
    observations = (
        db.query(func.count(VetObservation.id))
        .filter(VetObservation.case_id == case.id)
        .scalar()
    )
    parts = []
    if plans:
        parts.append(f"{plans} treatment plan{'s' if plans != 1 else ''}")
    if signed:
        parts.append(f"{signed} signed exam note{'s' if signed != 1 else ''}")
    if scores:
        parts.append(f"{scores} endpoint score{'s' if scores != 1 else ''}")
    if observations:
        parts.append(f"{observations} observation{'s' if observations != 1 else ''}")
    if parts:
        return (
            f"{case.number} has {', '.join(parts)} and can't be deleted. "
            "Cancel it instead to keep the record."
        )
    return None


def delete_case(db: Session, case_id: UUID, *, company_id: UUID, actor: Actor) -> None:
    case = get_case(db, case_id, company_id=company_id, actor=actor)
    blocker = delete_blocker(db, case)
    if blocker:
        raise HTTPException(status_code=409, detail=blocker)
    _close_activity(db, case, actor_id=actor.user_id, done=False)
    if case.calendar_event_id:
        from api.v1.calendar.models import CalendarEvent

        event = (
            db.query(CalendarEvent)
            .filter(CalendarEvent.id == case.calendar_event_id)
            .first()
        )
        if event is not None:
            event.is_cancelled = True
    db.delete(case)
    safe_commit(db)


def bulk_delete(
    db: Session, ids: list[UUID], *, company_id: UUID, actor: Actor
) -> BulkResult:
    done: list[UUID] = []
    failed: list[BulkFailure] = []
    for case_id in ids:
        try:
            delete_case(db, case_id, company_id=company_id, actor=actor)
            done.append(case_id)
        except HTTPException as exc:
            db.rollback()
            failed.append(BulkFailure(id=case_id, reason=str(exc.detail)))
    return BulkResult(done_ids=done, failed=failed)


# ── Dashboard ────────────────────────────────────────────────────────────


def dashboard(db: Session, *, company_id: UUID, actor: Actor) -> DashboardResponse:
    from .rounds import today_progress

    moment = now()
    start_of_day = datetime.combine(moment.date(), time.min, tzinfo=UTC)
    base = visible_query(db, company_id=company_id, actor=actor)
    open_q = base.filter(VetCase.state.in_(OPEN_CASE_STATES))

    # The addon's widgets. `my_tasks` and `urgent_tasks` there counted
    # `state != 'completed'`, so a cancelled task stayed on your plate forever.
    pending = open_q.count()
    completed_today = base.filter(
        VetCase.state == CaseState.completed, VetCase.completed_at >= start_of_day
    ).count()
    my_tasks = open_q.filter(VetCase.assigned_to_id == actor.user_id).count()
    urgent = open_q.filter(VetCase.priority == CasePriority.urgent).count()
    overdue = open_q.filter(VetCase.due_at.isnot(None), VetCase.due_at < moment).count()
    unassigned = open_q.filter(
        VetCase.assigned_to_id.is_(None), VetCase.state != CaseState.draft
    ).count()

    open_obs = (
        db.query(VetObservation.id)
        .filter(
            VetObservation.company_id == company_id,
            VetObservation.status == ObservationStatus.open,
        )
        .count()
    )
    doses_due_now = (
        db.query(VetTreatmentDose.id)
        .filter(
            VetTreatmentDose.company_id == company_id,
            VetTreatmentDose.status == DoseStatus.due,
            VetTreatmentDose.due_at <= moment + timedelta(hours=1),
            VetTreatmentDose.due_at >= start_of_day,
        )
        .count()
    )
    doses_missed = (
        db.query(VetTreatmentDose.id)
        .filter(
            VetTreatmentDose.company_id == company_id,
            VetTreatmentDose.status == DoseStatus.missed,
            VetTreatmentDose.due_at >= start_of_day,
        )
        .count()
    )

    latest = (
        db.query(
            VetEndpointScore.test_system_id,
            func.max(VetEndpointScore.scored_at).label("at"),
        )
        .filter(
            VetEndpointScore.company_id == company_id,
            VetEndpointScore.scored_at >= moment - timedelta(days=14),
        )
        .group_by(VetEndpointScore.test_system_id)
        .subquery()
    )
    watch = (
        db.query(VetEndpointScore.id)
        .join(
            latest,
            and_(
                latest.c.test_system_id == VetEndpointScore.test_system_id,
                latest.c.at == VetEndpointScore.scored_at,
            ),
        )
        .filter(VetEndpointScore.level != EndpointLevel.normal)
        .count()
    )

    my_queue = (
        open_q.filter(VetCase.assigned_to_id == actor.user_id)
        .order_by(_PRIORITY_RANK_EXPR.desc(), VetCase.due_at.asc().nulls_last())
        .limit(8)
        .all()
    )
    attention = (
        open_q.filter(
            or_(
                VetCase.priority == CasePriority.urgent,
                and_(VetCase.due_at.isnot(None), VetCase.due_at < moment),
            )
        )
        .order_by(_PRIORITY_RANK_EXPR.desc(), VetCase.due_at.asc().nulls_last())
        .limit(8)
        .all()
    )

    by_type_rows = (
        open_q.join(VetCareType, VetCareType.id == VetCase.care_type_id)
        .with_entities(VetCareType.code, VetCareType.name, func.count(VetCase.id))
        .group_by(VetCareType.code, VetCareType.name)
        .all()
    )
    by_care_type = sorted(
        (CountByKey(key=code, label=name, count=n) for code, name, n in by_type_rows),
        key=lambda r: -r.count,
    )

    # 14-day opened vs completed trend.
    since = moment.date() - timedelta(days=13)
    opened = dict(
        base.filter(VetCase.request_date >= since)
        .with_entities(VetCase.request_date, func.count(VetCase.id))
        .group_by(VetCase.request_date)
        .all()
    )
    closed_day = func.date(VetCase.completed_at)
    completed = dict(
        base.filter(VetCase.completed_at.isnot(None), closed_day >= since)
        .with_entities(closed_day, func.count(VetCase.id))
        .group_by(closed_day)
        .all()
    )
    trend = []
    for i in range(14):
        day = since + timedelta(days=i)
        trend.append(
            {
                "date": day.isoformat(),
                "opened": int(opened.get(day, 0)),
                "completed": int(completed.get(day, 0)),
            }
        )

    return DashboardResponse(
        pending_count=pending,
        completed_today=completed_today,
        my_tasks=my_tasks,
        urgent_tasks=urgent,
        overdue_tasks=overdue,
        unassigned_count=unassigned,
        open_observations=open_obs,
        doses_due_now=doses_due_now,
        doses_missed_today=doses_missed,
        endpoint_watch=watch,
        rounds=today_progress(db, company_id=company_id),
        my_queue=[list_item(c, moment) for c in my_queue],
        attention=[list_item(c, moment) for c in attention],
        by_care_type=by_care_type,
        trend=trend,
    )


# ── Sweeps ───────────────────────────────────────────────────────────────


def overdue_sweep(db: Session, *, company_id: UUID) -> int:
    """Once a day per overdue case, tell the assignee (or the triage pool if
    nobody has it). The addon's overdue flag only ever changed colour."""
    moment = now()
    rows = (
        db.query(VetCase)
        .filter(
            VetCase.company_id == company_id,
            VetCase.state.in_(OPEN_CASE_STATES),
            VetCase.state != CaseState.draft,
            VetCase.due_at.isnot(None),
            VetCase.due_at < moment,
        )
        .all()
    )
    sent = 0
    for case in rows:
        if not notify.claim(
            db,
            company_id=company_id,
            kind="case_overdue",
            res_id=case.id,
            key=moment.date().isoformat(),
            on=moment.date(),
        ):
            continue
        recipients = (
            [case.assigned_to_id]
            if case.assigned_to_id
            else _triage_recipients(db, company_id)
        )
        notify.post_note(
            db,
            res_model=RES_MODEL,
            res_id=case.id,
            company_id=company_id,
            actor_id=None,
            body=f"Overdue — was due {case.due_at:%d %b %Y %H:%M} UTC.",
            mention_ids=recipients,
        )
        notify.send_emails(
            db,
            company_id=company_id,
            user_ids=recipients,
            subject=f"Overdue veterinary case: {case.number}",
            build_html=lambda name, case=case: notify.render_email(
                heading=f"Overdue: {case.number}",
                greeting=name,
                intro=f"This case was due {case.due_at:%d %b %Y %H:%M} UTC and is still open.",
                rows=_email_rows(case),
                link=notify.case_url(case.id),
            ),
        )
        sent += 1
    safe_commit(db)
    return sent
