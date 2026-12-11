"""Channel legal hold (ADR 0001 D1/D14).

A held channel is exempt from the company's auto-delete retention sweep and
can't be deleted, so a conversation that matters to a study or an inspection is
kept while the retention period still applies to everything else. Placing and
releasing both need a reason and are logged in ``ChannelHoldEvent``.
"""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit

from .models import Channel, ChannelHoldEvent, HoldAction
from .schemas import HeldChannelItem, HoldEventItem, LegalHoldInfo


def hold_info(channel: Channel, users: dict) -> LegalHoldInfo | None:
    from .services import _user_mini

    if channel.legal_hold_at is None:
        return None
    return LegalHoldInfo(
        placed_at=channel.legal_hold_at,
        placed_by=_user_mini(users.get(channel.legal_hold_by)),
        reason=channel.legal_hold_reason or "",
    )


def _log(
    db: Session, channel: Channel, action: HoldAction, reason: str, actor_id: UUID
):
    db.add(
        ChannelHoldEvent(
            company_id=channel.company_id,
            channel_id=channel.id,
            action=action,
            reason=reason,
            actor_id=actor_id,
        )
    )


def place_hold(
    db: Session, *, channel_id: UUID, company_id: UUID, actor_id: UUID, reason: str
) -> LegalHoldInfo:
    from .services import _require_channel, _users_map

    channel = _require_channel(db, channel_id, company_id)
    if channel.legal_hold_at is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This channel is already on legal hold."
        )
    channel.legal_hold_at = datetime.now(UTC)
    channel.legal_hold_by = actor_id
    channel.legal_hold_reason = reason
    _log(db, channel, HoldAction.placed, reason, actor_id)
    safe_commit(db)
    db.refresh(channel)
    info = hold_info(channel, _users_map(db, [actor_id]))
    assert info is not None
    return info


def release_hold(
    db: Session, *, channel_id: UUID, company_id: UUID, actor_id: UUID, reason: str
) -> None:
    from .services import _require_channel

    channel = _require_channel(db, channel_id, company_id)
    if channel.legal_hold_at is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This channel is not on legal hold."
        )
    channel.legal_hold_at = None
    channel.legal_hold_by = None
    channel.legal_hold_reason = None
    _log(db, channel, HoldAction.released, reason, actor_id)
    safe_commit(db)


def list_held_channels(db: Session, *, company_id: UUID) -> list[HeldChannelItem]:
    from .services import _users_map

    channels = (
        db.query(Channel)
        .filter(Channel.company_id == company_id, Channel.legal_hold_at.isnot(None))
        .order_by(Channel.legal_hold_at.desc())
        .all()
    )
    users = _users_map(db, [c.legal_hold_by for c in channels])
    items: list[HeldChannelItem] = []
    for c in channels:
        info = hold_info(c, users)
        if info is not None:
            items.append(
                HeldChannelItem(
                    channel_id=c.id,
                    channel_name=c.name,
                    channel_type=c.channel_type,
                    legal_hold=info,
                )
            )
    return items


def list_hold_events(
    db: Session, *, channel_id: UUID, company_id: UUID
) -> list[HoldEventItem]:
    from .services import _require_channel, _user_mini, _users_map

    _require_channel(db, channel_id, company_id)
    rows = (
        db.query(ChannelHoldEvent)
        .filter(ChannelHoldEvent.channel_id == channel_id)
        .order_by(ChannelHoldEvent.created_at.desc(), ChannelHoldEvent.id.desc())
        .all()
    )
    users = _users_map(db, [r.actor_id for r in rows])
    return [
        HoldEventItem(
            id=r.id,
            action=r.action,
            reason=r.reason,
            actor=_user_mini(users.get(r.actor_id)),
            created_at=r.created_at,
        )
        for r in rows
    ]
