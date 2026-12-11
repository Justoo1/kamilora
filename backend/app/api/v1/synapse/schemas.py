from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.validators import FieldValueError, clean_text, normalize_name

from .constants import MAX_ATTACHMENTS_PER_MESSAGE, MAX_SUBJECT_LENGTH
from .models import (
    ChannelLayout,
    ChannelType,
    HoldAction,
    MessageKind,
    PostingPolicy,
    RevisionKind,
)


class UserMini(BaseModel):
    """Lightweight user descriptor used for authors and members."""

    id: UUID
    full_name: str | None = None
    email: str | None = None
    picture: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ChannelMemberInfo(UserMini):
    is_admin: bool = False
    # Kept in step with a linked record's team (D11); can't be removed by hand.
    managed: bool = False


class PendingInviteInfo(BaseModel):
    """Someone invited to the channel who hasn't accepted yet."""

    invite_id: UUID
    user: UserMini
    invited_by: UserMini | None = None
    invited_at: datetime | None = None


class LinkedRecordInfo(BaseModel):
    res_model: str
    res_id: UUID
    label: str
    href: str | None = None


# ── Channels ──────────────────────────────────────────────────────────────────


class ChannelCreate(BaseModel):
    # Trim first so a whitespace-only name gets "Name is required." (and a
    # blank description is stored as nothing) instead of saving spaces.
    model_config = ConfigDict(str_strip_whitespace=True)

    # 255 = Channel.name's column length (CB-10).
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    is_private: bool = False
    member_ids: list[UUID] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _collapse_name_spaces(cls, value: str) -> str:
        return normalize_name(value) or value

    @field_validator("description")
    @classmethod
    def _blank_description_is_none(cls, value: str | None) -> str | None:
        return clean_text(value)


class ChannelSummary(BaseModel):
    id: UUID
    name: str | None
    channel_type: ChannelType
    is_private: bool
    description: str | None = None
    member_count: int = 0
    unread_count: int = 0
    last_message: str | None = None
    # Who wrote ``last_message`` (None for a system post) — the top-bar chat
    # list prefixes "You:" or the author's name, as Odoo's messaging menu does.
    last_author: UserMini | None = None
    last_activity_at: datetime | None = None
    # For DMs, the other participant — lets the UI render a name/avatar.
    counterpart: UserMini | None = None
    # The viewer's own chat state (D6).
    is_muted: bool = False
    is_pinned: bool = False
    has_draft: bool = False


class LegalHoldInfo(BaseModel):
    placed_at: datetime
    placed_by: UserMini | None = None
    reason: str


class ChannelDetail(ChannelSummary):
    members: list[ChannelMemberInfo] = Field(default_factory=list)
    is_member: bool = True
    # Set while the channel is on legal hold (exempt from auto-delete).
    legal_hold: LegalHoldInfo | None = None
    # The viewer's unsent text, restored into the composer (D6).
    draft_body: str | None = None
    # Set when the channel belongs to an ERP record, e.g. a study (D11).
    linked: LinkedRecordInfo | None = None
    # Invited but not joined yet — shown to members so nobody invites twice.
    pending_invites: list[PendingInviteInfo] = Field(default_factory=list)
    # The viewer's read cursor as it stood when this was fetched — the client
    # keeps it so "Catch me up" still knows what was unread after the chat is
    # marked read on opening (D12).
    last_read_at: datetime | None = None
    # Channel posts (named channels): who starts new posts, how the timeline
    # looks, and whether the viewer may start one.
    posting_policy: PostingPolicy = PostingPolicy.everyone
    layout: ChannelLayout = ChannelLayout.chat
    can_post: bool = True


class ChannelSettingsUpdate(BaseModel):
    """A channel admin's settings for a named channel. Omitted = unchanged."""

    posting_policy: PostingPolicy | None = None
    layout: ChannelLayout | None = None


class MemberAdminRequest(BaseModel):
    is_admin: bool


# ── Messages ──────────────────────────────────────────────────────────────────


class MessageCreate(BaseModel):
    # A whitespace-only message is empty → "Body is required.", not a blank bubble.
    model_config = ConfigDict(str_strip_whitespace=True)

    # May be empty only when the message carries files (D2), as in Teams.
    body: str = ""
    reply_to_id: UUID | None = None
    # Staged uploads to attach (POST /channels/{id}/attachments first).
    attachment_ids: list[UUID] = Field(
        default_factory=list, max_length=MAX_ATTACHMENTS_PER_MESSAGE
    )
    # Set to post into a thread (D4) — must be a top-level message.
    thread_root_id: UUID | None = None
    # People @mentioned (D15); ids that aren't members of the chat are dropped.
    mention_ids: list[UUID] = Field(default_factory=list, max_length=50)
    # A new post in a named channel: optional subject; an announcement needs one.
    subject: str | None = Field(default=None, max_length=MAX_SUBJECT_LENGTH)
    is_announcement: bool = False

    @field_validator("subject")
    @classmethod
    def _blank_subject_is_none(cls, value: str | None) -> str | None:
        return clean_text(value)

    @model_validator(mode="after")
    def _needs_body_or_files(self):
        if self.is_announcement and not self.subject:
            raise FieldValueError("subject", "An announcement needs a subject.")
        if not self.body and not self.attachment_ids:
            raise FieldValueError("body", "Body is required.")
        return self


class MessageUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    body: str = Field(min_length=1)
    # Sent only when the subject changes; null or blank clears it.
    subject: str | None = Field(default=None, max_length=MAX_SUBJECT_LENGTH)

    @field_validator("subject")
    @classmethod
    def _blank_subject_is_none(cls, value: str | None) -> str | None:
        return clean_text(value)


class ReplyPreview(BaseModel):
    """The message a reply points at — author + short snippet for the quoted bar."""

    id: UUID
    author_name: str | None = None
    snippet: str | None = None
    is_deleted: bool = False


class AttachmentResponse(BaseModel):
    id: UUID
    file_name: str
    mime_type: str
    size_bytes: int
    # Raster images are previewed inline; everything else downloads.
    is_image: bool = False
    uploaded_by: UserMini | None = None
    created_at: datetime | None = None
    # Set on the Shared tab, where a file links back to its message.
    message_id: UUID | None = None
    # A Word or Excel file that opens in the live editor instead of downloading.
    editable: bool = False


class EditorSession(BaseModel):
    """What the browser needs to open one attachment in the live editor."""

    url: str
    access_token: str
    # When the pass stops working, in milliseconds since 1970 (what the editor expects).
    access_token_ttl: int
    file_name: str
    can_edit: bool


class AttachmentVersionItem(BaseModel):
    """One saved copy of a live-edited attachment. 0 is the file as uploaded."""

    version_no: int
    saved_at: datetime | None = None
    # Everyone who had the file open to edit during that session; the person
    # who uploaded it for 0, who restored it for a restored version.
    editors: list[UserMini] = []
    # The version this one was restored from, when it was not made by editing.
    restored_from: int | None = None
    size_bytes: int
    is_current: bool = False


class AttachmentHistory(BaseModel):
    file_name: str
    can_restore: bool
    # Newest first; the upload (0) is last.
    versions: list[AttachmentVersionItem]


class ChangePart(BaseModel):
    op: Literal["same", "removed", "added"]
    text: str


class ChangeBlock(BaseModel):
    """One changed paragraph, cell or row."""

    # Where it is when that isn't the body of a Word file: "Header",
    # "Sheet1 · B4", "Sheet1 · row 7 added".
    label: str | None = None
    parts: list[ChangePart]


class VersionChanges(BaseModel):
    """What one version changed, compared with the one before it."""

    version_no: int
    compared_with: int
    blocks: list[ChangeBlock]
    # Every change found; more than ``len(blocks)`` when the list was cut short.
    total: int


class ReactionSummary(BaseModel):
    emoji: str
    count: int
    # Every reactor's id (so each client can tell "mine") and the first names.
    user_ids: list[UUID] = Field(default_factory=list)
    user_names: list[str] = Field(default_factory=list)


class ReactionToggle(BaseModel):
    emoji: str = Field(min_length=1, max_length=16)


class ThreadReplyPreview(BaseModel):
    """One of a post's latest replies, shown under it in the Posts layout."""

    id: UUID
    author: UserMini | None = None
    snippet: str | None = None  # None once deleted
    is_deleted: bool = False
    created_at: datetime


class ThreadInfo(BaseModel):
    reply_count: int = 0
    last_reply_at: datetime | None = None
    # Whether the viewer follows this thread (None in broadcasts, which go to
    # many viewers at once).
    following: bool | None = None
    # The latest replies, oldest first — filled only in a Posts-layout channel.
    recent_replies: list[ThreadReplyPreview] = Field(default_factory=list)


class ChannelMessageResponse(BaseModel):
    id: UUID
    channel_id: UUID
    author: UserMini | None = None
    body: str | None = None
    reply_to_id: UUID | None = None
    reply_to: ReplyPreview | None = None
    edited_at: datetime | None = None
    deleted_at: datetime | None = None
    created_at: datetime
    attachments: list[AttachmentResponse] = Field(default_factory=list)
    reactions: list[ReactionSummary] = Field(default_factory=list)
    # Set on a thread reply: the root it belongs to.
    thread_root_id: UUID | None = None
    # Set on a top-level message that has a thread.
    thread: ThreadInfo | None = None
    # Pinned to the channel (D7).
    pinned_at: datetime | None = None
    pinned_by: UserMini | None = None
    # "user" or "system" (D10); a system post names the module that sent it.
    kind: MessageKind = MessageKind.user
    source_app: str | None = None
    # ERP records the message links to (D9) — resolve per viewer for cards.
    record_refs: list["RecordRef"] = Field(default_factory=list)
    # People @mentioned (D15).
    mentions: list[UserMini] = Field(default_factory=list)
    # Channel posts: a subject line, and the announcement banner.
    subject: str | None = None
    is_announcement: bool = False

    model_config = ConfigDict(from_attributes=True)


# ── Members ───────────────────────────────────────────────────────────────────


class AddMembersRequest(BaseModel):
    user_ids: list[UUID] = Field(min_length=1)


class InviteRequest(BaseModel):
    user_ids: list[UUID] = Field(min_length=1)


class MarkReadRequest(BaseModel):
    # If omitted, marks the whole channel read up to now.
    read_at: datetime | None = None


# ── Inbox ─────────────────────────────────────────────────────────────────────


class InboxItem(BaseModel):
    channel_id: UUID
    channel_name: str | None = None
    channel_type: ChannelType
    counterpart: UserMini | None = None
    unread_count: int
    last_message: str | None = None
    last_author: UserMini | None = None
    last_activity_at: datetime | None = None


class ChatterNotificationItem(BaseModel):
    """An unread Chatter notification (a mention or activity on a followed record).

    The second source the inbox aggregates alongside Synapse channel unreads — the one
    place the two messaging worlds (record-attached vs conversation-attached) reunite.
    """

    notification_id: UUID
    res_model: str
    res_id: UUID
    message_type: str
    preview: str | None = None
    author: UserMini | None = None
    created_at: datetime | None = None


class ChannelInviteItem(BaseModel):
    """A pending channel invite, surfaced in the invitee's inbox."""

    invite_id: UUID
    channel_id: UUID
    channel_name: str | None = None
    channel_type: ChannelType
    is_private: bool = False
    member_count: int = 0
    invited_by: UserMini | None = None
    created_at: datetime | None = None


class ThreadInboxItem(BaseModel):
    """A followed thread with replies the user hasn't read."""

    root_id: UUID
    channel_id: UUID
    channel_name: str | None = None
    channel_type: ChannelType
    root_author: UserMini | None = None
    root_preview: str | None = None
    unread_count: int
    last_reply_at: datetime | None = None


class ThreadSummary(BaseModel):
    """A thread the user follows, read or not — the top-bar chat list's
    "Thread" filter. ``last_reply`` is the newest reply's preview."""

    root_id: UUID
    channel_id: UUID
    channel_name: str | None = None
    channel_type: ChannelType
    root_author: UserMini | None = None
    root_preview: str | None = None
    reply_count: int = 0
    last_reply: str | None = None
    last_reply_author: UserMini | None = None
    last_reply_at: datetime | None = None
    unread_count: int = 0


class InboxResponse(BaseModel):
    total_unread: int
    items: list[InboxItem]
    notifications: list[ChatterNotificationItem] = []
    invites: list[ChannelInviteItem] = []
    threads: list[ThreadInboxItem] = []
    # So the client's live badge can ignore muted chats (D6).
    muted_channel_ids: list[UUID] = []
    # Unread messages that @mention the user (D15), muted chats included.
    mentions: list["MentionInboxItem"] = []


# ── Settings ──────────────────────────────────────────────────────────────────


class RetentionSettingsResponse(BaseModel):
    message_retention_days: int | None = None


class RetentionSettingsUpdate(BaseModel):
    # Full replace, not a partial merge — null explicitly disables auto-delete.
    message_retention_days: int | None = Field(default=None, ge=1, le=3650)


class ReminderSettingsResponse(BaseModel):
    reply_reminder_minutes: int | None = None


class ReminderSettingsUpdate(BaseModel):
    # Full replace, not a partial merge — null explicitly disables reminders.
    reply_reminder_minutes: int | None = Field(default=None, ge=1, le=10080)


# ── Presence ──────────────────────────────────────────────────────────────────


class PresenceResponse(BaseModel):
    online_user_ids: list[str]


# ── Compliance: revisions + legal hold (ADR 0001 D1) ─────────────────────────


class MessageRevisionResponse(BaseModel):
    id: UUID
    kind: RevisionKind
    body: str
    subject: str | None = None
    actor: UserMini | None = None
    created_at: datetime


class LegalHoldRequest(BaseModel):
    # Whitespace-only is empty → "Reason is required." (CB whitespace rule).
    model_config = ConfigDict(str_strip_whitespace=True)

    reason: str = Field(min_length=1, max_length=1000)


class HoldEventItem(BaseModel):
    id: UUID
    action: HoldAction
    reason: str
    actor: UserMini | None = None
    created_at: datetime


class HeldChannelItem(BaseModel):
    channel_id: UUID
    channel_name: str | None
    channel_type: ChannelType
    legal_hold: LegalHoldInfo


# ── Threads (ADR 0001 D4) ────────────────────────────────────────────────────


class ThreadResponse(BaseModel):
    root: ChannelMessageResponse
    replies: list[ChannelMessageResponse]
    # More replies exist before the first one returned.
    has_older: bool = False
    following: bool = False


# ── Chat state, settings, pins, search (ADR 0001 D6–D8) ─────────────────────

MAX_DRAFT_LENGTH = 20000
MAX_PINNED_CHATS = 15
MAX_PINNED_MESSAGES = 25


class MuteRequest(BaseModel):
    muted: bool


class PinChatRequest(BaseModel):
    pinned: bool


class DraftRequest(BaseModel):
    # Empty / whitespace-only clears the draft.
    body: str | None = Field(default=None, max_length=MAX_DRAFT_LENGTH)


class DraftItem(BaseModel):
    channel_id: UUID
    channel_name: str | None = None
    channel_type: ChannelType
    counterpart: UserMini | None = None
    preview: str | None = None
    updated_at: datetime | None = None


class UserSettingsResponse(BaseModel):
    enter_to_send: bool = True


class UserSettingsUpdate(BaseModel):
    enter_to_send: bool | None = None


class SearchHit(BaseModel):
    message: ChannelMessageResponse
    channel_id: UUID
    channel_type: ChannelType
    channel_title: str


# ── Record cards, sharing, feeds, mentions (ADR 0001 D9, D10, D15) ──────────


class RecordRef(BaseModel):
    res_model: str = Field(min_length=1, max_length=64)
    res_id: UUID


class RecordCard(BaseModel):
    res_model: str
    res_id: UUID
    # False → "Record not found" (deleted, or never in this company).
    found: bool = True
    # False → "Restricted record": the viewer can't read it; nothing else is sent.
    accessible: bool = False
    label: str | None = None
    title: str | None = None
    subtitle: str | None = None
    status: str | None = None
    href: str | None = None


class ResolveRecordsRequest(BaseModel):
    refs: list[RecordRef] = Field(max_length=50)


class ShareRecordRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    channel_id: UUID
    res_model: str = Field(min_length=1, max_length=64)
    res_id: UUID
    comment: str = Field(default="", max_length=MAX_DRAFT_LENGTH)


class ShareCheckResponse(BaseModel):
    """Whether everyone in the chat could open the record (ADR 0001 D9): the
    share dialog asks as soon as a chat is picked, and the share itself
    refuses with the same message."""

    allowed: bool
    blocked: list[UserMini] = []
    message: str | None = None


class FeedInfo(BaseModel):
    key: str
    label: str
    app_name: str


class ChannelFeedItem(BaseModel):
    key: str
    label: str
    app_name: str
    subscribed_at: datetime | None = None


class FeedSubscribeRequest(BaseModel):
    key: str = Field(min_length=1, max_length=128)


class MentionInboxItem(BaseModel):
    message_id: UUID
    channel_id: UUID
    channel_name: str | None = None
    channel_type: ChannelType
    thread_root_id: UUID | None = None
    author: UserMini | None = None
    preview: str | None = None
    created_at: datetime


ChannelMessageResponse.model_rebuild()
InboxResponse.model_rebuild()


class OpenLinkedChannelRequest(BaseModel):
    res_model: str = Field(min_length=1, max_length=64)
    res_id: UUID


# ── Admin settings + AI catch-up (ADR 0001 D12, D14) ─────────────────────────


class AdminSettingsResponse(BaseModel):
    """Everything an administrator sets up for Synapse, on one page."""

    message_retention_days: int | None = None
    reply_reminder_minutes: int | None = None
    ai_catchup_enabled: bool = False
    # Is the AI module on for this region (FEATURE_AI_ASSISTANT and the
    # region's app list)? When False the page hides the AI section entirely
    # and the company switch can't be turned on.
    ai_available: bool = False
    ai_provider: str | None = None


class AdminSettingsUpdate(BaseModel):
    # Partial: only fields sent are changed; null clears a period (= off).
    message_retention_days: int | None = Field(default=None, ge=1, le=3650)
    reply_reminder_minutes: int | None = Field(default=None, ge=1, le=10080)
    ai_catchup_enabled: bool | None = None


class SynapseFeatures(BaseModel):
    """What the signed-in user's Synapse can do, for showing buttons."""

    ai_catchup: bool = False


class CatchupRequest(BaseModel):
    # Summarise messages after this point (the read cursor when the chat was
    # opened). Omitted → the current read cursor.
    since: datetime | None = None


class CatchupStarted(BaseModel):
    request_id: UUID
    message_count: int
    # "unread": what you hadn't read; "recent": nothing unread, so a recap of
    # the latest conversation (your own messages included).
    mode: Literal["unread", "recent"] = "unread"
