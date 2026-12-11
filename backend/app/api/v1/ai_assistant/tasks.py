"""Celery tasks for the AI Assistant — routed to the dedicated `ai` queue.

House rules observed here (see synapse/tasks.py): plain ``SessionLocal()`` in
try/finally rather than the request-scoped dependency, task names prefixed
``ai_assistant.`` so the queue route in celery_app.py catches them.

``max_retries=0`` on run_turn is deliberate and load-bearing: a redelivered
LLM turn double-spends tokens and (from Phase 3) double-executes tools;
recovery is the user resending. The Redis turn lock in services.py is the
idempotency backstop for broker redelivery.
"""

import asyncio
import json
from datetime import UTC, datetime
from uuid import UUID

from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded

from core.cache import publish_ai_event
from core.config import config
from core.db import SessionLocal
from core.loggers import logger

from .agent.loop import run_agent
from .llm.base import AllProvidersFailed, LLMError
from .models import (
    AIConversation,
    AIMessage,
    AIPendingAction,
    MessageRole,
    PendingActionStatus,
)
from .services import release_turn_lock
from .tool_context import ToolPermissionError, build_tool_context

_TIMEOUT_TEXT = "The assistant timed out on this question. Try asking it more narrowly."


def _persist_active_apps(db, conversation, active_apps: list[str]) -> None:
    """Write the loop's final active-app set back to the conversation row
    when it changed (open_app / warm-start). A paused turn persists too — the
    continuation must see the same set."""
    current = list(conversation.active_apps or [])
    if current == list(active_apps):
        return
    conversation.active_apps = list(active_apps)
    db.commit()


def _mark_turn_failed(db, conversation, user_id: str, detail: str) -> None:
    """Persist an error assistant message and tell the open stream. The
    persisted row is the durable record a reconnecting client sees."""
    try:
        db.rollback()
        row = AIMessage(
            company_id=conversation.company_id,
            conversation_id=conversation.id,
            role=MessageRole.assistant,
            content="",
            error=detail,
        )
        db.add(row)
        db.commit()
        publish_ai_event(
            user_id,
            "turn_error",
            {
                "conversation_id": str(conversation.id),
                "message_id": str(row.id),
                "detail": detail,
            },
        )
    except Exception:
        db.rollback()
        logger.exception("ai_assistant: failed to record turn failure")


@shared_task(
    name="ai_assistant.run_turn",
    bind=True,
    soft_time_limit=config.AI_TURN_SOFT_TIMEOUT,
    time_limit=config.AI_TURN_SOFT_TIMEOUT + 30,
    max_retries=0,
)
def run_turn(
    self, *, conversation_id: str, message_id: str, user_id: str, company_id: str
) -> dict:
    """Run one assistant turn for an already-persisted user message."""
    db = SessionLocal()
    try:
        conversation = (
            db.query(AIConversation)
            .filter(
                AIConversation.id == conversation_id,
                AIConversation.company_id == company_id,
            )
            .first()
        )
        if conversation is None:
            return {"skipped": "conversation gone"}
        user_message = db.query(AIMessage).filter(AIMessage.id == message_id).first()
        if user_message is None:
            return {"skipped": "message gone"}

        publish_ai_event(user_id, "turn_started", {"conversation_id": conversation_id})

        from .services import (
            company_provider,
            create_pending_action,
            load_history_messages,
            maybe_set_title,
            persist_turn_messages,
        )

        try:
            ctx = build_tool_context(
                db, user_id=user_id, conversation_id=conversation.id
            )
        except ToolPermissionError as exc:
            _mark_turn_failed(db, conversation, user_id, str(exc))
            return {"status": "context_failed"}

        history = load_history_messages(
            db, conversation.id, company_id=conversation.company_id
        )

        def on_event(event_type: str, data: dict) -> None:
            publish_ai_event(
                user_id, event_type, {"conversation_id": conversation_id, **data}
            )

        try:
            turn = asyncio.run(
                run_agent(
                    db,
                    ctx,
                    history=history,
                    provider_override=company_provider(db, conversation.company_id),
                    on_event=on_event,
                    active_apps=list(conversation.active_apps or []),
                    page_path=(user_message.page_context or {}).get("path"),
                )
            )
        except AllProvidersFailed as exc:
            _mark_turn_failed(
                db,
                conversation,
                user_id,
                f"No AI provider could answer: {exc}",
            )
            return {"status": "providers_failed"}
        except LLMError as exc:
            _mark_turn_failed(
                db, conversation, user_id, f"The AI provider failed: {exc}"
            )
            return {"status": "provider_error"}

        _persist_active_apps(db, conversation, turn.active_apps)
        rows = persist_turn_messages(
            db,
            conversation,
            turn.new_messages,
            provider=turn.provider,
            model=turn.model,
            input_tokens=turn.usage.input_tokens,
            output_tokens=turn.usage.output_tokens,
        )
        final = next(
            (r for r in reversed(rows) if r.role == MessageRole.assistant), rows[-1]
        )

        if turn.pending is not None:
            action = create_pending_action(
                db,
                conversation,
                user_id=user_id,
                message_id=final.id,
                tool_name=turn.pending.tool_name,
                tool_call_id=turn.pending.tool_call_id,
                arguments=turn.pending.arguments,
                preview=turn.pending.preview,
                target_fingerprint=turn.pending.target_fingerprint,
            )
            if maybe_set_title(db, conversation, user_message.content):
                publish_ai_event(
                    user_id,
                    "title_updated",
                    {"conversation_id": conversation_id, "title": conversation.title},
                )
            publish_ai_event(
                user_id,
                "pending_action",
                {
                    "conversation_id": conversation_id,
                    "action_id": str(action.id),
                    "tool_name": action.tool_name,
                    "preview": action.preview,
                    "expires_at": action.expires_at.isoformat(),
                },
            )
            return {"status": "pending_approval", "action_id": str(action.id)}

        if maybe_set_title(db, conversation, user_message.content):
            publish_ai_event(
                user_id,
                "title_updated",
                {"conversation_id": conversation_id, "title": conversation.title},
            )
        publish_ai_event(
            user_id,
            "message_completed",
            {
                "conversation_id": conversation_id,
                "message_id": str(final.id),
                "usage": {
                    "input_tokens": turn.usage.input_tokens,
                    "output_tokens": turn.usage.output_tokens,
                },
            },
        )
        return {"status": "ok", "message_id": str(final.id)}
    except SoftTimeLimitExceeded:
        conversation = (
            db.query(AIConversation)
            .filter(AIConversation.id == conversation_id)
            .first()
        )
        if conversation is not None:
            _mark_turn_failed(db, conversation, user_id, _TIMEOUT_TEXT)
        return {"status": "timeout"}
    except Exception as exc:
        logger.exception("ai_assistant.run_turn failed for %s", conversation_id)
        conversation = (
            db.query(AIConversation)
            .filter(AIConversation.id == conversation_id)
            .first()
        )
        if conversation is not None:
            _mark_turn_failed(db, conversation, user_id, f"Unexpected failure: {exc}")
        raise
    finally:
        release_turn_lock(conversation_id)
        db.close()


@shared_task(
    name="ai_assistant.resolve_pending_action",
    bind=True,
    soft_time_limit=config.AI_TURN_SOFT_TIMEOUT,
    time_limit=config.AI_TURN_SOFT_TIMEOUT + 30,
    max_retries=0,
)
def resolve_pending_action(self, *, action_id: str, user_id: str) -> dict:
    """Execute an APPROVED action (or acknowledge a REJECTED one), then resume
    the agent so the model composes the closing message.

    Order is load-bearing: the tool-result row is persisted BEFORE the history
    is reloaded, so the paused tool_use is paired by its real result — not by
    the loader's synthetic repair — and only then does the model continue.
    Authority is re-checked NOW, not at proposal time: a grant revoked between
    propose and approve must bite.
    """
    from .agent.loop import run_agent
    from .services import (
        acquire_turn_lock,
        company_provider,
        latest_page_path,
        load_history_messages,
        persist_turn_messages,
    )
    from .tools import execute_tool

    db = SessionLocal()
    lock_conversation_id: str | None = None
    try:
        action = (
            db.query(AIPendingAction).filter(AIPendingAction.id == action_id).first()
        )
        if action is None or action.status not in (
            PendingActionStatus.approved,
            PendingActionStatus.rejected,
        ):
            return {"skipped": "action gone or not decided"}
        conversation = (
            db.query(AIConversation)
            .filter(AIConversation.id == action.conversation_id)
            .first()
        )
        if conversation is None:
            return {"skipped": "conversation gone"}
        conversation_id = str(conversation.id)
        lock_conversation_id = conversation_id
        acquire_turn_lock(conversation_id)  # best-effort; sends are blocked anyway

        approved = action.status == PendingActionStatus.approved
        if approved:
            try:
                ctx = build_tool_context(
                    db, user_id=user_id, conversation_id=conversation.id
                )
            except ToolPermissionError as exc:
                action.status = PendingActionStatus.failed
                action.result = {"status": "denied", "summary": str(exc)}
                db.commit()
                _mark_turn_failed(db, conversation, user_id, str(exc))
                return {"status": "context_failed"}
            # TEMPORARY (remove next release): reservation creation moved from
            # the bespoke create_facility_reservation tool to the generic
            # create_record surface on 2026-10-10. A pending action frozen
            # under the old name inside its 30-min TTL window still executes —
            # the frozen args validate unchanged against the same
            # CreateReservationParams, just wrapped in the generic envelope.
            tool_name, arguments = action.tool_name, action.arguments
            if tool_name == "create_facility_reservation":
                tool_name, arguments = (
                    "create_record",
                    {
                        "module": "facility",
                        "entity": "reservation",
                        "fields_data": arguments,
                    },
                )
            outcome = execute_tool(
                db,
                ctx,
                name=tool_name,
                arguments=arguments,
                allow_mutating=True,
                expected_fingerprint=action.target_fingerprint,
            )
            action.status = (
                PendingActionStatus.executed
                if outcome.status == "ok"
                else PendingActionStatus.failed
            )
            action.result = {
                "status": outcome.status,
                "summary": outcome.content[:500],
            }
            db.commit()
            result_content = outcome.content
            publish_ai_event(
                user_id,
                "action_executed",
                {
                    "conversation_id": conversation_id,
                    "action_id": str(action.id),
                    "status": outcome.status,
                },
            )
        else:
            ctx = build_tool_context(
                db, user_id=user_id, conversation_id=conversation.id
            )
            result_content = (
                "User declined this action. Do not retry it; acknowledge and "
                "ask how they would like to proceed."
            )
            publish_ai_event(
                user_id,
                "action_rejected",
                {"conversation_id": conversation_id, "action_id": str(action.id)},
            )

        # Persist the paused call's result FIRST (see docstring).
        db.add(
            AIMessage(
                company_id=conversation.company_id,
                conversation_id=conversation.id,
                role=MessageRole.tool,
                content=result_content,
                tool_call_id=action.tool_call_id,
            )
        )
        db.commit()

        publish_ai_event(user_id, "turn_started", {"conversation_id": conversation_id})
        history = load_history_messages(
            db, conversation.id, company_id=conversation.company_id
        )

        def on_event(event_type: str, data: dict) -> None:
            publish_ai_event(
                user_id, event_type, {"conversation_id": conversation_id, **data}
            )

        try:
            turn = asyncio.run(
                run_agent(
                    db,
                    ctx,
                    history=history,
                    provider_override=company_provider(db, conversation.company_id),
                    on_event=on_event,
                    # The continuation sees the SAME active set the paused
                    # turn left behind — the app the action came from stays
                    # loaded for the closing message.
                    active_apps=list(conversation.active_apps or []),
                    page_path=latest_page_path(db, conversation.id),
                )
            )
        except (AllProvidersFailed, LLMError) as exc:
            # The ACTION's outcome stands (executed/rejected); only the closing
            # message failed. Persist that honestly.
            _mark_turn_failed(
                db,
                conversation,
                user_id,
                f"The action was {action.status.value}, but the assistant could "
                f"not compose a reply: {exc}",
            )
            return {"status": "resume_failed", "action": action.status.value}

        _persist_active_apps(db, conversation, turn.active_apps)
        rows = persist_turn_messages(
            db,
            conversation,
            turn.new_messages,
            provider=turn.provider,
            model=turn.model,
            input_tokens=turn.usage.input_tokens,
            output_tokens=turn.usage.output_tokens,
        )
        final = next(
            (r for r in reversed(rows) if r.role == MessageRole.assistant), rows[-1]
        )
        publish_ai_event(
            user_id,
            "message_completed",
            {
                "conversation_id": conversation_id,
                "message_id": str(final.id),
                "usage": {
                    "input_tokens": turn.usage.input_tokens,
                    "output_tokens": turn.usage.output_tokens,
                },
            },
        )
        return {"status": "ok", "action": action.status.value}
    except SoftTimeLimitExceeded:
        return {"status": "timeout"}
    except Exception:
        db.rollback()
        logger.exception("ai_assistant.resolve_pending_action failed for %s", action_id)
        raise
    finally:
        if lock_conversation_id:
            release_turn_lock(lock_conversation_id)
        db.close()


@shared_task(name="ai_assistant.expire_pending_actions")
def expire_pending_actions() -> dict:
    """Beat sweep: flip overdue `pending` actions to `expired` and tell the
    owner's open stream. A stale approval card must not stay actionable — the
    arguments were validated against a world that has since moved on."""
    db = SessionLocal()
    try:
        now = datetime.now(UTC)
        overdue = (
            db.query(AIPendingAction)
            .filter(
                AIPendingAction.status == PendingActionStatus.pending,
                AIPendingAction.expires_at < now,
            )
            .all()
        )
        for action in overdue:
            action.status = PendingActionStatus.expired
            action.decided_at = now
        db.commit()
        for action in overdue:
            publish_ai_event(
                str(action.user_id),
                "action_expired",
                {
                    "conversation_id": str(action.conversation_id),
                    "action_id": str(action.id),
                },
            )
        if overdue:
            logger.info("ai_assistant: expired %d pending actions", len(overdue))
        return {"expired": len(overdue)}
    except Exception:
        db.rollback()
        logger.exception("ai_assistant.expire_pending_actions failed")
        raise
    finally:
        db.close()


# The company-local hour the morning digest goes out.
DIGEST_LOCAL_HOUR = 7


@shared_task(name="ai_assistant.send_daily_digests")
def send_daily_digests() -> dict:
    """Hourly: email each opted-in user their digest once a day, at
    DIGEST_LOCAL_HOUR in their company's time zone. The user must still be
    active and hold the AI Assistant; an empty digest sends nothing but still
    counts as today's. Counts are read as the user (digest.py), so a grant
    revoked yesterday is already reflected."""
    from tasks.email import send_email_task

    from api.v1.users.models import User
    from core.email_settings import AI_DAILY_DIGEST
    from core.validators import company_zone

    from .digest import build_digest
    from .email_templates import daily_digest_email
    from .models import AIUserPreference
    from .tool_context import check_tool_permission

    if not config.FEATURE_AI_ASSISTANT:
        return {"skipped": "assistant disabled"}
    db = SessionLocal()
    sent = 0
    try:
        prefs = (
            db.query(AIUserPreference)
            .filter(AIUserPreference.daily_digest.is_(True))
            .all()
        )
        for pref in prefs:
            now = datetime.now(company_zone(db, pref.company_id))
            today = now.date()
            if now.hour < DIGEST_LOCAL_HOUR or pref.digest_last_sent_on == today:
                continue
            try:
                ctx = build_tool_context(
                    db, user_id=pref.user_id, conversation_id=UUID(int=0)
                )
                check_tool_permission(ctx, "ai_assistant", ["read"])
            except ToolPermissionError:
                continue  # left the assistant or the company: no email
            items = build_digest(db, ctx, today)
            pref.digest_last_sent_on = today
            db.commit()
            if not items:
                continue
            user = db.query(User).filter(User.id == pref.user_id).first()
            if user is None or not user.email:
                continue
            from api.v1.user_profiles.models import UserProfile

            profile = (
                db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
            )
            name = (profile.full_name if profile else None) or user.email
            send_email_task.delay(
                user.email,
                f"Your {config.APP_NAME} digest for {today.strftime('%d %b %Y')}",
                daily_digest_email(
                    user_name=name,
                    today=today,
                    items=items,
                    base_url=config.FRONTEND_URL,
                ),
                category=AI_DAILY_DIGEST,
                company_id=str(pref.company_id),
            )
            sent += 1
        return {"sent": sent}
    except Exception:
        db.rollback()
        logger.exception("ai_assistant.send_daily_digests failed")
        raise
    finally:
        db.close()


_DRAFT_FAILED = "The assistant couldn't draft this right now. Try again later."


@shared_task(
    name="ai_assistant.draft_text",
    soft_time_limit=config.AI_TURN_SOFT_TIMEOUT,
    time_limit=config.AI_TURN_SOFT_TIMEOUT + 30,
    max_retries=0,
)
def draft_text(*, draft_id: str, user_id: str, payload: dict) -> dict:
    """Write one field's draft (drafting.py). Reads the record as the user,
    stores the text for the browser to fetch, and audits the draft."""
    from .drafting import prompt_messages, store
    from .llm.factory import resolve_chain, stream_with_fallback
    from .llm.types import StreamDone, StreamError, TextDelta
    from .models import AIToolInvocation
    from .services import company_provider
    from .tools import execute_tool

    def fail(message: str) -> dict:
        store(draft_id, {"status": "error", "user_id": user_id, "error": message})
        return {"status": "error"}

    db = SessionLocal()
    started = datetime.now(UTC)
    try:
        try:
            ctx = build_tool_context(
                db, user_id=user_id, conversation_id=UUID(draft_id)
            )
        except ToolPermissionError as exc:
            return fail(str(exc))

        record = history = None
        module, record_id = payload.get("module"), payload.get("record_id")
        if module and record_id:
            if payload.get("entity"):
                got = execute_tool(
                    db,
                    ctx,
                    name="get_record",
                    arguments={
                        "module": module,
                        "entity": payload["entity"],
                        "record": record_id,
                    },
                )
                if got.status != "ok":
                    return fail("You can't open that record through the assistant.")
                record = json.loads(got.content).get("record")
            past = execute_tool(
                db,
                ctx,
                name="get_record_history",
                arguments={"module": module, "record": record_id, "limit": 20},
            )
            if past.status == "ok":
                history = json.loads(past.content).get("entries")

        messages = prompt_messages(
            field_label=payload["field_label"],
            instructions=payload.get("instructions"),
            current_text=payload.get("current_text"),
            record=record,
            history=history,
            max_words=payload.get("max_words") or 150,
        )

        async def run() -> str:
            text = ""
            async for event in stream_with_fallback(
                resolve_chain(company_provider(db, ctx.company_id)),
                messages,
                max_tokens=config.AI_MAX_TOKENS,
            ):
                if isinstance(event, TextDelta):
                    text += event.text
                elif isinstance(event, StreamError):
                    raise RuntimeError(event.message)
                elif isinstance(event, StreamDone):
                    text = event.result.text or text
            return text.strip()

        try:
            text = asyncio.run(run())
        except Exception as exc:  # noqa: BLE001 — report, never crash the worker
            logger.warning("ai_assistant: draft %s failed: %s", draft_id, exc)
            return fail(_DRAFT_FAILED)
        if not text:
            return fail(_DRAFT_FAILED)

        store(draft_id, {"status": "done", "user_id": user_id, "text": text})
        db.add(
            AIToolInvocation(
                company_id=ctx.company_id,
                conversation_id=UUID(draft_id),
                user_id=ctx.user_id,
                tool_name="draft_text",
                arguments={
                    k: payload.get(k)
                    for k in (
                        "field_label",
                        "module",
                        "entity",
                        "record_id",
                        "instructions",
                    )
                },
                status="ok",
                duration_ms=int((datetime.now(UTC) - started).total_seconds() * 1000),
                result_summary=text[:500],
            )
        )
        db.commit()
        return {"status": "ok", "chars": len(text)}
    except SoftTimeLimitExceeded:
        return fail(_DRAFT_FAILED)
    finally:
        db.close()


@shared_task(name="ai_assistant.index_documents")
def index_documents() -> dict:
    """Keep the search_documents passage index in line with effective SOPs
    and Document Library files (doc_index.sync_index). Derived data only."""
    from .doc_index import sync_index

    if not config.FEATURE_AI_ASSISTANT:
        return {"skipped": "assistant disabled"}
    db = SessionLocal()
    try:
        stats = sync_index(db)
        if stats["indexed"] or stats["removed_chunks"] or stats["failed"]:
            logger.info("ai_assistant: document index %s", stats)
        return stats
    finally:
        db.close()
