from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from api.v1.auth.dependencies import require_permission
from core.config import config
from core.dependencies import CurrentCompany, CurrentUser, DbSession
from core.validators import field_error

from . import services
from .schemas import (
    AssistantContext,
    AssistantSettings,
    AssistantSettingsUpdate,
    ConversationCreate,
    ConversationDetail,
    ConversationListItem,
    ConversationUpdate,
    DigestResponse,
    DraftCreate,
    DraftResponse,
    DraftStarted,
    MemoryCreate,
    MemoryResponse,
    MessageAccepted,
    MessageCreate,
    PendingActionResponse,
    PreferencesResponse,
    PreferencesUpdate,
    ProviderInfo,
    RecordCheckResponse,
    UsageReport,
)
from .sse import router as sse_router

router = APIRouter()
router.include_router(sse_router)

require_ai_read = require_permission("ai_assistant", ["read"])
require_ai_create = require_permission("ai_assistant", ["create"])


# ── Providers ────────────────────────────────────────────────────────────────


@router.get(
    "/providers",
    response_model=list[ProviderInfo],
    dependencies=[Depends(require_ai_read)],
)
async def list_providers_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return await services.providers_with_health()


# ── Company model choice (administrators) ────────────────────────────────────


@router.get(
    "/settings",
    response_model=AssistantSettings,
    dependencies=[Depends(require_permission("ai_assistant", ["manage_config"]))],
)
async def get_settings_endpoint(db: DbSession, company_id: CurrentCompany):
    """Settings → Technical → AI Assistant: the model the company uses."""
    return await services.get_assistant_settings(db, company_id=company_id)


@router.put(
    "/settings",
    response_model=AssistantSettings,
    dependencies=[Depends(require_permission("ai_assistant", ["manage_config"]))],
)
async def update_settings_endpoint(
    data: AssistantSettingsUpdate, db: DbSession, company_id: CurrentCompany
):
    """Choose the model every conversation in the company uses (null = the
    deployment default). Users have no choice of their own."""
    return await services.update_assistant_settings(
        db, company_id=company_id, data=data
    )


# ── Admin usage (manage_config) ──────────────────────────────────────────────

require_ai_manage_config = require_permission("ai_assistant", ["manage_config"])


@router.get(
    "/usage",
    response_model=UsageReport,
    dependencies=[Depends(require_ai_manage_config)],
)
def usage_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
):
    """Company-wide assistant usage: turns, tokens, tool calls (incl. denials),
    per user and per provider. Defaults to the last 30 days."""
    from datetime import UTC, datetime, time, timedelta

    # CB-01: an inverted range is a field error under "To", not an empty report.
    if date_from and date_to and date_to < date_from:
        raise field_error("date_to", "To date must be on or after From date.")
    end = (
        datetime.combine(date_to, time.max, tzinfo=UTC)
        if date_to
        else datetime.now(UTC)
    )
    start = (
        datetime.combine(date_from, time.min, tzinfo=UTC)
        if date_from
        else end - timedelta(days=30)
    )
    return services.get_usage_report(
        db, company_id=company_id, date_from=start, date_to=end
    )


# ── Conversations ────────────────────────────────────────────────────────────


@router.post(
    "/conversations",
    response_model=ConversationListItem,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_ai_create)],
)
def create_conversation_endpoint(
    data: ConversationCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.create_conversation(
        db, data, company_id=company_id, user_id=current_user.user_id
    )


@router.get(
    "/conversations",
    response_model=Page[ConversationListItem],
    dependencies=[Depends(require_ai_read)],
)
def list_conversations_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    include_archived: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=200),
):
    return paginate_query(
        services.list_conversations_query(
            db,
            company_id=company_id,
            user_id=current_user.user_id,
            include_archived=include_archived,
            search=q,
        )
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetail,
    dependencies=[Depends(require_ai_read)],
)
def get_conversation_endpoint(
    conversation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    conversation = services.get_conversation_detail(
        db, conversation_id, company_id=company_id, user_id=current_user.user_id
    )
    detail = ConversationDetail.model_validate(conversation)
    detail.pending_actions = [
        PendingActionResponse.model_validate(a)
        for a in services.list_open_pending_actions(
            db, conversation_id, company_id=company_id, user_id=current_user.user_id
        )
    ]
    return detail


@router.patch(
    "/conversations/{conversation_id}",
    response_model=ConversationListItem,
    dependencies=[Depends(require_ai_create)],
)
def update_conversation_endpoint(
    conversation_id: UUID,
    data: ConversationUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.update_conversation(
        db, conversation_id, data, company_id=company_id, user_id=current_user.user_id
    )


# ── Messages ─────────────────────────────────────────────────────────────────


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_ai_create)],
)
def send_message_endpoint(
    conversation_id: UUID,
    data: MessageCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Persist the user message and enqueue the turn on the `ai` queue (202).

    Progress streams over GET /ai_assistant/events/stream; the client refetches
    the conversation on `message_completed` / `turn_error`.
    """
    if not config.FEATURE_AI_ASSISTANT:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="The AI Assistant is not enabled on this deployment",
        )
    conversation = services.get_owned_conversation(
        db, conversation_id, company_id=company_id, user_id=current_user.user_id
    )
    if conversation.archived_at is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This conversation is archived — unarchive it to continue",
        )
    if services.has_open_pending_action(db, conversation_id, company_id=company_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Approve or reject the pending action before continuing",
        )
    if not services.check_and_count_daily_turn(current_user.user_id):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily assistant limit reached — try again tomorrow",
        )
    if not services.acquire_turn_lock(conversation_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="The assistant is still answering — wait for it to finish",
        )
    message = services.add_user_message(
        db, conversation, data.content, page_path=data.page_path
    )

    from .tasks import run_turn  # local import — keeps module import light

    run_turn.delay(
        conversation_id=str(conversation_id),
        message_id=str(message.id),
        user_id=str(current_user.user_id),
        company_id=str(company_id),
    )
    return MessageAccepted(conversation_id=conversation_id, message_id=message.id)


@router.get(
    "/context",
    response_model=AssistantContext,
    dependencies=[Depends(require_ai_read)],
)
def assistant_context_endpoint(
    db: DbSession,
    current_user: CurrentUser,
    path: str | None = Query(default=None, max_length=512),
):
    """The page the user is on as the assistant understands it, starter
    questions for it, and the areas this user has no access to."""
    return services.assistant_context(db, user_id=current_user.user_id, path=path)


@router.get(
    "/digest",
    response_model=DigestResponse,
    dependencies=[Depends(require_ai_read)],
)
def digest_endpoint(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
):
    """What needs the signed-in user's attention today, from the registers
    they can open (counts only; see digest.py)."""
    return services.get_digest(db, user_id=current_user.user_id, company_id=company_id)


@router.get(
    "/preferences",
    response_model=PreferencesResponse,
    dependencies=[Depends(require_ai_read)],
)
def get_preferences_endpoint(db: DbSession, current_user: CurrentUser):
    return services.get_preferences(db, user_id=current_user.user_id)


@router.patch(
    "/preferences",
    response_model=PreferencesResponse,
    dependencies=[Depends(require_ai_read)],
)
def update_preferences_endpoint(
    data: PreferencesUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """The signed-in user's own assistant settings (the morning email)."""
    return services.update_preferences(
        db, user_id=current_user.user_id, company_id=company_id, data=data
    )


@router.post(
    "/drafts",
    response_model=DraftStarted,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_ai_create)],
)
def start_draft_endpoint(data: DraftCreate, current_user: CurrentUser):
    """Draft one form field's text on the ``ai`` queue (202); poll
    GET /drafts/{id}. Counts toward the daily assistant limit."""
    if not config.FEATURE_AI_ASSISTANT:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="The AI Assistant is not enabled on this deployment",
        )
    if not services.check_and_count_daily_turn(current_user.user_id):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily assistant limit reached — try again tomorrow",
        )
    from .drafting import new_draft
    from .tasks import draft_text

    draft_id = new_draft(current_user.user_id)
    draft_text.delay(
        draft_id=draft_id,
        user_id=str(current_user.user_id),
        payload=data.model_dump(),
    )
    return DraftStarted(draft_id=draft_id)


@router.get(
    "/drafts/{draft_id}",
    response_model=DraftResponse,
    dependencies=[Depends(require_ai_read)],
)
def get_draft_endpoint(draft_id: UUID, current_user: CurrentUser):
    """A draft's state; only its requester can read it (404 otherwise)."""
    from .drafting import load

    draft = load(str(draft_id))
    if draft is None or draft.get("user_id") != str(current_user.user_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Draft not found")
    return DraftResponse(
        status=draft["status"], text=draft.get("text"), error=draft.get("error")
    )


@router.get(
    "/record-check",
    response_model=RecordCheckResponse,
    dependencies=[Depends(require_ai_read)],
)
def record_check_endpoint(
    db: DbSession,
    current_user: CurrentUser,
    module: str = Query(min_length=1, max_length=64),
    entity: str = Query(min_length=1, max_length=64),
    record_id: str = Query(min_length=1, max_length=128),
):
    """Deterministic pre-sign checks on one record (the signature dialog's
    "Check for gaps"). Advisory only — it never blocks a signature."""
    return services.record_check(
        db,
        user_id=current_user.user_id,
        module=module,
        entity=entity,
        record_id=record_id,
    )


@router.get(
    "/memories",
    response_model=list[MemoryResponse],
    dependencies=[Depends(require_ai_read)],
)
def list_memories_endpoint(db: DbSession, current_user: CurrentUser):
    """The notes the signed-in user asked the assistant to remember."""
    return services.list_memories(db, user_id=current_user.user_id)


@router.post(
    "/memories",
    response_model=MemoryResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_ai_create)],
)
def add_memory_endpoint(
    data: MemoryCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return services.add_memory(
        db, user_id=current_user.user_id, company_id=company_id, text=data.text
    )


@router.delete(
    "/memories/{memory_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_ai_read)],
)
def delete_memory_endpoint(memory_id: UUID, db: DbSession, current_user: CurrentUser):
    """Users delete only their own notes (404 for anyone else's)."""
    services.delete_memory(db, user_id=current_user.user_id, memory_id=memory_id)


# ── Pending actions ──────────────────────────────────────────────────────────


@router.get(
    "/pending-actions",
    response_model=list[PendingActionResponse],
    dependencies=[Depends(require_ai_read)],
)
def list_pending_actions_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Every action waiting for the signed-in user's approval, across their
    conversations, oldest first — the approvals inbox."""
    return services.pending_actions_inbox(
        db, company_id=company_id, user_id=current_user.user_id
    )


def _decide_and_enqueue(
    db,
    action_id: UUID,
    *,
    company_id: UUID,
    user_id: UUID,
    approve: bool,
) -> PendingActionResponse:
    action = services.decide_pending_action(
        db, action_id, company_id=company_id, user_id=user_id, approve=approve
    )
    from .tasks import resolve_pending_action

    resolve_pending_action.delay(action_id=str(action.id), user_id=str(user_id))
    return PendingActionResponse.model_validate(action)


@router.post(
    "/pending-actions/{action_id}/approve",
    response_model=PendingActionResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_ai_create)],
)
def approve_pending_action_endpoint(
    action_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Owner-only. Execution runs on the `ai` queue with the FROZEN arguments
    and a fresh permission check; the result streams over SSE like any turn."""
    return _decide_and_enqueue(
        db, action_id, company_id=company_id, user_id=current_user.user_id, approve=True
    )


@router.post(
    "/pending-actions/{action_id}/reject",
    response_model=PendingActionResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_ai_create)],
)
def reject_pending_action_endpoint(
    action_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Nothing executes; the assistant is resumed with a 'user declined'
    result so it acknowledges instead of leaving the thread hanging."""
    return _decide_and_enqueue(
        db,
        action_id,
        company_id=company_id,
        user_id=current_user.user_id,
        approve=False,
    )
