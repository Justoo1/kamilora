import { apiClient } from "@/lib/api-client";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";
import type { FetchRecordPage } from "@/lib/record-pager";

// QADM — Quality Assurance / Document Management. Backend module is served
// at /qadm. Phase 1: Audit + Finding lifecycle, e-signatures, study/room
// lookups. Phase 3: Document Format (was "Document Format"). Phase 4: CAPA.

// ── Shared ──────────────────────────────────────────────────────────────

/**
 * Input limits — the same numbers the API enforces (backend `schemas.py`),
 * so a field refuses what the server would reject (CB-10 / CB-06 / CB-07).
 */
export const QADM_LIMITS = {
  code: 32,
  catalogName: 128,
  title: 255,
  taskName: 255,
  fileLocation: 1024,
  reason: 2000,
  longText: 10000,
  maxSequence: 2147483647,
  maxTimeFrameDays: 3650,
} as const;

/** Shared list-query params: free-text search, column sort (`name` /
 *  `-name`), page. */
export interface QadmListParams {
  q?: string;
  sort?: string;
  page?: number;
  size?: number;
}

function listQuery(params: QadmListParams & Record<string, string | number | undefined>): string {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    qs.set(key, String(value));
  }
  const query = qs.toString();
  return query ? `?${query}` : "";
}

/**
 * Re-read a record's History panel after a save (CB-25). The shared Chatter
 * panel reloads itself on this event; a user's own edits never arrive as a
 * notification, so without it the panel stayed stale until a page reload
 * (QADM-BUG-04).
 */
export function refreshHistory(resModel: string, resId: string) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent(SYNAPSE_CHATTER_EVENT, { detail: { res_model: resModel, res_id: resId } }),
  );
}

// ── Transition guards ───────────────────────────────────────────────────
//
// Asked before a button opens any reason/signature dialog: the same state
// machine `/transition` enforces, run for the caller's own permissions. A
// move that would fail is disabled with `reason` as its explanation (CB-29).

export interface TransitionOption {
  target: string;
  allowed: boolean;
  reason: string | null;
  requires_reason: boolean;
  requires_signature: boolean;
}

export type QadmTransitionKind = "audits" | "findings" | "capas" | "deviations" | "document-formats";

export function getTransitionOptions(
  kind: QadmTransitionKind,
  id: string,
  extra: Record<string, string | undefined> = {},
): Promise<TransitionOption[]> {
  return apiClient.get<TransitionOption[]>(`/qadm/${kind}/${id}/transitions${listQuery(extra)}`);
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

//: `audit_type`/`in_life_audit_type` are a catalog row's stable `code` (a
//: free-form string resolved server-side against the Audit Type / In-Life
//: Audit Type catalogs), not a fixed union — see AuditTypeResponse below.
//: Renaming a catalog entry's display name never breaks an Audit's
//: reference, the same contract `sequences` uses for its codes.
export type AuditType = string;

export type AuditState =
  | "draft"
  | "qa_action"
  | "sd_action"
  | "completed"
  | "on_hold"
  | "cancelled";

export type AuditPriority = "normal" | "low" | "high" | "very_high";

export type FindingSeverity = "critical" | "major" | "minor" | "observation";

export type FindingClassification =
  | "documentation"
  | "procedural"
  | "data_integrity"
  | "equipment_facility"
  | "training"
  | "sop_deviation"
  | "other";

export type FindingState = "open" | "in_progress" | "disposition_pending" | "closed";

export type FindingDispositionOutcome =
  | "no_action_required"
  | "capa_initiated"
  | "risk_accepted"
  | "duplicate_rejected";

export type DocumentFormatState =
  | "draft"
  | "dm_action"
  | "qa_action"
  | "sd_action"
  | "completed"
  | "on_hold"
  | "cancelled";

export type FormatTaskState = "pending" | "in_progress" | "completed" | "waived";

// ── Audit ───────────────────────────────────────────────────────────────

export interface AuditListItem {
  id: string;
  audit_number: string;
  audit_type: AuditType;
  study_id: string | null;
  state: AuditState;
  lead_auditor_id: string | null;
  scheduled_date: string | null;
  priority: AuditPriority;
}

export interface AuditResponse {
  id: string;
  company_id: string;
  audit_number: string;
  audit_type: AuditType;
  in_life_audit_type: string | null;
  study_id: string | null;
  room_id: string | null;
  scope_description: string | null;
  state: AuditState;
  state_before_hold: string | null;
  lead_auditor_id: string | null;
  scheduled_date: string | null;
  actual_start_date: string | null;
  actual_end_date: string | null;
  completed_at: string | null;
  on_hold_reason: string | null;
  cancelled_reason: string | null;
  file_location: string | null;
  priority: AuditPriority;
  created_at: string;
  updated_at: string;
}

export interface AuditCreateInput {
  audit_type: AuditType;
  in_life_audit_type?: string | null;
  study_id?: string | null;
  room_id?: string | null;
  scope_description?: string | null;
  lead_auditor_id?: string | null;
  scheduled_date?: string | null;
  priority?: AuditPriority;
}

export interface AuditUpdateInput {
  audit_type?: AuditType;
  in_life_audit_type?: string | null;
  study_id?: string | null;
  room_id?: string | null;
  scope_description?: string | null;
  lead_auditor_id?: string | null;
  scheduled_date?: string | null;
  actual_start_date?: string | null;
  actual_end_date?: string | null;
  file_location?: string | null;
  priority?: AuditPriority;
}

export interface GetAuditsParams extends QadmListParams {
  state?: AuditState;
}

export function getAudits(params: GetAuditsParams = {}): Promise<Page<AuditListItem>> {
  return apiClient.get<Page<AuditListItem>>(`/qadm/audits${listQuery({ ...params })}`);
}

export function getAudit(id: string): Promise<AuditResponse> {
  return apiClient.get<AuditResponse>(`/qadm/audits/${id}`);
}

export function createAudit(data: AuditCreateInput): Promise<AuditResponse> {
  return apiClient.post<AuditResponse>("/qadm/audits", data);
}

export function updateAudit(id: string, data: AuditUpdateInput): Promise<AuditResponse> {
  return apiClient.patch<AuditResponse>(`/qadm/audits/${id}`, data);
}

export interface TransitionInput {
  target: string;
  reason?: string;
  /** The signer's signature PIN — on transitions that sign. */
  pin?: string;
  /** Drawn/typed signature (PNG data URL) — required on audit completion,
   *  document format completion and finding closure. */
  signature_image?: string;
}

export function transitionAudit(
  id: string,
  data: TransitionInput,
): Promise<AuditResponse> {
  return apiClient.post<AuditResponse>(`/qadm/audits/${id}/transition`, data);
}

export function resumeAudit(id: string): Promise<AuditResponse> {
  return apiClient.post<AuditResponse>(`/qadm/audits/${id}/resume`, {});
}

// ── Audit Type / In-Life Audit Type config (configurable catalogs) ──────
//
// Replaces the hardcoded audit-type value set — both are real, tenant-
// editable catalog rows addressed by a stable `code`, the same contract
// Document Format Type (below) uses for its `id`. `audit_type`/
// `in_life_audit_type` on an Audit reference these by `code`, not `id`.

export interface AuditTypeResponse {
  id: string;
  code: string;
  name: string;
  sequence: number;
  description: string | null;
  is_in_life: boolean;
  is_active: boolean;
}

export interface AuditTypeCreateInput {
  code: string;
  name: string;
  sequence?: number;
  description?: string | null;
  is_in_life?: boolean;
}

export interface AuditTypeUpdateInput {
  code?: string;
  name?: string;
  sequence?: number;
  description?: string | null;
  is_in_life?: boolean;
  is_active?: boolean;
}

export function getAuditTypes(includeInactive = false, q?: string): Promise<AuditTypeResponse[]> {
  const qs = listQuery({ include_inactive: includeInactive ? "true" : undefined, q });
  return apiClient.get<AuditTypeResponse[]>(`/qadm/audit-types${qs}`);
}

export function getAuditType(id: string): Promise<AuditTypeResponse> {
  return apiClient.get<AuditTypeResponse>(`/qadm/audit-types/${id}`);
}

export function createAuditType(data: AuditTypeCreateInput): Promise<AuditTypeResponse> {
  return apiClient.post<AuditTypeResponse>("/qadm/audit-types", data);
}

export function updateAuditType(
  id: string,
  data: AuditTypeUpdateInput,
): Promise<AuditTypeResponse> {
  return apiClient.patch<AuditTypeResponse>(`/qadm/audit-types/${id}`, data);
}

export interface InLifeAuditTypeResponse {
  id: string;
  code: string;
  name: string;
  sequence: number;
  description: string | null;
  is_active: boolean;
}

export interface InLifeAuditTypeCreateInput {
  code: string;
  name: string;
  sequence?: number;
  description?: string | null;
}

export interface InLifeAuditTypeUpdateInput {
  code?: string;
  name?: string;
  sequence?: number;
  description?: string | null;
  is_active?: boolean;
}

export function getInLifeAuditTypes(
  includeInactive = false,
  q?: string,
): Promise<InLifeAuditTypeResponse[]> {
  const qs = listQuery({ include_inactive: includeInactive ? "true" : undefined, q });
  return apiClient.get<InLifeAuditTypeResponse[]>(`/qadm/in-life-audit-types${qs}`);
}

export function getInLifeAuditType(id: string): Promise<InLifeAuditTypeResponse> {
  return apiClient.get<InLifeAuditTypeResponse>(`/qadm/in-life-audit-types/${id}`);
}

export function createInLifeAuditType(
  data: InLifeAuditTypeCreateInput,
): Promise<InLifeAuditTypeResponse> {
  return apiClient.post<InLifeAuditTypeResponse>("/qadm/in-life-audit-types", data);
}

export function updateInLifeAuditType(
  id: string,
  data: InLifeAuditTypeUpdateInput,
): Promise<InLifeAuditTypeResponse> {
  return apiClient.patch<InLifeAuditTypeResponse>(`/qadm/in-life-audit-types/${id}`, data);
}

// ── Finding ─────────────────────────────────────────────────────────────

export interface FindingResponse {
  id: string;
  company_id: string;
  audit_id: string;
  sequence_in_audit: number;
  title: string;
  description: string;
  severity: FindingSeverity;
  classification: FindingClassification;
  assignee_id: string | null;
  state: FindingState;
  disposition_outcome: FindingDispositionOutcome | null;
  disposition_reason: string | null;
  due_date: string | null;
  closed_at: string | null;
  capa_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface FindingCreateInput {
  title: string;
  description: string;
  severity: FindingSeverity;
  classification: FindingClassification;
  assignee_id?: string | null;
  due_date?: string | null;
}

export function getFindingsForAudit(auditId: string): Promise<FindingResponse[]> {
  return apiClient.get<FindingResponse[]>(`/qadm/audits/${auditId}/findings`);
}

export function getFinding(id: string): Promise<FindingResponse> {
  return apiClient.get<FindingResponse>(`/qadm/findings/${id}`);
}

export function createFinding(
  auditId: string,
  data: FindingCreateInput,
): Promise<FindingResponse> {
  return apiClient.post<FindingResponse>(`/qadm/audits/${auditId}/findings`, data);
}

export interface FindingTransitionInput extends TransitionInput {
  disposition_outcome?: FindingDispositionOutcome;
  disposition_reason?: string;
}

export function transitionFinding(
  id: string,
  data: FindingTransitionInput,
): Promise<FindingResponse> {
  return apiClient.post<FindingResponse>(`/qadm/findings/${id}/transition`, data);
}

// ── Document Format config (format types + task templates) [Phase 3] ───

export interface DocumentFormatTaskTemplateResponse {
  id: string;
  format_type_id: string;
  name: string;
  sequence: number;
  is_required: boolean;
  is_active: boolean;
}

export interface DocumentFormatTaskTemplateCreateInput {
  name: string;
  sequence?: number;
  is_required?: boolean;
}

export interface DocumentFormatTaskTemplateUpdateInput {
  name?: string;
  sequence?: number;
  is_required?: boolean;
  is_active?: boolean;
}

export interface DocumentFormatTypeResponse {
  id: string;
  name: string;
  standard_time_frame_days: number;
  is_active: boolean;
  tasks: DocumentFormatTaskTemplateResponse[];
}

export interface DocumentFormatTypeCreateInput {
  name: string;
  standard_time_frame_days: number;
}

export interface DocumentFormatTypeUpdateInput {
  name?: string;
  standard_time_frame_days?: number;
  is_active?: boolean;
}

export function getDocumentFormatTypes(
  includeInactive = false,
  q?: string,
): Promise<DocumentFormatTypeResponse[]> {
  const qs = listQuery({ include_inactive: includeInactive ? "true" : undefined, q });
  return apiClient.get<DocumentFormatTypeResponse[]>(`/qadm/document-format-types${qs}`);
}

export function getDocumentFormatType(id: string): Promise<DocumentFormatTypeResponse> {
  return apiClient.get<DocumentFormatTypeResponse>(`/qadm/document-format-types/${id}`);
}

export function createDocumentFormatType(
  data: DocumentFormatTypeCreateInput,
): Promise<DocumentFormatTypeResponse> {
  return apiClient.post<DocumentFormatTypeResponse>("/qadm/document-format-types", data);
}

export function updateDocumentFormatType(
  id: string,
  data: DocumentFormatTypeUpdateInput,
): Promise<DocumentFormatTypeResponse> {
  return apiClient.patch<DocumentFormatTypeResponse>(`/qadm/document-format-types/${id}`, data);
}

export function createDocumentFormatTaskTemplate(
  formatTypeId: string,
  data: DocumentFormatTaskTemplateCreateInput,
): Promise<DocumentFormatTaskTemplateResponse> {
  return apiClient.post<DocumentFormatTaskTemplateResponse>(
    `/qadm/document-format-types/${formatTypeId}/tasks`,
    data,
  );
}

export function updateDocumentFormatTaskTemplate(
  templateId: string,
  data: DocumentFormatTaskTemplateUpdateInput,
): Promise<DocumentFormatTaskTemplateResponse> {
  return apiClient.patch<DocumentFormatTaskTemplateResponse>(
    `/qadm/document-format-task-templates/${templateId}`,
    data,
  );
}

// ── Document Format [Phase 3] ────────────────────────────────────────────

export interface DocumentFormatListItem {
  id: string;
  production_number: string;
  study_id: string | null;
  format_type_id: string;
  state: DocumentFormatState;
  due_date: string | null;
}

export interface DocumentFormatResponse {
  id: string;
  company_id: string;
  production_number: string;
  study_id: string | null;
  format_type_id: string;
  state: DocumentFormatState;
  state_before_hold: string | null;
  dm_owner_id: string | null;
  qa_owner_id: string | null;
  sd_owner_id: string | null;
  due_date: string | null;
  completed_at: string | null;
  on_hold_reason: string | null;
  cancelled_reason: string | null;
  file_location: string | null;
  created_by_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentFormatCreateInput {
  study_id?: string | null;
  format_type_id: string;
  dm_owner_id?: string | null;
  qa_owner_id?: string | null;
  sd_owner_id?: string | null;
  task_template_ids?: string[] | null;
}

export interface DocumentFormatUpdateInput {
  file_location?: string | null;
  study_id?: string | null;
  format_type_id?: string;
  dm_owner_id?: string | null;
  qa_owner_id?: string | null;
  sd_owner_id?: string | null;
}

export interface DocumentFormatTaskResponse {
  id: string;
  production_id: string;
  template_task_id: string | null;
  name: string;
  sequence: number;
  is_required: boolean;
  state: FormatTaskState;
  assignee_id: string | null;
  completed_at: string | null;
  waived_reason: string | null;
  /** False for an already-worked task kept after its template was deactivated
   *  on the format type — it is then never required. */
  on_format_type: boolean;
}

export interface GetDocumentFormatsParams extends QadmListParams {
  state?: DocumentFormatState;
}

export function getDocumentFormats(
  params: GetDocumentFormatsParams = {},
): Promise<Page<DocumentFormatListItem>> {
  return apiClient.get<Page<DocumentFormatListItem>>(
    `/qadm/document-formats${listQuery({ ...params })}`,
  );
}

export function getDocumentFormat(id: string): Promise<DocumentFormatResponse> {
  return apiClient.get<DocumentFormatResponse>(`/qadm/document-formats/${id}`);
}

export function updateDocumentFormat(
  id: string,
  data: DocumentFormatUpdateInput,
): Promise<DocumentFormatResponse> {
  return apiClient.patch<DocumentFormatResponse>(`/qadm/document-formats/${id}`, data);
}

export function createDocumentFormat(
  data: DocumentFormatCreateInput,
): Promise<DocumentFormatResponse> {
  return apiClient.post<DocumentFormatResponse>("/qadm/document-formats", data);
}

export function transitionDocumentFormat(
  id: string,
  data: TransitionInput,
): Promise<DocumentFormatResponse> {
  return apiClient.post<DocumentFormatResponse>(
    `/qadm/document-formats/${id}/transition`,
    data,
  );
}

export function resumeDocumentFormat(id: string): Promise<DocumentFormatResponse> {
  return apiClient.post<DocumentFormatResponse>(`/qadm/document-formats/${id}/resume`, {});
}

export function getDocumentFormatTasks(
  productionId: string,
): Promise<DocumentFormatTaskResponse[]> {
  return apiClient.get<DocumentFormatTaskResponse[]>(
    `/qadm/document-formats/${productionId}/tasks`,
  );
}

export interface FormatTaskTransitionInput {
  target: FormatTaskState;
  reason?: string;
}

export function transitionDocumentFormatTask(
  productionId: string,
  taskId: string,
  data: FormatTaskTransitionInput,
): Promise<DocumentFormatTaskResponse> {
  return apiClient.post<DocumentFormatTaskResponse>(
    `/qadm/document-formats/${productionId}/tasks/${taskId}/transition`,
    data,
  );
}

export function updateDocumentFormatTask(
  productionId: string,
  taskId: string,
  data: { assignee_id: string | null },
): Promise<DocumentFormatTaskResponse> {
  return apiClient.patch<DocumentFormatTaskResponse>(
    `/qadm/document-formats/${productionId}/tasks/${taskId}`,
    data,
  );
}

export function getDocumentFormatSignatures(
  productionId: string,
): Promise<SignatureResponse[]> {
  return apiClient.get<SignatureResponse[]>(
    `/qadm/document-formats/${productionId}/signatures`,
  );
}

// ── Document Format Action (ad-hoc follow-up items) ────────────────────────
//
// Mirrors the legacy's ``study.format.action`` — the kanban card's "pending
// task" indicator reads from this, not the structured checklist above.

export type DocumentFormatActionState = "draft" | "in_progress" | "completed" | "cancelled";

export interface DocumentFormatActionResponse {
  id: string;
  production_id: string;
  title: string;
  description: string | null;
  assignee_id: string | null;
  due_date: string | null;
  state: DocumentFormatActionState;
  completed_at: string | null;
}

export interface DocumentFormatActionCreateInput {
  title: string;
  description?: string | null;
  assignee_id?: string | null;
  due_date?: string | null;
}

export interface DocumentFormatActionUpdateInput {
  title?: string;
  description?: string | null;
  assignee_id?: string | null;
  due_date?: string | null;
  state?: DocumentFormatActionState;
}

export function listDocumentFormatActions(
  productionId: string,
): Promise<DocumentFormatActionResponse[]> {
  return apiClient.get<DocumentFormatActionResponse[]>(
    `/qadm/document-formats/${productionId}/actions`,
  );
}

export function createDocumentFormatAction(
  productionId: string,
  data: DocumentFormatActionCreateInput,
): Promise<DocumentFormatActionResponse> {
  return apiClient.post<DocumentFormatActionResponse>(
    `/qadm/document-formats/${productionId}/actions`,
    data,
  );
}

export function updateDocumentFormatAction(
  productionId: string,
  actionId: string,
  data: DocumentFormatActionUpdateInput,
): Promise<DocumentFormatActionResponse> {
  return apiClient.patch<DocumentFormatActionResponse>(
    `/qadm/document-formats/${productionId}/actions/${actionId}`,
    data,
  );
}

export const DOCUMENT_FORMAT_ACTION_STATE_LABELS: Record<DocumentFormatActionState, string> = {
  draft: "Draft",
  in_progress: "In Progress",
  completed: "Completed",
  cancelled: "Cancelled",
};

// ── CAPA [Phase 4] ────────────────────────────────────────────────────────

export type CapaSourceType =
  | "audit_finding"
  | "deviation"
  | "ncr"
  | "management_review"
  | "customer_complaint"
  | "trend_analysis"
  | "other";

export type RootCauseMethod = "five_whys" | "fishbone_ishikawa" | "fmea" | "other";

export type CapaEffectivenessOutcome = "effective" | "not_effective" | "inconclusive";

export type CapaState =
  | "draft"
  | "investigation"
  | "action_planning"
  | "implementation"
  | "pending_effectiveness_check"
  | "closed"
  | "cancelled";

export type CapaActionState = "pending" | "in_progress" | "completed";

export interface CapaListItem {
  id: string;
  capa_number: string;
  source_type: CapaSourceType;
  owner_id: string | null;
  state: CapaState;
  due_date: string | null;
}

export interface CapaResponse {
  id: string;
  company_id: string;
  capa_number: string;
  source_type: CapaSourceType;
  source_id: string | null;
  problem_description: string;
  root_cause_method: RootCauseMethod | null;
  root_cause_summary: string | null;
  corrective_action_plan: string | null;
  preventive_action_plan: string | null;
  owner_id: string | null;
  due_date: string | null;
  implementation_notes: string | null;
  implemented_at: string | null;
  effectiveness_check_due_date: string | null;
  effectiveness_check_notes: string | null;
  effectiveness_check_outcome: CapaEffectivenessOutcome | null;
  state: CapaState;
  closed_at: string | null;
  cancelled_reason: string | null;
  created_at: string;
  updated_at: string;
}

export interface CapaCreateInput {
  source_type: CapaSourceType;
  problem_description: string;
  owner_id?: string | null;
  due_date?: string | null;
}

export interface CapaUpdateInput {
  problem_description?: string;
  root_cause_method?: RootCauseMethod | null;
  root_cause_summary?: string | null;
  corrective_action_plan?: string | null;
  preventive_action_plan?: string | null;
  owner_id?: string | null;
  due_date?: string | null;
  implementation_notes?: string | null;
  implemented_at?: string | null;
  effectiveness_check_due_date?: string | null;
  effectiveness_check_notes?: string | null;
  effectiveness_check_outcome?: CapaEffectivenessOutcome | null;
}

export interface GetCapasParams extends QadmListParams {
  state?: CapaState;
}

export function getCapas(params: GetCapasParams = {}): Promise<Page<CapaListItem>> {
  return apiClient.get<Page<CapaListItem>>(`/qadm/capas${listQuery({ ...params })}`);
}

export function getCapa(id: string): Promise<CapaResponse> {
  return apiClient.get<CapaResponse>(`/qadm/capas/${id}`);
}

export function createCapa(data: CapaCreateInput): Promise<CapaResponse> {
  return apiClient.post<CapaResponse>("/qadm/capas", data);
}

export function updateCapa(id: string, data: CapaUpdateInput): Promise<CapaResponse> {
  return apiClient.patch<CapaResponse>(`/qadm/capas/${id}`, data);
}

export function transitionCapa(id: string, data: TransitionInput): Promise<CapaResponse> {
  return apiClient.post<CapaResponse>(`/qadm/capas/${id}/transition`, data);
}

export function getCapaSignatures(capaId: string): Promise<SignatureResponse[]> {
  return apiClient.get<SignatureResponse[]>(`/qadm/capas/${capaId}/signatures`);
}

export function convertFindingToCapa(findingId: string): Promise<CapaResponse> {
  return apiClient.post<CapaResponse>(`/qadm/findings/${findingId}/convert-to-capa`, {});
}

export interface CapaActionResponse {
  id: string;
  capa_id: string;
  description: string;
  owner_id: string | null;
  due_date: string | null;
  state: CapaActionState;
  completed_at: string | null;
}

export interface CapaActionCreateInput {
  description: string;
  owner_id?: string | null;
  due_date?: string | null;
}

export interface CapaActionUpdateInput {
  description?: string;
  owner_id?: string | null;
  due_date?: string | null;
  state?: CapaActionState;
}

export function listCapaActions(capaId: string): Promise<CapaActionResponse[]> {
  return apiClient.get<CapaActionResponse[]>(`/qadm/capas/${capaId}/actions`);
}

export function createCapaAction(
  capaId: string,
  data: CapaActionCreateInput,
): Promise<CapaActionResponse> {
  return apiClient.post<CapaActionResponse>(`/qadm/capas/${capaId}/actions`, data);
}

export function updateCapaAction(
  capaId: string,
  actionId: string,
  data: CapaActionUpdateInput,
): Promise<CapaActionResponse> {
  return apiClient.patch<CapaActionResponse>(`/qadm/capas/${capaId}/actions/${actionId}`, data);
}

// ── Deviation / NCR [Phase 5] ───────────────────────────────────────────

export type DeviationRecordType = "deviation" | "non_conformance";

export type DeviationState = "draft" | "investigation" | "disposition_pending" | "closed" | "cancelled";

export type DeviationDispositionOutcome =
  | "capa_required"
  | "closed_no_capa"
  | "risk_accepted"
  | "rejected_not_a_deviation";

export interface DeviationListItem {
  id: string;
  deviation_number: string;
  record_type: DeviationRecordType;
  study_id: string | null;
  state: DeviationState;
  disposition_outcome: DeviationDispositionOutcome | null;
}

export interface DeviationResponse {
  id: string;
  company_id: string;
  deviation_number: string;
  record_type: DeviationRecordType;
  study_id: string | null;
  room_id: string | null;
  reported_by_id: string | null;
  description: string;
  immediate_containment_action: string | null;
  investigation_summary: string | null;
  root_cause_summary: string | null;
  disposition_outcome: DeviationDispositionOutcome | null;
  disposition_reason: string | null;
  recurrence_flag: boolean;
  recurrence_of_id: string | null;
  capa_id: string | null;
  state: DeviationState;
  closed_at: string | null;
  cancelled_reason: string | null;
  created_at: string;
  updated_at: string;
}

export interface DeviationCreateInput {
  record_type: DeviationRecordType;
  description: string;
  study_id?: string | null;
  room_id?: string | null;
  reported_by_id?: string | null;
}

export interface DeviationUpdateInput {
  description?: string;
  immediate_containment_action?: string | null;
  investigation_summary?: string | null;
  root_cause_summary?: string | null;
  disposition_outcome?: DeviationDispositionOutcome | null;
  disposition_reason?: string | null;
  study_id?: string | null;
  room_id?: string | null;
  reported_by_id?: string | null;
  recurrence_of_id?: string | null;
}

export interface GetDeviationsParams extends QadmListParams {
  state?: DeviationState;
  record_type?: DeviationRecordType;
}

export function getDeviations(
  params: GetDeviationsParams = {},
): Promise<Page<DeviationListItem>> {
  return apiClient.get<Page<DeviationListItem>>(`/qadm/deviations${listQuery({ ...params })}`);
}

export function getDeviation(id: string): Promise<DeviationResponse> {
  return apiClient.get<DeviationResponse>(`/qadm/deviations/${id}`);
}

export function createDeviation(data: DeviationCreateInput): Promise<DeviationResponse> {
  return apiClient.post<DeviationResponse>("/qadm/deviations", data);
}

export function updateDeviation(
  id: string,
  data: DeviationUpdateInput,
): Promise<DeviationResponse> {
  return apiClient.patch<DeviationResponse>(`/qadm/deviations/${id}`, data);
}

export function transitionDeviation(
  id: string,
  data: TransitionInput,
): Promise<DeviationResponse> {
  return apiClient.post<DeviationResponse>(`/qadm/deviations/${id}/transition`, data);
}

export function getDeviationSignatures(deviationId: string): Promise<SignatureResponse[]> {
  return apiClient.get<SignatureResponse[]>(`/qadm/deviations/${deviationId}/signatures`);
}

export function convertDeviationToCapa(deviationId: string): Promise<CapaResponse> {
  return apiClient.post<CapaResponse>(`/qadm/deviations/${deviationId}/convert-to-capa`, {});
}

// ── Signatures ──────────────────────────────────────────────────────────

export interface SignatureResponse {
  id: string;
  entity_type: string;
  entity_id: string;
  meaning: string;
  signed_meaning: string;
  signer_id: string;
  signed_at: string;
  reason: string | null;
  /** The signer's drawn/typed signature, when that signing step captured one. */
  signature_image_base64?: string | null;
}

export function getAuditSignatures(auditId: string): Promise<SignatureResponse[]> {
  return apiClient.get<SignatureResponse[]>(`/qadm/audits/${auditId}/signatures`);
}

export function getFindingSignatures(findingId: string): Promise<SignatureResponse[]> {
  return apiClient.get<SignatureResponse[]>(`/qadm/findings/${findingId}/signatures`);
}

// ── Lookups (study/room pickers) ────────────────────────────────────────

export interface StudyLookupItem {
  id: string;
  study_number: string | null;
  title: string;
}

export function searchQadmStudies(q: string): Promise<StudyLookupItem[]> {
  const qs = new URLSearchParams();
  if (q) qs.set("q", q);
  const query = qs.toString();
  return apiClient.get<StudyLookupItem[]>(`/qadm/studies/lookup${query ? `?${query}` : ""}`);
}

export interface RoomLookupItem {
  id: string;
  name: string;
}

export function searchQadmRooms(q: string): Promise<RoomLookupItem[]> {
  const qs = new URLSearchParams();
  if (q) qs.set("q", q);
  const query = qs.toString();
  return apiClient.get<RoomLookupItem[]>(`/qadm/rooms/lookup${query ? `?${query}` : ""}`);
}

export function getQadmRoom(roomId: string): Promise<RoomLookupItem> {
  return apiClient.get<RoomLookupItem>(`/qadm/rooms/${roomId}`);
}

export type DocumentOwnerRole = "dm" | "qa" | "sd";

export interface DocumentOwnerLookupItem {
  id: string;
  email: string;
  full_name: string | null;
}

/**
 * Users eligible for the DM/QA/SD owner fields — i.e. who hold that role's
 * review permission (`report_dm_action` / `report_qa_action` /
 * `report_sd_action`), via a dedicated group or a ladder role like Quality
 * Admin that bundles it. Narrower than `listUserDirectory`, same reasoning
 * as the Study/Room lookups above.
 */
export function searchDocumentOwners(
  role: DocumentOwnerRole,
): Promise<DocumentOwnerLookupItem[]> {
  const qs = new URLSearchParams({ role });
  return apiClient.get<DocumentOwnerLookupItem[]>(
    `/qadm/document-formats/owners/lookup?${qs.toString()}`,
  );
}

// ── Display labels ──────────────────────────────────────────────────────

export const AUDIT_PRIORITY_LABELS: Record<AuditPriority, string> = {
  normal: "Normal",
  low: "Low",
  high: "High",
  very_high: "Very High",
};

export const AUDIT_STATE_LABELS: Record<AuditState, string> = {
  draft: "Draft",
  qa_action: "QA Review",
  sd_action: "SD Review",
  completed: "Completed",
  on_hold: "On Hold",
  cancelled: "Cancelled",
};

export const FINDING_STATE_LABELS: Record<FindingState, string> = {
  open: "Open",
  in_progress: "In Progress",
  disposition_pending: "Disposition Pending",
  closed: "Closed",
};

export const FINDING_SEVERITY_LABELS: Record<FindingSeverity, string> = {
  critical: "Critical",
  major: "Major",
  minor: "Minor",
  observation: "Observation",
};

export const FINDING_CLASSIFICATION_LABELS: Record<FindingClassification, string> = {
  documentation: "Documentation",
  procedural: "Procedural",
  data_integrity: "Data Integrity",
  equipment_facility: "Equipment/Facility",
  training: "Training",
  sop_deviation: "SOP Deviation",
  other: "Other",
};

export const FINDING_DISPOSITION_LABELS: Record<FindingDispositionOutcome, string> = {
  no_action_required: "No Action Required",
  capa_initiated: "CAPA Initiated",
  risk_accepted: "Risk Accepted",
  duplicate_rejected: "Duplicate/Rejected",
};

export const DOCUMENT_FORMAT_STATE_LABELS: Record<DocumentFormatState, string> = {
  draft: "Draft",
  dm_action: "DM Review",
  qa_action: "QA Review",
  sd_action: "SD Review",
  completed: "Completed",
  on_hold: "On Hold",
  cancelled: "Cancelled",
};

export const FORMAT_TASK_STATE_LABELS: Record<FormatTaskState, string> = {
  pending: "Pending",
  in_progress: "In Progress",
  completed: "Completed",
  waived: "Waived",
};

export const CAPA_STATE_LABELS: Record<CapaState, string> = {
  draft: "Draft",
  investigation: "Investigation",
  action_planning: "Action Planning",
  implementation: "Implementation",
  pending_effectiveness_check: "Pending Effectiveness Check",
  closed: "Closed",
  cancelled: "Cancelled",
};

export const CAPA_SOURCE_TYPE_LABELS: Record<CapaSourceType, string> = {
  audit_finding: "Audit Finding",
  deviation: "Deviation",
  ncr: "Non-Conformance",
  management_review: "Management Review",
  customer_complaint: "Customer Complaint",
  trend_analysis: "Trend Analysis",
  other: "Other",
};

export const ROOT_CAUSE_METHOD_LABELS: Record<RootCauseMethod, string> = {
  five_whys: "5 Whys",
  fishbone_ishikawa: "Fishbone/Ishikawa",
  fmea: "FMEA",
  other: "Other",
};

export const CAPA_EFFECTIVENESS_OUTCOME_LABELS: Record<CapaEffectivenessOutcome, string> = {
  effective: "Effective",
  not_effective: "Not Effective",
  inconclusive: "Inconclusive",
};

export const CAPA_ACTION_STATE_LABELS: Record<CapaActionState, string> = {
  pending: "Pending",
  in_progress: "In Progress",
  completed: "Completed",
};

export const DEVIATION_RECORD_TYPE_LABELS: Record<DeviationRecordType, string> = {
  deviation: "Deviation",
  non_conformance: "Non-Conformance",
};

export const DEVIATION_STATE_LABELS: Record<DeviationState, string> = {
  draft: "Draft",
  investigation: "Investigation",
  disposition_pending: "Disposition Pending",
  closed: "Closed",
  cancelled: "Cancelled",
};

export const DEVIATION_DISPOSITION_LABELS: Record<DeviationDispositionOutcome, string> = {
  capa_required: "CAPA Required",
  closed_no_capa: "Closed, No CAPA",
  risk_accepted: "Risk Accepted",
  rejected_not_a_deviation: "Rejected — Not a Deviation",
};

// ── Quality Dashboard [Phase 6] ─────────────────────────────────────────

export interface QadmDashboardItem {
  id: string;
  label: string;
  due_date: string | null;
  href: string;
}

export interface QadmDashboardKpi {
  count: number;
  items: QadmDashboardItem[];
}

export interface QadmDashboardResponse {
  open_findings: QadmDashboardKpi;
  open_capas: QadmDashboardKpi;
  capas_overdue_effectiveness: QadmDashboardKpi;
  open_deviations: QadmDashboardKpi;
  document_formats_due_soon: QadmDashboardKpi;
  audits_overdue: QadmDashboardKpi;
}

export function getQadmDashboard(): Promise<QadmDashboardResponse> {
  return apiClient.get<QadmDashboardResponse>("/qadm/dashboard");
}

// ── PDF Reports [Phase 6] ────────────────────────────────────────────────
//
// Fetched as a Blob (not a plain <a href>) — the Bearer token lives in
// memory, not a cookie, so an authenticated PDF route can't be reached by a
// plain link. See core/report_engine.py::pdf_response's docstring for why
// these routes end in a bare "/pdf" segment rather than a .pdf extension.

export function fetchAuditPdf(auditId: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(`/qadm/audits/${auditId}/pdf?inline=${inline}`);
}

export function fetchCapaPdf(capaId: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(`/qadm/capas/${capaId}/pdf?inline=${inline}`);
}

export function fetchDeviationPdf(deviationId: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(`/qadm/deviations/${deviationId}/pdf?inline=${inline}`);
}

export function fetchDocumentFormatPdf(productionId: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(`/qadm/document-formats/${productionId}/pdf?inline=${inline}`);
}

// ── Record pager ────────────────────────────────────────────────────────
//
// Scopes for the "3 / 42 ‹ ›" pager on each record page
// (components/shared/RecordPager), and, for the server-paged registers, one
// page of the register's ids in its order so the pager can step past the page
// the list had loaded. The catalogs and an audit's findings are loaded whole.

export const AUDIT_PAGER_SCOPE = "qadm.audits";
export const FINDING_PAGER_SCOPE = "qadm.findings";
export const AUDIT_TYPE_PAGER_SCOPE = "qadm.audit-types";
export const IN_LIFE_AUDIT_TYPE_PAGER_SCOPE = "qadm.in-life-audit-types";
export const CAPA_PAGER_SCOPE = "qadm.capas";
export const DEVIATION_PAGER_SCOPE = "qadm.deviations";
export const DOCUMENT_FORMAT_PAGER_SCOPE = "qadm.document-formats";
export const DOCUMENT_FORMAT_TYPE_PAGER_SCOPE = "qadm.document-format-types";

/** The Document Formats kanban's columns, left to right. */
export const DOCUMENT_FORMAT_KANBAN_STATES: DocumentFormatState[] = [
  "draft",
  "dm_action",
  "qa_action",
  "sd_action",
  "completed",
  "on_hold",
  "cancelled",
];

function pagerPage<P extends QadmListParams>(
  fetch: (params: P) => Promise<Page<{ id: string }>>,
): FetchRecordPage {
  return (query, page, size) =>
    fetch({ ...(query as P), page, size }).then((r) => ({
      ids: r.items.map((item) => item.id),
      total: r.total,
    }));
}

export const fetchAuditPagerPage = pagerPage(getAudits);
export const fetchCapaPagerPage = pagerPage(getCapas);
export const fetchDeviationPagerPage = pagerPage(getDeviations);

/** `query.kanban`: the kanban groups each page by state (it never regroups
 *  across pages), so the pager steps through a page column by column, as the
 *  board shows it. */
export const fetchDocumentFormatPagerPage: FetchRecordPage = (query, page, size) => {
  const { kanban, ...params } = query as GetDocumentFormatsParams & { kanban?: boolean };
  return getDocumentFormats({ ...params, page, size }).then((r) => {
    const items = kanban
      ? DOCUMENT_FORMAT_KANBAN_STATES.flatMap((state) => r.items.filter((f) => f.state === state))
      : r.items;
    return { ids: items.map((f) => f.id), total: r.total };
  });
};

// ── Bulk delete ─────────────────────────────────────────────────────────
//
// `POST /qadm/<resource>/bulk-delete` with `{ids}`. Only draft / unsigned /
// unused records are deletable; anything else comes back in `skipped` with the
// reason, and the rest are deleted (not all-or-nothing).

export interface BulkDeleteSkipped {
  id: string;
  reason: string;
}

export interface BulkDeleteResult {
  deleted: number;
  skipped: BulkDeleteSkipped[];
}

// The backend caps `ids` at 100 per request; selections can span pages, so
// send in chunks and merge the outcomes.
async function bulkDelete(resource: string, ids: string[]): Promise<BulkDeleteResult> {
  const merged: BulkDeleteResult = { deleted: 0, skipped: [] };
  for (let i = 0; i < ids.length; i += 100) {
    const part = await apiClient.post<BulkDeleteResult>(`/qadm/${resource}/bulk-delete`, {
      ids: ids.slice(i, i + 100),
    });
    merged.deleted += part.deleted;
    merged.skipped.push(...part.skipped);
  }
  return merged;
}

export const bulkDeleteAudits = (ids: string[]) => bulkDelete("audits", ids);
export const bulkDeleteCapas = (ids: string[]) => bulkDelete("capas", ids);
export const bulkDeleteDeviations = (ids: string[]) => bulkDelete("deviations", ids);
export const bulkDeleteDocumentFormats = (ids: string[]) => bulkDelete("document-formats", ids);
export const bulkDeleteAuditTypes = (ids: string[]) => bulkDelete("audit-types", ids);
export const bulkDeleteInLifeAuditTypes = (ids: string[]) => bulkDelete("in-life-audit-types", ids);
export const bulkDeleteDocumentFormatTypes = (ids: string[]) =>
  bulkDelete("document-format-types", ids);

// ── Catalog CSV import (bulk create) ────────────────────────────────────
//
// `POST /qadm/<catalog>/import` with `{rows, dry_run}`. dry_run=true is the
// preview (nothing written); dry_run=false writes the rows tagged "create".

export type CatalogImportAction = "create" | "skip" | "error";

export interface CatalogImportRowResult {
  row: number;
  action: CatalogImportAction;
  message: string | null;
}

export interface CatalogImportResult {
  rows: CatalogImportRowResult[];
  created: number;
}

export type CatalogImportResource =
  | "audit-types"
  | "in-life-audit-types"
  | "document-format-types";

export function importCatalog(
  resource: CatalogImportResource,
  rows: Record<string, unknown>[],
  dryRun: boolean,
): Promise<CatalogImportResult> {
  return apiClient.post<CatalogImportResult>(`/qadm/${resource}/import`, {
    rows,
    dry_run: dryRun,
  });
}
