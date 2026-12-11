/**
 * AI Assistant data layer.
 *
 * Shape of a turn: POST a message and get a 202 back immediately — the answer
 * never rides the HTTP response. It streams over the SSE connection
 * (`aiStreamUrl`) as `token` deltas and tool events, and the durable record is
 * the persisted message fetched on `message_completed`/`turn_error`. A client
 * that missed every delta still converges by refetching the conversation.
 */

import { API_BASE, apiClient } from "@/lib/api-client";
import { ALL_APPS } from "@/lib/apps-registry";
import { PRODUCT_NAME } from "@/lib/product";

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

// ── Vocabulary (mirrors backend ai_assistant/schemas.py) ─────────────────────

export type MessageRole = "user" | "assistant" | "tool" | "system";

export type PendingActionStatus =
  | "pending"
  | "approved"
  | "rejected"
  | "expired"
  | "executed"
  | "failed";

export type ProviderId = "ollama" | "anthropic" | "openai" | "gemini";

/** Display names for provider ids (same as the backend's `ProviderInfo.label`)
 *  where the live `/providers` list isn't at hand, e.g. the usage report —
 *  never render the raw id (CB-17). */
export const PROVIDER_LABELS: Record<ProviderId, string> = {
  ollama: "Ollama (local)",
  anthropic: "Anthropic Claude",
  openai: "OpenAI",
  gemini: "Google Gemini",
};

export function providerLabel(id: string | null | undefined): string {
  if (!id) return "—";
  return PROVIDER_LABELS[id as ProviderId] ?? id;
}

export interface ConversationListItem {
  id: string;
  title: string | null;
  provider: ProviderId | null;
  archived_at: string | null;
  created_at: string;
  updated_at: string | null;
}

export interface AIMessage {
  id: string;
  conversation_id: string;
  role: MessageRole;
  content: string;
  tool_calls: { id: string; name: string; arguments: object }[] | null;
  tool_call_id: string | null;
  provider: string | null;
  model: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  error: string | null;
  created_at: string;
}

export interface PendingAction {
  id: string;
  conversation_id: string;
  tool_name: string;
  arguments: object;
  preview: string;
  status: PendingActionStatus;
  expires_at: string;
  decided_at: string | null;
  created_at: string;
  /** The approvals inbox only: the conversation the action waits in. */
  conversation_title?: string | null;
}

export interface ConversationDetail extends ConversationListItem {
  messages: AIMessage[];
  pending_actions: PendingAction[];
}

export interface ProviderInfo {
  id: ProviderId;
  label: string;
  model: string | null;
  available: boolean;
  healthy: boolean | null;
  is_default: boolean;
}

export interface MessageAccepted {
  conversation_id: string;
  message_id: string;
}

// ── API ──────────────────────────────────────────────────────────────────────

export function listProviders(): Promise<ProviderInfo[]> {
  return apiClient.get<ProviderInfo[]>("/ai_assistant/providers");
}

export function createConversation(payload: {
  title?: string;
  provider?: ProviderId | null;
}): Promise<ConversationListItem> {
  return apiClient.post<ConversationListItem>("/ai_assistant/conversations", payload);
}

export function listConversations(params: {
  page?: number;
  size?: number;
  include_archived?: boolean;
  /** Search over conversation titles. */
  q?: string;
} = {}): Promise<Page<ConversationListItem>> {
  const qs = new URLSearchParams();
  if (params.q?.trim()) qs.set("q", params.q.trim());
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  if (params.include_archived) qs.set("include_archived", "true");
  const query = qs.toString();
  return apiClient.get<Page<ConversationListItem>>(
    `/ai_assistant/conversations${query ? `?${query}` : ""}`,
  );
}

export function getConversation(id: string): Promise<ConversationDetail> {
  return apiClient.get<ConversationDetail>(`/ai_assistant/conversations/${id}`);
}

export function updateConversation(
  id: string,
  payload: { title?: string; provider?: ProviderId | null; archived?: boolean },
): Promise<ConversationListItem> {
  return apiClient.patch<ConversationListItem>(
    `/ai_assistant/conversations/${id}`,
    payload,
  );
}

/** `pagePath` is the page the message is sent from (the floating assistant),
 *  so "this record" means the record on screen; omit it on the full page. */
export function sendMessage(
  conversationId: string,
  content: string,
  pagePath?: string | null,
): Promise<MessageAccepted> {
  return apiClient.post<MessageAccepted>(
    `/ai_assistant/conversations/${conversationId}/messages`,
    pagePath ? { content, page_path: pagePath } : { content },
  );
}

/** The page as the assistant understands it. */
export interface AssistantPage {
  module: string;
  label: string;
  accessible: boolean;
  entity: string | null;
  entity_label: string | null;
  record_id: string | null;
  /** On a report page, the report's name ("Trial Balance"); "Reports" on an index. */
  report: string | null;
  /** Set when the page's area is out of the user's reach: show it as is. */
  notice: string | null;
}

export interface AssistantContext {
  page: AssistantPage | null;
  suggestions: string[];
  /** Areas this user has no access to — the assistant refuses these. */
  denied_areas: string[];
}

/** One line of the daily digest — a count from a register the user can open. */
export interface DigestItem {
  key: string;
  label: string;
  count: number;
  link: string | null;
  /** What the "Ask" button sends to the assistant. */
  ask: string | null;
}

export interface Digest {
  date: string;
  items: DigestItem[];
  daily_digest_email: boolean;
  /** False when the company has this kind of email switched off. */
  email_available: boolean;
}

export function getDigest(): Promise<Digest> {
  return apiClient.get<Digest>("/ai_assistant/digest");
}

// ── Progress wording: what a step is, in words ───────────────────────────────

const ACRONYMS = new Set(["ai", "crm", "hr", "pt", "qa", "sop"]);

function humanize(raw: string): string {
  return raw
    .split(/[_-]+/)
    .filter(Boolean)
    .map((w) => (ACRONYMS.has(w.toLowerCase()) ? w.toUpperCase() : w[0].toUpperCase() + w.slice(1)))
    .join(" ");
}

/** A module's name as the launcher shows it ("sop_tracker" → "Procedures"). */
export function moduleName(module: unknown): string {
  if (typeof module !== "string" || !module) return PRODUCT_NAME;
  const key = module.toLowerCase();
  const app = ALL_APPS.find((a) => a.id === key || a.id === key.replace(/_/g, "-"));
  return app?.name ?? humanize(key);
}

function singular(entity: unknown): string {
  if (typeof entity !== "string" || !entity) return "record";
  const word = humanize(entity).toLowerCase();
  if (word.endsWith("ies")) return word.slice(0, -3) + "y";
  if (word.endsWith("s") && !word.endsWith("ss")) return word.slice(0, -1);
  return word;
}

/**
 * One step of a reply, in words — the live progress line ("Searching SOP
 * Tracker for “gowning”…") and, in the past tense, the summary of a finished
 * reply. Never the tool's name; unknown tools read "Working".
 */
export function toolStep(
  tool: string,
  args: Record<string, unknown> = {},
): { doing: string; done: string } {
  const area = moduleName(args.module);
  const q = typeof args.q === "string" && args.q ? ` for “${args.q}”` : "";
  const thing = singular(args.entity ?? args.record_type);
  const pair = (doing: string, done: string) => ({ doing, done });
  switch (tool) {
    case "list_apps":
    case "open_app":
      return pair("Finding the right area", "Found the right area");
    case "search_records":
      return pair(`Searching ${area}${q}`, `Searched ${area}${q}`);
    case "list_records":
      return pair(`Looking through ${area}`, `Looked through ${area}`);
    case "get_record":
      return args.check
        ? pair(`Checking the ${thing} for gaps`, `Checked the ${thing} for gaps`)
        : pair(`Reading the ${thing}`, `Read the ${thing}`);
    case "get_record_history":
      return pair("Reading its history", "Read its history");
    case "search_documents":
      return pair(`Searching SOPs and documents${q}`, `Searched SOPs and documents${q}`);
    case "get_model_schema":
      return pair(`Checking what ${area} needs`, `Checked what ${area} needs`);
    case "create_record":
      return pair(`Preparing a new ${thing} for your approval`, `Prepared a new ${thing} for your approval`);
    case "update_record":
    case "transition_reservation":
      return pair("Preparing the change for your approval", "Prepared the change for your approval");
    case "search_accounting":
      return pair(`Searching Accounting${q}`, `Searched Accounting${q}`);
    case "query_journal_entries":
      return pair("Looking through journal entries", "Looked through journal entries");
    case "get_journal_entry":
      return pair("Reading the journal entry", "Read the journal entry");
    case "list_transactions":
      return pair("Looking through transactions", "Looked through transactions");
    case "generate_financial_report":
      return pair("Running the report", "Ran the report");
    case "suggest_bank_matches":
      return pair("Matching bank lines", "Matched bank lines");
    case "check_room_availability":
      return pair("Checking room availability", "Checked room availability");
    case "list_reservations":
      return pair("Looking through reservations", "Looked through reservations");
    case "get_reservation":
      return pair("Reading the reservation", "Read the reservation");
    case "search_qadm":
      return pair(`Searching Quality Assurance${q}`, `Searched Quality Assurance${q}`);
    case "list_qadm_records":
      return pair("Looking through Quality Assurance", "Looked through Quality Assurance");
    case "get_qadm_record":
      return pair("Reading the QA record", "Read the QA record");
    default:
      return pair("Working", "Worked");
  }
}

/** Settings → Technical → AI Assistant: the company's model (administrators). */
export interface AssistantSettings {
  /** null = the deployment default (AI_PROVIDER and its fallbacks). */
  provider: ProviderId | null;
  default_provider: string;
  providers: ProviderInfo[];
}

export function getAssistantSettings(): Promise<AssistantSettings> {
  return apiClient.get<AssistantSettings>("/ai_assistant/settings");
}

export function updateAssistantSettings(payload: {
  provider: ProviderId | null;
}): Promise<AssistantSettings> {
  return apiClient.put<AssistantSettings>("/ai_assistant/settings", payload);
}

export interface AssistantPreferences {
  daily_digest: boolean;
  /** Whether the assistant uses the notes it was asked to remember. */
  use_memory: boolean;
}

export function getAssistantPreferences(): Promise<AssistantPreferences> {
  return apiClient.get<AssistantPreferences>("/ai_assistant/preferences");
}

export function updateAssistantPreferences(
  payload: Partial<AssistantPreferences>,
): Promise<AssistantPreferences> {
  return apiClient.patch<AssistantPreferences>("/ai_assistant/preferences", payload);
}

/** A note the user asked the assistant to remember about them. */
export interface AssistantMemory {
  id: string;
  text: string;
  created_at: string;
}

export function listMemories(): Promise<AssistantMemory[]> {
  return apiClient.get<AssistantMemory[]>("/ai_assistant/memories");
}

export function addMemory(text: string): Promise<AssistantMemory> {
  return apiClient.post<AssistantMemory>("/ai_assistant/memories", { text });
}

export function deleteMemory(id: string): Promise<void> {
  return apiClient.delete<void>(`/ai_assistant/memories/${id}`);
}

export interface RecordCheckFinding {
  rule: string;
  field: string;
  message: string;
}

/** Deterministic pre-sign checks on one record, as the user sees it. */
export function getRecordCheck(record: {
  module: string;
  entity: string;
  recordId: string;
}): Promise<{ findings: RecordCheckFinding[] }> {
  const qs = new URLSearchParams({
    module: record.module,
    entity: record.entity,
    record_id: record.recordId,
  });
  return apiClient.get<{ findings: RecordCheckFinding[] }>(
    `/ai_assistant/record-check?${qs.toString()}`,
  );
}

/** A field the assistant can draft text for — and the record it belongs to,
 *  read as the user so the draft only uses what they can open. */
export interface DraftRequest {
  field_label: string;
  instructions?: string | null;
  current_text?: string | null;
  module?: string | null;
  entity?: string | null;
  record_id?: string | null;
  max_words?: number;
}

export interface DraftState {
  status: "pending" | "done" | "error";
  text: string | null;
  error: string | null;
}

export function startDraft(payload: DraftRequest): Promise<{ draft_id: string }> {
  return apiClient.post<{ draft_id: string }>("/ai_assistant/drafts", payload);
}

export function getDraft(draftId: string): Promise<DraftState> {
  return apiClient.get<DraftState>(`/ai_assistant/drafts/${draftId}`);
}

export function getAssistantContext(path: string | null): Promise<AssistantContext> {
  return apiClient.get<AssistantContext>(
    path
      ? `/ai_assistant/context?path=${encodeURIComponent(path)}`
      : "/ai_assistant/context",
  );
}

export function listPendingActions(): Promise<PendingAction[]> {
  return apiClient.get<PendingAction[]>("/ai_assistant/pending-actions");
}

/** 202 — execution runs server-side with the frozen arguments and a fresh
 *  permission check; the outcome streams over SSE like any turn. */
export function approvePendingAction(id: string): Promise<PendingAction> {
  return apiClient.post<PendingAction>(
    `/ai_assistant/pending-actions/${id}/approve`,
    {},
  );
}

export function rejectPendingAction(id: string): Promise<PendingAction> {
  return apiClient.post<PendingAction>(
    `/ai_assistant/pending-actions/${id}/reject`,
    {},
  );
}

/** `?token=` because EventSource cannot set an Authorization header — same
 *  pattern as synapseStreamUrl. */
export function aiStreamUrl(accessToken: string): string {
  return `${API_BASE}/ai_assistant/events/stream?token=${encodeURIComponent(accessToken)}`;
}

/** Fetch a report PDF the assistant linked (tool result `pdf_path`). The path
 *  is an EXISTING accounting endpoint — fetching with the user's own session
 *  re-enforces accounting.read at click time. Guarded to that prefix so a
 *  message can never steer the client at an arbitrary URL. */
export function getAssistantReportPdf(pdfPath: string): Promise<Blob> {
  if (!pdfPath.startsWith("/accounting/reports/")) {
    return Promise.reject(new Error("Unexpected report link."));
  }
  return apiClient.getBlob(pdfPath);
}

// ── Admin usage (ai_assistant.manage_config) ─────────────────────────────────

export interface UsageTotals {
  turns: number;
  input_tokens: number;
  output_tokens: number;
  tool_calls: number;
  denied_tool_calls: number;
}

export interface UsageUserRow extends UsageTotals {
  user_id: string;
  name: string | null;
  email: string | null;
}

export interface UsageProviderRow {
  provider: string;
  turns: number;
  input_tokens: number;
  output_tokens: number;
}

export interface UsageReport {
  date_from: string;
  date_to: string;
  totals: UsageTotals;
  users: UsageUserRow[];
  users_omitted: number;
  providers: UsageProviderRow[];
}

export function getUsageReport(params: {
  date_from?: string;
  date_to?: string;
} = {}): Promise<UsageReport> {
  const qs = new URLSearchParams();
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  const query = qs.toString();
  return apiClient.get<UsageReport>(
    `/ai_assistant/usage${query ? `?${query}` : ""}`,
  );
}
