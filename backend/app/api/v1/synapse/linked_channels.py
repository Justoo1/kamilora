"""Channels that belong to an ERP record — a study's team channel (ADR 0001 D11
and its 2026-11-06 amendment).

Opening a record's channel creates it on first use (private, named after the
record's number). Its "managed" members are the people the record names in its
team columns; they're added and removed by the sync, never by hand. People who
join or are added by hand are left alone. A GLP record's channel is put on
legal hold automatically; becoming non-GLP never releases a hold.

The sync runs from a SQLAlchemy session hook, so a personnel change made by
any code path (the study form, an import, the AI assistant) is followed
without the owning module calling Synapse. Columns are declared here as
strings — no import of the owning module — and a test checks they still exist.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from api.v1.chatter.registry import get_chatter_meta
from api.v1.users.models import User
from core.cache import publish_to_user
from core.db import safe_commit

from .models import Channel, ChannelHoldEvent, ChannelMember, ChannelType, HoldAction
from .record_links import ROUTES, can_read_record
from .schemas import ChannelDetail, LinkedRecordInfo

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LinkedChannelProvider:
    res_model: str
    label: str  # "Study" → channel "Study 2026-014"
    team_fields: tuple[str, ...]  # columns holding users.id of the team
    admin_fields: tuple[str, ...] = ()  # of those, who administers the channel
    glp_field: str | None = None  # truthy → the channel is held (D1)


PROVIDERS: dict[str, LinkedChannelProvider] = {
    "sr_study": LinkedChannelProvider(
        res_model="sr_study",
        label="Study",
        team_fields=("study_director_id", "study_coordinator_id", "lead_technician_id"),
        admin_fields=("study_director_id",),
        glp_field="is_glp",
    ),
}

_PENDING_KEY = "synapse_linked_channel_sync"


# ── Helpers ───────────────────────────────────────────────────────────────────


def _record(db: Session, res_model: str, res_id: UUID, company_id: UUID):
    meta = get_chatter_meta(res_model)
    if meta is None:
        return None, None
    record = db.get(meta.model, res_id)
    if record is None or getattr(record, "company_id", None) != company_id:
        return meta, None
    return meta, record


def _number(meta, record) -> str:
    value = getattr(record, meta.title_field, None)
    return str(value) if value else "(unnumbered)"


def channel_name(provider: LinkedChannelProvider, meta, record) -> str:
    return f"{provider.label} {_number(meta, record)}"[:255]


def linked_info(channel: Channel) -> LinkedRecordInfo | None:
    if not channel.linked_res_model or not channel.linked_res_id:
        return None
    provider = PROVIDERS.get(channel.linked_res_model)
    template = ROUTES.get(channel.linked_res_model)
    return LinkedRecordInfo(
        res_model=channel.linked_res_model,
        res_id=channel.linked_res_id,
        label=provider.label if provider else channel.linked_res_model,
        href=template.format(id=channel.linked_res_id) if template else None,
    )


def _team(db: Session, provider: LinkedChannelProvider, record, company_id: UUID):
    ids = {getattr(record, f, None) for f in provider.team_fields} - {None}
    admins = {getattr(record, f, None) for f in provider.admin_fields} - {None}
    if not ids:
        return set(), set()
    # Only active people in this company — a stale or foreign id grants nothing.
    live = {
        uid
        for (uid,) in db.query(User.id).filter(
            User.id.in_(ids), User.company_id == company_id, User.active.is_(True)
        )
    }
    return live, admins & live


def record_team_admins(db: Session, channel: Channel) -> set[UUID]:
    """The people a linked channel's record names as its admins (the Study
    Director). They keep the role while on the team — the sync restores it."""
    provider = PROVIDERS.get(channel.linked_res_model or "")
    if provider is None or channel.linked_res_id is None:
        return set()
    _meta, record = _record(
        db, provider.res_model, channel.linked_res_id, channel.company_id
    )
    if record is None:
        return set()
    return _team(db, provider, record, channel.company_id)[1]


# ── Sync ──────────────────────────────────────────────────────────────────────


def sync_linked_channel(
    db: Session, *, company_id: UUID, res_model: str, res_id: UUID
) -> tuple[set[UUID], set[UUID], UUID | None]:
    """Bring a record's channel in step with the record. Flushes in the
    caller's transaction; returns (added, removed, channel_id) so the caller
    can tell those people once it commits. No channel yet → nothing to do."""
    provider = PROVIDERS.get(res_model)
    if provider is None:
        return set(), set(), None
    channel = (
        db.query(Channel)
        .filter(
            Channel.company_id == company_id,
            Channel.linked_res_model == res_model,
            Channel.linked_res_id == res_id,
        )
        .first()
    )
    if channel is None:
        return set(), set(), None
    meta, record = _record(db, res_model, res_id, company_id)
    if record is None:
        return set(), set(), channel.id  # record gone: leave the chat as it was

    team, admins = _team(db, provider, record, company_id)
    members = {
        m.user_id: m
        for m in db.query(ChannelMember).filter(ChannelMember.channel_id == channel.id)
    }
    added: set[UUID] = set()
    removed: set[UUID] = set()
    for uid, m in members.items():
        if m.managed and uid not in team:
            db.delete(m)
            removed.add(uid)
        elif m.managed:
            m.is_admin = uid in admins or m.is_admin
    for uid in team - set(members):
        db.add(
            ChannelMember(
                company_id=company_id,
                channel_id=channel.id,
                user_id=uid,
                managed=True,
                is_admin=uid in admins,
            )
        )
        added.add(uid)

    name = channel_name(provider, meta, record)
    if channel.name != name:
        channel.name = name

    held = channel.legal_hold_at is not None
    if provider.glp_field and getattr(record, provider.glp_field, False) and not held:
        reason = f"GLP study {_number(meta, record)}"
        channel.legal_hold_at = datetime.now(UTC)
        channel.legal_hold_by = None  # placed by the system, not a person
        channel.legal_hold_reason = reason
        db.add(
            ChannelHoldEvent(
                company_id=company_id,
                channel_id=channel.id,
                action=HoldAction.placed,
                reason=reason,
                actor_id=None,
            )
        )
    db.flush()
    return added, removed, channel.id


def _announce(channel_id: UUID | None, added: set[UUID], removed: set[UUID]) -> None:
    if channel_id is None:
        return
    for uid in added:
        publish_to_user(
            uid, "channel_access", {"channel_id": str(channel_id), "member": True}
        )
    for uid in removed:
        publish_to_user(
            uid, "channel_access", {"channel_id": str(channel_id), "member": False}
        )


# ── Open (create on first use) ────────────────────────────────────────────────


def open_linked_channel(
    db: Session, *, company_id: UUID, user_id: UUID, res_model: str, res_id: UUID
) -> ChannelDetail:
    """The record's channel, created on first use. The caller must be able to
    read the record; opening it makes them a member if they weren't."""
    from .services import get_channel

    provider = PROVIDERS.get(res_model)
    if provider is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This record has no chat.")
    if not can_read_record(
        db, user_id=user_id, company_id=company_id, res_model=res_model, res_id=res_id
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Record not found")
    meta, record = _record(db, res_model, res_id, company_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Record not found")

    channel = (
        db.query(Channel)
        .filter(
            Channel.company_id == company_id,
            Channel.linked_res_model == res_model,
            Channel.linked_res_id == res_id,
        )
        .first()
    )
    if channel is None:
        channel = Channel(
            company_id=company_id,
            name=channel_name(provider, meta, record),
            channel_type=ChannelType.channel,
            is_private=True,
            description=f"Team chat for {provider.label.lower()} {_number(meta, record)}.",
            created_by=user_id,
            linked_res_model=res_model,
            linked_res_id=res_id,
        )
        db.add(channel)
        db.flush()
    added, removed, _ = sync_linked_channel(
        db, company_id=company_id, res_model=res_model, res_id=res_id
    )
    member = (
        db.query(ChannelMember)
        .filter(
            ChannelMember.channel_id == channel.id, ChannelMember.user_id == user_id
        )
        .first()
    )
    if member is None:
        db.add(
            ChannelMember(company_id=company_id, channel_id=channel.id, user_id=user_id)
        )
    channel_id = channel.id
    safe_commit(db)
    _announce(channel_id, added - {user_id}, removed)
    return get_channel(
        db, channel_id=channel_id, user_id=user_id, company_id=company_id
    )


# ── Follow changes made anywhere (session hooks) ──────────────────────────────


def _scan(session: Session) -> None:
    pending: set = session.info.setdefault(_PENDING_KEY, set())
    for obj in session.dirty:
        provider = PROVIDERS.get(getattr(type(obj), "__chatter_model__", None) or "")
        if provider is None:
            continue
        watched = provider.team_fields + (
            (provider.glp_field,) if provider.glp_field else ()
        )
        try:
            state = inspect(obj)
            if any(state.attrs[f].history.has_changes() for f in watched):
                pending.add((obj.company_id, provider.res_model, obj.id))
        except Exception:  # never break the caller's flush
            logger.warning("linked-channel change scan failed", exc_info=True)


@event.listens_for(Session, "before_flush")
def _linked_before_flush(session: Session, flush_context, instances) -> None:
    _scan(session)


@event.listens_for(Session, "before_commit")
def _linked_before_commit(session: Session) -> None:
    _scan(session)  # changes set but not yet flushed
    pending = session.info.pop(_PENDING_KEY, None)
    if not pending:
        return
    notices = []
    for company_id, res_model, res_id in pending:
        try:
            with session.begin_nested():
                notices.append(
                    sync_linked_channel(
                        session,
                        company_id=company_id,
                        res_model=res_model,
                        res_id=res_id,
                    )
                )
        except Exception:  # a chat sync must never fail the record's save
            logger.exception("linked-channel sync failed for %s %s", res_model, res_id)
    session.info.pop(_PENDING_KEY, None)  # the sync's own flushes found nothing new
    if any(added or removed for added, removed, _ in notices):

        def announce(_session) -> None:
            for added, removed, channel_id in notices:
                _announce(channel_id, added, removed)

        event.listen(session, "after_commit", announce, once=True)
