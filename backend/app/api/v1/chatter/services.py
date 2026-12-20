"""Business logic for Chatter — record threads, followers, notifications.

Access is enforced at the controller layer by inheriting the parent record's RBAC
(see ``registry``); these services assume the caller is already authorised for the
``res_model``. Every service is ``company_id``-scoped.

Two entry points create messages:

- :func:`post_message` — a user posting a comment/note. Commits, then fans out and
  publishes realtime notifications.
- :func:`record_field_tracking` — called by the flush listener (``tracking.py``) to
  log an automatic field change. Runs *inside* an in-progress flush, so it only adds
  ORM objects (the caller's commit persists them) and never commits itself.
"""

from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, joinedload

from api.v1.users.models import User
from core.cache import publish_to_user
from core.db import safe_commit

from .models import (
    Follower,
    Message,
    MessageNotification,
    MessageTrackingValue,
    MessageType,
)
from .registry import ChatterModelMeta, get_chatter_meta
from .schemas import (
    AuthorMini,
    FollowerResponse,
    MessageCreate,
    MessageResponse,
    TrackingValueResponse,
)
from .tracking import resolve_legacy_fk_values, value_labels

# ── Helpers ─────────────────────────────────────────────────────────────────


def resolve_meta(res_model: str) -> ChatterModelMeta:
    meta = get_chatter_meta(res_model)
    if meta is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Unknown chatter model '{res_model}'"
        )
    return meta


def require_record(db: Session, meta: ChatterModelMeta, res_id: UUID, company_id: UUID):
    record = (
        db.query(meta.model)
        .filter(meta.model.id == res_id, meta.model.company_id == company_id)
        .first()
    )
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{meta.label} not found")
    return record


def _author_mini(user: User | None) -> AuthorMini | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    return AuthorMini(
        id=user.id,
        full_name=(profile.full_name if profile else None) or user.email,
        email=user.email,
        picture=profile.picture if profile else None,
    )


def _users_map(db: Session, ids) -> dict[UUID, User]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    users = (
        db.query(User)
        .options(joinedload(User.profile))
        .filter(User.id.in_(wanted))
        .all()
    )
    return {u.id: u for u in users}


def _valid_company_user_ids(db: Session, ids, company_id: UUID) -> set[UUID]:
    wanted = {i for i in ids if i}
    if not wanted:
        return set()
    return {
        uid
        for (uid,) in db.query(User.id).filter(
            User.id.in_(wanted),
            User.company_id == company_id,
            User.portal_kind.is_(None),
            User.is_support.is_(False),
        )
    }


def _follower_user_ids(db: Session, res_model: str, res_id: UUID) -> list[UUID]:
    return [
        uid
        for (uid,) in db.query(Follower.user_id).filter(
            Follower.res_model == res_model, Follower.res_id == res_id
        )
    ]


def _message_response(
    message: Message,
    users: dict[UUID, User],
    fk_labels: dict[str, str] | None = None,
    thread_label: str | None = None,
) -> MessageResponse:
    labels = fk_labels or {}
    meta = get_chatter_meta(message.res_model)

    def shown(tv, value: str | None) -> str | None:
        if value is None:
            return None
        # An entry stored as a code (before labels were recorded) reads as
        # its label; the stored row itself is left exactly as written.
        codes = value_labels(meta.model, tv.field_name) if meta else None
        if codes and value in codes:
            return codes[value]
        return labels.get(value, value)

    return MessageResponse(
        id=message.id,
        res_model=message.res_model,
        res_id=message.res_id,
        thread_label=thread_label,
        author=_author_mini(users.get(message.author_id)),
        message_type=message.message_type,
        body=message.body,
        is_internal=message.is_internal,
        is_system=bool(message.is_system),
        via=message.via,
        tracking_values=[
            TrackingValueResponse(
                field_name=tv.field_name,
                field_label=tv.field_label,
                old_value=shown(tv, tv.old_value),
                new_value=shown(tv, tv.new_value),
                field_type=tv.field_type,
            )
            for tv in sorted(message.tracking_values, key=lambda t: t.field_name)
        ],
        created_at=message.created_at,
    )


def _preview(text: str | None, length: int = 140) -> str | None:
    text = (text or "").strip()
    if not text:
        return None
    return text if len(text) <= length else text[: length - 1] + "…"


def _ensure_follower(
    db: Session, res_model: str, res_id: UUID, user_id: UUID, company_id: UUID
) -> None:
    exists = (
        db.query(Follower.id)
        .filter(
            Follower.res_model == res_model,
            Follower.res_id == res_id,
            Follower.user_id == user_id,
        )
        .first()
    )
    if exists is None:
        db.add(
            Follower(
                res_model=res_model,
                res_id=res_id,
                user_id=user_id,
                company_id=company_id,
            )
        )


def _fan_out(
    db: Session,
    message: Message,
    *,
    recipient_ids,
    company_id: UUID,
    exclude_user_id: UUID | None,
    author: AuthorMini | None,
) -> None:
    """Create a notification row per recipient and publish a realtime event.

    Attaches notifications via the relationship so they share the message's flush
    (works whether we are committing now or mid-flush). Publishing is best-effort.
    """
    targets = {uid for uid in recipient_ids if uid and uid != exclude_user_id}
    if not targets:
        return
    payload = {
        "res_model": message.res_model,
        "res_id": str(message.res_id),
        "message_type": message.message_type.value,
        "preview": _preview(message.body),
        "author": author.model_dump(mode="json") if author else None,
    }
    for uid in targets:
        message.notifications.append(
            MessageNotification(user_id=uid, company_id=company_id)
        )
        publish_to_user(uid, "notification", payload)


# ── Messages ──────────────────────────────────────────────────────────────────


def post_message(
    db: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
    author_id: UUID | None,
    data: MessageCreate,
    auto_follow: bool = True,
    notify_followers: bool = True,
    is_system: bool = False,
) -> MessageResponse:
    """Post a message and notify its audience: every follower plus anyone
    @mentioned, or, with ``notify_followers=False``, the @mentioned only.

    The composer passes ``notify_followers=False`` for a Log note (Odoo's
    "Log note" vs "Send message"); system posts keep the default.
    ``is_system`` marks a module's own audit entry, which nobody may delete
    (CB-26); the composer never sets it.
    """
    meta = resolve_meta(res_model)
    require_record(db, meta, res_id, company_id)
    if data.message_type == MessageType.tracking:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Tracking messages are system-generated and cannot be posted",
        )

    message = Message(
        res_model=res_model,
        res_id=res_id,
        author_id=author_id,
        message_type=data.message_type,
        body=data.body,
        is_internal=data.is_internal,
        is_system=is_system,
        company_id=company_id,
    )
    db.add(message)

    # Posting a comment subscribes the author to the record (Odoo's
    # message_post behaviour). Two exceptions skip the auto-follow:
    #   * system-authored posts (author_id=None — cron/automation) have no
    #     user to subscribe (Follower.user_id is NOT NULL);
    #   * auto_follow=False — workflow event pings (Odoo's message_notify
    #     semantics): the author is shown but acting on a record must not
    #     subscribe them to its thread, or they leak into every future
    #     follower fan-out on it (e.g. mandatory-reading notices).
    if author_id is not None and auto_follow:
        _ensure_follower(db, res_model, res_id, author_id, company_id)

    recipients = (
        set(_follower_user_ids(db, res_model, res_id)) if notify_followers else set()
    )
    recipients.update(_valid_company_user_ids(db, data.mentioned_user_ids, company_id))
    author = _author_mini(_users_map(db, [author_id]).get(author_id))
    _fan_out(
        db,
        message,
        recipient_ids=recipients,
        company_id=company_id,
        exclude_user_id=author_id,
        author=author,
    )

    safe_commit(db)
    db.refresh(message)
    return _message_response(message, _users_map(db, [message.author_id]))


def list_thread(
    db: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
    include_internal: bool = True,
    limit: int = 50,
    before: datetime | None = None,
) -> list[MessageResponse]:
    meta = resolve_meta(res_model)
    require_record(db, meta, res_id, company_id)
    related = _related_threads(db, meta, res_id)
    q = (
        db.query(Message)
        .options(joinedload(Message.tracking_values))
        .filter(_thread_filter(res_model, res_id, related))
        .filter(Message.company_id == company_id)
    )
    if not include_internal:
        q = q.filter(Message.is_internal.is_(False))
    if before is not None:
        q = q.filter(Message.created_at < before)
    messages = q.order_by(Message.created_at.desc()).limit(limit).all()
    messages.reverse()  # chronological (oldest first)
    umap = _users_map(db, [m.author_id for m in messages])
    # Stored FK ids name rows of the model whose field they are, so each
    # thread's tracking values resolve against its own model.
    fk_labels: dict[str, str] = {}
    for model_key in {m.res_model for m in messages}:
        fk_labels.update(
            resolve_legacy_fk_values(
                db,
                resolve_meta(model_key).model,
                [
                    tv
                    for m in messages
                    if m.res_model == model_key
                    for tv in m.tracking_values
                ],
            )
        )
    return [
        _message_response(m, umap, fk_labels, related.get((m.res_model, m.res_id)))
        for m in messages
    ]


def _related_threads(
    db: Session, meta: ChatterModelMeta, res_id: UUID
) -> dict[tuple[str, UUID], str]:
    """The other threads that belong in this record's history, with labels."""
    if meta.related_threads is None:
        return {}
    return dict(meta.related_threads(db, res_id))


def _thread_filter(res_model: str, res_id: UUID, related: dict[tuple[str, UUID], str]):
    """Messages on this thread, plus on each related one."""
    own = and_(Message.res_model == res_model, Message.res_id == res_id)
    if not related:
        return own
    by_model: dict[str, list[UUID]] = {}
    for model_key, rid in related:
        by_model.setdefault(model_key, []).append(rid)
    return or_(
        own,
        *(
            and_(Message.res_model == model_key, Message.res_id.in_(ids))
            for model_key, ids in by_model.items()
        ),
    )


def count_thread(
    db: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
) -> int:
    """The thread's length. The page shows the latest few and pages back on
    demand, so this is what tells it (and the reader) how much there is."""
    meta = resolve_meta(res_model)
    require_record(db, meta, res_id, company_id)
    related = _related_threads(db, meta, res_id)
    return (
        db.query(Message)
        .filter(_thread_filter(res_model, res_id, related))
        .filter(Message.company_id == company_id)
        .count()
    )


def delete_message(
    db: Session, *, message_id: UUID, company_id: UUID, user_id: UUID, is_admin: bool
) -> None:
    message = (
        db.query(Message)
        .filter(Message.id == message_id, Message.company_id == company_id)
        .first()
    )
    if message is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found")
    if message.message_type == MessageType.tracking:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Tracking messages cannot be deleted",
        )
    if message.is_system:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Audit trail entries recorded by the system cannot be deleted",
        )
    if not is_admin and message.author_id != user_id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only the author or an admin can delete this message",
        )
    db.delete(message)
    safe_commit(db)


# ── Followers ──────────────────────────────────────────────────────────────────


def list_followers(
    db: Session, *, res_model: str, res_id: UUID, company_id: UUID
) -> list[FollowerResponse]:
    meta = resolve_meta(res_model)
    require_record(db, meta, res_id, company_id)
    followers = (
        db.query(Follower)
        .filter(Follower.res_model == res_model, Follower.res_id == res_id)
        .all()
    )
    umap = _users_map(db, [f.user_id for f in followers])
    result = []
    for f in followers:
        mini = _author_mini(umap.get(f.user_id))
        result.append(
            FollowerResponse(
                user_id=f.user_id,
                full_name=mini.full_name if mini else None,
                email=mini.email if mini else None,
                picture=mini.picture if mini else None,
            )
        )
    return result


def add_follower(
    db: Session, *, res_model: str, res_id: UUID, company_id: UUID, user_id: UUID
) -> list[FollowerResponse]:
    meta = resolve_meta(res_model)
    require_record(db, meta, res_id, company_id)
    if not _valid_company_user_ids(db, [user_id], company_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    _ensure_follower(db, res_model, res_id, user_id, company_id)
    safe_commit(db)
    return list_followers(db, res_model=res_model, res_id=res_id, company_id=company_id)


def remove_follower(
    db: Session, *, res_model: str, res_id: UUID, company_id: UUID, user_id: UUID
) -> None:
    follower = (
        db.query(Follower)
        .filter(
            Follower.res_model == res_model,
            Follower.res_id == res_id,
            Follower.user_id == user_id,
        )
        .first()
    )
    if follower is not None:
        db.delete(follower)
        safe_commit(db)


# ── Automatic field tracking (called from tracking.py during flush) ─────────────


def record_field_tracking(
    session: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
    changes: list[dict],
    actor_id: UUID | None,
) -> Message:
    """Create the ``tracking`` message + value rows for a set of field changes.

    Runs inside the flush triggered by the user's update — must NOT commit. The
    new objects are persisted by the same transaction's commit. ``author_id`` is the
    acting user from the request context (``None`` → system-authored).
    """
    message = Message(
        res_model=res_model,
        res_id=res_id,
        author_id=actor_id,
        message_type=MessageType.tracking,
        body=None,
        is_internal=True,
        company_id=company_id,
    )
    for change in changes:
        message.tracking_values.append(
            MessageTrackingValue(
                field_name=change["field_name"],
                field_label=change["field_label"],
                old_value=change["old_value"],
                new_value=change["new_value"],
                field_type=change.get("field_type"),
                company_id=company_id,
            )
        )
    session.add(message)

    recipients = set(_follower_user_ids(session, res_model, res_id))
    author = (
        _author_mini(_users_map(session, [actor_id]).get(actor_id))
        if actor_id
        else None
    )
    _fan_out(
        session,
        message,
        recipient_ids=recipients,
        company_id=company_id,
        exclude_user_id=actor_id,
        author=author,
    )
    return message
