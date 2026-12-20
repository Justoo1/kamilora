"""Calls: who may call whom, who is on a call, and passing set-up messages between browsers.

Owner, 2026-12-02: one-to-one calls first, then groups of up to ten people with no server of our own
for the media. Every pair of people on a call has its own direct browser-to-browser connection
("mesh"); Kamilora only passes the short set-up messages. The person who joins connects to everyone
already on the call, so two people never try to start the same connection at once.

Events go to each person's live chat connection (``publish_to_user``):

- ``call_ring``      to someone rung: who is calling, who else is on it, whether it's a video call;
- ``call_answered``  to the person who answered: in which tab (their other tabs stop ringing);
- ``call_update``    to everyone on the call or rung: who is on it now (joined, ringing...);
- ``call_signal``    to one person (or, for "state", everyone on the call): a WebRTC offer, answer,
                     network candidate, or state (camera / screen / muted);
- ``call_ended``     to everyone still on it or rung: the call is over; and to someone who declined,
                     so their other tabs stop ringing.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from core.cache import get_online_user_ids, publish_to_user
from core.config import config
from core.search import ilike_any
from core.validators import field_error

from .models import VoiceCall, VoiceParticipant

logger = logging.getLogger(__name__)

LIVE = ("ringing", "answered")  # calls
ON = ("ringing", "joined")  # participants
MAX_PEOPLE = 10  # owner, 2026-12-02: "up to 10 people", no media server
#: Someone rung this long without answering has missed the call (browsers stop ringing at 45 s).
RING_SECONDS = 60
#: A call still in progress this long after it started was left open by crashed browsers.
STALE_CALL = timedelta(hours=8)
#: The tab holding a person's place on a call checks in every 10 s (``beat``); one silent this
#: long was closed or crashed, and the person is taken off the call.
BEAT_STALE = timedelta(seconds=45)
MAX_SIGNAL_BYTES = 20_000


def _now() -> datetime:
    return datetime.now(UTC)


def _publish(user_id, event: str, payload: dict[str, Any]) -> None:
    """Best effort, like every other realtime side effect in Kamilora."""
    from fastapi.encoders import jsonable_encoder

    try:
        # Plain JSON only (dates as text): the live connection's publisher can't send datetimes.
        publish_to_user(user_id, event, jsonable_encoder(payload))
    except Exception as exc:  # Redis down: the call can't ring, never an error page
        logger.warning("call event %s to %s failed: %s", event, user_id, exc)


def _people(db: Session, user_ids) -> dict[str, dict[str, Any]]:
    from api.v1.user_profiles.models import UserProfile
    from api.v1.users.models import User

    ids = list({str(u) for u in user_ids})
    out = {u: {"id": u, "name": "Unknown person", "picture": None} for u in ids}
    if not ids:
        return out
    for uid, email, full, pic in db.execute(
        select(User.id, User.email, UserProfile.full_name, UserProfile.picture)
        .outerjoin(UserProfile, UserProfile.user_id == User.id)
        .where(User.id.in_([UUID(i) for i in ids]))
    ).all():
        out[str(uid)] = {
            "id": str(uid),
            "name": (full or "").strip() or email or "Unknown person",
            "picture": pic,
        }
    return out


def _person(db: Session, user_id) -> dict[str, Any]:
    return _people(db, [user_id])[str(user_id)]


def _parts(db: Session, c: VoiceCall) -> list[VoiceParticipant]:
    return list(
        db.execute(
            select(VoiceParticipant)
            .where(VoiceParticipant.call_id == c.id)
            .order_by(VoiceParticipant.created_at)
        ).scalars()
    )


def call_out(
    db: Session, c: VoiceCall, parts: list[VoiceParticipant] | None = None
) -> dict[str, Any]:
    parts = parts if parts is not None else _parts(db, c)
    who = _people(db, [p.user_id for p in parts] + [c.caller_id])
    return {
        "id": str(c.id),
        "status": c.status,
        "caller": who[str(c.caller_id)],
        "participants": [{**who[str(p.user_id)], "status": p.status} for p in parts],
        "started_at": c.created_at,
        "answered_at": c.answered_at,
        "ended_at": c.ended_at,
    }


def _stale(p: VoiceParticipant, now: datetime) -> bool:
    """On the call, but the tab holding their place stopped checking in."""
    return (
        p.status == "joined" and p.seen_at is not None and p.seen_at < now - BEAT_STALE
    )


def _tidy(db: Session, company_id) -> None:
    """Close what was left behind: people rung too long (missed), people whose tab stopped checking
    in (closed or crashed), calls nobody is on any more, and calls in progress for hours."""
    now = _now()
    for c in (
        db.execute(
            select(VoiceCall).where(
                VoiceCall.company_id == company_id, VoiceCall.status.in_(LIVE)
            )
        )
        .scalars()
        .all()
    ):
        parts = _parts(db, c)
        for p in parts:
            if p.status == "ringing" and (p.rung_at or c.created_at) < now - timedelta(
                seconds=RING_SECONDS
            ):
                p.status = "missed"
        dropped = False
        for p in parts:
            if _stale(p, now):
                p.status, p.left_at, dropped = "left", p.seen_at, True
        if (
            c.status == "answered"
            and c.answered_at
            and c.answered_at < now - STALE_CALL
        ):
            _close(db, c, parts, "failed", None, notify=False)
        elif not _alive(parts):
            _close(
                db,
                c,
                parts,
                "missed" if c.status == "ringing" else "ended",
                None,
                notify=dropped,  # the others' browsers are still open: tell them
            )
        elif dropped:
            db.flush()
            _update(db, c, parts)
    db.flush()  # Kamilora's sessions don't autoflush: the busy checks below must see this


def _alive(parts: list[VoiceParticipant]) -> bool:
    """A call goes on while two people are on it, or one is on it and someone is still being rung."""
    joined = sum(1 for p in parts if p.status == "joined")
    ringing = sum(1 for p in parts if p.status == "ringing")
    return joined >= 2 or (joined == 1 and ringing >= 1)


def _close(
    db: Session,
    c: VoiceCall,
    parts: list[VoiceParticipant],
    final: str,
    by,
    notify: bool = True,
) -> None:
    """End the whole call and tell everyone still on it or being rung."""
    now = _now()
    tell = [p.user_id for p in parts if p.status in ON]
    for p in parts:
        if p.status == "ringing":
            p.status = (
                "cancelled" if final in ("cancelled", "ended", "failed") else "missed"
            )
        elif p.status == "joined":
            p.status, p.left_at = "left", now
    c.status, c.ended_at, c.ended_by_id = final, now, by
    if notify:
        db.flush()
        payload = {
            "call_id": str(c.id),
            "status": final,
            "call": call_out(db, c, parts),
        }
        for u in tell:
            _publish(u, "call_ended", payload)


def _update(db: Session, c: VoiceCall, parts: list[VoiceParticipant]) -> None:
    out = call_out(db, c, parts)
    for p in parts:
        if p.status in ON:
            _publish(p.user_id, "call_update", {"call_id": str(c.id), "call": out})


def _busy(db: Session, user_ids) -> set[str]:
    """People already on (or being rung for) a call that is still going. Someone whose tab stopped
    checking in is not busy (even before ``_tidy`` takes them off)."""
    ids = [UUID(str(u)) for u in user_ids]
    if not ids:
        return set()
    return {
        str(u)
        for u in db.execute(
            select(VoiceParticipant.user_id)
            .join(VoiceCall, VoiceCall.id == VoiceParticipant.call_id)
            .where(
                VoiceParticipant.user_id.in_(ids),
                VoiceParticipant.status.in_(ON),
                VoiceCall.status.in_(LIVE),
                or_(
                    VoiceParticipant.status == "ringing",
                    VoiceParticipant.seen_at.is_(None),
                    VoiceParticipant.seen_at >= _now() - BEAT_STALE,
                ),
            )
        ).scalars()
    }


def _call(
    db: Session, company_id, call_id, user_id
) -> tuple[VoiceCall, list[VoiceParticipant], VoiceParticipant]:
    """The call, its people, and ``user_id``'s place on it (anyone never on it: not found)."""
    c = (
        db.execute(
            select(VoiceCall).where(
                VoiceCall.id == call_id, VoiceCall.company_id == company_id
            )
        )
        .scalars()
        .first()
    )
    parts = _parts(db, c) if c is not None else []
    me = next((p for p in parts if str(p.user_id) == str(user_id)), None)
    if c is None or me is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Call not found"
        )
    return c, parts, me


def _check_callable(
    db: Session, company_id, user_id, ids: list[str]
) -> dict[str, dict[str, Any]]:
    """Refuse anyone who can't be rung now: not in the company, not online, or on another call."""
    from api.v1.users.models import User

    if str(user_id) in ids:
        raise field_error("callee_ids", "You can't call yourself.")
    found = {
        str(u.id): u
        for u in db.execute(
            select(User).where(
                User.id.in_([UUID(i) for i in ids]), User.company_id == company_id
            )
        ).scalars()
    }
    if any(i not in found or not found[i].active for i in ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Person not found"
        )
    who = _people(db, ids)
    online = {str(u) for u in get_online_user_ids(ids)}
    offline = [who[i]["name"] for i in ids if i not in online]
    if offline:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{', '.join(offline)} {'is' if len(offline) == 1 else 'are'} not online in {config.APP_NAME}, "
            "so the call can't ring.",
        )
    busy_ids = _busy(db, ids)
    busy = [who[i]["name"] for i in ids if i in busy_ids]
    if busy:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{', '.join(busy)} {'is' if len(busy) == 1 else 'are'} on another call.",
        )
    return who


def _ring(
    db: Session,
    c: VoiceCall,
    parts: list[VoiceParticipant],
    user_ids: list[str],
    by,
    video: bool,
) -> None:
    out = call_out(db, c, parts)
    for u in user_ids:
        _publish(
            u, "call_ring", {"call": out, "from": _person(db, by), "video": bool(video)}
        )


def start(
    db: Session,
    company_id,
    user_id,
    callee_ids: list[UUID],
    tab_id: str,
    video: bool = False,
) -> dict[str, Any]:
    ids = list(dict.fromkeys(str(i) for i in callee_ids))
    if not ids:
        raise field_error("callee_ids", "Choose who to call.")
    if len(ids) > MAX_PEOPLE - 1:
        raise field_error(
            "callee_ids",
            f"A call can have up to {MAX_PEOPLE} people (you and {MAX_PEOPLE - 1} others).",
        )
    _tidy(db, company_id)
    try:
        if _busy(db, [user_id]):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="You're already in a call."
            )
        _check_callable(db, company_id, user_id, ids)
    except HTTPException:
        db.commit()  # keep the tidying
        raise
    now = _now()
    c = VoiceCall(
        company_id=company_id,
        caller_id=user_id,
        callee_id=UUID(ids[0]),
        status="ringing",
    )
    db.add(c)
    db.flush()
    db.add(
        VoiceParticipant(
            company_id=company_id,
            call_id=c.id,
            user_id=user_id,
            status="joined",
            rung_at=now,
            joined_at=now,
            tab_id=tab_id,
            seen_at=now,
        )
    )
    for i in ids:
        db.add(
            VoiceParticipant(
                company_id=company_id,
                call_id=c.id,
                user_id=UUID(i),
                status="ringing",
                invited_by_id=user_id,
                rung_at=now,
            )
        )
    db.commit()
    db.refresh(c)
    parts = _parts(db, c)
    _ring(db, c, parts, ids, user_id, video)
    return {"call": call_out(db, c, parts), "tab_id": tab_id, "video": bool(video)}


def invite(
    db: Session, company_id, user_id, call_id, user_ids: list[UUID], video: bool = False
) -> dict[str, Any]:
    """Ring more people into a call you're on (up to ten people in all)."""
    c, parts, me = _call(db, company_id, call_id, user_id)
    if c.status not in LIVE or me.status != "joined":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="You're not on this call."
        )
    ids = [i for i in dict.fromkeys(str(u) for u in user_ids)]
    current = {str(p.user_id) for p in parts if p.status in ON}
    ids = [i for i in ids if i not in current]
    if not ids:
        raise field_error("user_ids", "They're already on the call.")
    if len(current) + len(ids) > MAX_PEOPLE:
        raise field_error("user_ids", f"A call can have up to {MAX_PEOPLE} people.")
    _tidy(db, company_id)
    try:
        _check_callable(db, company_id, user_id, ids)
    except HTTPException:
        db.commit()
        raise
    now = _now()
    by_user = {str(p.user_id): p for p in parts}
    for i in ids:
        p = by_user.get(i)
        if p is None:
            db.add(
                VoiceParticipant(
                    company_id=company_id,
                    call_id=c.id,
                    user_id=UUID(i),
                    status="ringing",
                    invited_by_id=user_id,
                    rung_at=now,
                )
            )
        else:  # rung again after declining, missing or leaving
            p.status, p.invited_by_id, p.rung_at, p.left_at = (
                "ringing",
                user_id,
                now,
                None,
            )
            p.tab_id = p.seen_at = None
    db.commit()
    parts = _parts(db, c)
    _ring(db, c, parts, ids, user_id, video)
    _update(db, c, parts)
    return {"call": call_out(db, c, parts)}


def answer(db: Session, company_id, user_id, call_id, tab_id: str) -> dict[str, Any]:
    """Join a call you're being rung for. Returns who is already on it: the joiner connects to each."""
    c, parts, me = _call(db, company_id, call_id, user_id)
    _tidy(db, company_id)
    if c.status not in LIVE or me.status != "ringing":
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The call isn't ringing for you any more.",
        )
    now = _now()
    me.status, me.joined_at, me.tab_id, me.seen_at = "joined", now, tab_id, now
    if c.status == "ringing":
        c.status, c.answered_at = "answered", now
    db.commit()
    parts = _parts(db, c)
    _publish(
        user_id, "call_answered", {"call_id": str(c.id), "tab_id": tab_id}
    )  # other tabs stop ringing
    _update(db, c, parts)
    peers = [
        str(p.user_id)
        for p in parts
        if p.status == "joined" and str(p.user_id) != str(user_id)
    ]
    return {"call": call_out(db, c, parts), "peers": peers}


def end(
    db: Session, company_id, user_id, call_id, reason: str, tab_id: str | None = None
) -> dict[str, Any]:
    """Leave a call, decline it, or (the caller, before anyone answers) stop it ringing.

    Once someone is on the call, only the tab holding their place can leave for them while it is
    still checking in: another tab that missed the "answered" event, or Kamilora opened on another
    computer, must not drop the call they are on elsewhere."""
    c, parts, me = _call(db, company_id, call_id, user_id)
    if c.status not in LIVE or me.status not in ON:
        return {"call": call_out(db, c, parts)}  # already over for this person
    now = _now()
    if (
        me.status == "joined"
        and tab_id
        and me.tab_id
        and tab_id != me.tab_id
        and not _stale(me, now)
    ):
        return {"call": call_out(db, c, parts), "elsewhere": True}
    nobody_else = not any(p.status == "joined" for p in parts if p is not me)
    if me.status == "ringing":
        me.status = "missed" if reason == "no_answer" else "declined"
    elif str(c.caller_id) == str(user_id) and c.status == "ringing" and nobody_else:
        _close(
            db, c, parts, "missed" if reason == "no_answer" else "cancelled", user_id
        )
        db.commit()
        return {"call": call_out(db, c, parts)}
    else:
        me.status, me.left_at = "left", now
    if _alive(parts):
        db.commit()
        _update(db, c, parts)
        if me.status in ("declined", "missed"):
            _publish(
                user_id, "call_ended", {"call_id": str(c.id), "status": me.status}
            )  # their other tabs
    else:
        if c.status == "answered":
            final = "failed" if reason == "failed" else "ended"
        else:  # nobody ever answered
            final = (
                "declined" if any(p.status == "declined" for p in parts) else "missed"
            )
        tell_me = me.status in ("declined", "missed")
        _close(db, c, parts, final, user_id)
        db.commit()
        if tell_me:
            _publish(user_id, "call_ended", {"call_id": str(c.id), "status": me.status})
    return {"call": call_out(db, c, parts)}


def beat(db: Session, company_id, user_id, call_id, tab_id: str) -> None:
    """The tab holding this person's place on the call checks in (every 10 s). A 409 tells it the
    call is over for this person (an event it may have missed)."""
    c, parts, me = _call(db, company_id, call_id, user_id)
    if (
        c.status not in LIVE
        or me.status != "joined"
        or (me.tab_id and me.tab_id != tab_id)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="You're not on this call."
        )
    me.seen_at = _now()
    db.commit()


def signal(
    db: Session,
    company_id,
    user_id,
    call_id,
    to: UUID | None,
    kind: str,
    data: dict[str, Any],
) -> None:
    """Pass a WebRTC offer, answer or network candidate to one person on the call, or this person's
    state (camera / screen / muted) to everyone on it."""
    c, parts, me = _call(db, company_id, call_id, user_id)
    if c.status not in LIVE or me.status != "joined":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="You're not on this call."
        )
    if len(json.dumps(data)) > MAX_SIGNAL_BYTES:
        raise field_error("data", "Too large.")
    payload = {"call_id": str(c.id), "from": str(user_id), "kind": kind, "data": data}
    joined = [
        p for p in parts if p.status == "joined" and str(p.user_id) != str(user_id)
    ]
    if to is None:
        if kind != "state":
            raise field_error("to", "Say who this is for.")
        for p in joined:
            _publish(p.user_id, "call_signal", payload)
        return
    target = next((p for p in joined if str(p.user_id) == str(to)), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That person isn't on the call.",
        )
    _publish(target.user_id, "call_signal", payload)


def people(
    db: Session,
    company_id,
    user_id,
    q: str | None = None,
    ids: list[UUID] | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """People of the company who could be called: online first, then by name; whether each is busy."""
    from api.v1.user_profiles.models import UserProfile
    from api.v1.users.models import User

    query = (
        select(User.id, User.email, UserProfile.full_name, UserProfile.picture)
        .outerjoin(UserProfile, UserProfile.user_id == User.id)
        .where(
            User.company_id == company_id,
            User.active.is_(True),
            User.id != user_id,
            User.portal_kind.is_(None),
            User.is_support.is_(False),
        )
    )
    if ids:
        query = query.where(User.id.in_(ids))
    match = ilike_any(q, UserProfile.full_name, User.email)
    if match is not None:
        query = query.where(match)
    rows = db.execute(query.limit(500)).all()
    all_ids = [str(r.id) for r in rows]
    online = {str(u) for u in get_online_user_ids(all_ids)} if all_ids else set()
    busy = _busy(db, all_ids)
    out = [
        {
            "id": str(r.id),
            "name": (r.full_name or "").strip() or r.email or "Unknown person",
            "picture": r.picture,
            "online": str(r.id) in online,
            "busy": str(r.id) in busy,
        }
        for r in rows
    ]
    out.sort(key=lambda x: (not x["online"], x["name"].lower()))
    return out[:limit]


def recent(db: Session, company_id, user_id, limit: int = 20) -> list[dict[str, Any]]:
    rows = db.execute(
        select(VoiceCall)
        .join(VoiceParticipant, VoiceParticipant.call_id == VoiceCall.id)
        .where(VoiceCall.company_id == company_id, VoiceParticipant.user_id == user_id)
        .order_by(VoiceCall.created_at.desc())
        .limit(limit)
    ).scalars()
    return [call_out(db, c) for c in rows]


def ice_servers(user_id) -> dict[str, Any]:
    """How browsers find a route to each other. Set by IT in the backend's environment:

    - ``VOICE_STUN_URLS``  comma-separated, e.g. ``stun:turn.example.com:3478``;
    - ``VOICE_TURN_URLS``  comma-separated, e.g. ``turn:turn.example.com:3478?transport=udp,turns:turn.example.com:5349``;
    - ``VOICE_TURN_SECRET`` the coturn ``static-auth-secret`` (``use-auth-secret`` mode);
    - ``VOICE_TURN_TTL``   seconds a relay password lasts (default 3600).

    Relay passwords are made per person and expire (coturn's REST scheme: user name
    ``<expiry>:<user id>``, password = base64 HMAC-SHA1 of the user name with the secret).
    With nothing set, browsers only connect directly (fine on one office network).
    """
    servers: list[dict[str, Any]] = []
    stun = [u.strip() for u in os.getenv("VOICE_STUN_URLS", "").split(",") if u.strip()]
    if stun:
        servers.append({"urls": stun})
    turn = [u.strip() for u in os.getenv("VOICE_TURN_URLS", "").split(",") if u.strip()]
    secret = os.getenv("VOICE_TURN_SECRET", "")
    if turn and secret:
        try:
            ttl = int(os.getenv("VOICE_TURN_TTL", "3600") or 3600)
        except ValueError:  # a typo in the environment must not stop calls
            ttl = 3600
        username = f"{int(time.time()) + ttl}:{user_id}"
        password = base64.b64encode(
            hmac.new(secret.encode(), username.encode(), hashlib.sha1).digest()
        ).decode()
        servers.append({"urls": turn, "username": username, "credential": password})
    return {"ice_servers": servers, "relay": bool(turn and secret)}
