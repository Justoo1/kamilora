"""Room screens (2026-12-02): a tablet in a room showing its planned tasks for
the day, where technicians record Started / Done / Couldn't do.

Built to avoid what made Alf Botchway's room tablets unsafe (a shared tablet
signed in as a Kamilora account, where people typed their e-signature PIN):

* The tablet has no Kamilora login. An administrator creates a screen for a room
  and gets a one-time code (10 characters, 15 minutes, used once); the tablet
  trades it for a device key. Only the key's SHA-256 is kept. The key can read
  that room's planned tasks for today and record check-ins, nothing else, and
  revoking the screen (or a new code) ends it.
* The usual way to record is the technician's own phone: the screen shows a QR
  code that opens the room's tasks in Kamilora, signed in as themselves. Nothing
  secret is typed on the shared screen.
* The fallback is a room PIN: 6 digits of the person's own, never their
  e-signature PIN, hashed like a password and good only here. Only the people
  planned on the task can be picked. Five wrong PINs in 15 minutes lock that
  person out of room screens for 15 minutes; ten on one screen lock the screen.
  Every attempt is kept, and a lock is noted on the reservation.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, time, timedelta
from typing import Any
from urllib.parse import quote
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.config import config
from core.db import safe_commit
from core.security import hash_password, verify_password
from core.validators import clean_text, company_zone, field_error

from ..models import FacilityTask, Room
from .design import _note, _user_name
from .models import FacilityRoomPin, FacilityRoomPinAttempt, FacilityRoomScreen

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 10
CODE_MINUTES = 15
PIN_LENGTH = 6
LOCK_MINUTES = 15
PERSON_MAX_WRONG = 5
SCREEN_MAX_WRONG = 10
NAME_MAX = 120
WEAK_PINS = {
    "123456", "654321", "123123", "112233", "121212", "101010", "123321",
    "696969", "159753", "147258", "258369", "246810", "135790", "000111",
}  # fmt: skip


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def _pretty(code: str) -> str:
    return f"{code[:5]}-{code[5:]}"


def _now() -> datetime:
    return datetime.now(UTC)


# ── Screens (administrators) ────────────────────────────────────────────────


def _status(s: FacilityRoomScreen, now: datetime) -> str:
    if s.revoked_at is not None:
        return "revoked"
    if s.token_hash:
        return "enrolled"
    if s.code_hash and s.code_expires_at and s.code_expires_at > now:
        return "waiting"
    return "code_expired"


def _screen_out(
    s: FacilityRoomScreen, rooms: dict[UUID, str], now: datetime
) -> dict[str, Any]:
    return {
        "id": s.id,
        "name": s.name,
        "room_id": s.room_id,
        "room_name": rooms.get(s.room_id, ""),
        "status": _status(s, now),
        "code_expires_at": s.code_expires_at,
        "enrolled_at": s.enrolled_at,
        "last_seen_at": s.last_seen_at,
        "revoked_at": s.revoked_at,
    }


def _rooms(db: Session, company_id: UUID) -> dict[UUID, str]:
    return dict(
        db.query(Room.id, Room.name).filter(Room.company_id == company_id).all()
    )


def list_screens(db: Session, company_id: UUID) -> list[dict[str, Any]]:
    rooms, now = _rooms(db, company_id), _now()
    rows = (
        db.query(FacilityRoomScreen)
        .filter(FacilityRoomScreen.company_id == company_id)
        .order_by(FacilityRoomScreen.created_at.desc())
        .all()
    )
    return [_screen_out(s, rooms, now) for s in rows]


def _screen(db: Session, company_id: UUID, screen_id: UUID) -> FacilityRoomScreen:
    s = (
        db.query(FacilityRoomScreen)
        .filter(
            FacilityRoomScreen.id == screen_id,
            FacilityRoomScreen.company_id == company_id,
        )
        .first()
    )
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Room screen not found")
    return s


def _issue_code(s: FacilityRoomScreen) -> str:
    code = _code()
    s.code_hash = _hash(code)
    s.code_expires_at = _now() + timedelta(minutes=CODE_MINUTES)
    # A new code ends any tablet enrolled before: it must enrol again.
    s.token_hash, s.enrolled_at = None, None
    return code


def create_screen(
    db: Session, company_id: UUID, user_id: UUID, *, room_id: UUID, name: str | None
) -> dict[str, Any]:
    room = (
        db.query(Room).filter(Room.id == room_id, Room.company_id == company_id).first()
    )
    if room is None or not room.is_active:
        raise field_error("room_id", "Choose an active room.")
    label = clean_text(name) or room.name
    if len(label) > NAME_MAX:
        raise field_error("name", f"Name must be {NAME_MAX} characters or fewer.")
    taken = (
        db.query(FacilityRoomScreen.id)
        .filter(
            FacilityRoomScreen.company_id == company_id,
            FacilityRoomScreen.revoked_at.is_(None),
            FacilityRoomScreen.name.ilike(label),
        )
        .first()
    )
    if taken is not None:
        raise field_error("name", f"A room screen named '{label}' already exists.")
    s = FacilityRoomScreen(
        company_id=company_id, room_id=room_id, name=label, created_by_id=user_id
    )
    code = _issue_code(s)
    db.add(s)
    safe_commit(db)
    return {
        "screen": _screen_out(s, _rooms(db, company_id), _now()),
        "code": _pretty(code),
    }


def new_code(db: Session, company_id: UUID, screen_id: UUID) -> dict[str, Any]:
    s = _screen(db, company_id, screen_id)
    if s.revoked_at is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="This room screen is revoked."
        )
    code = _issue_code(s)
    safe_commit(db)
    return {
        "screen": _screen_out(s, _rooms(db, company_id), _now()),
        "code": _pretty(code),
    }


def revoke_screens(db: Session, company_id: UUID, ids: list[UUID]) -> int:
    n = 0
    for sid in ids:
        s = _screen(db, company_id, sid)
        if s.revoked_at is None:
            s.revoked_at, s.token_hash, s.code_hash = _now(), None, None
            n += 1
    safe_commit(db)
    return n


# ── The tablet ──────────────────────────────────────────────────────────────


def enrol(db: Session, code: str) -> dict[str, Any]:
    """Trade a one-time code for the screen's device key (shown once)."""
    clean = "".join(c for c in (code or "").upper() if c.isalnum())
    s = (
        db.query(FacilityRoomScreen)
        .filter(
            FacilityRoomScreen.code_hash == _hash(clean),
            FacilityRoomScreen.revoked_at.is_(None),
        )
        .first()
        if len(clean) == CODE_LENGTH
        else None
    )
    if s is None or s.code_expires_at is None or s.code_expires_at <= _now():
        raise field_error(
            "code", "That code isn't valid or has expired. Ask for a new one."
        )
    token = secrets.token_urlsafe(32)
    s.token_hash, s.code_hash, s.code_expires_at = _hash(token), None, None
    s.enrolled_at = s.last_seen_at = _now()
    safe_commit(db)
    return {
        "token": token,
        "name": s.name,
        "room_name": _rooms(db, s.company_id).get(s.room_id, ""),
    }


def screen_for_token(db: Session, token: str | None) -> FacilityRoomScreen:
    s = (
        db.query(FacilityRoomScreen)
        .filter(
            FacilityRoomScreen.token_hash == _hash(token),
            FacilityRoomScreen.revoked_at.is_(None),
        )
        .first()
        if token
        else None
    )
    if s is None:
        # 403, not 401: a tablet has no session to renew.
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="This room screen isn't enrolled any more. Ask an administrator for a new code.",
        )
    now = _now()
    if s.last_seen_at is None or now - s.last_seen_at > timedelta(minutes=1):
        s.last_seen_at = now
        safe_commit(db)
    return s


def _today_tasks(db: Session, s: FacilityRoomScreen) -> list[FacilityTask]:
    tz = company_zone(db, s.company_id)
    today = _now().astimezone(tz).date()
    t0 = datetime.combine(today, time.min, tz).astimezone(UTC)
    t1 = t0 + timedelta(days=1)
    return (
        db.query(FacilityTask)
        .filter(
            FacilityTask.company_id == s.company_id,
            FacilityTask.room_id == s.room_id,
            FacilityTask.plan_key.isnot(None),
            FacilityTask.scheduled_start < t1,
            FacilityTask.scheduled_end > t0,
        )
        .order_by(FacilityTask.scheduled_start)
        .all()
    )


def phone_url(room_name: str) -> str:
    return (
        f"{config.FRONTEND_URL.rstrip('/')}/facility/my-tasks?room={quote(room_name)}"
    )


def agenda(db: Session, s: FacilityRoomScreen) -> dict[str, Any]:
    """The room's planned tasks today, with the people on each, and the QR code
    that opens them on a phone."""
    import segno

    from api.v1.calendar.models import CalendarEvent

    from .progress import (
        ACTIONS,
        NOT_DONE_REASONS,
        STATE_LABELS,
        _attendees,
        _status,
        task_state,
    )

    tz = company_zone(db, s.company_id)
    room_name = _rooms(db, s.company_id).get(s.room_id, "")
    tasks = _today_tasks(db, s)
    titles = (
        dict(
            db.query(CalendarEvent.id, CalendarEvent.title).filter(
                CalendarEvent.id.in_(
                    [t.calendar_event_id for t in tasks if t.calendar_event_id]
                )
            )
        )
        if tasks
        else {}
    )
    with_pin = {
        u
        for (u,) in db.query(FacilityRoomPin.user_id).filter(
            FacilityRoomPin.company_id == s.company_id
        )
    }
    rows = []
    for t in tasks:
        st = task_state(t)
        people = [
            {"user_id": u, "name": _user_name(db, u), "has_pin": u in with_pin}
            for u, a in _attendees(db, t).items()
            if _status(a) != "declined"
        ]
        rows.append(
            {
                "task_id": t.id,
                "title": (titles.get(t.calendar_event_id) or "").rsplit(" — ", 1)[0],
                "start": t.scheduled_start.astimezone(tz).strftime("%H:%M"),
                "end": t.scheduled_end.astimezone(tz).strftime("%H:%M"),
                "state": st,
                "state_label": STATE_LABELS[st],
                "open": st in ("planned", "started", "missed"),
                "people": sorted(people, key=lambda p: p["name"].lower()),
            }
        )
    url = phone_url(room_name)
    return {
        "screen": s.name,
        "room_name": room_name,
        "date": _now().astimezone(tz).date(),
        "tasks": rows,
        "phone_url": url,
        "actions": [{"code": k, "label": v} for k, v in ACTIONS.items()],
        "not_done_reasons": [
            {"code": k, "label": v} for k, v in NOT_DONE_REASONS.items()
        ],
        "qr_svg": segno.make(url, error="m").svg_inline(scale=5, dark="#111827"),
    }


def _wrong_since(
    db: Session, since: datetime, **by: Any
) -> list[FacilityRoomPinAttempt]:
    q = db.query(FacilityRoomPinAttempt).filter(
        FacilityRoomPinAttempt.ok.is_(False), FacilityRoomPinAttempt.created_at > since
    )
    for k, v in by.items():
        q = q.filter(getattr(FacilityRoomPinAttempt, k) == v)
    return q.order_by(FacilityRoomPinAttempt.created_at).all()


def pin_check_in(
    db: Session,
    s: FacilityRoomScreen,
    *,
    task_id: UUID,
    user_id: UUID,
    pin: str,
    action: str,
    reason: str | None,
    note: str | None,
) -> dict[str, Any]:
    from .progress import _attendees, _reservation_of, _status, record

    task = next((t for t in _today_tasks(db, s) if t.id == task_id), None)
    if task is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="That task isn't on this room's list today.",
        )
    people = _attendees(db, task)
    if user_id not in people or _status(people[user_id]) == "declined":
        raise field_error(
            "user_id", "Only the people planned on this task can record it here."
        )
    tz = company_zone(db, s.company_id)
    now = _now()
    since = now - timedelta(minutes=LOCK_MINUTES)
    wrong_screen = _wrong_since(db, since, room_screen_id=s.id)
    if len(wrong_screen) >= SCREEN_MAX_WRONG:
        until = wrong_screen[-SCREEN_MAX_WRONG].created_at + timedelta(
            minutes=LOCK_MINUTES
        )
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many wrong PINs on this screen. It takes PINs again at {until.astimezone(tz):%H:%M}; "
            "until then, record on your phone.",
        )
    name = _user_name(db, user_id)
    wrong_person = _wrong_since(db, since, user_id=user_id)
    if len(wrong_person) >= PERSON_MAX_WRONG:
        until = wrong_person[-PERSON_MAX_WRONG].created_at + timedelta(
            minutes=LOCK_MINUTES
        )
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many wrong PINs for {name}. Try again after {until.astimezone(tz):%H:%M}, "
            "or record it on your phone.",
        )
    row = db.query(FacilityRoomPin).filter(FacilityRoomPin.user_id == user_id).first()
    if row is None:
        raise field_error(
            "pin",
            f"{name} has no room PIN yet. Set one on My Tasks in {config.APP_NAME}, or scan the QR code with your phone.",
        )
    ok = (
        bool(pin)
        and len(pin) == PIN_LENGTH
        and pin.isdigit()
        and verify_password(pin, row.pin_hash)
    )
    db.add(
        FacilityRoomPinAttempt(
            company_id=s.company_id,
            user_id=user_id,
            room_screen_id=s.id,
            task_id=task.id,
            ok=ok,
        )
    )
    if not ok:
        left = PERSON_MAX_WRONG - len(wrong_person) - 1
        if left <= 0:
            _note(
                db,
                _reservation_of(db, task),
                None,
                f"**Room PIN locked**: {name}, after {PERSON_MAX_WRONG} wrong PINs on room screen {s.name}, "
                f"for {LOCK_MINUTES} minutes.",
            )
        safe_commit(db)
        raise field_error(
            "pin",
            "That PIN isn't right."
            + (
                f" {left} more tr{'y' if left == 1 else 'ies'} before a {LOCK_MINUTES}-minute lock."
                if left > 0
                else f" {name} is locked out of room screens for {LOCK_MINUTES} minutes."
            ),
        )
    db.flush()
    result = record(
        db,
        company_id=s.company_id,
        user_id=user_id,
        task_id=task.id,
        action=action,
        reason=reason,
        note=note,
        room_screen=s,
    )
    return {"recorded": result, "name": name}


# ── A person's room PIN ─────────────────────────────────────────────────────


def _weak(pin: str) -> bool:
    if len(set(pin)) == 1 or pin in WEAK_PINS:
        return True
    steps = {int(b) - int(a) for a, b in zip(pin, pin[1:], strict=False)}
    return steps in ({1}, {-1})


def room_pin_status(db: Session, user_id: UUID) -> dict[str, Any]:
    row = db.query(FacilityRoomPin).filter(FacilityRoomPin.user_id == user_id).first()
    return {"has_pin": row is not None, "set_at": row.updated_at if row else None}


def set_room_pin(
    db: Session, company_id: UUID, user_id: UUID, pin: str
) -> dict[str, Any]:
    from api.v1.users.models import User

    pin = (pin or "").strip()
    if len(pin) != PIN_LENGTH or not pin.isdigit():
        raise field_error("pin", f"Room PIN must be {PIN_LENGTH} digits.")
    if _weak(pin):
        raise field_error(
            "pin", "That PIN is too easy to guess. Avoid repeats and runs like 123456."
        )
    user = db.query(User).filter(User.id == user_id).first()
    if (
        user is not None
        and user.validation_pin
        and verify_password(pin, user.validation_pin)
    ):
        raise field_error("pin", "Use a PIN different from your e-signature PIN.")
    row = db.query(FacilityRoomPin).filter(FacilityRoomPin.user_id == user_id).first()
    if row is None:
        row = FacilityRoomPin(
            company_id=company_id, user_id=user_id, pin_hash=hash_password(pin)
        )
        db.add(row)
    else:
        row.pin_hash = hash_password(pin)
    safe_commit(db)
    return room_pin_status(db, user_id)


def remove_room_pin(db: Session, user_id: UUID) -> dict[str, Any]:
    db.query(FacilityRoomPin).filter(FacilityRoomPin.user_id == user_id).delete(
        synchronize_session=False
    )
    safe_commit(db)
    return room_pin_status(db, user_id)
