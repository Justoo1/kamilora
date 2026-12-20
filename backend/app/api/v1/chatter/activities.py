"""Scheduled activities: the next step on a record, for one person, by a day.

Odoo's ``mail.activity`` done the Kamilora way. An activity lives on any record
the chatter registry knows (``res_model``, ``res_id``), has a type (Call,
Email, Meeting, To-do…), a summary, a due day and an assignee. Its *state*
for the lists — ``overdue`` / ``today`` / ``planned`` — is read off the due
day when asked, so nothing has to roll over at midnight; ``done`` and
``cancelled`` are stored.

What leaves a trace on the record's thread, as Odoo's "Activities done"
messages did: scheduling (an internal note that mentions the assignee, so
the inbox tells them), marking done (with the feedback) and cancelling. The
reminder task (``tasks.py``) posts a system note for the assignee alone on
the due day and every third day after, so an overdue step is nagged about
without the thread filling up daily.

Who may do what follows the thread: whoever may read the record (the
host app's read verb, plus the model's own row visibility) may schedule,
reschedule, finish or cancel its activities — the controller's
``_authorize`` decides, as it does for messages.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.users.models import User
from core.db import safe_commit

from .models import (
    ActivityStatus,
    ChatterActivity,
    ChatterActivityType,
    Message,
    MessageType,
)
from .registry import ChatterModelMeta, get_chatter_meta
from .schemas import (
    ActivityCreate,
    ActivityDone,
    ActivityResponse,
    ActivityTypeResponse,
    ActivityUpdate,
    MessageCreate,
)
from .services import _author_mini, _fan_out, post_message, require_record

OPEN_STATES = ("overdue", "today", "planned")


# ── Reading ───────────────────────────────────────────────────────────────────


def activity_state(activity: ChatterActivity, today: date | None = None) -> str:
    if activity.status == ActivityStatus.done:
        return "done"
    if activity.status == ActivityStatus.cancelled:
        return "cancelled"
    today = today or date.today()
    if activity.due_on < today:
        return "overdue"
    if activity.due_on == today:
        return "today"
    return "planned"


def _type_response(t: ChatterActivityType) -> ActivityTypeResponse:
    return ActivityTypeResponse(
        id=t.id, name=t.name, icon=t.icon, sequence=t.sequence, is_active=t.is_active
    )


def _res_title(db: Session, meta: ChatterModelMeta | None, res_id: UUID) -> str | None:
    """The record's own title through the registry's ``title_field`` — the
    first thing this field has ever been read for."""
    if meta is None:
        return None
    record = db.query(meta.model).filter(meta.model.id == res_id).first()
    if record is None:
        return None
    value = getattr(record, meta.title_field, None)
    return str(value) if value is not None else None


def build_response(
    db: Session,
    activity: ChatterActivity,
    *,
    today: date | None = None,
    titles: dict[tuple[str, UUID], str | None] | None = None,
) -> ActivityResponse:
    key = (activity.res_model, activity.res_id)
    if titles is not None and key in titles:
        title = titles[key]
    else:
        title = _res_title(db, get_chatter_meta(activity.res_model), activity.res_id)
        if titles is not None:
            titles[key] = title
    return ActivityResponse(
        id=activity.id,
        res_model=activity.res_model,
        res_id=activity.res_id,
        res_title=title,
        activity_type=_type_response(activity.activity_type),
        summary=activity.summary,
        note=activity.note,
        due_on=activity.due_on,
        state=activity_state(activity, today),
        status=activity.status,
        assignee=_author_mini(activity.assignee),
        created_by=_author_mini(activity.created_by),
        done_at=activity.done_at,
        feedback=activity.feedback,
        created_at=activity.created_at,
    )


def list_activity_types(
    db: Session, company_id: UUID, *, include_inactive: bool = False
) -> list[ActivityTypeResponse]:
    q = db.query(ChatterActivityType).filter(
        ChatterActivityType.company_id == company_id
    )
    if not include_inactive:
        q = q.filter(ChatterActivityType.is_active.is_(True))
    return [
        _type_response(t)
        for t in q.order_by(
            ChatterActivityType.sequence, ChatterActivityType.name
        ).all()
    ]


def list_record_activities(
    db: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
    include_closed: bool = False,
) -> list[ActivityResponse]:
    """A record's activities: open ones first by due day, then the closed
    ones newest first when asked."""
    q = db.query(ChatterActivity).filter(
        ChatterActivity.company_id == company_id,
        ChatterActivity.res_model == res_model,
        ChatterActivity.res_id == res_id,
    )
    if not include_closed:
        q = q.filter(ChatterActivity.status == ActivityStatus.planned)
    rows = q.all()
    today = date.today()
    rows.sort(
        key=lambda a: (
            0 if a.status == ActivityStatus.planned else 1,
            a.due_on if a.status == ActivityStatus.planned else date.max,
            -(a.created_at.timestamp() if a.created_at else 0),
        )
    )
    titles: dict[tuple[str, UUID], str | None] = {}
    return [build_response(db, a, today=today, titles=titles) for a in rows]


def list_my_activities(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    states: list[str] | None = None,
    res_model: str | None = None,
) -> list[ActivityResponse]:
    """Everything assigned to one person, across records — the My Activities
    page. Open ones come first, overdue before today before planned, each
    by due day; done and cancelled only when asked for."""
    wanted = set(states) if states else set(OPEN_STATES)
    q = db.query(ChatterActivity).filter(
        ChatterActivity.company_id == company_id, ChatterActivity.assignee_id == user_id
    )
    if res_model:
        q = q.filter(ChatterActivity.res_model == res_model)
    stored: list[ActivityStatus] = []
    if wanted & set(OPEN_STATES):
        stored.append(ActivityStatus.planned)
    if "done" in wanted:
        stored.append(ActivityStatus.done)
    if "cancelled" in wanted:
        stored.append(ActivityStatus.cancelled)
    q = q.filter(ChatterActivity.status.in_(stored))
    today = date.today()
    rows = [a for a in q.all() if activity_state(a, today) in wanted]
    order = {"overdue": 0, "today": 1, "planned": 2, "done": 3, "cancelled": 4}
    rows.sort(key=lambda a: (order[activity_state(a, today)], a.due_on))
    titles: dict[tuple[str, UUID], str | None] = {}
    return [build_response(db, a, today=today, titles=titles) for a in rows]


# ── Writing ───────────────────────────────────────────────────────────────────


def get_activity_or_404(
    db: Session, activity_id: UUID, company_id: UUID
) -> ChatterActivity:
    activity = (
        db.query(ChatterActivity)
        .filter(
            ChatterActivity.id == activity_id, ChatterActivity.company_id == company_id
        )
        .first()
    )
    if activity is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "ChatterActivity not found")
    return activity


def _type_or_422(db: Session, company_id: UUID, type_id: UUID) -> ChatterActivityType:
    t = (
        db.query(ChatterActivityType)
        .filter(
            ChatterActivityType.company_id == company_id,
            ChatterActivityType.id == type_id,
        )
        .first()
    )
    if t is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "ChatterActivity type not found"
        )
    if not t.is_active:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"ChatterActivity type '{t.name}' has been retired — pick another.",
        )
    return t


def _assignee_or_422(db: Session, company_id: UUID, user_id: UUID) -> User:
    user = (
        db.query(User)
        .filter(
            User.company_id == company_id,
            User.id == user_id,
            User.portal_kind.is_(None),
            User.is_support.is_(False),
        )
        .first()
    )
    if user is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Assignee not found")
    return user


def _label(activity: ChatterActivity) -> str:
    name = activity.activity_type.name if activity.activity_type else "ChatterActivity"
    return f"{name} — {activity.summary}" if activity.summary else name


def _guard_open(activity: ChatterActivity, verb: str) -> None:
    if activity.status != ActivityStatus.planned:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"This activity is already {activity.status.value}; it cannot be {verb}.",
        )


def _note(
    db: Session,
    activity: ChatterActivity,
    actor_id: UUID | None,
    body: str,
    *,
    mention: UUID | None = None,
) -> None:
    """A trace on the record's thread, through the ordinary posting path so
    followers hear of it; ``mention`` adds the assignee to the recipients
    without making them a follower."""
    post_message(
        db,
        res_model=activity.res_model,
        res_id=activity.res_id,
        company_id=activity.company_id,
        author_id=actor_id,
        data=MessageCreate(
            body=body,
            is_internal=True,
            message_type=MessageType.note,
            mentioned_user_ids=[mention] if mention else [],
        ),
        auto_follow=False,
    )


def schedule_activity(
    db: Session,
    meta: ChatterModelMeta,
    *,
    res_id: UUID,
    company_id: UUID,
    actor_id: UUID | None,
    data: ActivityCreate,
) -> ActivityResponse:
    require_record(db, meta, res_id, company_id)
    activity_type = _type_or_422(db, company_id, data.activity_type_id)
    assignee_id = data.assignee_id or actor_id
    if assignee_id is not None:
        _assignee_or_422(db, company_id, assignee_id)
    activity = ChatterActivity(
        company_id=company_id,
        res_model=meta.res_model,
        res_id=res_id,
        activity_type_id=activity_type.id,
        summary=(data.summary or "").strip() or None,
        note=(data.note or "").strip() or None,
        due_on=data.due_on or date.today(),
        assignee_id=assignee_id,
        created_by_id=actor_id,
        status=ActivityStatus.planned,
    )
    db.add(activity)
    db.flush()
    db.refresh(activity)
    who = _author_mini(activity.assignee)
    who_text = (who.full_name or who.email) if who else "nobody"
    # Posting commits, so the activity goes in with its trace.
    _note(
        db,
        activity,
        actor_id,
        f"ChatterActivity scheduled for {who_text}: {_label(activity)}, due {activity.due_on:%b %d, %Y}.",
        mention=assignee_id if assignee_id != actor_id else None,
    )
    db.refresh(activity)
    return build_response(db, activity)


def update_activity(
    db: Session,
    activity: ChatterActivity,
    *,
    actor_id: UUID | None,
    data: ActivityUpdate,
) -> ActivityResponse:
    _guard_open(activity, "changed")
    fields = data.model_dump(exclude_unset=True)
    if "activity_type_id" in fields and fields["activity_type_id"] is not None:
        _type_or_422(db, activity.company_id, fields["activity_type_id"])
    if "assignee_id" in fields and fields["assignee_id"] is not None:
        _assignee_or_422(db, activity.company_id, fields["assignee_id"])
    new_assignee = fields.get("assignee_id", activity.assignee_id)
    reassigned = new_assignee != activity.assignee_id
    for key, value in fields.items():
        if key in ("summary", "note") and value is not None:
            value = value.strip() or None
        setattr(activity, key, value)
    if "due_on" in fields:
        activity.reminded_on = None  # a new day deserves a fresh reminder
    safe_commit(db)
    db.refresh(activity)
    if reassigned and new_assignee and new_assignee != actor_id:
        who = _author_mini(activity.assignee)
        _note(
            db,
            activity,
            actor_id,
            f"ChatterActivity reassigned to {who.full_name or who.email if who else 'nobody'}: "
            f"{_label(activity)}, due {activity.due_on:%b %d, %Y}.",
            mention=new_assignee,
        )
        db.refresh(activity)
    return build_response(db, activity)


def mark_done(
    db: Session,
    activity: ChatterActivity,
    *,
    actor_id: UUID | None,
    data: ActivityDone,
) -> ActivityResponse:
    _guard_open(activity, "marked done")
    activity.status = ActivityStatus.done
    activity.done_at = datetime.now(UTC)
    activity.done_by_id = actor_id
    activity.feedback = (data.feedback or "").strip() or None
    db.flush()
    body = f"{_label(activity)} — done."
    if activity.feedback:
        body += f"\n\n{activity.feedback}"
    _note(db, activity, actor_id, body)
    db.refresh(activity)
    return build_response(db, activity)


def cancel_activity(
    db: Session, activity: ChatterActivity, *, actor_id: UUID | None
) -> ActivityResponse:
    _guard_open(activity, "cancelled")
    activity.status = ActivityStatus.cancelled
    activity.cancelled_at = datetime.now(UTC)
    db.flush()
    _note(db, activity, actor_id, f"{_label(activity)} — cancelled.")
    db.refresh(activity)
    return build_response(db, activity)


# ── Reminders (``tasks.py`` calls this once an hour) ─────────────────────────

REMIND_AGAIN_AFTER_DAYS = 3


def send_due_reminders(db: Session, *, today: date | None = None) -> int:
    """Tell each assignee about an open activity that is due or overdue: a
    system note on the record, notified to the assignee alone, on the due
    day and then every third day while it stays open. ``reminded_on`` keeps
    it to one per day whatever the task's cadence."""
    today = today or date.today()
    due = (
        db.query(ChatterActivity)
        .filter(
            ChatterActivity.status == ActivityStatus.planned,
            ChatterActivity.assignee_id.isnot(None),
            ChatterActivity.due_on <= today,
        )
        .all()
    )
    sent = 0
    for activity in due:
        last = activity.reminded_on
        if last is not None and (today - last).days < REMIND_AGAIN_AFTER_DAYS:
            continue
        overdue_days = (today - activity.due_on).days
        when = (
            "today"
            if overdue_days == 0
            else f"{overdue_days} day{'s' if overdue_days != 1 else ''} overdue"
        )
        message = Message(
            company_id=activity.company_id,
            res_model=activity.res_model,
            res_id=activity.res_id,
            author_id=None,
            message_type=MessageType.note,
            body=f"Reminder — {_label(activity)} is due ({when}).",
            is_internal=True,
        )
        db.add(message)
        _fan_out(
            db,
            message,
            recipient_ids={activity.assignee_id},
            company_id=activity.company_id,
            exclude_user_id=None,
            author=None,
        )
        activity.reminded_on = today
        sent += 1
    db.commit()
    return sent
