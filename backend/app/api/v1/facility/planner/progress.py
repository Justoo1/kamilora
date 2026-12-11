"""Study planner, phase 4: the technician side.

Ported from Alf Botchway's Study Scheduler (``v2/responses.py``, ``v2/rooms.py``,
``v2/watch.py``), without the room tablets (they confirmed a check-in with a
colleague's e-signature PIN, which could be guessed):

* the person on a planned task accepts it, or declines it saying why; the answer
  is their calendar attendee status, the reason is kept (``facility_task_responses``)
  and noted on the reservation. The planner never puts them back on that task;
* the work is marked Started, Done (which also completes the Facility task) or
  Couldn't do with a reason, by the person on it - or recorded for them by
  someone with Facility ``update``; every entry is kept (``facility_task_checkins``);
* a planned task not marked done or not done within a grace after its end is
  missed; the plan's progress lists missed, not-done and declined work, and
  someone who declined can be replaced from the people who could take the slot.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.validators import field_error

from ..models import FacilityReservation, FacilityTask
from .design import _note, _reservation, _user_name
from .models import FacilityTaskCheckin, FacilityTaskResponse

DECLINE_REASONS = {
    "leave": "On leave",
    "clash": "Clash with other work",
    "not_trained": "Not trained for this",
    "no_time": "Not enough time",
    "other": "Other",
}
ACTIONS = {"started": "Started", "done": "Done", "not_done": "Couldn't do"}
NOT_DONE_REASONS = {
    "animal": "Animal health / vet hold",
    "equipment": "Equipment or room problem",
    "time": "Not enough time",
    "instruction": "Study instruction changed",
    "other": "Other",
}
#: Minutes after a task's end before it counts as missed, by the planner's kind.
GRACE = {"dosing": 30, "necropsy": 60, "routine": 120}
GRACE_DEFAULT = 60
NOTE_MAX = 500
PROGRESS_NOTE_MAX = 1000
STATE_LABELS = {
    "planned": "Planned",
    "started": "Started",
    "done": "Done",
    "not_done": "Couldn't do",
    "missed": "Missed",
}


# ── Helpers ─────────────────────────────────────────────────────────────────


def _plan_task(db: Session, company_id: UUID, task_id: UUID) -> FacilityTask:
    task = (
        db.query(FacilityTask)
        .filter(FacilityTask.id == task_id, FacilityTask.company_id == company_id)
        .first()
    )
    if task is None or task.plan_key is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Not a planned study task."
        )
    return task


def task_for_event(db: Session, company_id: UUID, event_id: UUID) -> FacilityTask:
    task = (
        db.query(FacilityTask)
        .filter(
            FacilityTask.calendar_event_id == event_id,
            FacilityTask.company_id == company_id,
            FacilityTask.plan_key.isnot(None),
        )
        .first()
    )
    if task is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Not a planned study task."
        )
    return task


def _attendees(db: Session, task: FacilityTask) -> dict[UUID, Any]:
    from api.v1.calendar.models import CalendarAttendee

    if task.calendar_event_id is None:
        return {}
    return {
        a.user_id: a
        for a in db.query(CalendarAttendee).filter(
            CalendarAttendee.event_id == task.calendar_event_id,
            CalendarAttendee.is_organizer.is_(False),
        )
    }


def _status(a) -> str:
    return getattr(a.status, "value", a.status)


def _can_record_for_others(db: Session, user_id: UUID) -> bool:
    from ..dependencies import _holds_facility_permission

    return _holds_facility_permission(db, user_id, "update")


def _due_by(task: FacilityTask) -> datetime:
    return task.scheduled_end + timedelta(
        minutes=GRACE.get(task.plan_kind or "", GRACE_DEFAULT)
    )


def task_state(task: FacilityTask, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    if task.is_completed or task.progress == "done":
        return "done"
    if task.progress == "not_done":
        return "not_done"
    if now > _due_by(task):
        return "missed"
    if task.progress == "started":
        return "started"
    return "planned"


def _checkin_out(db: Session, c: FacilityTaskCheckin, names: dict) -> dict[str, Any]:
    for uid in (c.user_id, c.recorded_by_id):
        if uid not in names:
            names[uid] = _user_name(db, uid)
    return {
        "id": c.id,
        "action": c.action,
        "action_label": ACTIONS.get(c.action, c.action),
        "user_id": c.user_id,
        "name": names[c.user_id],
        "assigned": c.assigned,
        "reason": c.reason,
        "reason_label": NOT_DONE_REASONS.get(c.reason or "") if c.reason else None,
        "note": c.note,
        "recorded_by": names[c.recorded_by_id]
        if c.recorded_by_id != c.user_id
        else None,
        "at": c.created_at,
    }


# ── One task, as its people see it ──────────────────────────────────────────


def my_task(
    db: Session, *, company_id: UUID, user_id: UUID, task_id: UUID
) -> dict[str, Any]:
    """A planned task for the person looking at it (calendar pop-up, My Tasks):
    whether they are on it, their answer, what they can do, and its check-ins.
    Someone not on it sees the check-ins only with Facility ``read``."""
    from ..dependencies import _holds_facility_permission

    task = _plan_task(db, company_id, task_id)
    people = _attendees(db, task)
    mine = people.get(user_id)
    on_task = mine is not None and _status(mine) != "declined"
    records_for_others = _can_record_for_others(db, user_id)
    if (
        mine is None
        and not records_for_others
        and not _holds_facility_permission(db, user_id, "read")
    ):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Not a planned study task."
        )
    last_reason = (
        db.query(FacilityTaskResponse)
        .filter(
            FacilityTaskResponse.task_id == task.id,
            FacilityTaskResponse.user_id == user_id,
        )
        .order_by(FacilityTaskResponse.created_at.desc())
        .first()
    )
    names: dict = {}
    checkins = (
        db.query(FacilityTaskCheckin)
        .filter(FacilityTaskCheckin.task_id == task.id)
        .order_by(FacilityTaskCheckin.created_at)
        .all()
    )
    state = task_state(task)
    open_ = state in ("planned", "started", "missed")
    return {
        "task_id": task.id,
        "event_id": task.calendar_event_id,
        "reservation_id": task.reservation_id,
        "on_task": on_task,
        "my_status": _status(mine) if mine is not None else None,
        "my_reason": (
            {
                "reason": last_reason.reason,
                "label": DECLINE_REASONS.get(
                    last_reason.reason or "", last_reason.reason
                ),
                "note": last_reason.note,
            }
            if last_reason and last_reason.status == "declined"
            else None
        ),
        "can_respond": mine is not None and open_,
        "can_record": (on_task or records_for_others) and open_,
        "state": state,
        "state_label": STATE_LABELS[state],
        "progress_reason": task.progress_reason,
        "due_by": _due_by(task),
        "checkins": [_checkin_out(db, c, names) for c in checkins],
        "decline_reasons": [
            {"code": k, "label": v} for k, v in DECLINE_REASONS.items()
        ],
        "actions": [{"code": k, "label": v} for k, v in ACTIONS.items()],
        "not_done_reasons": [
            {"code": k, "label": v} for k, v in NOT_DONE_REASONS.items()
        ],
    }


def _reservation_of(db: Session, task: FacilityTask) -> FacilityReservation:
    return (
        db.query(FacilityReservation)
        .filter(FacilityReservation.id == task.reservation_id)
        .one()
    )


def _label(db: Session, task: FacilityTask) -> str:
    from api.v1.calendar.models import CalendarEvent

    ev = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.id == task.calendar_event_id)
        .first()
    )
    title = (ev.title if ev else "a study task").rsplit(" — ", 1)[0]
    return f"{title} on {task.scheduled_start:%Y-%m-%d %H:%M} UTC"


def respond(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    task_id: UUID,
    answer: str,
    reason: str | None,
    note: str | None,
) -> dict[str, Any]:
    """Accept, or decline saying why, a planned task the caller is on."""
    from api.v1.calendar.models import AttendeeStatus

    task = _plan_task(db, company_id, task_id)
    mine = _attendees(db, task).get(user_id)
    if mine is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="You aren't on this task."
        )
    if task_state(task) in ("done", "not_done"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This task is already recorded as done or not done.",
        )
    note = (note or "").strip() or None
    if note and len(note) > NOTE_MAX:
        raise field_error("note", f"Note must be {NOTE_MAX} characters or fewer.")
    was = _status(mine)
    reservation = _reservation_of(db, task)
    who = _user_name(db, user_id)
    if answer == "accepted":
        if was == "accepted":
            return my_task(db, company_id=company_id, user_id=user_id, task_id=task_id)
        mine.status = AttendeeStatus.accepted
        db.add(
            FacilityTaskResponse(
                company_id=company_id,
                task_id=task.id,
                user_id=user_id,
                status="accepted",
            )
        )
        _note(
            db, reservation, user_id, f"**Task accepted** by {who}: {_label(db, task)}."
        )
    elif answer == "declined":
        if reason not in DECLINE_REASONS:
            raise field_error("reason", "Choose why you can't do this task.")
        if reason == "other" and not note:
            raise field_error("note", "Say briefly why you can't do this task.")
        mine.status = AttendeeStatus.declined
        db.add(
            FacilityTaskResponse(
                company_id=company_id,
                task_id=task.id,
                user_id=user_id,
                status="declined",
                reason=reason,
                note=note,
            )
        )
        _note(
            db,
            reservation,
            user_id,
            f"**Task declined** by {who}: {_label(db, task)}. Reason: {DECLINE_REASONS[reason]}"
            + (f" ({note})" if note else "")
            + ". Find a replacement on the study plan's Progress tab.",
        )
    else:
        raise field_error("answer", "Answer accepted or declined.")
    safe_commit(db)
    return my_task(db, company_id=company_id, user_id=user_id, task_id=task_id)


def record(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    task_id: UUID,
    action: str,
    reason: str | None,
    note: str | None,
    person_id: UUID | None = None,
    room_screen: Any = None,
) -> dict[str, Any]:
    """Started, Done or Couldn't do, by the person on the task (no PIN: they are
    signed in as themselves) or recorded for ``person_id`` by someone with
    Facility ``update``. ``room_screen``: recorded on that room screen with the
    person's room PIN (room_screens.pin_check_in)."""
    task = _plan_task(db, company_id, task_id)
    if action not in ACTIONS:
        raise field_error("action", "Choose Started, Done or Couldn't do.")
    people = _attendees(db, task)
    person = person_id or user_id
    on_task = person in people and _status(people[person]) != "declined"
    if (person != user_id or not on_task) and not _can_record_for_others(db, user_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="Only the people on this task can record its progress.",
        )
    state = task_state(task)
    if state in ("done", "not_done"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This task is already recorded as done or not done.",
        )
    note = (note or "").strip() or None
    if note and len(note) > PROGRESS_NOTE_MAX:
        raise field_error(
            "note", f"Note must be {PROGRESS_NOTE_MAX} characters or fewer."
        )
    if action == "not_done":
        if reason not in NOT_DONE_REASONS:
            raise field_error("reason", "Choose why it couldn't be done.")
        if reason == "other" and not note:
            raise field_error("note", "Say briefly why it couldn't be done.")
    else:
        reason = None
    now = datetime.now(UTC)
    db.add(
        FacilityTaskCheckin(
            company_id=company_id,
            task_id=task.id,
            user_id=person,
            action=action,
            reason=reason,
            note=note,
            assigned=on_task,
            recorded_by_id=user_id,
            room_screen_id=room_screen.id if room_screen is not None else None,
        )
    )
    task.progress, task.progress_reason, task.progress_note = action, reason, note
    task.progress_at, task.progress_by_id = now, user_id
    if action == "done":
        task.is_completed, task.completed_at, task.completed_by_id = True, now, person
    safe_flush(db)
    who = _user_name(db, person)
    text_ = f"**{ACTIONS[action]}**: {_label(db, task)}, by {who}"
    if person != user_id:
        text_ += f" (recorded by {_user_name(db, user_id)})"
    if room_screen is not None:
        text_ += f", on room screen {room_screen.name} with their room PIN"
    if action == "not_done":
        text_ += f". Reason: {NOT_DONE_REASONS[reason]}" + (
            f" ({note})" if note else ""
        )
    if not on_task:
        text_ += f". {who} wasn't on this task"
    _note(db, _reservation_of(db, task), user_id, text_ + ".")
    safe_commit(db)
    return my_task(db, company_id=company_id, user_id=user_id, task_id=task_id)


# ── The plan's progress ─────────────────────────────────────────────────────


def plan_progress(
    db: Session, *, company_id: UUID, reservation_id: UUID
) -> dict[str, Any]:
    """Every planned task with its state and people, and what needs attention:
    missed, couldn't do, and slots whose person declined (to replace)."""
    from api.v1.calendar.models import CalendarAttendee, CalendarEvent

    reservation = _reservation(db, reservation_id, company_id)
    tasks = (
        db.query(FacilityTask)
        .filter(
            FacilityTask.reservation_id == reservation.id,
            FacilityTask.plan_key.isnot(None),
        )
        .order_by(FacilityTask.scheduled_start)
        .all()
    )
    events = (
        {
            e.id: e
            for e in db.query(CalendarEvent).filter(
                CalendarEvent.id.in_(
                    [t.calendar_event_id for t in tasks if t.calendar_event_id]
                )
            )
        }
        if tasks
        else {}
    )
    people: dict[UUID, list[Any]] = {}
    if events:
        for a in db.query(CalendarAttendee).filter(
            CalendarAttendee.event_id.in_(list(events)),
            CalendarAttendee.is_organizer.is_(False),
        ):
            people.setdefault(a.event_id, []).append(a)
    reasons: dict[tuple, FacilityTaskResponse] = {}
    if tasks:
        for r in (
            db.query(FacilityTaskResponse)
            .filter(FacilityTaskResponse.task_id.in_([t.id for t in tasks]))
            .order_by(FacilityTaskResponse.created_at)
        ):
            reasons[(r.task_id, r.user_id)] = r
    names: dict = {}

    def name(uid):
        if uid not in names:
            names[uid] = _user_name(db, uid)
        return names[uid]

    now = datetime.now(UTC)
    from .apply import latest_applied
    from .watch import staff_issues

    issues = staff_issues(
        db, reservation, latest_applied(db, reservation.id), tasks, people, now
    )
    rows = []
    counts = dict.fromkeys(STATE_LABELS, 0)
    counts["declined"] = 0
    counts["staff"] = sum(
        1 for v in issues.values() if any(i["severity"] == "problem" for i in v)
    )
    for t in tasks:
        st = task_state(t, now)
        counts[st] += 1
        ev = events.get(t.calendar_event_id)
        who = []
        for a in people.get(t.calendar_event_id, []):
            s = _status(a)
            r = reasons.get((t.id, a.user_id))
            if s == "declined" and st in ("planned", "started", "missed"):
                counts["declined"] += 1
            who.append(
                {
                    "user_id": a.user_id,
                    "name": name(a.user_id),
                    "status": s,
                    "reason": DECLINE_REASONS.get(r.reason or "", r.reason)
                    if r and s == "declined"
                    else None,
                    "note": r.note if r and s == "declined" else None,
                    "issues": issues.get((t.id, a.user_id), []),
                }
            )
        rows.append(
            {
                "task_id": t.id,
                "key": t.plan_key,
                "title": (ev.title if ev else "").rsplit(" — ", 1)[0],
                "start": t.scheduled_start,
                "end": t.scheduled_end,
                "kind": t.plan_kind,
                "state": st,
                "state_label": STATE_LABELS[st],
                "progress_reason": NOT_DONE_REASONS.get(t.progress_reason or "")
                if t.progress_reason
                else None,
                "progress_note": t.progress_note,
                "due_by": _due_by(t),
                "people": who,
            }
        )
    return {"tasks": rows, "counts": counts}


def replace(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    reservation_id: UUID,
    task_id: UUID,
    out_user_id: UUID,
    in_user_id: UUID,
) -> dict[str, Any]:
    """Put ``in_user_id`` on a task in place of ``out_user_id`` (who declined or
    can't do it): they are added to the calendar entry and the choice is kept,
    so applying the plan again keeps them. The person replaced stays on record."""
    from api.v1.calendar.models import AttendeeStatus, CalendarAttendee

    from .models import FacilityPlanPins
    from .staffing import clean_pins

    reservation = _reservation(db, reservation_id, company_id)
    from .design import _assert_plannable

    _assert_plannable(reservation)
    task = _plan_task(db, company_id, task_id)
    if task.reservation_id != reservation.id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Not a planned study task."
        )
    if task_state(task) in ("done", "not_done"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This task is already recorded as done or not done.",
        )
    people = _attendees(db, task)
    if out_user_id not in people:
        raise field_error("out_user_id", "That person isn't on this task.")
    if in_user_id in people and _status(people[in_user_id]) != "declined":
        raise field_error("in_user_id", "That person is already on this task.")
    if in_user_id in people:
        raise field_error("in_user_id", "That person declined this task.")
    from api.v1.users.models import User

    if (
        db.query(User.id)
        .filter(User.id == in_user_id, User.company_id == company_id)
        .first()
        is None
    ):
        raise field_error("in_user_id", "Choose a person from the list.")
    db.add(
        CalendarAttendee(
            company_id=company_id,
            event_id=task.calendar_event_id,
            user_id=in_user_id,
            status=AttendeeStatus.needs_action,
            is_organizer=False,
        )
    )
    if _status(people[out_user_id]) != "declined":
        db.delete(people[out_user_id])
    # Keep the choice: the slot the replaced person held now names the new one.
    from .apply import latest_applied

    latest = latest_applied(db, reservation.id)
    slots = dict((latest.staffing or {}).get("slots") or {}) if latest else {}
    slot = next(
        (
            k
            for k, v in slots.items()
            if k.startswith(f"{task.plan_key}|") and v == str(out_user_id)
        ),
        None,
    )
    if slot:
        row = (
            db.query(FacilityPlanPins)
            .filter(FacilityPlanPins.reservation_id == reservation.id)
            .first()
        )
        if row is None:
            row = FacilityPlanPins(
                company_id=company_id, reservation_id=reservation.id, pins={}
            )
            db.add(row)
        pins = clean_pins(row.pins)
        pins["staff"][slot] = str(in_user_id)
        row.pins = pins
        row.updated_by_id = user_id
    _note(
        db,
        reservation,
        user_id,
        f"**Replaced on a task**: {_user_name(db, out_user_id)} → {_user_name(db, in_user_id)}, {_label(db, task)}.",
    )
    safe_commit(db)
    return plan_progress(db, company_id=company_id, reservation_id=reservation.id)


def replacement_candidates(
    db: Session,
    *,
    company_id: UUID,
    reservation_id: UUID,
    task_id: UUID,
    role: str | None,
) -> list[dict[str, Any]]:
    """Who could take the task instead: the planner's candidate list for the
    task's first kind of work, worked out from the plan as applied."""
    from .apply import candidates, latest_applied

    reservation = _reservation(db, reservation_id, company_id)
    task = _plan_task(db, company_id, task_id)
    latest = latest_applied(db, reservation.id)
    if latest is None or task.reservation_id != reservation.id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="No plan has been applied to this reservation.",
        )
    settings = dict(latest.settings or {})
    body: dict[str, Any] = {
        "settings": {
            k: v for k, v in settings.items() if k not in ("waves", "waves_spread")
        },
        "event_key": task.plan_key,
        "role": role or _first_role(latest, task.plan_key),
    }
    if settings.get("waves"):
        body["waves"], body["waves_spread"] = (
            settings["waves"],
            settings.get("waves_spread"),
        )
    else:
        body["first_dose"] = latest.first_dose
    return candidates(
        db, company_id=company_id, reservation_id=reservation.id, body=body
    )


def _first_role(plan, event_key: str) -> str:
    for k in (plan.staffing or {}).get("slots") or {}:
        parts = k.split("|")
        if len(parts) == 3 and parts[0] == event_key:
            return parts[1]
    raise HTTPException(
        status.HTTP_409_CONFLICT,
        detail="This task has no staffed slot in the applied plan.",
    )
