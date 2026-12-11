import { apiClient } from "@/lib/api-client";
import type { FetchRecordPage } from "@/lib/record-pager";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";

// Deviation Tracker — standalone GLP deviation/CAPA module. Backend is
// served at /deviation_tracker. Deliberately separate from qadm's own
// (also-named) Deviation/NCR + CAPA system — see
// docs/JIRA_DEVIATION_TRACKER_SPRINTS.md's "Relationship to qadm" section.

// ── Shared ──────────────────────────────────────────────────────────────

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface TransitionInput {
  target: string;
  reason?: string;
  /** The signer's signature PIN — on transitions that sign. */
  pin?: string;
  /** A drawn/typed signature image (base64 PNG data URL) — required on any
   *  transition that actually signs; see domain/state_machine.py's
   *  `required_signature` for which ones. */
  signature_image?: string;
}

export interface SignatureResponse {
  id: string;
  entity_type: string;
  entity_id: string;
  meaning: string;
  signed_meaning: string;
  signer_id: string;
  signed_at: string;
  reason: string | null;
  signature_image_base64: string | null;
}

// ── Field limits (mirror backend schemas.py / models.py column widths) ──

/** Free-text (`Text`) fields — `LONG_TEXT_MAX` in schemas.py. */
export const DVT_TEXT_MAX = 10_000;
/** Rich-text (HTML) fields — `RICH_TEXT_MAX` in schemas.py. */
export const DVT_RICH_TEXT_MAX = 50_000;
/** `String(n)` column widths on dvt_deviation / the catalogs. */
export const DVT_MAX = {
  code: 32,
  name: 255,
  sop_number: 64,
  sop_section: 128,
  sop_section_title: 255,
  protocol_section: 128,
  protocol_section_title: 255,
  method_number: 64,
  method_section: 128,
  method_section_title: 255,
  method_sequence: 64,
  external_study_director: 255,
  protocol_deviation_number: 64,
  facility_deviation_number: 64,
  study_number: 64,
  affected_animal: 255,
  study_day: 32,
} as const;
/** Postgres INTEGER — the catalogs' `sequence` column. */
export const DVT_MAX_INT = 2_147_483_647;

/**
 * Reload a record's History (Chatter) panel after a mutation (CB-25). The
 * shared Chatter widget refetches when this event names its record — the same
 * event the live Synapse stream dispatches.
 */
export function refreshDvtHistory(resModel: "dvt_deviation" | "dvt_capa", resId: string): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent(SYNAPSE_CHATTER_EVENT, { detail: { res_model: resModel, res_id: resId } }),
  );
}

// ── Enums ───────────────────────────────────────────────────────────────

export type DeviationRecordType = "deviation" | "non_conformance";

export type DeviationClassification = "study" | "facility";

export type DeviationSecondaryClassification = "sop" | "protocol" | "glp" | "method";

export type DeviationFunctionalArea =
  | "animal_care"
  | "analytical"
  | "clinical_lab"
  | "histology_necropsy"
  | "in_life"
  | "surgery"
  | "formulation"
  | "facility";

export type DeviationDepartment =
  | "pharmacology"
  | "pharmacokinetics"
  | "toxicology"
  | "analytical"
  | "facility";

export type DeviationSeverity = "none" | "minor" | "major" | "critical";

export type DeviationDispositionOutcome =
  | "capa_required"
  | "closed_no_capa"
  | "risk_accepted"
  | "rejected_not_a_deviation";

export type DeviationState =
  | "draft"
  | "in_progress"
  | "reviewed"
  | "author_signed"
  | "completed"
  | "cancelled";

export type CapaType = "corrective" | "preventive" | "both";

export type RootCauseMethod = "five_whys" | "fishbone_ishikawa" | "fmea" | "other";

export type CapaPriority = "low" | "medium" | "high" | "urgent";

export type CapaState =
  | "draft"
  | "approved"
  | "in_progress"
  | "completed"
  | "verified"
  | "closed"
  | "cancelled";

export type CapaActionState = "pending" | "in_progress" | "completed";

// ── Categories / GLP Subsections (configuration catalogs) ───────────────

export interface CategoryResponse {
  id: string;
  code: string;
  name: string;
  description: string | null;
  sequence: number;
  is_active: boolean;
}

export interface CategoryCreateInput {
  code: string;
  name: string;
  description?: string | null;
  sequence?: number;
}

export interface CategoryUpdateInput {
  name?: string;
  description?: string | null;
  sequence?: number;
  is_active?: boolean;
}

export function getCategories(includeInactive = false, q?: string): Promise<CategoryResponse[]> {
  const qs = new URLSearchParams({ include_inactive: String(includeInactive) });
  if (q?.trim()) qs.set("q", q.trim());
  return apiClient.get<CategoryResponse[]>(`/deviation_tracker/categories?${qs.toString()}`);
}

/** Record-pager scope for the category list → category page (components/shared/RecordPager). */
export const DVT_CATEGORY_PAGER_SCOPE = "deviation_tracker.categories";

export function getCategory(id: string): Promise<CategoryResponse> {
  return apiClient.get<CategoryResponse>(`/deviation_tracker/categories/${id}`);
}

export function createCategory(data: CategoryCreateInput): Promise<CategoryResponse> {
  return apiClient.post<CategoryResponse>("/deviation_tracker/categories", data);
}

export function updateCategory(
  id: string,
  data: CategoryUpdateInput,
): Promise<CategoryResponse> {
  return apiClient.patch<CategoryResponse>(`/deviation_tracker/categories/${id}`, data);
}

export interface GlpSubsectionResponse {
  id: string;
  code: string;
  name: string;
  description: string | null;
  sequence: number;
  is_active: boolean;
}

export interface GlpSubsectionCreateInput {
  code: string;
  name: string;
  description?: string | null;
  sequence?: number;
}

export interface GlpSubsectionUpdateInput {
  name?: string;
  description?: string | null;
  sequence?: number;
  is_active?: boolean;
}

export function getGlpSubsections(
  includeInactive = false,
  q?: string,
): Promise<GlpSubsectionResponse[]> {
  const qs = new URLSearchParams({ include_inactive: String(includeInactive) });
  if (q?.trim()) qs.set("q", q.trim());
  return apiClient.get<GlpSubsectionResponse[]>(
    `/deviation_tracker/glp-subsections?${qs.toString()}`,
  );
}

/** Record-pager scope for the GLP subsection list → subsection page (components/shared/RecordPager). */
export const DVT_GLP_SUBSECTION_PAGER_SCOPE = "deviation_tracker.glp_subsections";

export function getGlpSubsection(id: string): Promise<GlpSubsectionResponse> {
  return apiClient.get<GlpSubsectionResponse>(`/deviation_tracker/glp-subsections/${id}`);
}

export function createGlpSubsection(
  data: GlpSubsectionCreateInput,
): Promise<GlpSubsectionResponse> {
  return apiClient.post<GlpSubsectionResponse>("/deviation_tracker/glp-subsections", data);
}

export function updateGlpSubsection(
  id: string,
  data: GlpSubsectionUpdateInput,
): Promise<GlpSubsectionResponse> {
  return apiClient.patch<GlpSubsectionResponse>(`/deviation_tracker/glp-subsections/${id}`, data);
}

// ── Deviation ─────────────────────────────────────────────────────────────

export interface DeviationListItem {
  id: string;
  deviation_number: string;
  record_type: DeviationRecordType;
  study_id: string | null;
  severity: DeviationSeverity;
  functional_area: DeviationFunctionalArea | null;
  department_impacted: DeviationDepartment | null;
  due_date: string | null;
  capa_required: boolean;
  state: DeviationState;
  is_active: boolean;
}

export interface DeviationResponse {
  id: string;
  company_id: string;
  deviation_number: string;
  record_type: DeviationRecordType;
  study_id: string | null;
  room_id: string | null;
  /** The study's number (or title) and the room's name, read by the backend
   *  so the page needs no Projects or Facility right. */
  study_label?: string | null;
  /** The study's number. With no study_id, a study not in Projects yet:
   *  it links once Projects has it (nightly, or on demand). */
  study_number: string | null;
  /** The study's sponsor (legacy's related `sponsor`), read off the study. */
  sponsor_name?: string | null;
  room_name?: string | null;
  classification: DeviationClassification | null;
  secondary_classification: DeviationSecondaryClassification | null;
  sop_number: string | null;
  sop_section: string | null;
  protocol_section: string | null;
  method_number: string | null;
  method_section: string | null;
  glp_subsection_id: string | null;
  functional_area: DeviationFunctionalArea | null;
  department_impacted: DeviationDepartment | null;
  category_id: string | null;
  protocol_deviation_number: string | null;
  facility_deviation_number: string | null;
  reported_by_id: string | null;
  /** Legacy's "Study Director (SD)" — filled from the study unless method. */
  study_director_id: string | null;
  /** Legacy's "Responsible Party" (its `director`) — facility deviations. */
  responsible_party_id: string | null;
  assigned_to_id: string | null;
  /** Rich text (HTML) since 2026-11-26; older rows hold plain text. */
  description: string;
  immediate_containment_action: string | null;
  investigation_summary: string | null;
  root_cause_summary: string | null;
  severity: DeviationSeverity;
  due_date: string | null;
  capa_required: boolean;
  disposition_outcome: DeviationDispositionOutcome | null;
  disposition_reason: string | null;
  recurrence_flag: boolean;
  recurrence_of_id: string | null;
  capa_id: string | null;
  state: DeviationState;
  closed_at: string | null;
  /** The company's date the record completed on (legacy "Date Completed"). */
  date_completed: string | null;
  cancelled_reason: string | null;
  date_of_occurrence: string | null;
  date_initiated: string | null;
  directive: string | null;
  impact_note: string | null;
  additional_information: string | null;
  affected_animal: string | null;
  study_day: string | null;
  sop_section_title: string | null;
  protocol_section_title: string | null;
  method_section_title: string | null;
  method_sequence: string | null;
  external_study_director: string | null;
  study_contributor_id: string | null;
  is_active: boolean;
  notify_on_overdue: boolean;
  created_at: string;
  updated_at: string;
}

export interface DeviationCreateInput {
  record_type: DeviationRecordType;
  description: string;
  date_of_occurrence: string;
  study_id?: string | null;
  room_id?: string | null;
  reported_by_id?: string | null;
  classification?: DeviationClassification | null;
  secondary_classification?: DeviationSecondaryClassification | null;
  sop_number?: string | null;
  sop_section?: string | null;
  protocol_section?: string | null;
  method_number?: string | null;
  method_section?: string | null;
  glp_subsection_id?: string | null;
  functional_area?: DeviationFunctionalArea | null;
  department_impacted?: DeviationDepartment | null;
  category_id?: string | null;
  protocol_deviation_number?: string | null;
  facility_deviation_number?: string | null;
  severity?: DeviationSeverity;
  date_initiated?: string | null;
  directive?: string | null;
  impact_note?: string | null;
  additional_information?: string | null;
  affected_animal?: string | null;
  study_day?: string | null;
  sop_section_title?: string | null;
  protocol_section_title?: string | null;
  method_section_title?: string | null;
  method_sequence?: string | null;
  external_study_director?: string | null;
  study_contributor_id?: string | null;
  notify_on_overdue?: boolean;
  study_number?: string | null;
  study_director_id?: string | null;
  responsible_party_id?: string | null;
  assigned_to_id?: string | null;
}

export interface DeviationUpdateInput {
  study_id?: string | null;
  room_id?: string | null;
  reported_by_id?: string | null;
  classification?: DeviationClassification | null;
  secondary_classification?: DeviationSecondaryClassification | null;
  sop_number?: string | null;
  sop_section?: string | null;
  protocol_section?: string | null;
  method_number?: string | null;
  method_section?: string | null;
  glp_subsection_id?: string | null;
  functional_area?: DeviationFunctionalArea | null;
  department_impacted?: DeviationDepartment | null;
  category_id?: string | null;
  protocol_deviation_number?: string | null;
  facility_deviation_number?: string | null;
  severity?: DeviationSeverity;
  description?: string;
  immediate_containment_action?: string | null;
  investigation_summary?: string | null;
  root_cause_summary?: string | null;
  disposition_outcome?: DeviationDispositionOutcome | null;
  disposition_reason?: string | null;
  recurrence_of_id?: string | null;
  date_of_occurrence?: string | null;
  date_initiated?: string | null;
  directive?: string | null;
  impact_note?: string | null;
  additional_information?: string | null;
  affected_animal?: string | null;
  study_day?: string | null;
  sop_section_title?: string | null;
  protocol_section_title?: string | null;
  method_section_title?: string | null;
  method_sequence?: string | null;
  external_study_director?: string | null;
  study_contributor_id?: string | null;
  study_number?: string | null;
  study_director_id?: string | null;
  responsible_party_id?: string | null;
  assigned_to_id?: string | null;
  is_active?: boolean;
  notify_on_overdue?: boolean;
}

export interface GetDeviationsParams {
  page?: number;
  size?: number;
  state?: DeviationState;
  severity?: DeviationSeverity;
  functional_area?: DeviationFunctionalArea;
  department_impacted?: DeviationDepartment;
  category_id?: string;
  include_inactive?: boolean;
  /** Mirrors the dashboard's own "active" definition: state not in
   *  {completed, cancelled}. */
  active_only?: boolean;
  /** Mirrors the dashboard's own "overdue" definition: due_date in the past
   *  and state not terminal. */
  overdue_only?: boolean;
  /** Filters on the calendar day of `created_at` (inclusive), ISO "YYYY-MM-DD". */
  date_from?: string;
  date_to?: string;
  /** Free-text search: number, description, protocol/facility deviation no. */
  q?: string;
  /** Column key, `-`-prefixed for descending (see `DEVIATION_SORT_FIELDS`). */
  sort?: string;
}

/** Sortable column keys — `DEVIATION_SORT_COLUMNS` in services/deviations.py. */
export const DEVIATION_SORT_FIELDS = [
  "deviation_number",
  "severity",
  "functional_area",
  "state",
  "due_date",
] as const;

function deviationListQuery(params: GetDeviationsParams): string {
  const qs = new URLSearchParams();
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  if (params.state) qs.set("state", params.state);
  if (params.severity) qs.set("severity", params.severity);
  if (params.functional_area) qs.set("functional_area", params.functional_area);
  if (params.department_impacted) qs.set("department_impacted", params.department_impacted);
  if (params.category_id) qs.set("category_id", params.category_id);
  if (params.include_inactive) qs.set("include_inactive", "true");
  if (params.active_only) qs.set("active_only", "true");
  if (params.overdue_only) qs.set("overdue_only", "true");
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.q?.trim()) qs.set("q", params.q.trim());
  if (params.sort) qs.set("sort", params.sort);
  return qs.toString();
}

export function getDeviations(
  params: GetDeviationsParams = {},
): Promise<Page<DeviationListItem>> {
  const query = deviationListQuery(params);
  return apiClient.get<Page<DeviationListItem>>(
    `/deviation_tracker/deviations${query ? `?${query}` : ""}`,
  );
}

/** Record-pager scope for the deviation register (table + kanban) → deviation page (components/shared/RecordPager). */
export const DEVIATION_PAGER_SCOPE = "deviation_tracker.deviations";

/** One page of the deviation register's ids, in its order — lets the record pager step past the loaded page. */
export const fetchDeviationPagerPage: FetchRecordPage = (query, page, size) =>
  getDeviations({ ...(query as GetDeviationsParams), page, size }).then((r) => ({
    ids: r.items.map((d) => d.id),
    total: r.total,
  }));

export function getDeviation(id: string): Promise<DeviationResponse> {
  return apiClient.get<DeviationResponse>(`/deviation_tracker/deviations/${id}`);
}

export function createDeviation(data: DeviationCreateInput): Promise<DeviationResponse> {
  return apiClient.post<DeviationResponse>("/deviation_tracker/deviations", data);
}

export function updateDeviation(
  id: string,
  data: DeviationUpdateInput,
): Promise<DeviationResponse> {
  return apiClient.patch<DeviationResponse>(`/deviation_tracker/deviations/${id}`, data);
}

export function transitionDeviation(
  id: string,
  data: TransitionInput,
): Promise<DeviationResponse> {
  return apiClient.post<DeviationResponse>(`/deviation_tracker/deviations/${id}/transition`, data);
}

export function getDeviationSignatures(deviationId: string): Promise<SignatureResponse[]> {
  return apiClient.get<SignatureResponse[]>(
    `/deviation_tracker/deviations/${deviationId}/signatures`,
  );
}

export function getDeviationResponsible(deviationId: string): Promise<string[]> {
  return apiClient.get<string[]>(`/deviation_tracker/deviations/${deviationId}/responsible`);
}

export function setDeviationResponsible(
  deviationId: string,
  userIds: string[],
): Promise<string[]> {
  return apiClient.put<string[]>(`/deviation_tracker/deviations/${deviationId}/responsible`, {
    user_ids: userIds,
  });
}

export function convertDeviationToCapa(deviationId: string): Promise<CapaResponse> {
  return apiClient.post<CapaResponse>(
    `/deviation_tracker/deviations/${deviationId}/convert-to-capa`,
    {},
  );
}

// ── CAPA ────────────────────────────────────────────────────────────────
// No createCapa — a Capa is only ever spawned via convertDeviationToCapa
// above (POST /deviations/{id}/convert-to-capa).

export interface CapaListItem {
  id: string;
  capa_number: string;
  deviation_id: string;
  capa_type: CapaType;
  owner_id: string | null;
  priority: CapaPriority;
  target_completion_date: string | null;
  state: CapaState;
}

export interface CapaResponse {
  id: string;
  company_id: string;
  capa_number: string;
  /** Who raised (spawned) this CAPA — they may not approve it (CB-29). */
  raised_by_id: string | null;
  deviation_id: string;
  /** Legacy's related study and severity, read through the deviation. */
  study_label?: string | null;
  deviation_severity?: DeviationSeverity | null;
  capa_type: CapaType;
  problem_description: string;
  root_cause_method: RootCauseMethod | null;
  root_cause_summary: string | null;
  impact_assessment: string | null;
  corrective_action: string | null;
  preventive_action: string | null;
  owner_id: string | null;
  priority: CapaPriority;
  target_completion_date: string | null;
  actual_completion_date: string | null;
  effectiveness_check_date: string | null;
  effectiveness_verified: boolean;
  effectiveness_comments: string | null;
  state: CapaState;
  closed_at: string | null;
  cancelled_reason: string | null;
  created_at: string;
  updated_at: string;
}

export interface CapaUpdateInput {
  capa_type?: CapaType;
  root_cause_method?: RootCauseMethod | null;
  root_cause_summary?: string | null;
  impact_assessment?: string | null;
  corrective_action?: string | null;
  preventive_action?: string | null;
  owner_id?: string | null;
  priority?: CapaPriority;
  target_completion_date?: string | null;
  effectiveness_comments?: string | null;
}

export interface GetCapasParams {
  page?: number;
  size?: number;
  /** Only this deviation's CAPAs (its CAPAs tab). */
  deviation_id?: string;
  state?: CapaState;
  q?: string;
  sort?: string;
}

/** Sortable column keys — `CAPA_SORT_COLUMNS` in services/capa.py. */
export const CAPA_SORT_FIELDS = [
  "capa_number",
  "capa_type",
  "priority",
  "state",
  "target_completion_date",
] as const;

export function getCapas(params: GetCapasParams = {}): Promise<Page<CapaListItem>> {
  const qs = new URLSearchParams();
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  if (params.deviation_id) qs.set("deviation_id", params.deviation_id);
  if (params.state) qs.set("state", params.state);
  if (params.q?.trim()) qs.set("q", params.q.trim());
  if (params.sort) qs.set("sort", params.sort);
  const query = qs.toString();
  return apiClient.get<Page<CapaListItem>>(`/deviation_tracker/capas${query ? `?${query}` : ""}`);
}

/** Record-pager scope for the CAPA register (table + kanban) → CAPA page (components/shared/RecordPager). */
export const CAPA_PAGER_SCOPE = "deviation_tracker.capas";

/** One page of the CAPA register's ids, in its order — lets the record pager step past the loaded page. */
export const fetchCapaPagerPage: FetchRecordPage = (query, page, size) =>
  getCapas({ ...(query as GetCapasParams), page, size }).then((r) => ({
    ids: r.items.map((c) => c.id),
    total: r.total,
  }));

export function getCapa(id: string): Promise<CapaResponse> {
  return apiClient.get<CapaResponse>(`/deviation_tracker/capas/${id}`);
}

export function updateCapa(id: string, data: CapaUpdateInput): Promise<CapaResponse> {
  return apiClient.patch<CapaResponse>(`/deviation_tracker/capas/${id}`, data);
}

export function transitionCapa(id: string, data: TransitionInput): Promise<CapaResponse> {
  return apiClient.post<CapaResponse>(`/deviation_tracker/capas/${id}/transition`, data);
}

export function getCapaSignatures(capaId: string): Promise<SignatureResponse[]> {
  return apiClient.get<SignatureResponse[]>(`/deviation_tracker/capas/${capaId}/signatures`);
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
  return apiClient.get<CapaActionResponse[]>(`/deviation_tracker/capas/${capaId}/actions`);
}

export function createCapaAction(
  capaId: string,
  data: CapaActionCreateInput,
): Promise<CapaActionResponse> {
  return apiClient.post<CapaActionResponse>(`/deviation_tracker/capas/${capaId}/actions`, data);
}

export function updateCapaAction(
  capaId: string,
  actionId: string,
  data: CapaActionUpdateInput,
): Promise<CapaActionResponse> {
  return apiClient.patch<CapaActionResponse>(
    `/deviation_tracker/capas/${capaId}/actions/${actionId}`,
    data,
  );
}

// ── Analytics & Dashboard ─────────────────────────────────────────────────

export type AnalyticsGroupBy =
  | "functional_area"
  | "department_impacted"
  | "category_id"
  | "severity"
  | "month"
  | "quarter";

export type ProblemAreaDimension =
  | "functional_area"
  | "department_impacted"
  | "category_id"
  | "severity";

export interface TrendBucket {
  bucket: string | null;
  deviation_count: number;
  avg_resolution_days: number | null;
  overdue_count: number;
}

export interface GetTrendParams {
  group_by: AnalyticsGroupBy;
  date_from?: string;
  date_to?: string;
}

export function getDeviationTrend(params: GetTrendParams): Promise<TrendBucket[]> {
  const qs = new URLSearchParams();
  qs.set("group_by", params.group_by);
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  return apiClient.get<TrendBucket[]>(
    `/deviation_tracker/deviations/analytics/trend?${qs.toString()}`,
  );
}

export interface GetTopProblemAreasParams {
  dimension: ProblemAreaDimension;
  date_from?: string;
  date_to?: string;
  limit?: number;
}

export function getTopProblemAreas(params: GetTopProblemAreasParams): Promise<TrendBucket[]> {
  const qs = new URLSearchParams();
  qs.set("dimension", params.dimension);
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.limit != null) qs.set("limit", String(params.limit));
  return apiClient.get<TrendBucket[]>(
    `/deviation_tracker/deviations/analytics/top-problem-areas?${qs.toString()}`,
  );
}

export interface DashboardResponse {
  total_deviations: number;
  active_deviations: number;
  overdue_deviations: number;
  critical_deviations: number;
  avg_resolution_days: number | null;
  this_month_count: number;
  last_month_count: number;
  month_change_percent: number | null;
  top_functional_area: TrendBucket | null;
  top_department: TrendBucket | null;
  top_category: TrendBucket | null;
}

export function getDashboard(): Promise<DashboardResponse> {
  return apiClient.get<DashboardResponse>("/deviation_tracker/dashboard");
}

// ── PDF Reports & Exports ──────────────────────────────────────────────────
//
// Fetched as a Blob (not a plain <a href>) — the Bearer token lives in
// memory, not a cookie, so an authenticated download route can't be reached
// by a plain link. The caller must create an object URL and either open it
// (PDF) or trigger a download (CSV/XLSX export).

export function fetchDeviationPdf(deviationId: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(`/deviation_tracker/deviations/${deviationId}/pdf?inline=${inline}`);
}

export function fetchCapaPdf(capaId: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(`/deviation_tracker/capas/${capaId}/pdf?inline=${inline}`);
}

export type ExportFormat = "csv" | "xlsx";

export interface GetDeviationExportParams {
  fmt: ExportFormat;
  state?: DeviationState;
  severity?: DeviationSeverity;
  functional_area?: DeviationFunctionalArea;
  department_impacted?: DeviationDepartment;
  category_id?: string;
  include_inactive?: boolean;
  active_only?: boolean;
  overdue_only?: boolean;
  date_from?: string;
  date_to?: string;
  q?: string;
  sort?: string;
}

export function fetchDeviationExport(params: GetDeviationExportParams): Promise<Blob> {
  const qs = new URLSearchParams();
  qs.set("fmt", params.fmt);
  if (params.state) qs.set("state", params.state);
  if (params.severity) qs.set("severity", params.severity);
  if (params.functional_area) qs.set("functional_area", params.functional_area);
  if (params.department_impacted) qs.set("department_impacted", params.department_impacted);
  if (params.category_id) qs.set("category_id", params.category_id);
  if (params.include_inactive) qs.set("include_inactive", "true");
  if (params.active_only) qs.set("active_only", "true");
  if (params.overdue_only) qs.set("overdue_only", "true");
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.q?.trim()) qs.set("q", params.q.trim());
  if (params.sort) qs.set("sort", params.sort);
  return apiClient.getBlob(`/deviation_tracker/deviations/export?${qs.toString()}`);
}

export interface GetCapaExportParams {
  fmt: ExportFormat;
  state?: CapaState;
  q?: string;
  sort?: string;
}

export function fetchCapaExport(params: GetCapaExportParams): Promise<Blob> {
  const qs = new URLSearchParams();
  qs.set("fmt", params.fmt);
  if (params.state) qs.set("state", params.state);
  if (params.q?.trim()) qs.set("q", params.q.trim());
  if (params.sort) qs.set("sort", params.sort);
  return apiClient.getBlob(`/deviation_tracker/capas/export?${qs.toString()}`);
}

/** Triggers a browser download for a Blob fetched above (export files aren't
 *  opened inline like PDFs — they need a filename and a save prompt). */
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

// ── Display labels ──────────────────────────────────────────────────────

export const DEVIATION_RECORD_TYPE_LABELS: Record<DeviationRecordType, string> = {
  deviation: "Deviation",
  non_conformance: "Non-Conformance",
};

export const DEVIATION_CLASSIFICATION_LABELS: Record<DeviationClassification, string> = {
  study: "Study",
  facility: "Facility",
};

export const DEVIATION_SECONDARY_CLASSIFICATION_LABELS: Record<
  DeviationSecondaryClassification,
  string
> = {
  sop: "SOP",
  protocol: "Protocol",
  glp: "GLP Subsection",
  method: "Method",
};

export const DEVIATION_FUNCTIONAL_AREA_LABELS: Record<DeviationFunctionalArea, string> = {
  animal_care: "Animal Care",
  analytical: "Analytical",
  clinical_lab: "Clinical Lab",
  histology_necropsy: "Histology / Necropsy",
  in_life: "In-Life",
  surgery: "Surgery",
  formulation: "Formulation",
  facility: "Facility",
};

export const DEVIATION_DEPARTMENT_LABELS: Record<DeviationDepartment, string> = {
  pharmacology: "Pharmacology",
  pharmacokinetics: "Pharmacokinetics",
  toxicology: "Toxicology",
  analytical: "Analytical",
  facility: "Facility",
};

export const DEVIATION_SEVERITY_LABELS: Record<DeviationSeverity, string> = {
  none: "None",
  minor: "Minor",
  major: "Major",
  critical: "Critical",
};

export const DEVIATION_DISPOSITION_LABELS: Record<DeviationDispositionOutcome, string> = {
  capa_required: "CAPA Required",
  closed_no_capa: "Closed, No CAPA",
  risk_accepted: "Risk Accepted",
  rejected_not_a_deviation: "Rejected — Not a Deviation",
};

export const DEVIATION_STATE_LABELS: Record<DeviationState, string> = {
  draft: "Draft",
  in_progress: "In Progress",
  reviewed: "Reviewed",
  author_signed: "Author Signed",
  completed: "Completed",
  cancelled: "Cancelled",
};

export const CAPA_TYPE_LABELS: Record<CapaType, string> = {
  corrective: "Corrective",
  preventive: "Preventive",
  both: "Corrective & Preventive",
};

export const ROOT_CAUSE_METHOD_LABELS: Record<RootCauseMethod, string> = {
  five_whys: "5 Whys",
  fishbone_ishikawa: "Fishbone / Ishikawa",
  fmea: "FMEA",
  other: "Other",
};

export const CAPA_PRIORITY_LABELS: Record<CapaPriority, string> = {
  low: "Low",
  medium: "Medium",
  high: "High",
  urgent: "Urgent",
};

export const CAPA_STATE_LABELS: Record<CapaState, string> = {
  draft: "Draft",
  approved: "Approved",
  in_progress: "In Progress",
  completed: "Completed",
  verified: "Verified",
  closed: "Closed",
  cancelled: "Cancelled",
};

export const CAPA_ACTION_STATE_LABELS: Record<CapaActionState, string> = {
  pending: "Pending",
  in_progress: "In Progress",
  completed: "Completed",
};

export const ANALYTICS_GROUP_BY_LABELS: Record<AnalyticsGroupBy, string> = {
  functional_area: "Functional Area",
  department_impacted: "Department",
  category_id: "Category",
  severity: "Severity",
  month: "Month",
  quarter: "Quarter",
};

// ── Ordered state lists (for Kanban columns — forward chain, terminal last) ──

/** Completed and cancelled deviations are final — read-only on the API. */
export const DEVIATION_TERMINAL_STATES: readonly DeviationState[] = ["completed", "cancelled"];
/** Closed and cancelled CAPAs are final — read-only on the API. */
export const CAPA_TERMINAL_STATES: readonly CapaState[] = ["closed", "cancelled"];
/** From Completed on, a CAPA's action list is frozen (services/capa.py). */
export const CAPA_ACTIONS_LOCKED_STATES: readonly CapaState[] = [
  "completed",
  "verified",
  "closed",
  "cancelled",
];

export const DEVIATION_STATE_ORDER: DeviationState[] = [
  "draft",
  "in_progress",
  "reviewed",
  "author_signed",
  "completed",
  "cancelled",
];

export const CAPA_STATE_ORDER: CapaState[] = [
  "draft",
  "approved",
  "in_progress",
  "completed",
  "verified",
  "closed",
  "cancelled",
];
