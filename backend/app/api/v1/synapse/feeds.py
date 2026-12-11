"""Module feeds of system posts (ADR 0001 D10).

A module declares a feed (``register_feed`` — through ``synapse.api``) and
publishes to it (``publish_feed_event``). A channel admin chooses which feeds
their channel receives, and may only pick feeds whose app they can read.
"""

from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import field_error

from .models import ChannelFeed, ChannelType
from .record_links import ViewerAccess
from .schemas import ChannelFeedItem, FeedInfo


@dataclass(frozen=True)
class FeedMeta:
    key: str
    label: str
    app_name: str


FEEDS: dict[str, FeedMeta] = {}


def register_feed(key: str, *, label: str, app_name: str) -> None:
    FEEDS[key] = FeedMeta(key=key, label=label, app_name=app_name)


def _readable(access: ViewerAccess, feed: FeedMeta) -> bool:
    return access.has(feed.app_name, "read")


def list_feeds(db: Session, *, user_id: UUID) -> list[FeedInfo]:
    access = ViewerAccess(db, user_id)
    return [
        FeedInfo(key=f.key, label=f.label, app_name=f.app_name)
        for f in sorted(FEEDS.values(), key=lambda f: f.label)
        if _readable(access, f)
    ]


def _admin_channel(db: Session, channel_id: UUID, company_id: UUID, user_id: UUID):
    from .services import _require_channel, _require_member

    channel = _require_channel(db, channel_id, company_id)
    if channel.channel_type != ChannelType.channel:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Only named channels can receive feeds."
        )
    member = _require_member(db, channel, user_id)
    if not member.is_admin:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only channel admins can change its feeds."
        )
    return channel


def list_channel_feeds(
    db: Session, *, channel_id: UUID, company_id: UUID, user_id: UUID
) -> list[ChannelFeedItem]:
    from .services import _assert_readable, _require_channel

    _assert_readable(db, _require_channel(db, channel_id, company_id), user_id)
    rows = db.query(ChannelFeed).filter(ChannelFeed.channel_id == channel_id).all()
    items = []
    for r in rows:
        meta = FEEDS.get(r.feed_key)
        items.append(
            ChannelFeedItem(
                key=r.feed_key,
                label=meta.label if meta else r.feed_key,
                app_name=meta.app_name if meta else "",
                subscribed_at=r.created_at,
            )
        )
    return items


def subscribe(
    db: Session, *, channel_id: UUID, company_id: UUID, user_id: UUID, key: str
) -> list[ChannelFeedItem]:
    channel = _admin_channel(db, channel_id, company_id, user_id)
    meta = FEEDS.get(key)
    if meta is None or not _readable(ViewerAccess(db, user_id), meta):
        raise field_error("key", "That feed isn't available to you.")
    exists = (
        db.query(ChannelFeed)
        .filter(ChannelFeed.channel_id == channel.id, ChannelFeed.feed_key == key)
        .first()
    )
    if exists is None:
        db.add(
            ChannelFeed(
                company_id=company_id,
                channel_id=channel.id,
                feed_key=key,
                created_by=user_id,
            )
        )
        safe_commit(db)
    return list_channel_feeds(
        db, channel_id=channel_id, company_id=company_id, user_id=user_id
    )


def unsubscribe(
    db: Session, *, channel_id: UUID, company_id: UUID, user_id: UUID, key: str
) -> list[ChannelFeedItem]:
    channel = _admin_channel(db, channel_id, company_id, user_id)
    db.query(ChannelFeed).filter(
        ChannelFeed.channel_id == channel.id, ChannelFeed.feed_key == key
    ).delete(synchronize_session=False)
    safe_commit(db)
    return list_channel_feeds(
        db, channel_id=channel_id, company_id=company_id, user_id=user_id
    )
