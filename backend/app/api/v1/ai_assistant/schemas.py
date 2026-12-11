from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .models import MessageRole, PendingActionStatus

# What a conversation's `provider` override may be set to. The llm/ provider
# registry (Phase 1) becomes the source of truth; until then this list is the
# contract and services.available_providers() derives availability from config.
PROVIDER_IDS = ("ollama", "anthropic", "openai", "gemini")


class ConversationCreate(BaseModel):
    # Trim; a whitespace-only title is no title ("New conversation").
    model_config = ConfigDict(str_strip_whitespace=True)

    # 255 = AIConversation.title's column length (CB-10).
    title: str | None = Field(default=None, max_length=255)

    @field_validator("title")
    @classmethod
    def _blank_title_is_none(cls, value: str | None) -> str | None:
        return value or None


class ConversationUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str | None = Field(default=None, max_length=255)
    archived: bool | None = None

    @field_validator("title")
    @classmethod
    def _blank_title_is_none(cls, value: str | None) -> str | None:
        return value or None


class MessageCreate(BaseModel):
    # A whitespace-only prompt is empty → "Content is required.", not a turn.
    model_config = ConfigDict(str_strip_whitespace=True)

    content: str = Field(min_length=1, max_length=8000)
    # The browser path the message was sent from (the floating assistant);
    # omitted on the full chat page. A hint only — see page_context.py.
    page_path: str | None = Field(default=None, max_length=512)


class MessageAccepted(BaseModel):
    """202 body for POST /conversations/{id}/messages — the turn itself runs on
    the `ai` queue; progress arrives over the SSE stream."""

    conversation_id: UUID
    message_id: UUID


class AIMessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    role: MessageRole
    content: str
    tool_calls: list[dict] | None = None
    tool_call_id: str | None = None
    provider: str | None = None
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    error: str | None = None
    page_context: dict | None = None
    created_at: datetime


class PendingActionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    tool_name: str
    arguments: dict
    preview: str
    status: PendingActionStatus
    expires_at: datetime
    decided_at: datetime | None = None
    result: dict | None = None
    created_at: datetime
    # The approvals inbox only: which conversation the action is waiting in.
    conversation_title: str | None = None


class ConversationListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str | None = None
    provider: str | None = None
    archived_at: datetime | None = None
    created_at: datetime
    updated_at: datetime | None = None


class ConversationDetail(ConversationListItem):
    messages: list[AIMessageResponse] = []
    pending_actions: list[PendingActionResponse] = []
    # Apps whose tools are loaded for this conversation (two-stage routing);
    # null on rows that predate v2.
    active_apps: list[str] | None = None


class UsageTotals(BaseModel):
    turns: int
    input_tokens: int
    output_tokens: int
    tool_calls: int
    denied_tool_calls: int


class UsageUserRow(BaseModel):
    user_id: UUID
    name: str | None = None
    email: str | None = None
    turns: int
    input_tokens: int
    output_tokens: int
    tool_calls: int
    denied_tool_calls: int


class UsageProviderRow(BaseModel):
    provider: str
    turns: int
    input_tokens: int
    output_tokens: int


class UsageReport(BaseModel):
    date_from: datetime
    date_to: datetime
    totals: UsageTotals
    users: list[UsageUserRow]
    users_omitted: int
    providers: list[UsageProviderRow]


class ProviderInfo(BaseModel):
    id: str
    label: str
    model: str | None = None
    # Configured (key/URL present). Live health probing lands in Phase 2;
    # until then `healthy` stays null rather than pretending to know.
    available: bool
    healthy: bool | None = None
    is_default: bool = False


class PageInfo(BaseModel):
    """The page the user is on, as the assistant understands it."""

    module: str
    label: str
    accessible: bool
    entity: str | None = None
    entity_label: str | None = None
    record_id: str | None = None
    # On a report page: the report's name ("Trial Balance").
    report: str | None = None
    # Set when the page's area is out of reach: the sentence to show.
    notice: str | None = None


class AssistantContext(BaseModel):
    """GET /ai_assistant/context — what the chat shows above the composer."""

    page: PageInfo | None = None
    suggestions: list[str] = []
    # Areas this user has no access to, by label — shown on request, and the
    # same list the assistant is told to refuse.
    denied_areas: list[str] = []


class DigestItemResponse(BaseModel):
    key: str
    label: str
    count: int
    link: str | None = None
    ask: str | None = None


class DigestResponse(BaseModel):
    """GET /ai_assistant/digest — what needs this user's attention today."""

    date: date
    items: list[DigestItemResponse] = []
    # Whether this user gets it by email each morning.
    daily_digest_email: bool = False
    # Whether the company sends this kind of email at all (Settings →
    # Technical → Email Configuration); when off, opting in sends nothing.
    email_available: bool = True


class PreferencesUpdate(BaseModel):
    daily_digest: bool | None = None
    use_memory: bool | None = None


class PreferencesResponse(BaseModel):
    daily_digest: bool = False
    use_memory: bool = True


class MemoryCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    # 300 = AIUserMemory.text's column length (CB-10).
    text: str = Field(min_length=1, max_length=300)


class MemoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    text: str
    created_at: datetime


class DraftCreate(BaseModel):
    """POST /ai_assistant/drafts — draft one form field's text."""

    model_config = ConfigDict(str_strip_whitespace=True)

    field_label: str = Field(min_length=1, max_length=120)
    instructions: str | None = Field(default=None, max_length=1000)
    current_text: str | None = Field(default=None, max_length=8000)
    # The record the field belongs to, when it exists already; read as the
    # user through get_record / get_record_history.
    module: str | None = Field(default=None, max_length=64)
    entity: str | None = Field(default=None, max_length=64)
    record_id: str | None = Field(default=None, max_length=128)
    max_words: int = Field(default=150, ge=20, le=400)


class DraftStarted(BaseModel):
    draft_id: str


class DraftResponse(BaseModel):
    status: Literal["pending", "done", "error"]
    text: str | None = None
    error: str | None = None


class RecordCheckFinding(BaseModel):
    rule: str
    field: str
    message: str


class RecordCheckResponse(BaseModel):
    """GET /ai_assistant/record-check — the deterministic pre-sign checks
    (tools/record_checks.py) on one record, as the user sees it."""

    findings: list[RecordCheckFinding] = []


class AssistantSettings(BaseModel):
    """Settings → Technical → AI Assistant (administrators): the model every
    conversation in the company uses. ``provider`` null = the deployment's
    default (``AI_PROVIDER`` and its fallbacks)."""

    provider: str | None = None
    default_provider: str
    providers: list[ProviderInfo] = []


class AssistantSettingsUpdate(BaseModel):
    provider: str | None = None
