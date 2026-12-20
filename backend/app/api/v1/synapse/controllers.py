from datetime import date, datetime
from uuid import UUID

from fastapi import APIRouter, Body, Depends, File, Header, Query, UploadFile
from fastapi.responses import StreamingResponse
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from api.v1.auth.dependencies import require_admin, require_permission
from api.v1.auth.schemas import TokenData
from core.dependencies import CurrentCompany, CurrentUser, DbSession

from . import (
    attachments,
    catchup,
    feeds,
    legal_hold,
    linked_channels,
    live_docs,
    pins,
    posts,
    preferences,
    reactions,
    record_links,
    revisions,
    search,
    services,
    threads,
    typing_indicator,
)
from .constants import INLINE_MIME_TYPES, REACTION_EMOJI
from .schemas import (
    AddMembersRequest,
    AdminSettingsResponse,
    AdminSettingsUpdate,
    AttachmentHistory,
    AttachmentResponse,
    CatchupRequest,
    CatchupStarted,
    ChannelCreate,
    ChannelDetail,
    ChannelFeedItem,
    ChannelMessageResponse,
    ChannelSettingsUpdate,
    ChannelSummary,
    DraftItem,
    DraftRequest,
    EditorSession,
    FeedInfo,
    FeedSubscribeRequest,
    HeldChannelItem,
    HoldEventItem,
    InboxResponse,
    InviteRequest,
    LegalHoldInfo,
    LegalHoldRequest,
    MarkReadRequest,
    MemberAdminRequest,
    MessageCreate,
    MessageRevisionResponse,
    MessageUpdate,
    MuteRequest,
    OpenLinkedChannelRequest,
    PinChatRequest,
    PresenceResponse,
    ReactionSummary,
    ReactionToggle,
    RecordCard,
    ReminderSettingsResponse,
    ReminderSettingsUpdate,
    ResolveRecordsRequest,
    RetentionSettingsResponse,
    RetentionSettingsUpdate,
    SearchHit,
    ShareCheckResponse,
    ShareRecordRequest,
    SynapseFeatures,
    ThreadResponse,
    ThreadSummary,
    UserMini,
    UserSettingsResponse,
    UserSettingsUpdate,
    VersionChanges,
)
from .sse import router as sse_router

router = APIRouter()
router.include_router(sse_router)


# ── Directory & inbox ─────────────────────────────────────────────────────────


@router.get("/directory", response_model=list[UserMini])
def directory_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    search: str | None = Query(default=None),
):
    return services.list_directory(
        db, user_id=current_user.user_id, company_id=company_id, search=search
    )


@router.get("/inbox", response_model=InboxResponse)
def inbox_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.get_inbox(db, user_id=current_user.user_id, company_id=company_id)


@router.get("/presence", response_model=PresenceResponse)
def presence_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    user_ids: list[UUID] | None = Query(default=None),
):
    return services.get_presence(db, company_id=company_id, user_ids=user_ids)


@router.post("/inbox/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_notification_read_endpoint(
    notification_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    services.mark_notification_read(
        db,
        notification_id=notification_id,
        user_id=current_user.user_id,
        company_id=company_id,
    )


# ── Channels ──────────────────────────────────────────────────────────────────


@router.get("/channels", response_model=list[ChannelSummary])
def list_channels_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    discover: bool = Query(default=False, description="List joinable public channels"),
):
    return services.list_channels(
        db,
        user_id=current_user.user_id,
        company_id=company_id,
        discover=discover,
    )


@router.post(
    "/channels", response_model=ChannelDetail, status_code=status.HTTP_201_CREATED
)
def create_channel_endpoint(
    data: ChannelCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.create_channel(
        db, data, user_id=current_user.user_id, company_id=company_id
    )


@router.post(
    "/dm/{user_id}", response_model=ChannelDetail, status_code=status.HTTP_200_OK
)
def open_dm_endpoint(
    user_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.get_or_create_dm(
        db,
        user_id=current_user.user_id,
        other_user_id=user_id,
        company_id=company_id,
    )


@router.get("/channels/{channel_id}", response_model=ChannelDetail)
def get_channel_endpoint(
    channel_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.get_channel(
        db, channel_id=channel_id, user_id=current_user.user_id, company_id=company_id
    )


@router.delete("/channels/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_channel_endpoint(
    channel_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    services.delete_channel(
        db,
        channel_id=channel_id,
        actor_id=current_user.user_id,
        company_id=company_id,
    )


@router.post("/channels/{channel_id}/join", response_model=ChannelDetail)
def join_channel_endpoint(
    channel_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.join_channel(
        db, channel_id=channel_id, user_id=current_user.user_id, company_id=company_id
    )


# ── Members ───────────────────────────────────────────────────────────────────


@router.post("/channels/{channel_id}/members", response_model=ChannelDetail)
def add_members_endpoint(
    channel_id: UUID,
    data: AddMembersRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.add_members(
        db,
        channel_id=channel_id,
        actor_id=current_user.user_id,
        company_id=company_id,
        user_ids=data.user_ids,
    )


@router.delete(
    "/channels/{channel_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_member_endpoint(
    channel_id: UUID,
    user_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    services.remove_member(
        db,
        channel_id=channel_id,
        actor_id=current_user.user_id,
        target_user_id=user_id,
        company_id=company_id,
    )


@router.put(
    "/channels/{channel_id}/members/{user_id}/admin", response_model=ChannelDetail
)
def set_member_admin_endpoint(
    channel_id: UUID,
    user_id: UUID,
    data: MemberAdminRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Make a member a channel admin (moderator), or take it away."""
    return posts.set_member_admin(
        db,
        channel_id=channel_id,
        actor_id=current_user.user_id,
        target_user_id=user_id,
        company_id=company_id,
        is_admin=data.is_admin,
    )


@router.patch("/channels/{channel_id}/settings", response_model=ChannelDetail)
def update_channel_settings_endpoint(
    channel_id: UUID,
    data: ChannelSettingsUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Who starts new posts, and chat vs posts layout (channel admins)."""
    return posts.update_settings(
        db,
        channel_id=channel_id,
        user_id=current_user.user_id,
        company_id=company_id,
        data=data,
    )


# ── Invites ───────────────────────────────────────────────────────────────────


@router.post("/channels/{channel_id}/invite", response_model=ChannelDetail)
def invite_users_endpoint(
    channel_id: UUID,
    data: InviteRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.invite_users(
        db,
        channel_id=channel_id,
        actor_id=current_user.user_id,
        company_id=company_id,
        user_ids=data.user_ids,
    )


@router.delete(
    "/channels/{channel_id}/invites/{invite_id}", response_model=ChannelDetail
)
def cancel_invite_endpoint(
    channel_id: UUID,
    invite_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.cancel_invite(
        db,
        channel_id=channel_id,
        invite_id=invite_id,
        actor_id=current_user.user_id,
        company_id=company_id,
    )


@router.post("/invites/{invite_id}/accept", response_model=ChannelDetail)
def accept_invite_endpoint(
    invite_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.accept_invite(
        db, invite_id=invite_id, user_id=current_user.user_id, company_id=company_id
    )


@router.post("/invites/{invite_id}/decline", status_code=status.HTTP_204_NO_CONTENT)
def decline_invite_endpoint(
    invite_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    services.decline_invite(
        db, invite_id=invite_id, user_id=current_user.user_id, company_id=company_id
    )


# ── Messages ──────────────────────────────────────────────────────────────────


@router.get(
    "/channels/{channel_id}/messages",
    response_model=list[ChannelMessageResponse],
)
def list_messages_endpoint(
    channel_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    limit: int = Query(default=services.MESSAGE_PAGE_SIZE, ge=1, le=200),
    before: datetime | None = Query(default=None),
    before_id: UUID | None = Query(default=None),
    after: datetime | None = Query(default=None),
    after_id: UUID | None = Query(default=None),
):
    return services.list_messages(
        db,
        channel_id=channel_id,
        user_id=current_user.user_id,
        company_id=company_id,
        limit=limit,
        before=before,
        before_id=before_id,
        after=after,
        after_id=after_id,
    )


@router.get(
    "/channels/{channel_id}/messages/search",
    response_model=list[ChannelMessageResponse],
)
def search_messages_endpoint(
    channel_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    q: str = Query(..., min_length=1, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
):
    return services.search_messages(
        db,
        channel_id=channel_id,
        user_id=current_user.user_id,
        company_id=company_id,
        query=q,
        limit=limit,
    )


@router.post(
    "/channels/{channel_id}/messages",
    response_model=ChannelMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_message_endpoint(
    channel_id: UUID,
    data: MessageCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.post_message(
        db,
        channel_id=channel_id,
        user_id=current_user.user_id,
        company_id=company_id,
        data=data,
    )


@router.patch(
    "/channels/{channel_id}/messages/{message_id}",
    response_model=ChannelMessageResponse,
)
def edit_message_endpoint(
    channel_id: UUID,
    message_id: UUID,
    data: MessageUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.edit_message(
        db,
        channel_id=channel_id,
        message_id=message_id,
        user_id=current_user.user_id,
        company_id=company_id,
        body=data.body,
        subject=data.subject,
        change_subject="subject" in data.model_fields_set,
    )


@router.delete(
    "/channels/{channel_id}/messages/{message_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_message_endpoint(
    channel_id: UUID,
    message_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    services.delete_message(
        db,
        channel_id=channel_id,
        message_id=message_id,
        user_id=current_user.user_id,
        company_id=company_id,
    )


@router.post("/channels/{channel_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_read_endpoint(
    channel_id: UUID,
    data: MarkReadRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    services.mark_read(
        db,
        channel_id=channel_id,
        user_id=current_user.user_id,
        company_id=company_id,
        read_at=data.read_at,
    )


# ── Attachments (ADR 0001 D2) ─────────────────────────────────────────────────


@router.post(
    "/channels/{channel_id}/attachments",
    response_model=AttachmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def stage_attachment_endpoint(
    channel_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    file: UploadFile = File(...),
):
    return attachments.stage_attachment(
        db,
        channel_id=channel_id,
        company_id=company_id,
        user_id=current_user.user_id,
        file=file,
    )


@router.get("/attachments/{attachment_id}")
def download_attachment_endpoint(
    attachment_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    row, stream = attachments.open_attachment(
        db,
        attachment_id=attachment_id,
        company_id=company_id,
        user_id=current_user.user_id,
    )
    inline = row.mime_type in INLINE_MIME_TYPES
    return StreamingResponse(
        stream,
        media_type=row.mime_type,
        headers={
            "Content-Disposition": attachments.content_disposition(
                row.file_name, inline=inline
            ),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.post(
    "/attachments/{attachment_id}/editor-session", response_model=EditorSession
)
def open_in_editor_endpoint(
    attachment_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Open a Word or Excel attachment in the live editor."""
    return live_docs.start_session(
        db,
        attachment_id=attachment_id,
        company_id=company_id,
        user_id=current_user.user_id,
    )


@router.get("/attachments/{attachment_id}/versions", response_model=AttachmentHistory)
def list_attachment_versions_endpoint(
    attachment_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Every saved copy of a live-edited attachment, newest first."""
    return live_docs.list_versions(
        db,
        attachment_id=attachment_id,
        company_id=company_id,
        user_id=current_user.user_id,
    )


@router.get(
    "/attachments/{attachment_id}/versions/{version_no}/changes",
    response_model=VersionChanges,
)
def attachment_version_changes_endpoint(
    attachment_id: UUID,
    version_no: int,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """What one version removed and added, compared with the one before."""
    return live_docs.version_changes(
        db,
        attachment_id=attachment_id,
        version_no=version_no,
        company_id=company_id,
        user_id=current_user.user_id,
    )


@router.post(
    "/attachments/{attachment_id}/versions/{version_no}/restore",
    response_model=AttachmentHistory,
)
def restore_attachment_version_endpoint(
    attachment_id: UUID,
    version_no: int,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Make an earlier copy the newest version. Nothing is removed."""
    return live_docs.restore_version(
        db,
        attachment_id=attachment_id,
        version_no=version_no,
        company_id=company_id,
        user_id=current_user.user_id,
    )


# The next three are called by the editor's server, never by a browser: it
# shows the pass from ``editor-session`` instead of a Kamilora sign-in.


@router.get("/wopi/files/{attachment_id}", include_in_schema=False)
def wopi_file_info_endpoint(
    attachment_id: UUID, db: DbSession, access_token: str = Query(...)
):
    return live_docs.wopi_file_info(db, attachment_id=attachment_id, token=access_token)


@router.get("/wopi/files/{attachment_id}/contents", include_in_schema=False)
def wopi_read_endpoint(
    attachment_id: UUID, db: DbSession, access_token: str = Query(...)
):
    stream = live_docs.wopi_read(db, attachment_id=attachment_id, token=access_token)
    return StreamingResponse(stream, media_type="application/octet-stream")


@router.post("/wopi/files/{attachment_id}/contents", include_in_schema=False)
def wopi_save_endpoint(
    attachment_id: UUID,
    db: DbSession,
    access_token: str = Query(...),
    data: bytes = Body(default=b"", media_type="application/octet-stream"),
    last_save: str | None = Header(default=None, alias="X-COOL-WOPI-IsExitSave"),
):
    return live_docs.wopi_save(
        db,
        attachment_id=attachment_id,
        token=access_token,
        data=data,
        last_save=(last_save or "").lower() == "true",
    )


@router.get("/channels/{channel_id}/files", response_model=Page[AttachmentResponse])
def list_channel_files_endpoint(
    channel_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    q: str | None = Query(default=None, max_length=200),
    sort: str | None = Query(default=None),
):
    query = attachments.list_channel_files(
        db,
        channel_id=channel_id,
        company_id=company_id,
        user_id=current_user.user_id,
        q=q,
        sort=sort,
    )
    return paginate_query(
        db, query, transformer=lambda rows: attachments.file_page_items(db, rows)
    )


# ── Reactions (ADR 0001 D3) ───────────────────────────────────────────────────


@router.get("/reactions/emoji", response_model=list[str])
def list_reaction_emoji_endpoint(_current_user: CurrentUser):
    return list(REACTION_EMOJI)


@router.post(
    "/channels/{channel_id}/messages/{message_id}/reactions",
    response_model=list[ReactionSummary],
)
def toggle_reaction_endpoint(
    channel_id: UUID,
    message_id: UUID,
    data: ReactionToggle,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return reactions.toggle_reaction(
        db,
        channel_id=channel_id,
        message_id=message_id,
        company_id=company_id,
        user_id=current_user.user_id,
        emoji=data.emoji,
    )


# ── Threads (ADR 0001 D4) ─────────────────────────────────────────────────────


@router.get("/threads", response_model=list[ThreadSummary])
def list_followed_threads_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    limit: int = Query(default=threads.FOLLOWED_THREADS_LIMIT, ge=1, le=100),
):
    """Threads you follow, newest reply first, read or not."""
    return threads.followed_threads(
        db, user_id=current_user.user_id, company_id=company_id, limit=limit
    )


@router.get("/channels/{channel_id}/threads/{root_id}", response_model=ThreadResponse)
def get_thread_endpoint(
    channel_id: UUID,
    root_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    before: datetime | None = Query(default=None),
    before_id: UUID | None = Query(default=None),
    limit: int = Query(default=threads.THREAD_PAGE_SIZE, ge=1, le=200),
):
    return threads.list_thread(
        db,
        channel_id=channel_id,
        root_id=root_id,
        company_id=company_id,
        user_id=current_user.user_id,
        before=before,
        before_id=before_id,
        limit=limit,
    )


@router.post(
    "/channels/{channel_id}/threads/{root_id}/follow",
    status_code=status.HTTP_204_NO_CONTENT,
)
def follow_thread_endpoint(
    channel_id: UUID,
    root_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    threads.set_following(
        db,
        channel_id=channel_id,
        root_id=root_id,
        company_id=company_id,
        user_id=current_user.user_id,
        following=True,
    )


@router.delete(
    "/channels/{channel_id}/threads/{root_id}/follow",
    status_code=status.HTTP_204_NO_CONTENT,
)
def unfollow_thread_endpoint(
    channel_id: UUID,
    root_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    threads.set_following(
        db,
        channel_id=channel_id,
        root_id=root_id,
        company_id=company_id,
        user_id=current_user.user_id,
        following=False,
    )


@router.post(
    "/channels/{channel_id}/threads/{root_id}/read",
    status_code=status.HTTP_204_NO_CONTENT,
)
def mark_thread_read_endpoint(
    channel_id: UUID,
    root_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    threads.mark_thread_read(
        db,
        channel_id=channel_id,
        root_id=root_id,
        company_id=company_id,
        user_id=current_user.user_id,
    )


# ── Typing (ADR 0001 D5) ──────────────────────────────────────────────────────


@router.post("/channels/{channel_id}/typing", status_code=status.HTTP_204_NO_CONTENT)
def typing_endpoint(
    channel_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    thread_root_id: UUID | None = Query(default=None),
):
    typing_indicator.signal_typing(
        db,
        channel_id=channel_id,
        company_id=company_id,
        user_id=current_user.user_id,
        thread_root_id=thread_root_id,
    )


# ── Chat state + personal settings (ADR 0001 D6) ─────────────────────────────


@router.put("/channels/{channel_id}/mute", response_model=ChannelSummary)
def mute_channel_endpoint(
    channel_id: UUID,
    data: MuteRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return preferences.set_muted(
        db,
        channel_id=channel_id,
        company_id=company_id,
        user_id=current_user.user_id,
        muted=data.muted,
    )


@router.put("/channels/{channel_id}/pin", response_model=ChannelSummary)
def pin_channel_endpoint(
    channel_id: UUID,
    data: PinChatRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return preferences.set_pinned(
        db,
        channel_id=channel_id,
        company_id=company_id,
        user_id=current_user.user_id,
        pinned=data.pinned,
    )


@router.put("/channels/{channel_id}/draft", status_code=status.HTTP_204_NO_CONTENT)
def save_draft_endpoint(
    channel_id: UUID,
    data: DraftRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    preferences.save_draft(
        db,
        channel_id=channel_id,
        company_id=company_id,
        user_id=current_user.user_id,
        body=data.body,
    )


@router.get("/drafts", response_model=list[DraftItem])
def list_drafts_endpoint(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
):
    return preferences.list_drafts(
        db, company_id=company_id, user_id=current_user.user_id
    )


@router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
def read_all_endpoint(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
):
    preferences.mark_all_read(db, company_id=company_id, user_id=current_user.user_id)


@router.get("/settings/me", response_model=UserSettingsResponse)
def get_my_settings_endpoint(db: DbSession, current_user: CurrentUser):
    return preferences.get_user_settings(db, user_id=current_user.user_id)


@router.patch("/settings/me", response_model=UserSettingsResponse)
def update_my_settings_endpoint(
    data: UserSettingsUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return preferences.update_user_settings(
        db, user_id=current_user.user_id, company_id=company_id, payload=data
    )


# ── Pinned messages (ADR 0001 D7) ─────────────────────────────────────────────


@router.get("/channels/{channel_id}/pins", response_model=list[ChannelMessageResponse])
def list_pins_endpoint(
    channel_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return pins.list_pinned(
        db, channel_id=channel_id, company_id=company_id, user_id=current_user.user_id
    )


@router.post(
    "/channels/{channel_id}/messages/{message_id}/pin",
    response_model=ChannelMessageResponse,
)
def pin_message_endpoint(
    channel_id: UUID,
    message_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return pins.pin_message(
        db,
        channel_id=channel_id,
        message_id=message_id,
        company_id=company_id,
        user_id=current_user.user_id,
    )


@router.delete(
    "/channels/{channel_id}/messages/{message_id}/pin",
    response_model=ChannelMessageResponse,
)
def unpin_message_endpoint(
    channel_id: UUID,
    message_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return pins.unpin_message(
        db,
        channel_id=channel_id,
        message_id=message_id,
        company_id=company_id,
        user_id=current_user.user_id,
    )


# ── Search across all chats (ADR 0001 D8) ─────────────────────────────────────


@router.get("/search", response_model=Page[SearchHit])
def search_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    q: str = Query(..., min_length=1, max_length=200),
    channel_id: UUID | None = Query(default=None),
    author_id: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    has_file: bool | None = Query(default=None),
):
    query = search.search_query(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        q=q,
        channel_id=channel_id,
        author_id=author_id,
        date_from=date_from,
        date_to=date_to,
        has_file=has_file,
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: search.hits(
            db, user_id=current_user.user_id, rows=rows
        ),
    )


# ── Record cards + sharing (ADR 0001 D9) ──────────────────────────────────────


@router.post("/records/resolve", response_model=list[RecordCard])
def resolve_records_endpoint(
    data: ResolveRecordsRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return record_links.resolve_cards(
        db, company_id=company_id, user_id=current_user.user_id, refs=data.refs
    )


@router.get("/share/check", response_model=ShareCheckResponse)
def check_share_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    channel_id: UUID,
    res_id: UUID,
    res_model: str = Query(min_length=1, max_length=64),
):
    """Whether everyone in the chat could open the record, asked by the share
    dialog as soon as a chat is picked; the share refuses the same way."""
    return services.check_share(
        db,
        channel_id=channel_id,
        user_id=current_user.user_id,
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
    )


@router.post(
    "/share",
    response_model=ChannelMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
def share_record_endpoint(
    data: ShareRecordRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.share_record(
        db,
        channel_id=data.channel_id,
        user_id=current_user.user_id,
        company_id=company_id,
        res_model=data.res_model,
        res_id=data.res_id,
        comment=data.comment,
    )


# ── Record channels (ADR 0001 D11) ────────────────────────────────────────────


@router.post("/linked-channels", response_model=ChannelDetail)
def open_linked_channel_endpoint(
    data: OpenLinkedChannelRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return linked_channels.open_linked_channel(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        res_model=data.res_model,
        res_id=data.res_id,
    )


# ── Module feeds (ADR 0001 D10) ───────────────────────────────────────────────


@router.get("/feeds", response_model=list[FeedInfo])
def list_feeds_endpoint(db: DbSession, current_user: CurrentUser):
    return feeds.list_feeds(db, user_id=current_user.user_id)


@router.get("/channels/{channel_id}/feeds", response_model=list[ChannelFeedItem])
def list_channel_feeds_endpoint(
    channel_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return feeds.list_channel_feeds(
        db, channel_id=channel_id, company_id=company_id, user_id=current_user.user_id
    )


@router.post("/channels/{channel_id}/feeds", response_model=list[ChannelFeedItem])
def subscribe_feed_endpoint(
    channel_id: UUID,
    data: FeedSubscribeRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return feeds.subscribe(
        db,
        channel_id=channel_id,
        company_id=company_id,
        user_id=current_user.user_id,
        key=data.key,
    )


@router.delete(
    "/channels/{channel_id}/feeds/{key}", response_model=list[ChannelFeedItem]
)
def unsubscribe_feed_endpoint(
    channel_id: UUID,
    key: str,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return feeds.unsubscribe(
        db,
        channel_id=channel_id,
        company_id=company_id,
        user_id=current_user.user_id,
        key=key,
    )


# ── Compliance: revisions + legal hold (ADR 0001 D1) ─────────────────────────

_audit = require_permission("synapse", ["audit"])


@router.get(
    "/channels/{channel_id}/messages/{message_id}/revisions",
    response_model=list[MessageRevisionResponse],
)
def list_revisions_endpoint(
    channel_id: UUID,
    message_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: TokenData = Depends(_audit),
):
    return revisions.list_revisions(
        db, channel_id=channel_id, message_id=message_id, company_id=company_id
    )


@router.post(
    "/channels/{channel_id}/legal-hold",
    response_model=LegalHoldInfo,
    status_code=status.HTTP_201_CREATED,
)
def place_legal_hold_endpoint(
    channel_id: UUID,
    data: LegalHoldRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: TokenData = Depends(_audit),
):
    return legal_hold.place_hold(
        db,
        channel_id=channel_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=data.reason,
    )


# POST, not DELETE: releasing needs a reason in the body, and DELETE bodies are
# dropped by some proxies.
@router.post(
    "/channels/{channel_id}/legal-hold/release",
    status_code=status.HTTP_204_NO_CONTENT,
)
def release_legal_hold_endpoint(
    channel_id: UUID,
    data: LegalHoldRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: TokenData = Depends(_audit),
):
    legal_hold.release_hold(
        db,
        channel_id=channel_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=data.reason,
    )


@router.get(
    "/channels/{channel_id}/legal-hold/events", response_model=list[HoldEventItem]
)
def list_hold_events_endpoint(
    channel_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: TokenData = Depends(_audit),
):
    return legal_hold.list_hold_events(db, channel_id=channel_id, company_id=company_id)


@router.get("/settings/legal-holds", response_model=list[HeldChannelItem])
def list_legal_holds_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: TokenData = Depends(_audit),
):
    return legal_hold.list_held_channels(db, company_id=company_id)


# ── Settings ──────────────────────────────────────────────────────────────────


@router.get("/settings/admin", response_model=AdminSettingsResponse)
def get_admin_settings_endpoint(
    db: DbSession, company_id: CurrentCompany, _=Depends(require_admin)
):
    """Everything an administrator sets up for Synapse — Settings → Technical."""
    return services.get_admin_settings(db, company_id)


@router.patch("/settings/admin", response_model=AdminSettingsResponse)
def update_admin_settings_endpoint(
    data: AdminSettingsUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_admin),
):
    return services.update_admin_settings(db, company_id, data)


@router.get("/features", response_model=SynapseFeatures)
def features_endpoint(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
):
    return SynapseFeatures(
        ai_catchup=catchup.catchup_enabled_for(
            db, company_id=company_id, user_id=current_user.user_id
        )
    )


# ── AI catch-up (ADR 0001 D12) ────────────────────────────────────────────────


@router.post(
    "/channels/{channel_id}/catch-up",
    response_model=CatchupStarted,
    status_code=status.HTTP_202_ACCEPTED,
)
def catchup_endpoint(
    channel_id: UUID,
    data: CatchupRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Summarise what you haven't read here; the answer streams over SSE."""
    return catchup.start_catchup(
        db,
        channel_id=channel_id,
        company_id=company_id,
        user_id=current_user.user_id,
        since=data.since,
    )


@router.get("/settings/retention", response_model=RetentionSettingsResponse)
def get_retention_settings_endpoint(
    db: DbSession, _current_user: CurrentUser, company_id: CurrentCompany
):
    return services.get_retention_settings(db, company_id)


@router.patch("/settings/retention", response_model=RetentionSettingsResponse)
def update_retention_settings_endpoint(
    data: RetentionSettingsUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_admin),
):
    return services.update_retention_settings(
        db, company_id, days=data.message_retention_days
    )


@router.get("/settings/reminders", response_model=ReminderSettingsResponse)
def get_reminder_settings_endpoint(
    db: DbSession, _current_user: CurrentUser, company_id: CurrentCompany
):
    return services.get_reminder_settings(db, company_id)


@router.patch("/settings/reminders", response_model=ReminderSettingsResponse)
def update_reminder_settings_endpoint(
    data: ReminderSettingsUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_admin),
):
    return services.update_reminder_settings(
        db, company_id, minutes=data.reply_reminder_minutes
    )
