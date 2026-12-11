"""AI Assistant persistence — eight tables.

- ``AIConversation``   — a chat thread owned by one user.
- ``AIMessage``        — one turn element (user text, assistant text + tool
                         calls, or a tool result), in the normalized message
                         dialect the provider layer speaks.
- ``AIPendingAction``  — a mutating tool call paused for human approval. The
                         arguments are FROZEN at propose time and the preview
                         is rendered from those validated arguments by a
                         deterministic template — never from model prose — so
                         what the user approves is exactly what will run.
- ``AIToolInvocation`` — append-only audit: one row per tool execution,
                         including permission denials. Deliberately has no
                         foreign keys so a row survives its conversation or
                         user being deleted — in a GLP environment "what did
                         the AI touch and on whose authority" must outlive
                         housekeeping.
- ``AIUserPreference`` — a user's assistant settings (the morning digest email).
- ``AIUserMemory``     — a note a user asked the assistant to remember about
                         them; written only by the user, from the chat page.
- ``AICompanySettings`` — the company's model choice (administrators only).
- ``AIDocChunk``       — a passage of an effective SOP or a Document Library
                         file, full-text indexed for ``search_documents``.
                         Derived data, rebuilt by ``doc_index.py``.

Conversations/messages use CASCADE like synapse's messaging tables (chat is
not audit-critical — the audit lives in AIToolInvocation), not the SET NULL
convention of the ERP domain models.
"""

import enum

from sqlalchemy import (
    Boolean,
    Column,
    Computed,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import relationship

from core.model import BaseModel


class MessageRole(str, enum.Enum):
    user = "user"
    assistant = "assistant"
    tool = "tool"
    system = "system"


class PendingActionStatus(str, enum.Enum):
    pending = "pending"
    approved = "approved"  # user approved; execution task not yet finished
    rejected = "rejected"
    expired = "expired"
    executed = "executed"
    failed = "failed"  # approved but execution raised — distinct from rejected


class AIConversation(BaseModel):
    __tablename__ = "ai_conversations"

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Auto-set from the first user message in Phase 1; nullable until then.
    title = Column(String(255), nullable=True)
    # Null = platform default (config.AI_PROVIDER). A non-null value PINS the
    # conversation to that provider — no silent cross-provider fallback when
    # the user chose one deliberately (see llm/factory.resolve_chain, Phase 1).
    provider = Column(String(32), nullable=True)
    model = Column(String(128), nullable=True)
    archived_at = Column(DateTime(timezone=True), nullable=True)
    # Two-stage tool routing (v2 §A2): the app names whose tools are loaded
    # for this conversation, oldest first — ["facility", "accounting"]. Null
    # (pre-v2 rows) reads as empty. Capped at tools/registry.MAX_ACTIVE_APPS.
    active_apps = Column(JSONB, nullable=True)

    messages = relationship(
        "AIMessage",
        back_populates="conversation",
        passive_deletes=True,
        order_by="AIMessage.created_at",
    )


class AIMessage(BaseModel):
    __tablename__ = "ai_messages"

    conversation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("ai_conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role = Column(Enum(MessageRole, name="ai_message_role"), nullable=False)
    content = Column(Text, nullable=False, default="")
    # Normalized [{id, name, arguments}] — assistant messages only.
    tool_calls = Column(JSONB, nullable=True)
    # role == "tool" only: which call this message answers.
    tool_call_id = Column(String(64), nullable=True)
    # What actually answered — may differ from the conversation's setting when
    # the fallback chain stepped in; the per-message record is the honest one.
    provider = Column(String(32), nullable=True)
    model = Column(String(128), nullable=True)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    # Turn-level failure note (timeout, all providers failed, …). The SSE
    # deltas are ephemeral; this persisted row is the durable record a client
    # refetches after `message_completed` / `turn_error`.
    error = Column(Text, nullable=True)
    # User messages only: the browser path the user asked from
    # ({"path": "/qadm/deviations/<id>"}), resolved at turn time by
    # page_context.py so "this record" means the record on screen. Null when
    # sent from the full chat page.
    page_context = Column(JSONB, nullable=True)

    conversation = relationship("AIConversation", back_populates="messages")


class AIPendingAction(BaseModel):
    __tablename__ = "ai_pending_actions"

    conversation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("ai_conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # The assistant message whose tool call paused the turn.
    message_id = Column(
        UUID(as_uuid=True),
        ForeignKey("ai_messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tool_name = Column(String(128), nullable=False)
    # Resume key: the agent loop re-injects the execution result under this id
    # so the provider transcript keeps its tool_use/tool_result pairing.
    tool_call_id = Column(String(64), nullable=False)
    arguments = Column(JSONB, nullable=False)
    preview = Column(Text, nullable=False)
    # Auto-catalog updates only: SHA-256 of the target record as the user's
    # own GET returned it when the change was proposed. Approval refuses to
    # write if the record no longer matches ("changed since proposal").
    target_fingerprint = Column(String(64), nullable=True)
    status = Column(
        Enum(PendingActionStatus, name="ai_pending_action_status"),
        nullable=False,
        default=PendingActionStatus.pending,
        index=True,
    )
    expires_at = Column(DateTime(timezone=True), nullable=False)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    result = Column(JSONB, nullable=True)


class AIToolInvocation(BaseModel):
    __tablename__ = "ai_tool_invocations"

    # Plain UUIDs on purpose — see the module docstring: audit rows must
    # survive the deletion of what they describe.
    conversation_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    tool_name = Column(String(128), nullable=False)
    arguments = Column(JSONB, nullable=False)
    status = Column(String(16), nullable=False)  # ok | denied | error
    duration_ms = Column(Integer, nullable=True)
    # Truncated summary only — never full record payloads.
    result_summary = Column(Text, nullable=True)


class AIUserPreference(BaseModel):
    """One row per user who changed an assistant setting; no row = defaults."""

    __tablename__ = "ai_user_preferences"

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    # Email the daily digest each morning (company time). Off by default.
    daily_digest = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # The company-local day the digest was last sent (or found empty), so the
    # hourly job sends at most one a day.
    digest_last_sent_on = Column(Date, nullable=True)
    # Whether the assistant uses the user's remembered notes (AIUserMemory).
    # Off keeps the notes but stops them reaching any answer.
    use_memory = Column(Boolean, nullable=False, default=True, server_default="true")


MAX_MEMORY_NOTES = 20
MEMORY_NOTE_CHARS = 300


class AIUserMemory(BaseModel):
    """A short note about the user ("My default study is 2126-0051") that
    the assistant reads as a preference on every turn. Only the user adds or
    deletes notes, on the chat page — no tool writes here, so text inside a
    record can never plant one."""

    __tablename__ = "ai_user_memories"

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    text = Column(String(MEMORY_NOTE_CHARS), nullable=False)


class AIDocChunk(BaseModel):
    """One passage of a document the assistant can quote. Access is NOT
    stored here: every search re-checks the source record through Chatter's
    registry (``res_model`` / ``res_id``), so a grant revoked or a folder
    closed applies at once."""

    __tablename__ = "ai_doc_chunks"
    __table_args__ = (
        Index("ix_ai_doc_chunks_search", "search", postgresql_using="gin"),
        Index("ix_ai_doc_chunks_record", "company_id", "res_model", "res_id"),
    )

    source = Column(String(20), nullable=False)  # sop | document_library
    # The record a reader must be able to open, as Chatter's registry names it.
    res_model = Column(String(64), nullable=False)
    res_id = Column(UUID(as_uuid=True), nullable=False)
    # The exact version the text came from (effective SOP version / file
    # version) — a citation names what was quoted.
    source_version_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    reference = Column(String(120), nullable=False)
    title = Column(String(255), nullable=False)
    section = Column(String(255), nullable=True)
    link = Column(String(255), nullable=False)
    position = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    search = Column(
        TSVECTOR,
        Computed(
            "to_tsvector('english', coalesce(title, '') || ' ' || "
            "coalesce(section, '') || ' ' || content)",
            persisted=True,
        ),
    )


class AICompanySettings(BaseModel):
    """The company's assistant settings, set by an administrator on Settings
    → Technical → AI Assistant. One row per company that changed something;
    no row = the deployment defaults."""

    __tablename__ = "ai_company_settings"
    __table_args__ = (
        UniqueConstraint("company_id", name="uq_ai_company_settings_company"),
    )

    # The provider every conversation uses (ollama / anthropic / openai /
    # gemini). Null = the deployment's AI_PROVIDER and its fallback chain.
    provider = Column(String(32), nullable=True)
