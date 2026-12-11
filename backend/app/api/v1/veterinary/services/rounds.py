"""Daily health rounds.

Every configured room gets one round a day, with one check per animal housed
there (via `tms_locations.room_id`). A technician walks the room on a tablet:
"All normal" clears the room in one tap, an abnormal animal opens the
observation sheet inline, and the round closes itself when nothing is left
unchecked. A round still open two hours after its due time is marked missed
and the managers are told.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import (
    CheckStatus,
    RoundStatus,
    VetHealthRound,
    VetRoundCheck,
    VetRoundRoom,
)
from ..schemas import (
    NamedRef,
    ObservationCreate,
    RoundBulkNormal,
    RoundCheckRecord,
    RoundCheckResponse,
    RoundProgress,
    RoundResponse,
)
from . import notifications as notify
from .animals import animals_in_room, to_options
from .cases import Actor
from .common import (
    company_tz,
    get_scoped,
    ilike_any,
    invalid,
    local_today,
    named,
    now,
    user_ref,
)

MISSED_GRACE = timedelta(hours=2)


def _add_missing_checks(db: Session, rnd: VetHealthRound, *, company_id: UUID) -> int:
    present = {c.test_system_id for c in rnd.checks}
    added = 0
    for animal in animals_in_room(db, rnd.room_id, company_id=company_id):
        if animal.id in present:
            continue
        rnd.checks.append(
            VetRoundCheck(
                company_id=company_id,
                test_system_id=animal.id,
                location_id=animal.location_id,
                status=CheckStatus.pending,
            )
        )
        added += 1
    return added


def generate_for_day(db: Session, *, company_id: UUID, day: date | None = None) -> int:
    from .config import get_settings

    tz = company_tz(db, company_id)
    day = day or local_today(db, company_id)
    default_time = get_settings(db, company_id=company_id).round_due_time
    rooms = (
        db.query(VetRoundRoom)
        .filter(VetRoundRoom.company_id == company_id, VetRoundRoom.active.is_(True))
        .all()
    )
    created = 0
    for room in rooms:
        exists = (
            db.query(VetHealthRound.id)
            .filter(
                VetHealthRound.company_id == company_id,
                VetHealthRound.room_id == room.room_id,
                VetHealthRound.round_date == day,
            )
            .first()
        )
        if exists is not None:
            continue
        rnd = VetHealthRound(
            company_id=company_id,
            room_id=room.room_id,
            round_date=day,
            due_at=datetime.combine(day, room.due_time or default_time, tzinfo=tz),
            status=RoundStatus.open,
        )
        db.add(rnd)
        db.flush()
        _add_missing_checks(db, rnd, company_id=company_id)
        created += 1
    safe_commit(db)
    return created


def _counts(db: Session, round_ids: list[UUID]) -> dict[UUID, tuple[int, int, int]]:
    if not round_ids:
        return {}
    rows = (
        db.query(
            VetRoundCheck.round_id, VetRoundCheck.status, func.count(VetRoundCheck.id)
        )
        .filter(VetRoundCheck.round_id.in_(round_ids))
        .group_by(VetRoundCheck.round_id, VetRoundCheck.status)
        .all()
    )
    out: dict[UUID, list[int]] = {}
    for round_id, status, n in rows:
        total, checked, abnormal = out.setdefault(round_id, [0, 0, 0])
        total += n
        if status != CheckStatus.pending:
            checked += n
        if status == CheckStatus.abnormal:
            abnormal += n
        out[round_id] = [total, checked, abnormal]
    return {k: (v[0], v[1], v[2]) for k, v in out.items()}


def _round_response(
    rnd: VetHealthRound, counts, checks: list[RoundCheckResponse] | None = None
) -> RoundResponse:
    total, checked, abnormal = counts.get(rnd.id, (0, 0, 0))
    return RoundResponse(
        id=rnd.id,
        room=named(rnd.room) or NamedRef(id=rnd.room_id, name="—"),
        round_date=rnd.round_date,
        due_at=rnd.due_at,
        status=rnd.status,
        completed_by=user_ref(rnd.completed_by),
        completed_at=rnd.completed_at,
        total=total,
        checked=checked,
        abnormal=abnormal,
        checks=checks or [],
    )


def list_rounds(
    db: Session, *, company_id: UUID, day: date | None = None, q: str | None = None
) -> list[RoundResponse]:
    from api.v1.facility.models import Room

    day = day or local_today(db, company_id)
    if day == local_today(db, company_id):
        generate_for_day(db, company_id=company_id, day=day)
    query = db.query(VetHealthRound).filter(
        VetHealthRound.company_id == company_id, VetHealthRound.round_date == day
    )
    match = ilike_any(q, Room.name)
    if match is not None:
        query = query.join(Room, Room.id == VetHealthRound.room_id).filter(match)
    rows = query.all()
    counts = _counts(db, [r.id for r in rows])
    out = [_round_response(r, counts) for r in rows]
    return sorted(out, key=lambda r: r.room.name.lower())


def today_progress(db: Session, *, company_id: UUID) -> list[RoundProgress]:
    day = local_today(db, company_id)
    rows = (
        db.query(VetHealthRound)
        .filter(
            VetHealthRound.company_id == company_id, VetHealthRound.round_date == day
        )
        .all()
    )
    counts = _counts(db, [r.id for r in rows])
    out = []
    for r in rows:
        total, checked, abnormal = counts.get(r.id, (0, 0, 0))
        out.append(
            RoundProgress(
                round_id=r.id,
                room=named(r.room) or NamedRef(id=r.room_id, name="—"),
                status=r.status,
                total=total,
                checked=checked,
                abnormal=abnormal,
                due_at=r.due_at,
            )
        )
    return sorted(out, key=lambda r: r.room.name.lower())


def get_round(db: Session, round_id: UUID, *, company_id: UUID) -> RoundResponse:
    rnd = get_scoped(db, VetHealthRound, round_id, company_id=company_id, label="Round")
    if rnd.status == RoundStatus.open and _add_missing_checks(
        db, rnd, company_id=company_id
    ):
        # An animal moved into the room after the round was generated.
        safe_commit(db)
        db.refresh(rnd)
    checks = sorted(
        rnd.checks,
        key=lambda c: ((c.location.name if c.location else "~"), c.test_system.name),
    )
    options = {
        o.id: o
        for o in to_options(db, [c.test_system for c in checks], company_id=company_id)
    }
    check_rows = [
        RoundCheckResponse(
            id=c.id,
            animal=options[c.test_system_id],
            location=c.location.name if c.location else None,
            status=c.status,
            checked_by=user_ref(_user(db, c.checked_by_id)),
            checked_at=c.checked_at,
            note=c.note,
            observation_id=c.observation_id,
        )
        for c in checks
    ]
    return _round_response(rnd, _counts(db, [rnd.id]), check_rows)


def _user(db: Session, user_id: UUID | None):
    if user_id is None:
        return None
    from api.v1.users.models import User

    return db.query(User).filter(User.id == user_id).first()


def _close_if_done(db: Session, rnd: VetHealthRound, *, actor: Actor) -> None:
    pending = (
        db.query(VetRoundCheck.id)
        .filter(
            VetRoundCheck.round_id == rnd.id,
            VetRoundCheck.status == CheckStatus.pending,
        )
        .first()
    )
    if pending is None and rnd.status != RoundStatus.completed:
        rnd.status = RoundStatus.completed
        rnd.completed_by_id = actor.user_id
        rnd.completed_at = now()


def record_check(
    db: Session,
    check_id: UUID,
    data: RoundCheckRecord,
    *,
    company_id: UUID,
    actor: Actor,
) -> RoundResponse:
    from .welfare import create_observation

    check = get_scoped(
        db, VetRoundCheck, check_id, company_id=company_id, label="Round check"
    )
    rnd = check.round
    if rnd.status == RoundStatus.missed:
        raise HTTPException(
            status_code=409, detail="This round was missed and is closed."
        )
    if data.status == CheckStatus.pending:
        raise invalid("Pick normal, abnormal or not seen.")
    if data.status == CheckStatus.abnormal and check.observation_id is None:
        obs = create_observation(
            db,
            ObservationCreate(
                animal_ids=[check.test_system_id],
                location_id=check.location_id,
                room_id=rnd.room_id,
                sign_ids=data.sign_ids,
                severity=data.severity,
                notes=data.note,
            ),
            company_id=company_id,
            actor=actor,
        )
        check.observation_id = obs.id
    check.status = data.status
    check.note = (data.note or "").strip() or None
    check.checked_by_id = actor.user_id
    check.checked_at = now()
    _close_if_done(db, rnd, actor=actor)
    safe_commit(db)
    return get_round(db, rnd.id, company_id=company_id)


def bulk_normal(
    db: Session,
    round_id: UUID,
    data: RoundBulkNormal,
    *,
    company_id: UUID,
    actor: Actor,
) -> RoundResponse:
    rnd = get_scoped(db, VetHealthRound, round_id, company_id=company_id, label="Round")
    if rnd.status == RoundStatus.completed:
        raise HTTPException(status_code=409, detail="This round is already complete.")
    wanted = set(data.check_ids or [])
    moment = now()
    for check in rnd.checks:
        if check.status != CheckStatus.pending:
            continue
        if wanted and check.id not in wanted:
            continue
        check.status = CheckStatus.normal
        check.checked_by_id = actor.user_id
        check.checked_at = moment
    db.flush()
    _close_if_done(db, rnd, actor=actor)
    safe_commit(db)
    return get_round(db, rnd.id, company_id=company_id)


def missed_round_sweep(db: Session, *, company_id: UUID) -> int:
    from ..dependencies import users_with_permission

    cutoff = now() - MISSED_GRACE
    rows = (
        db.query(VetHealthRound)
        .filter(
            VetHealthRound.company_id == company_id,
            VetHealthRound.status == RoundStatus.open,
            VetHealthRound.due_at.isnot(None),
            VetHealthRound.due_at < cutoff,
        )
        .all()
    )
    if not rows:
        return 0
    recipients = list(
        dict.fromkeys(
            users_with_permission(db, company_id, "configure")
            + users_with_permission(db, company_id, "notify")
        )
    )
    counts = _counts(db, [r.id for r in rows])
    sent = 0
    for rnd in rows:
        rnd.status = RoundStatus.missed
        if not notify.claim(
            db,
            company_id=company_id,
            kind="round_missed",
            res_id=rnd.id,
            key=rnd.round_date.isoformat(),
            on=rnd.round_date,
        ):
            continue
        total, checked, _ = counts.get(rnd.id, (0, 0, 0))
        room = rnd.room.name if rnd.room else "a room"
        body = f"Health round for {room} on {rnd.round_date:%d %b} was not completed ({checked}/{total} checked)."
        notify.realtime(
            recipients,
            res_model="veterinary_round",
            res_id=rnd.id,
            title="Missed health round",
            body=body,
        )
        notify.send_emails(
            db,
            company_id=company_id,
            user_ids=recipients,
            subject=f"Missed health round: {room}",
            build_html=lambda name, body=body: notify.render_email(
                heading="Missed health round",
                greeting=name,
                intro=body,
            ),
        )
        sent += 1
    safe_commit(db)
    return sent
