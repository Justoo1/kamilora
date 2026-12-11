"""Synapse — the team-messaging app (channels, direct messages, inbox).

Core tables:

- ``Channel``        — a conversation: a named channel, a 1:1 DM, or an ad-hoc group.
- ``ChannelMember``  — a user's membership of a channel (+ their read cursor).
- ``ChannelMessage`` — a single message posted to a channel.

Membership/message join tables use ``CASCADE`` on channel deletion (mirroring the
``user_groups`` join table) rather than the ``SET NULL`` convention used elsewhere.
``author_id`` keeps ``SET NULL`` so a message survives its author being removed
(rendered as a former user).

Synapse is not the system of record for a GLP decision — the record's own Chatter
thread is (ADR 0001 D1). Chat is still kept honest: an edit or delete never
destroys what was said (``MessageRevision`` keeps the prior text, readable by
Synapse auditors), and a channel on legal hold is exempt from the auto-delete
retention sweep (``Channel.legal_hold_at`` + the ``ChannelHoldEvent`` log).
"""

import enum
from datetime import UTC, datetime

from sqlalchemy import (
    DDL,
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from core.model import BaseModel

from .constants import MAX_SUBJECT_LENGTH


class MessageKind(str, enum.Enum):
    user = "user"  # written by a person
    system = "system"  # posted by a module (D10): no author, carries source_app


class ChannelType(str, enum.Enum):
    channel = "channel"  # named, possibly-private group conversation
    dm = "dm"  # 1:1 direct message between exactly two users
    group = "group"  # ad-hoc multi-person conversation without a public name


class PostingPolicy(str, enum.Enum):
    """Who may start a new top-level post in a named channel (Teams' channel
    moderation). Anyone may still reply in a thread either way."""

    everyone = "everyone"
    admins = "admins"  # only channel admins (moderators) start posts


class ChannelLayout(str, enum.Enum):
    """How a named channel shows its timeline — a presentation choice on top of
    the same threads (ADR 0001 D4, "would change my mind")."""

    chat = "chat"  # chat bubbles; replies open in the thread pane
    posts = "posts"  # one card per post with its latest replies under it


class Channel(BaseModel):
    __tablename__ = "synapse_channels"
    __table_args__ = (
        Index(
            "uq_synapse_channels_linked_record",
            "company_id",
            "linked_res_model",
            "linked_res_id",
            unique=True,
            postgresql_where=text("linked_res_model IS NOT NULL"),
        ),
    )

    # Null for DMs/groups — the UI derives the title from the member list.
    name = Column(String(255), nullable=True)
    channel_type = Column(
        Enum(ChannelType, name="synapse_channel_type"),
        nullable=False,
        default=ChannelType.channel,
    )
    is_private = Column(Boolean, nullable=False, default=False)
    description = Column(Text, nullable=True)
    created_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Legal hold: while set, the retention purge never deletes this channel's
    # messages. Placing and releasing are logged in ChannelHoldEvent.
    legal_hold_at = Column(DateTime(timezone=True), nullable=True)
    legal_hold_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    legal_hold_reason = Column(String(1000), nullable=True)
    # A channel that belongs to an ERP record (ADR 0001 D11), e.g. a study's
    # team channel. One per record per company (partial unique index).
    linked_res_model = Column(String(64), nullable=True)
    linked_res_id = Column(UUID(as_uuid=True), nullable=True)
    # Set by a channel admin (named channels only).
    posting_policy = Column(
        Enum(PostingPolicy, name="synapse_posting_policy"),
        nullable=False,
        default=PostingPolicy.everyone,
        server_default=PostingPolicy.everyone.value,
    )
    layout = Column(
        Enum(ChannelLayout, name="synapse_channel_layout"),
        nullable=False,
        default=ChannelLayout.chat,
        server_default=ChannelLayout.chat.value,
    )

    members = relationship(
        "ChannelMember", back_populates="channel", passive_deletes=True
    )
    messages = relationship(
        "ChannelMessage", back_populates="channel", passive_deletes=True
    )


class ChannelMember(BaseModel):
    __tablename__ = "synapse_channel_members"
    __table_args__ = (
        UniqueConstraint("channel_id", "user_id", name="uq_synapse_member"),
    )

    channel_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Read cursor: messages created after this point (by other authors) are unread.
    last_read_at = Column(DateTime(timezone=True), nullable=True)
    is_admin = Column(Boolean, nullable=False, default=False)
    joined_at = Column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    # Per-person chat state (ADR 0001 D6). A muted chat shows no unread badge
    # and sends no reminder emails; pinned chats sort first; the draft is the
    # unsent text, kept on the server so it follows the person across devices.
    is_muted = Column(Boolean, nullable=False, default=False, server_default="false")
    pinned_at = Column(DateTime(timezone=True), nullable=True)
    draft_body = Column(Text, nullable=True)
    draft_updated_at = Column(DateTime(timezone=True), nullable=True)
    # Added by a linked record's team sync (D11): removed only by that sync.
    managed = Column(Boolean, nullable=False, default=False, server_default="false")

    channel = relationship("Channel", back_populates="members")


class ChannelMessage(BaseModel):
    __tablename__ = "synapse_channel_messages"
    __table_args__ = (
        Index("ix_synapse_messages_channel_created", "channel_id", "created_at"),
        # Supports the retention-purge sweep, which scans by company + age
        # rather than by channel.
        Index("ix_synapse_messages_company_created", "company_id", "created_at"),
        Index("ix_synapse_messages_thread_created", "thread_root_id", "created_at"),
        # Substring search across every chat a user is in (D8): ILIKE through
        # core.search, backed by a trigram index so it never scans the table.
        Index(
            "ix_synapse_messages_body_trgm",
            "body",
            postgresql_using="gin",
            postgresql_ops={"body": "gin_trgm_ops"},
        ),
        # A post's subject is searched with its body (an OR of two trigram
        # matches stays an index scan only if both columns are indexed).
        Index(
            "ix_synapse_messages_subject_trgm",
            "subject",
            postgresql_using="gin",
            postgresql_ops={"subject": "gin_trgm_ops"},
        ),
    )

    channel_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    author_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    body = Column(Text, nullable=False)
    # A top-level post in a named channel may carry a subject; an announcement
    # is a post shown with a headline banner and always has one.
    subject = Column(String(MAX_SUBJECT_LENGTH), nullable=True)
    is_announcement = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Self-referential FK for threaded replies (nullable — most messages are top-level).
    reply_to_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channel_messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Set when the author edits the body; surfaced as an "(edited)" marker.
    edited_at = Column(DateTime(timezone=True), nullable=True)
    # Soft-delete: the row is kept (so replies pointing at it stay intact) but the
    # body is cleared and the UI renders a "message deleted" placeholder.
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    # Threads (ADR 0001 D4), one level deep: a reply points at its top-level
    # root and is left out of the main timeline. The root carries the reply
    # count and last-reply time so the timeline never counts replies per row.
    thread_root_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channel_messages.id", ondelete="CASCADE"),
        nullable=True,
    )
    thread_reply_count = Column(Integer, nullable=False, default=0, server_default="0")
    thread_last_reply_at = Column(DateTime(timezone=True), nullable=True)
    # Who wrote it (D10). System posts have no author and name their module.
    kind = Column(
        Enum(MessageKind, name="synapse_message_kind"),
        nullable=False,
        default=MessageKind.user,
        server_default="user",
    )
    source_app = Column(String(64), nullable=True)
    # Pinned to the channel's "Pinned" panel (ADR 0001 D7).
    pinned_at = Column(DateTime(timezone=True), nullable=True)
    pinned_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    channel = relationship("Channel", back_populates="messages")


class MessageReminder(BaseModel):
    """Marks that a reply/read reminder email has already been sent to a given
    recipient for a given message. Row existence == "already reminded" — this
    is the send-once guarantee, enforced at the DB level via the unique
    constraint, not just in application logic.

    One row per (message, recipient) rather than a column on ChannelMessage,
    because channels/groups can have multiple recipients per message, each
    needing an independent read/reply/reminded state (unlike a DM's single
    other member).
    """

    __tablename__ = "synapse_message_reminders"
    __table_args__ = (
        UniqueConstraint(
            "message_id", "recipient_id", name="uq_synapse_message_reminder"
        ),
        Index("ix_synapse_reminders_message", "message_id"),
    )

    message_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channel_messages.id", ondelete="CASCADE"),
        nullable=False,
    )
    recipient_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    sent_at = Column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class ChannelInviteStatus(str, enum.Enum):
    pending = "pending"
    accepted = "accepted"
    declined = "declined"


class ChannelInvite(BaseModel):
    """An invitation for a user to join a channel/group.

    Used for private channels and groups (public channels are self-joinable via
    discovery). A pending invite surfaces in the invitee's Synapse inbox; accepting
    it creates the ``ChannelMember``. One row per (channel, user) — re-inviting a
    user who declined just flips the existing row back to ``pending``.
    """

    __tablename__ = "synapse_channel_invites"
    __table_args__ = (
        UniqueConstraint("channel_id", "invited_user_id", name="uq_synapse_invite"),
        Index("ix_synapse_invites_invitee", "invited_user_id", "status"),
    )

    channel_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    invited_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    invited_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    status = Column(
        Enum(ChannelInviteStatus, name="synapse_invite_status"),
        nullable=False,
        default=ChannelInviteStatus.pending,
    )


class RevisionKind(str, enum.Enum):
    original = "original"  # the body as first posted, saved on the first edit
    edit = "edit"  # the body as it stood before a later edit
    delete = "delete"  # the body as it stood when the message was deleted


class MessageRevision(BaseModel):
    """Append-only history of a message's text (ADR 0001 D1).

    Written *before* an edit or delete changes the live row, so the live row can
    keep its simple shape (edited body / cleared body) while nothing said is lost.
    Never updated or deleted by the API; removed only with its message (CASCADE),
    which the retention purge skips for channels on legal hold.
    """

    __tablename__ = "synapse_message_revisions"
    __table_args__ = (
        Index("ix_synapse_revisions_message_created", "message_id", "created_at"),
    )

    message_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channel_messages.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind = Column(Enum(RevisionKind, name="synapse_revision_kind"), nullable=False)
    body = Column(Text, nullable=False)
    # The post's subject as it stood (null for a message without one).
    subject = Column(String(MAX_SUBJECT_LENGTH), nullable=True)
    actor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class HoldAction(str, enum.Enum):
    placed = "placed"
    released = "released"


class ChannelHoldEvent(BaseModel):
    """One row per legal-hold change on a channel, with who and why."""

    __tablename__ = "synapse_channel_hold_events"
    __table_args__ = (
        Index("ix_synapse_hold_events_channel_created", "channel_id", "created_at"),
    )

    channel_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channels.id", ondelete="CASCADE"),
        nullable=False,
    )
    action = Column(Enum(HoldAction, name="synapse_hold_action"), nullable=False)
    reason = Column(String(1000), nullable=False)
    actor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class MessageAttachment(BaseModel):
    """A file shared in a channel (ADR 0001 D2).

    Uploaded one per request and *staged* (``message_id`` NULL) until the
    message that carries it is posted; staged files nobody attached are swept
    after a day. Bytes live in ``core.storage`` under a random key and are only
    ever served through the membership-checked download endpoint.
    """

    __tablename__ = "synapse_message_attachments"
    __table_args__ = (
        Index("ix_synapse_attachments_channel_created", "channel_id", "created_at"),
        Index("ix_synapse_attachments_message", "message_id"),
    )

    channel_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channels.id", ondelete="CASCADE"),
        nullable=False,
    )
    message_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channel_messages.id", ondelete="CASCADE"),
        nullable=True,
    )
    uploaded_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    file_name = Column(String(255), nullable=False)
    mime_type = Column(String(127), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    storage_backend = Column(String(16), nullable=False)
    storage_key = Column(String(512), nullable=False)


class AttachmentVersion(BaseModel):
    """A saved copy of a Word or Excel attachment edited in the live editor.

    The upload itself (``MessageAttachment.storage_key``) is never
    overwritten: it stays as the original. Each editing session adds one row;
    the newest row is what the channel and the editor open. While a session is
    open (``closed_at`` NULL) its saves replace that row's bytes.
    """

    __tablename__ = "synapse_attachment_versions"
    __table_args__ = (
        UniqueConstraint(
            "attachment_id", "version_no", name="uq_synapse_attachment_version_no"
        ),
    )

    attachment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_message_attachments.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_no = Column(Integer, nullable=False)
    # Whose pass wrote the bytes last, and everyone who had the file open to
    # edit during the session.
    saved_by = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    editor_ids = Column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    storage_backend = Column(String(16), nullable=False)
    storage_key = Column(String(512), nullable=False)
    closed_at = Column(DateTime(timezone=True), nullable=True)
    # Set when this version was made by restoring an earlier one, not by
    # editing: that version's number (0 = the file as uploaded).
    restored_from = Column(Integer, nullable=True)


class AttachmentEvent(BaseModel):
    """Who opened, saved or restored a Word or Excel attachment."""

    __tablename__ = "synapse_attachment_events"
    __table_args__ = (
        Index("ix_synapse_attachment_events_attachment", "attachment_id", "created_at"),
    )

    attachment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_message_attachments.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # "open" (may edit), "view" (read only), "save" or "restore".
    action = Column(String(16), nullable=False)
    version_no = Column(Integer, nullable=True)


class MessageReaction(BaseModel):
    """One user's emoji on one message (ADR 0001 D3)."""

    __tablename__ = "synapse_message_reactions"
    __table_args__ = (
        UniqueConstraint(
            "message_id", "user_id", "emoji", name="uq_synapse_message_reaction"
        ),
        Index("ix_synapse_reactions_message", "message_id"),
    )

    message_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channel_messages.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    emoji = Column(String(16), nullable=False)


class ThreadFollow(BaseModel):
    """A user following a thread, with their read cursor in it (ADR 0001 D4)."""

    __tablename__ = "synapse_thread_follows"
    __table_args__ = (
        UniqueConstraint("root_id", "user_id", name="uq_synapse_thread_follow"),
        Index("ix_synapse_thread_follows_user", "user_id"),
    )

    root_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channel_messages.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    last_read_at = Column(DateTime(timezone=True), nullable=True)


class MessageRecordRef(BaseModel):
    """An ERP record a message links to (ADR 0001 D9). Stored as a reference,
    never a copy: the card is looked up for each viewer, with their permissions,
    when it's shown."""

    __tablename__ = "synapse_message_record_refs"
    __table_args__ = (
        UniqueConstraint(
            "message_id", "res_model", "res_id", name="uq_synapse_message_record_ref"
        ),
        Index("ix_synapse_record_refs_message", "message_id"),
        Index("ix_synapse_record_refs_record", "res_model", "res_id"),
    )

    message_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channel_messages.id", ondelete="CASCADE"),
        nullable=False,
    )
    res_model = Column(String(64), nullable=False)
    res_id = Column(UUID(as_uuid=True), nullable=False)


class MessageMention(BaseModel):
    """A person @mentioned in a message (ADR 0001 D15)."""

    __tablename__ = "synapse_message_mentions"
    __table_args__ = (
        UniqueConstraint("message_id", "user_id", name="uq_synapse_message_mention"),
        Index("ix_synapse_mentions_user", "user_id"),
    )

    message_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channel_messages.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )


class ChannelFeed(BaseModel):
    """A channel subscribed to a module's feed of system posts (ADR 0001 D10)."""

    __tablename__ = "synapse_channel_feeds"
    __table_args__ = (
        UniqueConstraint("channel_id", "feed_key", name="uq_synapse_channel_feed"),
        Index("ix_synapse_channel_feeds_key", "feed_key"),
    )

    channel_id = Column(
        UUID(as_uuid=True),
        ForeignKey("synapse_channels.id", ondelete="CASCADE"),
        nullable=False,
    )
    feed_key = Column(String(128), nullable=False)
    created_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class UserSettings(BaseModel):
    """A person's own Synapse preferences (ADR 0001 D6). Created on first save."""

    __tablename__ = "synapse_user_settings"
    __table_args__ = (UniqueConstraint("user_id", name="uq_synapse_user_settings"),)

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Enter sends (Teams' default); off → Enter adds a line, Ctrl/Cmd+Enter sends.
    enter_to_send = Column(Boolean, nullable=False, default=True, server_default="true")


# The trigram index above needs pg_trgm. Migrations create it; this covers
# ``metadata.create_all`` (the test template), which runs no migrations.
event.listen(
    BaseModel.metadata,
    "before_create",
    DDL("CREATE EXTENSION IF NOT EXISTS pg_trgm").execute_if(dialect="postgresql"),
)
