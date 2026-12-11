"""The staff check of an applied plan (from Alf Botchway's ``watch.py``): each
person on an upcoming planned task, checked against today's data.

* problem: no longer an active employee the planner can use; no approved
  Hands-On Training for the kind of work any more; outside a consultant's
  agreed dates or days; on approved leave; booked elsewhere at the same time
  (their calendar, another study's task, a Facility child task).
* warning: leave asked for but not approved yet; not accepted yet and the task
  starts within 48 hours.

Declines are already shown by the progress view (with their reason), so they
are not repeated here. Read-only; the Replace action fixes a slot.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from core.validators import company_zone

from ..models import FacilityReservation, FacilityReservationLine, FacilityTask
from .config import planner_settings
from .people import terms_for
from .staffing import _local_parts, _species, load_people, load_roles

ACCEPT_WITHIN_H = 48
WHERE = {
    "calendar": "in their calendar",
    "facility": "a Facility task",
    "facility_work": "facility work",
}


def _fmt(d: date) -> str:
    return f"{d:%d %b %Y}"


def _design_species(db: Session, plan) -> str | None:
    from .models import FacilityDesignAnalysis

    a = (
        db.query(FacilityDesignAnalysis)
        .filter(FacilityDesignAnalysis.id == plan.analysis_id)
        .first()
    )
    sp = ((a.model if a else None) or {}).get("species") or {}
    return sp.get("label") or sp.get("name")


def staff_issues(
    db: Session,
    reservation: FacilityReservation,
    plan,
    tasks: list[FacilityTask],
    attendees: dict[UUID, list[Any]],
    now: datetime | None = None,
) -> dict[tuple[UUID, UUID], list[dict[str, str]]]:
    """{(task id, user id): [issue]} for upcoming, not finished planned tasks.
    ``attendees`` is each calendar event's attendee rows (organizer left out)."""
    now = now or datetime.now(UTC)
    upcoming = [
        t
        for t in tasks
        if t.calendar_event_id
        and t.scheduled_end
        and t.scheduled_end > now
        and t.progress not in ("done", "not_done")
        and not t.is_completed
    ]
    if plan is None or not upcoming:
        return {}
    cid = reservation.company_id
    tz = company_zone(db, cid)
    settings = planner_settings(db, cid)
    species_id, _ = _species(db, reservation, _design_species(db, plan))
    booked = (
        db.query(FacilityReservationLine.id)
        .filter(FacilityReservationLine.reservation_id == reservation.id)
        .first()
        is not None
    )
    roles, any_species = load_roles(db, cid, housing_booked=booked)
    starts = [t.scheduled_start.astimezone(tz).date() for t in upcoming]
    ends = [t.scheduled_end.astimezone(tz).date() for t in upcoming]
    people = {
        p.user_id: p
        for p in load_people(
            db,
            cid,
            species_id,
            roles,
            any_species,
            [t.calendar_event_id for t in tasks if t.calendar_event_id],
            min(starts),
            max(ends),
            tz,
            terms=terms_for(db, cid),
            train_counts=bool(settings.get("train_counts", True)),
        )
    }
    # Which kind of work each person does on each task, from the applied slots.
    work: dict[tuple[str, str], str] = {}
    for key, uid in ((plan.staffing or {}).get("slots") or {}).items():
        parts = key.split("|")
        if len(parts) == 3 and uid:
            work.setdefault((parts[0], str(uid)), parts[1])

    soon = now + timedelta(hours=ACCEPT_WITHIN_H)
    out: dict[tuple[UUID, UUID], list[dict[str, str]]] = {}
    for t in upcoming:
        parts = _local_parts(t.scheduled_start, t.scheduled_end, tz)
        for a in attendees.get(t.calendar_event_id, []):
            answer = getattr(a.status, "value", a.status)
            if answer == "declined":
                continue
            uid = str(a.user_id)
            found: list[dict[str, str]] = []

            def flag(severity: str, kind: str, message: str) -> None:
                found.append({"severity": severity, "kind": kind, "message": message})  # noqa: B023

            if answer == "needs_action" and t.scheduled_start <= soon:
                flag(
                    "warning",
                    "not_accepted",
                    f"Hasn't accepted yet and the task starts within {ACCEPT_WITHIN_H} hours.",
                )
            p = people.get(uid)
            if p is None:
                flag(
                    "problem",
                    "not_schedulable",
                    "No longer an active employee the planner can use.",
                )
                out[(t.id, a.user_id)] = found
                continue
            role = roles.get(work.get((t.plan_key or "", uid), ""))
            if role and role.skill_id and role.skill_id not in p.qualified_until:
                flag(
                    "problem",
                    "training",
                    p.not_qualified.get(role.skill_id)
                    or f"No longer trained for {role.label}.",
                )
            for d, s_min, e_min in parts:
                away = p.away(d)
                if away:
                    flag("problem", "availability", f"{away}.")
                    break
                leave = next(((x, y) for x, y in p.leave if x <= d <= y), None)
                if leave:
                    flag(
                        "problem",
                        "leave",
                        f"On approved leave {_fmt(leave[0])} to {_fmt(leave[1])}.",
                    )
                    break
                asked = p.leave_requested(d)
                if asked:
                    flag(
                        "warning",
                        "leave_requested",
                        f"Has asked for leave {_fmt(asked[0])} to {_fmt(asked[1])} (not approved yet).",
                    )
                clash = next(
                    (
                        b
                        for b in p.busy
                        if b.date == d and b.start < e_min and s_min < b.end
                    ),
                    None,
                )
                if clash:
                    flag(
                        "problem",
                        "double_booked",
                        f"Also booked {clash.start // 60:02d}:{clash.start % 60:02d}-"
                        f"{clash.end // 60:02d}:{clash.end % 60:02d}, "
                        f"{WHERE.get(clash.source, clash.source)}: {clash.what}.",
                    )
                    break
            if found:
                out[(t.id, a.user_id)] = found
    return out
