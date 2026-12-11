"""Conversation CRUD + the small Redis guards around the message endpoint.

House conventions: every function takes keyword-only ``company_id`` and filters
on it; ownership (``user_id``) is additionally enforced here because a
conversation is personal — unlike most ERP records, a colleague in the same
company must NOT see it.
"""

from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast
from uuid import UUID

if TYPE_CHECKING:
    from .llm.types import ChatMessage

from fastapi import HTTPException, status
from sqlalchemy.orm import Session, selectinload

from core.cache import get_redis
from core.config import config
from core.loggers import logger
from core.search import ilike_any

from .models import (
    AICompanySettings,
    AIConversation,
    AIMessage,
    AIPendingAction,
    AIUserMemory,
    AIUserPreference,
    MessageRole,
    PendingActionStatus,
)
from .schemas import (
    PROVIDER_IDS,
    AssistantContext,
    AssistantSettings,
    AssistantSettingsUpdate,
    ConversationCreate,
    ConversationUpdate,
    DigestItemResponse,
    DigestResponse,
    PageInfo,
    PendingActionResponse,
    PreferencesResponse,
    PreferencesUpdate,
    ProviderInfo,
    RecordCheckResponse,
)

# ── Providers ────────────────────────────────────────────────────────────────


def available_providers() -> list[ProviderInfo]:
    """Which providers this deployment could route to, from config alone.

    "Available" means configured (key/URL present), not proven reachable —
    live probes land with the provider layer in Phase 2 and will fill
    ``healthy``. Ollama counts as available when a base URL is set because it
    needs no key; whether the container is actually up is a health question.
    """
    infos = [
        ProviderInfo(
            id="ollama",
            label="Ollama (local)",
            model=config.OLLAMA_MODEL,
            available=bool(config.OLLAMA_BASE_URL),
        ),
        ProviderInfo(
            id="anthropic",
            label="Anthropic Claude",
            model=config.ANTHROPIC_MODEL,
            available=bool(config.ANTHROPIC_API_KEY),
        ),
        ProviderInfo(
            id="openai",
            label="OpenAI",
            model=config.OPENAI_MODEL,
            available=bool(config.OPENAI_API_KEY),
        ),
        ProviderInfo(
            id="gemini",
            label="Google Gemini",
            model=config.GEMINI_MODEL,
            available=bool(config.GEMINI_API_KEY),
        ),
    ]
    for info in infos:
        info.is_default = info.id == config.AI_PROVIDER
    return infos


PROVIDER_HEALTH_KEY = "ai:provider_health"
PROVIDER_HEALTH_TTL = 60  # seconds — health is a dashboard hint, not a gate
_PROBE_TIMEOUT = 5.0  # per provider; the UI must not hang on a dead vendor


async def providers_with_health() -> list[ProviderInfo]:
    """available_providers() plus a live `healthy` verdict per configured
    provider, probed concurrently and cached briefly in Redis so an open
    provider menu doesn't hammer four vendors. Fail-open everywhere: no Redis
    means probe-per-request; a probe timeout means healthy=False, never a 500.
    """
    import asyncio
    import json as _json

    from .llm.base import ProviderNotConfigured
    from .llm.factory import get_provider

    infos = available_providers()

    cached: dict[str, bool] | None = None
    try:
        raw = get_redis().get(PROVIDER_HEALTH_KEY)
        cached = _json.loads(raw) if raw else None
    except Exception as exc:
        logger.warning("Redis provider-health read failed: %s", exc)

    if cached is None:

        async def probe_one(provider_id: str) -> tuple[str, bool]:
            try:
                provider = get_provider(provider_id)
            except ProviderNotConfigured:
                return provider_id, False
            try:
                capabilities = await asyncio.wait_for(
                    provider.probe(), timeout=_PROBE_TIMEOUT
                )
                return provider_id, capabilities.reachable
            except Exception:
                return provider_id, False
            finally:
                await provider.aclose()

        results = await asyncio.gather(
            *(probe_one(info.id) for info in infos if info.available)
        )
        cached = dict(results)
        try:
            get_redis().setex(
                PROVIDER_HEALTH_KEY, PROVIDER_HEALTH_TTL, _json.dumps(cached)
            )
        except Exception as exc:
            logger.warning("Redis provider-health write failed: %s", exc)

    for info in infos:
        info.healthy = cached.get(info.id) if info.available else None
    return infos


def _validate_provider(provider: str | None) -> None:
    if provider is None:
        return
    if provider not in PROVIDER_IDS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown provider '{provider}'. Valid: {', '.join(PROVIDER_IDS)}",
        )
    if not any(p.id == provider and p.available for p in available_providers()):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Provider '{provider}' is not configured on this deployment",
        )


# ── Company model choice (Settings → Technical → AI Assistant) ─────────────


def _company_settings(db: Session, company_id: UUID) -> AICompanySettings | None:
    return (
        db.query(AICompanySettings)
        .filter(AICompanySettings.company_id == company_id)
        .first()
    )


def company_provider(db: Session, company_id: UUID) -> str | None:
    """The provider the company's administrator chose, while it is still
    configured on this deployment; otherwise None (the deployment default
    and its fallbacks). Users never choose — every turn asks this."""
    settings = _company_settings(db, company_id)
    provider = settings.provider if settings else None
    if provider and any(
        p.id == provider and p.available for p in available_providers()
    ):
        return provider
    return None


async def get_assistant_settings(db: Session, *, company_id: UUID) -> AssistantSettings:
    settings = _company_settings(db, company_id)
    return AssistantSettings(
        provider=settings.provider if settings else None,
        default_provider=config.AI_PROVIDER,
        providers=await providers_with_health(),
    )


async def update_assistant_settings(
    db: Session, *, company_id: UUID, data: AssistantSettingsUpdate
) -> AssistantSettings:
    _validate_provider(data.provider)
    settings = _company_settings(db, company_id)
    if settings is None:
        settings = AICompanySettings(company_id=company_id)
        db.add(settings)
    settings.provider = data.provider
    db.commit()
    return await get_assistant_settings(db, company_id=company_id)


# ── Conversation CRUD ────────────────────────────────────────────────────────


def create_conversation(
    db: Session, data: ConversationCreate, *, company_id: UUID, user_id: UUID
) -> AIConversation:
    conversation = AIConversation(
        company_id=company_id,
        user_id=user_id,
        title=data.title,
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


def list_conversations_query(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    include_archived: bool = False,
    search: str | None = None,
):
    """The caller's conversations, newest activity first, as a query for the
    paginator. ``search`` matches the title (``%``/``_`` literal — CB-15)."""
    query = db.query(AIConversation).filter(
        AIConversation.company_id == company_id,
        AIConversation.user_id == user_id,
    )
    if not include_archived:
        query = query.filter(AIConversation.archived_at.is_(None))
    match = ilike_any(search, AIConversation.title)
    if match is not None:
        query = query.filter(match)
    return query.order_by(
        AIConversation.updated_at.desc().nulls_last(), AIConversation.id
    )


def get_owned_conversation(
    db: Session, conversation_id: UUID, *, company_id: UUID, user_id: UUID
) -> AIConversation:
    """404 (not 403) when the conversation exists but belongs to someone else —
    a personal thread's existence is itself private."""
    conversation = (
        db.query(AIConversation)
        .filter(
            AIConversation.id == conversation_id,
            AIConversation.company_id == company_id,
            AIConversation.user_id == user_id,
        )
        .first()
    )
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    return conversation


def get_conversation_detail(
    db: Session, conversation_id: UUID, *, company_id: UUID, user_id: UUID
) -> AIConversation:
    conversation = (
        db.query(AIConversation)
        .options(selectinload(AIConversation.messages))
        .filter(
            AIConversation.id == conversation_id,
            AIConversation.company_id == company_id,
            AIConversation.user_id == user_id,
        )
        .first()
    )
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    return conversation


def list_open_pending_actions(
    db: Session, conversation_id: UUID, *, company_id: UUID, user_id: UUID
) -> list[AIPendingAction]:
    return (
        db.query(AIPendingAction)
        .filter(
            AIPendingAction.conversation_id == conversation_id,
            AIPendingAction.company_id == company_id,
            AIPendingAction.user_id == user_id,
            AIPendingAction.status == PendingActionStatus.pending,
        )
        .order_by(AIPendingAction.created_at)
        .all()
    )


def list_user_pending_actions(
    db: Session, *, company_id: UUID, user_id: UUID
) -> list[AIPendingAction]:
    return (
        db.query(AIPendingAction)
        .filter(
            AIPendingAction.company_id == company_id,
            AIPendingAction.user_id == user_id,
            AIPendingAction.status == PendingActionStatus.pending,
        )
        .order_by(AIPendingAction.created_at)
        .all()
    )


def pending_actions_inbox(
    db: Session, *, company_id: UUID, user_id: UUID
) -> list[PendingActionResponse]:
    """``list_user_pending_actions`` with each action's conversation title."""
    actions = list_user_pending_actions(db, company_id=company_id, user_id=user_id)
    ids = {action.conversation_id for action in actions}
    titles = (
        dict(
            db.query(AIConversation.id, AIConversation.title)
            .filter(AIConversation.id.in_(ids))
            .all()
        )
        if ids
        else {}
    )
    return [
        PendingActionResponse.model_validate(action).model_copy(
            update={"conversation_title": titles.get(action.conversation_id)}
        )
        for action in actions
    ]


PENDING_ACTION_TTL_MINUTES = 30


def has_open_pending_action(
    db: Session, conversation_id: UUID, *, company_id: UUID
) -> bool:
    return (
        db.query(AIPendingAction.id)
        .filter(
            AIPendingAction.conversation_id == conversation_id,
            AIPendingAction.company_id == company_id,
            AIPendingAction.status == PendingActionStatus.pending,
        )
        .first()
        is not None
    )


def create_pending_action(
    db: Session,
    conversation: AIConversation,
    *,
    user_id: UUID | str,  # str from the Celery task's serialized args
    message_id: UUID | None,
    tool_name: str,
    tool_call_id: str,
    arguments: dict,
    preview: str,
    target_fingerprint: str | None = None,
) -> AIPendingAction:
    from datetime import timedelta

    action = AIPendingAction(
        company_id=conversation.company_id,
        conversation_id=conversation.id,
        message_id=message_id,
        user_id=user_id,
        tool_name=tool_name,
        tool_call_id=tool_call_id,
        arguments=arguments,
        preview=preview,
        target_fingerprint=target_fingerprint,
        status=PendingActionStatus.pending,
        expires_at=datetime.now(UTC) + timedelta(minutes=PENDING_ACTION_TTL_MINUTES),
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    return action


def decide_pending_action(
    db: Session, action_id: UUID, *, company_id: UUID, user_id: UUID, approve: bool
) -> AIPendingAction:
    """Owner-only compare-and-set pending → approved/rejected. Safe against a
    double click: the second request finds a non-pending status and 409s
    instead of enqueuing a second execution."""
    action = (
        db.query(AIPendingAction)
        .filter(
            AIPendingAction.id == action_id,
            AIPendingAction.company_id == company_id,
            AIPendingAction.user_id == user_id,
        )
        .first()
    )
    if action is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Action not found")
    if action.status != PendingActionStatus.pending:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"This action is already {action.status.value}",
        )
    now = datetime.now(UTC)
    if action.expires_at < now:
        action.status = PendingActionStatus.expired
        action.decided_at = now
        db.commit()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This action expired — ask the assistant again",
        )
    action.status = (
        PendingActionStatus.approved if approve else PendingActionStatus.rejected
    )
    action.decided_at = now
    db.commit()
    db.refresh(action)
    return action


def update_conversation(
    db: Session,
    conversation_id: UUID,
    data: ConversationUpdate,
    *,
    company_id: UUID,
    user_id: UUID,
) -> AIConversation:
    conversation = get_owned_conversation(
        db, conversation_id, company_id=company_id, user_id=user_id
    )
    payload = data.model_dump(exclude_unset=True)
    if "title" in payload:
        conversation.title = payload["title"]
    if "archived" in payload and payload["archived"] is not None:
        conversation.archived_at = datetime.now(UTC) if payload["archived"] else None
    db.commit()
    db.refresh(conversation)
    return conversation


def load_history_messages(
    db: Session, conversation_id: UUID, *, company_id: UUID
) -> list["ChatMessage"]:
    """The conversation so far, in the normalized dialect the loop speaks.

    Failed turns (error set, no content) are skipped — replaying an aborted
    assistant stub would teach the model that errors are normal replies — and
    so are tool messages whose owning assistant message was skipped, which
    would otherwise orphan a tool result at the start of the window."""
    from .llm.types import ChatMessage, ToolCall

    rows = (
        db.query(AIMessage)
        .filter(
            AIMessage.conversation_id == conversation_id,
            AIMessage.company_id == company_id,
        )
        .order_by(AIMessage.created_at)
        .all()
    )
    history: list[ChatMessage] = []
    skipping_tools_of_failed_turn = False
    for row in rows:
        if row.error and not row.content:
            skipping_tools_of_failed_turn = True
            continue
        if row.role == MessageRole.tool and skipping_tools_of_failed_turn:
            continue
        if row.role != MessageRole.tool:
            skipping_tools_of_failed_turn = False
        history.append(
            ChatMessage(
                role=row.role.value,
                content=row.content or "",
                tool_calls=[ToolCall.model_validate(c) for c in (row.tool_calls or [])],
                tool_call_id=row.tool_call_id,
            )
        )
    return _repair_unpaired_tool_calls(history)


def _repair_unpaired_tool_calls(history: list["ChatMessage"]) -> list["ChatMessage"]:
    """Every tool_use must have a tool_result or Anthropic 400s (and the rest
    mis-correlate). An unpaired call is a paused action whose approval expired
    or whose resume never ran — synthesize an honest result so the transcript
    stays valid. Pairing is by id, so a later-persisted real result (the
    resolve task writes it BEFORE continuing) is never duplicated."""
    from .llm.types import ChatMessage

    answered = {m.tool_call_id for m in history if m.role == "tool" and m.tool_call_id}
    repaired: list[ChatMessage] = []
    open_calls: list[tuple[str, str]] = []  # (id, name) awaiting results

    def flush_unanswered() -> None:
        for call_id, call_name in open_calls:
            if call_id not in answered:
                repaired.append(
                    ChatMessage(
                        role="tool",
                        content=(
                            "This action was never executed (the approval was "
                            "declined or expired). Propose it again if still wanted."
                        ),
                        tool_call_id=call_id,
                        tool_name=call_name,
                        is_error=True,
                    )
                )
        open_calls.clear()

    for message in history:
        if message.role != "tool":
            flush_unanswered()
        repaired.append(message)
        if message.role == "assistant" and message.tool_calls:
            open_calls = [(c.id, c.name) for c in message.tool_calls]
    flush_unanswered()
    return repaired


def persist_turn_messages(
    db: Session,
    conversation: AIConversation,
    new_messages: list["ChatMessage"],
    *,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
) -> list[AIMessage]:
    """Write this turn's normalized messages; usage and provenance land on the
    LAST ASSISTANT message (the one the client renders — on a paused turn,
    trailing rows may be synthetic tool results). Returns all rows in order."""
    rows: list[AIMessage] = []
    for message in new_messages:
        rows.append(
            AIMessage(
                company_id=conversation.company_id,
                conversation_id=conversation.id,
                role=MessageRole(message.role),
                content=message.content,
                tool_calls=(
                    [c.model_dump() for c in message.tool_calls]
                    if message.tool_calls
                    else None
                ),
                tool_call_id=message.tool_call_id,
            )
        )
    final = next(
        (row for row in reversed(rows) if row.role == MessageRole.assistant), rows[-1]
    )
    final.provider = provider or None
    final.model = model or None
    final.input_tokens = input_tokens
    final.output_tokens = output_tokens
    db.add_all(rows)
    db.commit()
    for row in rows:
        db.refresh(row)
    return rows


def maybe_set_title(db: Session, conversation: AIConversation, user_text: str) -> bool:
    """First turn names the thread — a cheap heuristic, not an LLM call."""
    if conversation.title:
        return False
    title = " ".join(user_text.split())[:60]
    conversation.title = title or None
    db.commit()
    return conversation.title is not None


def add_user_message(
    db: Session,
    conversation: AIConversation,
    content: str,
    *,
    page_path: str | None = None,
) -> AIMessage:
    message = AIMessage(
        company_id=conversation.company_id,
        conversation_id=conversation.id,
        role=MessageRole.user,
        content=content,
        page_context={"path": page_path} if page_path else None,
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    return message


def latest_page_path(db: Session, conversation_id: UUID) -> str | None:
    """The page the conversation's latest user message was sent from — what
    a pending action's continuation still refers to as "this record"."""
    context = (
        db.query(AIMessage.page_context)
        .filter(
            AIMessage.conversation_id == conversation_id,
            AIMessage.role == MessageRole.user,
        )
        .order_by(AIMessage.created_at.desc())
        .limit(1)
        .scalar()
    )
    path = (context or {}).get("path")
    return path if isinstance(path, str) else None


def assistant_context(
    db: Session, *, user_id: UUID, path: str | None
) -> AssistantContext:
    """What the chat shows above the composer for a user on ``path``: the
    page as the assistant understands it, starter questions, and the areas
    the user has no access to. Same rules the turn itself applies."""
    from .access import denied_areas, no_access_sentence
    from .page_context import resolve_page, suggestions
    from .tool_context import ToolPermissionError, build_tool_context

    try:
        ctx = build_tool_context(db, user_id=user_id, conversation_id=UUID(int=0))
    except ToolPermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=str(exc)) from None
    page = resolve_page(ctx, path)
    info = None
    if page is not None:
        notice = None
        if not page.accessible:
            notice = (
                f"The assistant can't look up {page.label} records for you."
                if page.granted
                else no_access_sentence(page.label)
            )
        info = PageInfo(
            module=page.module,
            label=page.label,
            accessible=page.accessible,
            entity=page.entity,
            entity_label=page.entity_label,
            record_id=page.record_id,
            report=page.report,
            notice=notice,
        )
    return AssistantContext(
        page=info,
        suggestions=suggestions(ctx, page),
        denied_areas=[area.label for area in denied_areas(ctx)],
    )


# ── Daily digest ─────────────────────────────────────────────────────────────

DIGEST_CACHE_SECONDS = 300


def _preference(db: Session, user_id: UUID) -> AIUserPreference | None:
    return (
        db.query(AIUserPreference).filter(AIUserPreference.user_id == user_id).first()
    )


def get_preferences(db: Session, *, user_id: UUID) -> PreferencesResponse:
    pref = _preference(db, user_id)
    return PreferencesResponse(
        daily_digest=bool(pref and pref.daily_digest),
        use_memory=pref.use_memory if pref is not None else True,
    )


def update_preferences(
    db: Session, *, user_id: UUID, company_id: UUID, data: PreferencesUpdate
) -> PreferencesResponse:
    pref = _preference(db, user_id)
    if pref is None:
        pref = AIUserPreference(user_id=user_id, company_id=company_id)
        db.add(pref)
    if data.daily_digest is not None:
        pref.daily_digest = data.daily_digest
    if data.use_memory is not None:
        pref.use_memory = data.use_memory
    db.commit()
    return get_preferences(db, user_id=user_id)


# ── Pre-sign check (the signature dialog's "Check for gaps") ───────────────


def record_check(
    db: Session, *, user_id: UUID, module: str, entity: str, record_id: str
) -> RecordCheckResponse:
    """Run get_record(check=true) through the ordinary executor — the same
    permission check and audit row as when the assistant does it — and
    return only the findings. Deterministic; no model involved."""
    import json

    from .tool_context import ToolPermissionError, build_tool_context
    from .tools import execute_tool

    try:
        ctx = build_tool_context(db, user_id=user_id, conversation_id=UUID(int=0))
    except ToolPermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=str(exc)) from None
    outcome = execute_tool(
        db,
        ctx,
        name="get_record",
        arguments={
            "module": module,
            "entity": entity,
            "record": record_id,
            "check": True,
        },
    )
    if outcome.status == "denied":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="You can't open this record."
        )
    if outcome.status != "ok":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="This record can't be checked automatically.",
        )
    findings = json.loads(outcome.content).get("checks", {}).get("findings", [])
    return RecordCheckResponse(findings=findings)


# ── Memory: notes the user asked the assistant to remember ────────────────


def list_memories(db: Session, *, user_id: UUID) -> list[AIUserMemory]:
    return (
        db.query(AIUserMemory)
        .filter(AIUserMemory.user_id == user_id)
        .order_by(AIUserMemory.created_at, AIUserMemory.id)
        .all()
    )


def add_memory(
    db: Session, *, user_id: UUID, company_id: UUID, text: str
) -> AIUserMemory:
    from core.validators import field_error

    from .models import MAX_MEMORY_NOTES

    existing = list_memories(db, user_id=user_id)
    if len(existing) >= MAX_MEMORY_NOTES:
        raise field_error(
            "text",
            f"You can keep up to {MAX_MEMORY_NOTES} notes — delete one first.",
        )
    clean = " ".join(text.split())
    if any(" ".join(m.text.split()).lower() == clean.lower() for m in existing):
        raise field_error("text", "The assistant already remembers this.")
    memory = AIUserMemory(user_id=user_id, company_id=company_id, text=clean)
    db.add(memory)
    db.commit()
    db.refresh(memory)
    return memory


def delete_memory(db: Session, *, user_id: UUID, memory_id: UUID) -> None:
    memory = (
        db.query(AIUserMemory)
        .filter(AIUserMemory.id == memory_id, AIUserMemory.user_id == user_id)
        .first()
    )
    if memory is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Note not found")
    db.delete(memory)
    db.commit()


def memories_for_prompt(db: Session, *, user_id: UUID) -> list[str]:
    """The notes a turn may use — none when the user switched memory off."""
    pref = _preference(db, user_id)
    if pref is not None and not pref.use_memory:
        return []
    return [m.text for m in list_memories(db, user_id=user_id)]


def get_digest(db: Session, *, user_id: UUID, company_id: UUID) -> DigestResponse:
    """Today's digest for the signed-in user, cached five minutes (each check
    is a route call) — counts can lag a change by that much."""
    import contextlib
    import json

    from core.email_settings import AI_DAILY_DIGEST, email_enabled
    from core.validators import company_today

    from .digest import build_digest
    from .tool_context import ToolPermissionError, build_tool_context

    today = company_today(db, company_id)
    key = f"ai:digest:{user_id}:{today.isoformat()}"
    items: list[dict] | None = None
    try:
        cached = get_redis().get(key)
        items = json.loads(cached) if cached else None
    except Exception:  # noqa: BLE001 — the cache is an optimisation only
        items = None
    if items is None:
        try:
            ctx = build_tool_context(db, user_id=user_id, conversation_id=UUID(int=0))
        except ToolPermissionError as exc:
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=str(exc)) from None
        items = [item.as_dict() for item in build_digest(db, ctx, today)]
        with contextlib.suppress(Exception):  # the cache is an optimisation
            get_redis().setex(key, DIGEST_CACHE_SECONDS, json.dumps(items))
    return DigestResponse(
        date=today,
        items=[DigestItemResponse(**item) for item in items],
        daily_digest_email=get_preferences(db, user_id=user_id).daily_digest,
        email_available=email_enabled(AI_DAILY_DIGEST, company_id, db=db),
    )


# ── Admin usage report (ai_assistant.manage_config) ─────────────────────────

MAX_USAGE_ROWS = 100


def get_usage_report(
    db: Session, *, company_id: UUID, date_from: datetime, date_to: datetime
) -> dict:
    """Aggregates from the two durable records: AIMessage (turns + tokens,
    attributed via the conversation's owner) and AIToolInvocation (tool calls,
    including permission denials — the number an admin actually wants to see).
    """
    from sqlalchemy import func

    from api.v1.user_profiles.models import UserProfile
    from api.v1.users.models import User

    from .models import AIToolInvocation

    turn_rows = (
        db.query(
            AIConversation.user_id,
            AIMessage.provider,
            func.count(AIMessage.id).label("turns"),
            func.coalesce(func.sum(AIMessage.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(AIMessage.output_tokens), 0).label("output_tokens"),
        )
        .join(AIConversation, AIMessage.conversation_id == AIConversation.id)
        .filter(
            AIMessage.company_id == company_id,
            AIMessage.role == MessageRole.assistant,
            AIMessage.created_at >= date_from,
            AIMessage.created_at <= date_to,
        )
        .group_by(AIConversation.user_id, AIMessage.provider)
        .all()
    )
    tool_rows = (
        db.query(
            AIToolInvocation.user_id,
            AIToolInvocation.status,
            func.count(AIToolInvocation.id).label("calls"),
        )
        .filter(
            AIToolInvocation.company_id == company_id,
            AIToolInvocation.created_at >= date_from,
            AIToolInvocation.created_at <= date_to,
        )
        .group_by(AIToolInvocation.user_id, AIToolInvocation.status)
        .all()
    )

    users: dict[UUID, dict] = {}
    providers: dict[str, dict] = {}
    for row in turn_rows:
        user = users.setdefault(
            row.user_id,
            {
                "user_id": row.user_id,
                "turns": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "tool_calls": 0,
                "denied_tool_calls": 0,
            },
        )
        user["turns"] += row.turns
        user["input_tokens"] += row.input_tokens
        user["output_tokens"] += row.output_tokens
        if row.provider:
            provider = providers.setdefault(
                row.provider,
                {
                    "provider": row.provider,
                    "turns": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                },
            )
            provider["turns"] += row.turns
            provider["input_tokens"] += row.input_tokens
            provider["output_tokens"] += row.output_tokens
    for row in tool_rows:
        user = users.setdefault(
            row.user_id,
            {
                "user_id": row.user_id,
                "turns": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "tool_calls": 0,
                "denied_tool_calls": 0,
            },
        )
        user["tool_calls"] += row.calls
        if row.status == "denied":
            user["denied_tool_calls"] += row.calls

    # Names/emails for the involved users only.
    if users:
        identities = (
            db.query(User.id, User.email, UserProfile.full_name)
            .outerjoin(UserProfile, UserProfile.user_id == User.id)
            .filter(User.id.in_(users.keys()))
            .all()
        )
        for identity in identities:
            users[identity.id]["email"] = identity.email
            users[identity.id]["name"] = identity.full_name or identity.email

    ranked = sorted(
        users.values(),
        key=lambda u: u["input_tokens"] + u["output_tokens"],
        reverse=True,
    )
    dropped = max(0, len(ranked) - MAX_USAGE_ROWS)
    totals = {
        "turns": sum(u["turns"] for u in users.values()),
        "input_tokens": sum(u["input_tokens"] for u in users.values()),
        "output_tokens": sum(u["output_tokens"] for u in users.values()),
        "tool_calls": sum(u["tool_calls"] for u in users.values()),
        "denied_tool_calls": sum(u["denied_tool_calls"] for u in users.values()),
    }
    return {
        "date_from": date_from,
        "date_to": date_to,
        "totals": totals,
        "users": ranked[:MAX_USAGE_ROWS],
        "users_omitted": dropped,
        "providers": sorted(providers.values(), key=lambda p: p["provider"]),
    }


# ── Redis guards for the message endpoint ────────────────────────────────────
# Both fail OPEN on Redis trouble, matching every cache helper in core/cache.py:
# a transient Redis outage must degrade to "no guard", never to "no assistant".

TURN_LOCK_KEY = "ai:turnlock:{conversation_id}"
TURN_LOCK_TTL = 300  # > the task's hard time limit, so a crash can't wedge a thread
DAILY_COUNT_KEY = "ai:turns:{user_id}:{day}"


def acquire_turn_lock(conversation_id: UUID | str) -> bool:
    """One in-flight turn per conversation. Released by the Celery task's
    `finally`; the TTL is the backstop for a worker that died mid-turn."""
    try:
        return bool(
            get_redis().set(
                TURN_LOCK_KEY.format(conversation_id=conversation_id),
                "1",
                nx=True,
                ex=TURN_LOCK_TTL,
            )
        )
    except Exception as exc:
        logger.warning("Redis turn lock failed for %s: %s", conversation_id, exc)
        return True


def release_turn_lock(conversation_id: UUID | str) -> None:
    """Accepts str as well as UUID: the Celery task receives ids as strings,
    and both must format to the SAME key the endpoint acquired."""
    try:
        get_redis().delete(TURN_LOCK_KEY.format(conversation_id=conversation_id))
    except Exception as exc:
        logger.warning("Redis turn unlock failed for %s: %s", conversation_id, exc)


def check_and_count_daily_turn(user_id: UUID) -> bool:
    """Spend guard: increment today's counter, False once past the limit.

    INCR-then-check rather than check-then-INCR so two racing requests can't
    both slip under the limit; the key expires after 48h (set only when the
    INCR created it) so counters don't accumulate forever.
    """
    try:
        key = DAILY_COUNT_KEY.format(
            user_id=user_id, day=datetime.now(UTC).strftime("%Y%m%d")
        )
        r = get_redis()
        # The sync redis client returns int here; the stubs' ResponseT union
        # covers the async client too, hence the cast.
        count = cast(int, r.incr(key))
        if count == 1:
            r.expire(key, 60 * 60 * 48)
        return count <= config.AI_DAILY_TURN_LIMIT_PER_USER
    except Exception as exc:
        logger.warning("Redis daily turn count failed for %s: %s", user_id, exc)
        return True
