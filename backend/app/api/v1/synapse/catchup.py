"""AI catch-up (ADR 0001 D12): summarise what someone missed in one chat.

Behind three switches — the deployment's ``FEATURE_AI_ASSISTANT``, the
company's ``synapse_ai_catchup_enabled`` (off by default; an administrator
turns it on in Settings → Technical → Synapse) and the person's own AI
Assistant permission. Summarises the requester's unread messages in a chat
they belong to (newest 300) or, when nothing is unread, recaps the latest
100 messages, their own included; runs on the ``ai`` queue; streams the
answer back over the Synapse SSE connection; stores nothing.

It does NOT go through the AI Assistant's tool layer: the assistant's policy
keeps ``"synapse": Access.DENY``, so the general assistant still can't read
anyone's chats. This endpoint is the only way chat text reaches a model, and
only when the person asks for it in that chat.
"""

import logging
from datetime import datetime
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from api.v1.ai_assistant.llm.types import ChatMessage
from api.v1.company.models import Company
from core.apps import app_enabled
from core.cache import get_redis
from core.config import config

from .models import ChannelMember, ChannelMessage, MessageKind
from .record_links import ViewerAccess
from .schemas import CatchupStarted

logger = logging.getLogger(__name__)

MAX_MESSAGES = 300  # unread mode
RECENT_MESSAGES = 100  # recap mode: nothing unread, so the latest conversation
MAX_CHARS_PER_MESSAGE = 1000
MAX_TRANSCRIPT_CHARS = 60_000
COOLDOWN_SECONDS = 60

SYSTEM_PROMPT = (
    "You help someone catch up on a team chat in a laboratory company. "
    "Use ONLY the messages provided; never invent people, dates, numbers or "
    "decisions. Write plain text (no Markdown symbols) in exactly three short "
    "sections with these headings on their own lines:\n"
    "Summary\nAction items\nUnanswered questions\n"
    "Under Summary write two to five sentences. Under the other two, one line "
    "per item starting with '- ', naming who it concerns when the chat says. "
    "If a section has nothing, write '- None'. Keep record numbers "
    "(e.g. QDEV-2026-0042) exactly as written."
)


# The AI module's id in the region's app list (ENABLED_APPS uses the frontend
# apps-registry ids — hyphenated, not the "ai_assistant" permission app name).
AI_APP_ID = "ai-assistant"


def ai_available(installed_apps: list[str] | None = None) -> bool:
    """Is the AI module switched on? The deployment flag, the deployment's app
    list and the company's installed apps (Settings → Apps; pass
    ``Company.installed_apps``) must all allow it — the same rule the AI
    Assistant widget uses (None means every app). When it's off, Synapse hides
    its AI settings and refuses catch-up, whatever the company switch says."""
    if not config.FEATURE_AI_ASSISTANT:
        return False
    return app_enabled(AI_APP_ID, config.ENABLED_APPS, installed_apps)


def _installed_apps(db: Session, company_id: UUID) -> list[str] | None:
    from api.v1.company.services import installed_apps_for

    return installed_apps_for(db, company_id)


def catchup_enabled_for(db: Session, *, company_id: UUID, user_id: UUID) -> bool:
    """All three switches on (used to show or hide the button)."""
    if not ai_available(_installed_apps(db, company_id)):
        return False
    enabled = (
        db.query(Company.synapse_ai_catchup_enabled)
        .filter(Company.id == company_id)
        .scalar()
    )
    return bool(enabled) and ViewerAccess(db, user_id).has("ai_assistant", "create")


def build_transcript(
    db: Session, messages: list[ChannelMessage], viewer_id: UUID | None = None
) -> str:
    from .services import _user_mini, _users_map

    users = _users_map(db, [m.author_id for m in messages])
    lines: list[str] = []
    total = 0
    # Newest last; if over budget, keep the newest (drop from the front).
    for m in reversed(messages):
        if m.kind == MessageKind.system:
            who = f"System ({m.source_app or 'module'})"
        else:
            mini = _user_mini(users.get(m.author_id))
            who = mini.full_name if mini else "Former member"
            if viewer_id is not None and m.author_id == viewer_id:
                who = f"You ({who})"  # so a recap can say what you said
        body = (m.body or "").strip() or "(shared a file)"
        if m.subject:
            kind = "Announcement" if m.is_announcement else "Post"
            body = f"{kind} '{m.subject}': {body}"
        if len(body) > MAX_CHARS_PER_MESSAGE:
            body = body[: MAX_CHARS_PER_MESSAGE - 1] + "…"
        where = " (in a thread)" if m.thread_root_id else ""
        line = f"[{m.created_at:%Y-%m-%d %H:%M} UTC] {who}{where}: {body}"
        if total + len(line) > MAX_TRANSCRIPT_CHARS:
            break
        lines.append(line)
        total += len(line) + 1
    return "\n".join(reversed(lines))


def start_catchup(
    db: Session,
    *,
    channel_id: UUID,
    company_id: UUID,
    user_id: UUID,
    since: datetime | None = None,
) -> CatchupStarted:
    from api.v1.ai_assistant.services import check_and_count_daily_turn

    from .services import _require_channel, _require_member
    from .tasks import run_catchup

    if not ai_available(_installed_apps(db, company_id)):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "AI isn't enabled for this region."
        )
    enabled = (
        db.query(Company.synapse_ai_catchup_enabled)
        .filter(Company.id == company_id)
        .scalar()
    )
    if not enabled:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "AI catch-up is turned off. An administrator can turn it on in "
            "Settings → Technical → Synapse.",
        )
    if not ViewerAccess(db, user_id).has("ai_assistant", "create"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You'll need AI Assistant access to use catch-up. Contact your Administrator.",
        )
    channel = _require_channel(db, channel_id, company_id)
    member: ChannelMember = _require_member(db, channel, user_id)

    live = db.query(ChannelMessage).filter(
        ChannelMessage.channel_id == channel.id,
        ChannelMessage.deleted_at.is_(None),
    )
    newest_first = (ChannelMessage.created_at.desc(), ChannelMessage.id.desc())

    # Unread first: other people's messages since the read cursor. Opening a
    # chat marks it read, so the client sends the cursor it had on opening. A
    # member may read the whole history anyway, so any "since" only chooses
    # which of their own chat's messages to summarise.
    cursor = since if since is not None else member.last_read_at
    unread = live.filter(
        or_(ChannelMessage.author_id.is_(None), ChannelMessage.author_id != user_id)
    )
    if cursor is not None:
        unread = unread.filter(ChannelMessage.created_at > cursor)
    messages = unread.order_by(*newest_first).limit(MAX_MESSAGES).all()
    mode = "unread"
    if not messages:
        # Nothing unread: recap the recent conversation, your own messages
        # included, so you can see what you agreed and asked.
        messages = live.order_by(*newest_first).limit(RECENT_MESSAGES).all()
        mode = "recent"
    if not messages:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "There's nothing in this chat to summarise yet."
        )

    try:
        fresh = get_redis().set(
            f"synapse:catchup:{user_id}:{channel.id}", "1", nx=True, ex=COOLDOWN_SECONDS
        )
    except Exception:  # Redis down: no rate limit, but don't refuse the user
        fresh = True
    if not fresh:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "You just asked for a catch-up here. Try again in a minute.",
        )
    if not check_and_count_daily_turn(user_id):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Daily AI limit reached — try again tomorrow.",
        )

    transcript = build_transcript(db, list(reversed(messages)), viewer_id=user_id)
    request_id = uuid4()
    run_catchup.delay(
        request_id=str(request_id),
        channel_id=str(channel.id),
        user_id=str(user_id),
        transcript=transcript,
        mode=mode,
    )
    return CatchupStarted(request_id=request_id, message_count=len(messages), mode=mode)


def prompt_messages(transcript: str, mode: str = "unread") -> list[ChatMessage]:
    intro = (
        "Here are the unread messages, oldest first:"
        if mode == "unread"
        else "Here are the most recent messages in this conversation, oldest first. "
        "Recap what was discussed and decided, including what the reader "
        "(marked 'You') said or agreed to do:"
    )
    return [
        ChatMessage(role="system", content=SYSTEM_PROMPT),
        ChatMessage(role="user", content=f"{intro}\n\n{transcript}"),
    ]
