/**
 * Projects data layer.
 *
 * Plain typed functions over `apiClient`, one per endpoint — the shape every
 * other module in this repo uses (see `lib/sop-tracker.ts`). Bearer token, CSRF
 * header and the silent 401 refresh are all handled inside `apiClient`, so
 * nothing here touches them.
 *
 * The interfaces mirror the Pydantic response schemas in
 * `backend/app/api/v1/study_radar/schemas.py`. Keep them in step: they are the
 * contract, and a field renamed on one side only shows up as `undefined` at
 * runtime rather than as a type error.
 *
 * Backend routes are underscored (`/study_radar/...`) while the frontend route
 * and appId are hyphenated (`study-radar`), matching `sop_tracker`.
 */

import { apiClient } from "@/lib/api-client";
import type { SubstanceListItem } from "@/lib/substance-tracker";

const BASE = "/study_radar";

// ── Lifecycle ────────────────────────────────────────────────────────────────

/**
 * The coarse lifecycle enum, in order. Distinct from `status`, which is the
 * finer-grained percentage-bearing stage derived from milestones.
 */
export type StudyState =
  | "new"
  | "negotiation"
  | "blue_sky"
  | "won"
  | "uninitiated"
  | "protocol_issued"
  | "experimental"
  | "report_typing"
  | "unaudited_draft_report_delivered"
  | "draft_report_delivered"
  | "final_report_delivered"
  | "completed"
  | "cancelled";

export type SignatureMeaning =
  | "study_director_assignment"
  | "protocol_issue"
  | "report_approval"
  | "pps_sc_confirmation"
  | "pps_sd_confirmation";

export type StatusOperation = "sales" | "operational" | "post_operational";

// ── Configuration ────────────────────────────────────────────────────────────

/**
 * A domain in the polymorphic reference table. The legacy system had one Odoo
 * model per entry here; they are one table keyed by `(domain, code)`.
 */
export type ReferenceDomain =
  | "species"
  | "site"
  | "study_code"
  | "category"
  | "study_type"
  | "study_subtype"
  | "functional_endpoint"
  | "dose_route"
  | "dose_route_complexity"
  | "duration"
  | "recovery"
  | "frequency_of_administration"
  | "guideline"
  | "length"
  | "post_in_life_duration"
  | "design_template"
  | "agency"
  | "nature"
  | "grouping"
  | "contributor_type"
  | "wip_status"
  | "storage_location"
  | "storage_condition"
  | "storage_option"
  | "receipt_condition"
  | "container"
  | "fate"
  | "unit"
  | "controlled_substance_name"
  | "attachment_type"
  | "pps_frequency_type"
  | "pps_time_slot";

export interface ReferenceValue {
  id: string;
  domain: string;
  /** Stable identifier. All business logic keys on this, never on `label`. */
  code: string;
  label: string;
  sequence: number;
  is_active: boolean;
  parent_id: string | null;
  /** Domain-specific extras — `number_value` for the study-number parts. */
  extra: Record<string, unknown>;
}

export interface StudyStatus {
  id: string;
  code: string;
  name: string;
  sequence: number;
  /** Percentage of the study's value earned on reaching this status. */
  percentage: number;
  operation: StatusOperation;
  state_association: string | null;
  next_status_id: string | null;
  previous_status_id: string | null;
  valid_for_reporting: boolean;
  is_active: boolean;
}

export interface StatusLadderCheck {
  total_percentage: number;
  is_balanced: boolean;
  message: string;
}

export interface StudyActivity {
  id: string;
  code: string;
  name: string;
  status_id: string;
  sequence: number;
  is_default: boolean;
  is_core_milestone: boolean;
  include_on_email: boolean;
  related_activity_id: string | null;
  notify_group_code: string | null;
  start_notification_buffer_days: number;
  completion_notification_buffer_days: number;
  is_active: boolean;
}

export interface MilestoneTemplateLine {
  id: string;
  template_id: string;
  activity_id: string;
  previous_activity_id: string | null;
  sequence: number;
  offset_days_from_previous: number;
  duration_days: number;
  is_core_milestone: boolean;
  notes: string | null;
}

export interface MilestoneTemplate {
  id: string;
  code: string;
  name: string;
  study_type_id: string | null;
  is_default_for_type: boolean;
  is_active: boolean;
  lines: MilestoneTemplateLine[];
}

export interface SpeciesStrain {
  id: string;
  species_id: string;
  code: string;
  label: string;
  sequence: number;
  is_active: boolean;
}

export interface StudyProgram {
  id: string;
  code: string;
  name: string;
  client_partner_id: string;
  studies_included: number;
  is_active: boolean;
}

export interface DateMonth {
  id: string;
  name: string;
  start_date: string;
  end_date: string;
  business_days: number;
  is_active: boolean;
}

// ── The study aggregate ──────────────────────────────────────────────────────

export interface StudyDesign {
  study_code_id: string | null;
  site_id: string | null;
  species_id: string | null;
  species_strain_id: string | null;
  species_count: number | null;
  category_id: string | null;
  type_id: string | null;
  subtype_id: string | null;
  functional_endpoint_id: string | null;
  length_id: string | null;
  dose_route_id: string | null;
  duration_id: string | null;
  recovery_id: string | null;
  frequency_of_administration_id: string | null;
  guideline_id: string | null;
  post_in_life_duration_id: string | null;
  design_template_id: string | null;
  is_pk_data_analysis: boolean | null;
  is_ecg_screening: boolean | null;
  is_tk_data_analysis: boolean | null;
  drf_vs_main: string | null;
  sponsor_study_number: string | null;
  enquiry_number: string | null;
  reference_number: string | null;
  legacy_index_number: string | null;
}

export interface StudySchedule {
  milestone_template_id: string | null;
  date_estimated_initiated: string | null;
  date_initiated: string | null;
  date_completed: string | null;
  date_in_life_end: string | null;
  date_costing_requested: string | null;
  date_costing_provided: string | null;
  date_scheduling_requested: string | null;
  date_scheduling_provided: string | null;
  date_study_director_requested: string | null;
  date_study_director_assigned: string | null;
  draft_report_due_date: string | null;
  draft_report_send_date_estimated: string | null;
  draft_report_send_date_actual: string | null;
  is_pps_sc_confirmed: boolean | null;
  is_pps_sd_confirmed: boolean | null;
  /**
   * Who confirmed, and when. The legacy pair were bare booleans set by
   * `write({...: True})` — recording that somebody agreed without recording who.
   */
  pps_sc_confirmed_by_id?: string | null;
  pps_sc_confirmed_at?: string | null;
  pps_sd_confirmed_by_id?: string | null;
  pps_sd_confirmed_at?: string | null;
  is_exclude_from_mss: boolean | null;
}

/**
 * Money. Decimals arrive as strings so they survive the trip without floating
 * point — the legacy system used Python floats for study value and revenue, and
 * it showed. Format for display; never parse and re-serialise for arithmetic.
 */
export interface StudyFinancials {
  currency: string;
  base_study_value: string;
  change_order_value: string;
  study_value: string;
  /**
   * Advances received and not yet applied, summed live from the advance rows.
   * There is deliberately no column behind it: a cached copy would be a second
   * figure for the same money, free to drift from the liability account it
   * mirrors.
   */
  unapplied_advance_balance: string;
  is_accounting_information_verified: boolean;
  /**
   * This study's own WIP-rebalance revenue account, overriding the
   * company-wide default in WIP settings — for a study billed to a
   * different income account than most. `null` means "use the company
   * default."
   */
  revenue_account_id: string | null;
}

export interface StudyIntegration {
  external_system: string | null;
  external_id: string | null;
  salesforce_id: string | null;
  salesforce_opportunity_number: string | null;
  salesforce_mapping_state: string | null;
  sync_status: string;
}

export interface StudyContributor {
  id: string;
  study_id: string;
  user_id: string;
  contribution: string | null;
  contributor_type_id: string | null;
  show_on_mss: boolean;
}

/** The study list row. Deliberately narrow — the list is the latency target. */
export interface StudyListItem {
  id: string;
  study_number: string | null;
  title: string;
  state: StudyState;
  status_id: string | null;
  sponsor_id: string | null;
  client_id: string | null;
  study_director_id: string | null;
  study_coordinator_id: string | null;
  is_glp: boolean;
  is_active: boolean;
  version: number;
}

export interface Study extends StudyListItem {
  wip_status_id: string | null;
  sale_order_id: string | null;
  salesperson_id: string | null;
  external_study_director: string | null;
  lead_technician_id: string | null;
  agency_id: string | null;
  cancelled_reason: string | null;

  design: StudyDesign | null;
  schedule: StudySchedule | null;
  /**
   * `null` when the caller does not hold `view_financials`. The server omits
   * the block rather than sending it for the client to hide, so an absent value
   * here means "not permitted", not "not loaded".
   */
  financials: StudyFinancials | null;
  integration: StudyIntegration | null;
  contributors: StudyContributor[];
}

/**
 * The editable part of the study detail page's header/tab form, held as
 * strings throughout (including the id fields — a `<select>` value is a
 * string, and `""` is how "nothing chosen" is expressed there) and converted
 * to `null` on the way out. Shared between the page and `StudyDetailTabs`
 * (whose Study Details tab edits several of these fields itself), so neither
 * can drift from the other's idea of the shape.
 */
export interface StudyEditDraft {
  title: string;
  reference_number: string;
  sale_order_id: string;
  sponsor_id: string;
  client_id: string;
  salesperson_id: string;
  study_director_id: string;
  external_study_director: string;
  study_coordinator_id: string;
  lead_technician_id: string;
  agency_id: string;
  is_glp: boolean;
  // Study Details classification (`design`). Odoo gates these to the Study
  // Director/Admin groups; this app has no per-field RBAC tier yet, so for
  // now they share the same `update` right as everything else on this page.
  study_code_id: string;
  site_id: string;
  category_id: string;
  type_id: string;
  subtype_id: string;
  functional_endpoint_id: string;
  dose_route_id: string;
  species_id: string;
  species_strain_id: string;
  /** Numeric-as-string, same "" == unset convention as every other field here. */
  species_count: string;
}

export interface StudyCreateInput {
  title: string;
  sale_order_id?: string | null;
  sponsor_id?: string | null;
  client_id?: string | null;
  salesperson_id?: string | null;
  study_director_id?: string | null;
  external_study_director?: string | null;
  study_coordinator_id?: string | null;
  lead_technician_id?: string | null;
  agency_id?: string | null;
  is_glp?: boolean;
  design?: Partial<StudyDesign>;
  schedule?: Partial<StudySchedule>;
  financials?: {
    currency?: string;
    base_study_value?: string;
    is_accounting_information_verified?: boolean;
  };
}

export interface StudyUpdateInput
  extends Partial<Omit<StudyCreateInput, "design" | "schedule" | "financials">> {
  wip_status_id?: string | null;
  is_active?: boolean;
  design?: Partial<StudyDesign>;
  schedule?: Partial<StudySchedule>;
  financials?: {
    currency?: string;
    base_study_value?: string;
    is_accounting_information_verified?: boolean;
    /** Send `""` to clear the override back to the company default. */
    revenue_account_id?: string;
  };
  /**
   * Required when the payload touches a regulated field (study director, GLP
   * flag, actual dates, study number, status). The API replies 422 naming the
   * fields that need one.
   */
  reason?: string;
  /** The version last read. Send it to be told when someone else edited first. */
  expected_version?: number;
}

export interface TransitionOption {
  target: StudyState;
  allowed: boolean;
  /** Why not, when `allowed` is false. Shown instead of hiding the action. */
  reason: string | null;
  requires_reason: boolean;
  requires_signature: SignatureMeaning | null;
}

export interface StateChangeInput {
  target: StudyState;
  reason?: string;
  /** Re-authentication for transitions that must be signed. Never stored. */
  password?: string;
  force?: boolean;
  expected_version?: number;
}

export interface StudyNumberPreview {
  study_number: string | null;
  can_generate: boolean;
  missing: string[];
}

// ── Signatures ───────────────────────────────────────────────────────────────
//
// No audit types: a study's history is a Chatter thread, typed in `lib/chatter.ts`
// and rendered by `components/shared/Chatter`.

export interface Signature {
  id: string;
  entity_type: string;
  entity_id: string;
  meaning: SignatureMeaning;
  signed_meaning: string;
  signer_id: string;
  signed_at: string;
  reauth_method: string;
  reason: string | null;
  content_hash: string;
  prev_hash: string | null;
  hash: string;
  /**
   * `false` when the record has changed since it was signed. Not a forgery —
   * the thing beneath the signature moved — but it must be shown.
   */
  is_still_valid: boolean | null;
}

// ── Query helpers ────────────────────────────────────────────────────────────

/**
 * Build a query string, dropping empty values so the URL stays readable.
 *
 * Takes `object` rather than `Record<string, unknown>` so the typed params
 * interfaces below can be passed directly: an interface has no index signature
 * and would otherwise need a cast at every call site.
 */
function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

export interface StudyListParams {
  q?: string;
  state?: StudyState;
  status_id?: string;
  study_director_id?: string;
  study_coordinator_id?: string;
  sponsor_id?: string;
  is_glp?: boolean;
  include_archived?: boolean;
  include_inactive?: boolean;
  /** A column key (see `STUDY_SORT_FIELDS`), optionally "-"-prefixed for
   *  descending — the same convention `chem_inventory`'s own `sort` uses. */
  sort?: string;
}

/** Backend `STUDY_SORT_COLUMNS` keys, label-ordered for the "Sort by"
 *  dropdown — kept in sync by hand since the set rarely changes. */
export const STUDY_SORT_FIELDS: { value: string; label: string }[] = [
  { value: "created_at", label: "Date Created" },
  { value: "study_number", label: "Study Number" },
  { value: "title", label: "Title" },
  { value: "state", label: "State" },
  { value: "is_glp", label: "GLP Status" },
];

// ── Studies ──────────────────────────────────────────────────────────────────

export function fetchStudies(params: StudyListParams = {}) {
  return apiClient.get<StudyListItem[]>(`${BASE}/studies${qs(params)}`);
}

export function fetchStudy(id: string) {
  return apiClient.get<Study>(`${BASE}/studies/${id}`);
}

export interface PartnerOption {
  id: string;
  name: string;
}

/** The study form's Client and Sponsor choices, under Projects' own read
 *  right: active customers, plus `include` (the study's own client and
 *  sponsor) whatever they are. Asking Partners instead failed (403) for
 *  someone who opens studies without a Partners right. */
export function listPartnerOptions(include: string[] = []) {
  const search = new URLSearchParams();
  for (const id of include) search.append("include", id);
  const query = search.toString();
  return apiClient.get<PartnerOption[]>(`${BASE}/lookups/partners${query ? `?${query}` : ""}`);
}

export function createStudy(data: StudyCreateInput) {
  return apiClient.post<Study>(`${BASE}/studies`, data);
}

export function updateStudy(id: string, data: StudyUpdateInput) {
  return apiClient.patch<Study>(`${BASE}/studies/${id}`, data);
}

export function deleteStudy(id: string, reason: string) {
  return apiClient.delete<void>(`${BASE}/studies/${id}${qs({ reason })}`);
}

/** All-or-nothing, like `deleteStudy` — see the backend docstring. */
export function bulkDeleteStudies(ids: string[], reason: string) {
  return apiClient.post<{ deleted: number }>(`${BASE}/studies/bulk-delete`, { ids, reason });
}

/** A role-typed person on a study, beyond the four named on the study
 * itself — gated by the same `update` verb as the rest of the
 * Client/Personnel section these rows sit alongside. */
export function addStudyContributor(
  studyId: string,
  data: {
    user_id: string;
    contribution?: string | null;
    contributor_type_id?: string | null;
    show_on_mss?: boolean;
  },
) {
  return apiClient.post<StudyContributor>(
    `${BASE}/studies/${studyId}/contributors`,
    data,
  );
}

export function removeStudyContributor(studyId: string, contributorId: string) {
  return apiClient.delete<void>(
    `${BASE}/studies/${studyId}/contributors/${contributorId}`,
  );
}

// ── State machine ────────────────────────────────────────────────────────────

export function fetchTransitions(id: string) {
  return apiClient.get<TransitionOption[]>(`${BASE}/studies/${id}/transitions`);
}

/**
 * The only way to move a study. The transition table decides whether the move
 * is legal, which permission it needs, what must be true first, and whether it
 * must be signed.
 */
export function changeStudyState(id: string, data: StateChangeInput) {
  return apiClient.patch<Study>(`${BASE}/studies/${id}/state`, data);
}

/**
 * Restore a cancelled study to the state it was cancelled from. Outside the
 * transition table -- the target depends on the study's own history, not a
 * fixed pair -- so it's its own endpoint rather than a `changeStudyState`
 * target.
 */
export function uncancelStudy(id: string, reason: string, expectedVersion?: number) {
  return apiClient.post<Study>(`${BASE}/studies/${id}/uncancel`, {
    reason,
    expected_version: expectedVersion,
  });
}

/** Restore an archived ("completed") study to the state it was archived from.
 *  Same shape as `uncancelStudy` -- see its docstring. */
export function unarchiveStudy(id: string, reason: string, expectedVersion?: number) {
  return apiClient.post<Study>(`${BASE}/studies/${id}/unarchive`, {
    reason,
    expected_version: expectedVersion,
  });
}

// ── Study numbering ──────────────────────────────────────────────────────────

export function fetchStudyNumberPreview(id: string) {
  return apiClient.get<StudyNumberPreview>(`${BASE}/studies/${id}/number`);
}

export function generateStudyNumber(id: string, reason?: string) {
  return apiClient.post<Study>(`${BASE}/studies/${id}/number${qs({ reason })}`, {});
}

// ── Signatures ───────────────────────────────────────────────────────────────

export function fetchStudySignatures(id: string) {
  return apiClient.get<Signature[]>(`${BASE}/studies/${id}/signatures`);
}

// ── Facility reservations (read-only) ───────────────────────────────────────

export interface FacilityReservationSummary {
  id: string;
  reservation_no: string;
  state: string;
  checkin_date: string;
  checkout_date: string;
  room_names: string[];
}

export function fetchFacilityReservationsForStudy(studyId: string) {
  return apiClient.get<FacilityReservationSummary[]>(
    `${BASE}/studies/${studyId}/facility-reservations`,
  );
}

export function signStudy(
  id: string,
  data: { meaning: SignatureMeaning; password: string; reason?: string },
) {
  return apiClient.post<Signature>(`${BASE}/studies/${id}/signatures`, data);
}

// ── Configuration ────────────────────────────────────────────────────────────

export function fetchReferenceValues(
  params: {
    domain?: ReferenceDomain;
    include_inactive?: boolean;
    q?: string;
  } = {},
) {
  return apiClient.get<ReferenceValue[]>(`${BASE}/reference-values${qs(params)}`);
}

export function createReferenceValue(data: {
  domain: ReferenceDomain;
  code: string;
  label: string;
  sequence?: number;
  is_active?: boolean;
  parent_id?: string | null;
  extra?: Record<string, unknown>;
}) {
  return apiClient.post<ReferenceValue>(`${BASE}/reference-values`, data);
}

export function updateReferenceValue(
  valueId: string,
  data: {
    label?: string;
    sequence?: number;
    is_active?: boolean;
    parent_id?: string | null;
    extra?: Record<string, unknown>;
  },
) {
  return apiClient.patch<ReferenceValue>(`${BASE}/reference-values/${valueId}`, data);
}

export function deleteReferenceValue(valueId: string) {
  return apiClient.delete<void>(`${BASE}/reference-values/${valueId}`);
}

export function fetchStatuses(params: { include_inactive?: boolean } = {}) {
  return apiClient.get<StudyStatus[]>(`${BASE}/statuses${qs(params)}`);
}

export function fetchStatusLadderCheck() {
  return apiClient.get<StatusLadderCheck>(`${BASE}/statuses/ladder-check`);
}

export function createStatus(data: {
  code: string;
  name: string;
  sequence: number;
  percentage?: number;
  operation?: StatusOperation;
  state_association?: string | null;
  valid_for_reporting?: boolean;
  is_active?: boolean;
}) {
  return apiClient.post<StudyStatus>(`${BASE}/statuses`, data);
}

export function updateStatus(
  statusId: string,
  data: {
    name?: string;
    sequence?: number;
    percentage?: number;
    operation?: StatusOperation;
    state_association?: string | null;
    next_status_id?: string | null;
    previous_status_id?: string | null;
    valid_for_reporting?: boolean;
    is_active?: boolean;
  },
) {
  return apiClient.patch<StudyStatus>(`${BASE}/statuses/${statusId}`, data);
}

export function deleteStatus(statusId: string) {
  return apiClient.delete<void>(`${BASE}/statuses/${statusId}`);
}

export function fetchActivities(
  params: {
    status_id?: string;
    default_only?: boolean;
    include_inactive?: boolean;
  } = {},
) {
  return apiClient.get<StudyActivity[]>(`${BASE}/activities${qs(params)}`);
}

export function createActivity(data: {
  code: string;
  name: string;
  status_id: string;
  sequence?: number;
  is_default?: boolean;
  is_core_milestone?: boolean;
  include_on_email?: boolean;
  related_activity_id?: string | null;
  notify_group_code?: string | null;
  start_notification_buffer_days?: number;
  completion_notification_buffer_days?: number;
  is_active?: boolean;
}) {
  return apiClient.post<StudyActivity>(`${BASE}/activities`, data);
}

export function updateActivity(
  activityId: string,
  data: {
    name?: string;
    status_id?: string;
    sequence?: number;
    is_default?: boolean;
    is_core_milestone?: boolean;
    include_on_email?: boolean;
    related_activity_id?: string | null;
    notify_group_code?: string | null;
    start_notification_buffer_days?: number;
    completion_notification_buffer_days?: number;
    is_active?: boolean;
  },
) {
  return apiClient.patch<StudyActivity>(`${BASE}/activities/${activityId}`, data);
}

export function deleteActivity(activityId: string) {
  return apiClient.delete<void>(`${BASE}/activities/${activityId}`);
}

export function fetchMilestoneTemplates(
  params: { study_type_id?: string; include_inactive?: boolean } = {},
) {
  return apiClient.get<MilestoneTemplate[]>(
    `${BASE}/milestone-templates${qs(params)}`,
  );
}

/** A line as the create endpoint takes it — same shape whether it arrives
 *  bundled with a new template or added to an existing one afterward. */
export interface MilestoneTemplateLineInput {
  activity_id: string;
  previous_activity_id?: string | null;
  sequence?: number;
  offset_days_from_previous?: number;
  duration_days?: number;
  is_core_milestone?: boolean;
  notes?: string | null;
}

export function createMilestoneTemplate(data: {
  code: string;
  name: string;
  study_type_id?: string | null;
  is_default_for_type?: boolean;
  is_active?: boolean;
  lines?: MilestoneTemplateLineInput[];
}) {
  return apiClient.post<MilestoneTemplate>(`${BASE}/milestone-templates`, {
    ...data,
    lines: data.lines ?? [],
  });
}

export function updateMilestoneTemplate(
  templateId: string,
  data: {
    name?: string;
    study_type_id?: string | null;
    is_default_for_type?: boolean;
    is_active?: boolean;
  },
) {
  return apiClient.patch<MilestoneTemplate>(
    `${BASE}/milestone-templates/${templateId}`,
    data,
  );
}

export function deleteMilestoneTemplate(templateId: string) {
  return apiClient.delete<void>(`${BASE}/milestone-templates/${templateId}`);
}

export function addMilestoneTemplateLine(
  templateId: string,
  data: MilestoneTemplateLineInput,
) {
  return apiClient.post<MilestoneTemplateLine>(
    `${BASE}/milestone-templates/${templateId}/lines`,
    data,
  );
}

export function updateMilestoneTemplateLine(
  templateId: string,
  lineId: string,
  data: Partial<Omit<MilestoneTemplateLineInput, "activity_id">>,
) {
  return apiClient.patch<MilestoneTemplateLine>(
    `${BASE}/milestone-templates/${templateId}/lines/${lineId}`,
    data,
  );
}

export function deleteMilestoneTemplateLine(templateId: string, lineId: string) {
  return apiClient.delete<void>(
    `${BASE}/milestone-templates/${templateId}/lines/${lineId}`,
  );
}

export function fetchSpeciesStrains(
  params: { species_id?: string; include_inactive?: boolean } = {},
) {
  return apiClient.get<SpeciesStrain[]>(`${BASE}/species-strains${qs(params)}`);
}

export function fetchStudyPrograms(
  params: { client_partner_id?: string; include_inactive?: boolean } = {},
) {
  return apiClient.get<StudyProgram[]>(`${BASE}/study-programs${qs(params)}`);
}

export function createStudyProgram(data: {
  code: string;
  name: string;
  client_partner_id: string;
  studies_included?: number;
  is_active?: boolean;
}) {
  return apiClient.post<StudyProgram>(`${BASE}/study-programs`, data);
}

export function updateStudyProgram(
  programId: string,
  data: {
    name?: string;
    client_partner_id?: string;
    studies_included?: number;
    is_active?: boolean;
  },
) {
  return apiClient.patch<StudyProgram>(`${BASE}/study-programs/${programId}`, data);
}

export function deleteStudyProgram(programId: string) {
  return apiClient.delete<void>(`${BASE}/study-programs/${programId}`);
}

export function fetchDateMonths(params: { include_inactive?: boolean } = {}) {
  return apiClient.get<DateMonth[]>(`${BASE}/date-months${qs(params)}`);
}

export function createDateMonth(data: {
  name: string;
  start_date: string;
  end_date: string;
  business_days?: number;
  is_active?: boolean;
}) {
  return apiClient.post<DateMonth>(`${BASE}/date-months`, data);
}

export function updateDateMonth(
  monthId: string,
  data: {
    name?: string;
    start_date?: string;
    end_date?: string;
    business_days?: number;
    is_active?: boolean;
  },
) {
  return apiClient.patch<DateMonth>(`${BASE}/date-months/${monthId}`, data);
}

export function deleteDateMonth(monthId: string) {
  return apiClient.delete<void>(`${BASE}/date-months/${monthId}`);
}

// ── Display helpers ──────────────────────────────────────────────────────────

/**
 * Labels for the lifecycle states.
 *
 * `completed` reads as "Archived" because that is what the business calls it —
 * the legacy selection used the same pairing. The enum value stays `completed`
 * so nothing keys on the display string (spec 9.5).
 */
export const STATE_LABELS: Record<StudyState, string> = {
  new: "New",
  negotiation: "Negotiation",
  blue_sky: "Blue Sky",
  won: "Won",
  uninitiated: "Uninitiated",
  protocol_issued: "Protocol Issued",
  experimental: "Experimental",
  report_typing: "Report Typing",
  unaudited_draft_report_delivered: "Unaudited Draft Delivered",
  draft_report_delivered: "Draft Report Delivered",
  final_report_delivered: "Final Report Delivered",
  completed: "Archived",
  cancelled: "Cancelled",
};

/** The kanban's column order, and the order of the lifecycle itself. */
export const STATE_ORDER: StudyState[] = [
  "new",
  "negotiation",
  "blue_sky",
  "won",
  "uninitiated",
  "protocol_issued",
  "experimental",
  "report_typing",
  "unaudited_draft_report_delivered",
  "draft_report_delivered",
  "final_report_delivered",
  "completed",
  "cancelled",
];

/** Tailwind classes per state. Sales stages cool, in-life warm, terminals muted. */
export const STATE_STYLES: Record<StudyState, { dot: string; badge: string }> = {
  new: {
    dot: "bg-slate-400",
    badge: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
  },
  negotiation: {
    dot: "bg-sky-400",
    badge: "bg-sky-100 text-sky-700 dark:bg-sky-900/40 dark:text-sky-300",
  },
  blue_sky: {
    dot: "bg-cyan-400",
    badge: "bg-cyan-100 text-cyan-700 dark:bg-cyan-900/40 dark:text-cyan-300",
  },
  won: {
    dot: "bg-indigo-500",
    badge: "bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300",
  },
  uninitiated: {
    dot: "bg-blue-400",
    badge: "bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300",
  },
  protocol_issued: {
    dot: "bg-violet-500",
    badge: "bg-violet-100 text-violet-700 dark:bg-violet-900/40 dark:text-violet-300",
  },
  experimental: {
    dot: "bg-fuchsia-500",
    badge:
      "bg-fuchsia-100 text-fuchsia-700 dark:bg-fuchsia-900/40 dark:text-fuchsia-300",
  },
  report_typing: {
    dot: "bg-amber-500",
    badge: "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  },
  unaudited_draft_report_delivered: {
    dot: "bg-orange-500",
    badge: "bg-orange-100 text-orange-700 dark:bg-orange-900/40 dark:text-orange-300",
  },
  draft_report_delivered: {
    dot: "bg-lime-500",
    badge: "bg-lime-100 text-lime-700 dark:bg-lime-900/40 dark:text-lime-300",
  },
  final_report_delivered: {
    dot: "bg-emerald-500",
    badge:
      "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300",
  },
  completed: {
    dot: "bg-teal-500",
    badge: "bg-teal-100 text-teal-700 dark:bg-teal-900/40 dark:text-teal-300",
  },
  cancelled: {
    dot: "bg-red-500",
    badge: "bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300",
  },
};

/** Format a Decimal-as-string for display without ever doing float maths on it. */
export function formatMoney(value: string | null, currency = "USD"): string {
  if (value === null) return "—";
  const asNumber = Number(value);
  if (Number.isNaN(asNumber)) return value;
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
  }).format(asNumber);
}

// ── Animal groups ────────────────────────────────────────────────────────────

export interface AnimalGroup {
  id: string;
  study_id: string;
  name: string;
  species_id: string | null;
  male_count: number;
  female_count: number;
  sequence: number;
}

export function fetchAnimalGroups(studyId: string) {
  return apiClient.get<AnimalGroup[]>(`${BASE}/studies/${studyId}/animal-groups`);
}

export function createAnimalGroup(
  studyId: string,
  data: {
    name: string;
    species_id?: string | null;
    male_count?: number;
    female_count?: number;
    sequence?: number;
  },
) {
  return apiClient.post<AnimalGroup>(`${BASE}/studies/${studyId}/animal-groups`, data);
}

export function updateAnimalGroup(
  studyId: string,
  groupId: string,
  data: {
    name?: string;
    species_id?: string | null;
    male_count?: number;
    female_count?: number;
    sequence?: number;
  },
) {
  return apiClient.patch<AnimalGroup>(
    `${BASE}/studies/${studyId}/animal-groups/${groupId}`,
    data,
  );
}

export function deleteAnimalGroup(studyId: string, groupId: string) {
  return apiClient.delete<void>(`${BASE}/studies/${studyId}/animal-groups/${groupId}`);
}

export function createAnimalGroupsInBulk(
  studyId: string,
  data: {
    count: number;
    name_prefix?: string;
    species_id?: string | null;
    male_count?: number;
    female_count?: number;
  },
) {
  return apiClient.post<AnimalGroup[]>(
    `${BASE}/studies/${studyId}/animal-groups/bulk`,
    data,
  );
}

// ── Milestones ───────────────────────────────────────────────────────────────

export type ChangeRequestStatus = "pending" | "approved" | "rejected";

/** How one milestone's dates constrain another's. */
export type MilestoneRelation = "fs" | "ss" | "ff" | "sf";

export interface MilestoneDateChangeRequest {
  id: string;
  milestone_id: string;
  requested_by_id: string;
  requested_estimated_start: string | null;
  requested_estimated_completion: string | null;
  reason: string;
  status: ChangeRequestStatus;
  decided_by_id: string | null;
  decided_at: string | null;
  decision_note: string | null;
  created_at: string | null;
}

export interface Milestone {
  id: string;
  study_id: string;
  activity_id: string;
  status_id: string;
  sequence: number;
  is_core_milestone: boolean;
  date_estimated_start: string | null;
  date_estimated_completion: string | null;
  date_actual_start: string | null;
  date_actual_completion: string | null;
  related_milestone_id: string | null;
  is_enforce_related_timeline: boolean;
  user_responsible_id: string | null;
  bill_milestone: boolean;
  notes: string | null;
  version: number;
  /**
   * Read-only. The legacy equivalents lived on the milestone and were
   * writable, which is how a requested date could be applied with nobody
   * approving it.
   */
  open_change_request: MilestoneDateChangeRequest | null;
}

export interface MilestoneUpdateInput {
  sequence?: number;
  is_core_milestone?: boolean;
  date_estimated_start?: string | null;
  date_estimated_completion?: string | null;
  related_milestone_id?: string | null;
  is_enforce_related_timeline?: boolean;
  user_responsible_id?: string | null;
  bill_milestone?: boolean;
  notes?: string | null;
  reason?: string;
  /** Send what you read. A stale value comes back as a 409, not a silent overwrite. */
  expected_version?: number;
}

export interface MilestoneDependency {
  id: string;
  predecessor_id: string;
  successor_id: string;
  relation_type: MilestoneRelation;
  lag_days: number;
}

/** What the milestones say the status is, next to what is stored. */
export interface DerivedStatus {
  derived_status_id: string | null;
  stored_status_id: string | null;
  in_step: boolean;
}

export function fetchMilestones(studyId: string) {
  return apiClient.get<Milestone[]>(`${BASE}/studies/${studyId}/milestones`);
}

/**
 * Build a study's milestones from a template. Idempotent — activities the
 * study already has are left alone, so it is safe to re-run after a template
 * gains a line.
 */
export function generateMilestones(studyId: string, templateId?: string) {
  return apiClient.post<Milestone[]>(`${BASE}/studies/${studyId}/milestones/generate`, {
    template_id: templateId ?? null,
  });
}

/** Cascade the estimated dates down the template chain. */
export function recalculateMilestoneDates(studyId: string, startFrom?: string) {
  return apiClient.post<Milestone[]>(
    `${BASE}/studies/${studyId}/milestones/recalculate`,
    { start_from: startFrom ?? null },
  );
}

export function updateMilestone(
  studyId: string,
  milestoneId: string,
  data: MilestoneUpdateInput,
) {
  return apiClient.patch<Milestone>(
    `${BASE}/studies/${studyId}/milestones/${milestoneId}`,
    data,
  );
}

export function deleteMilestone(
  studyId: string,
  milestoneId: string,
  reason: string,
) {
  return apiClient.delete<void>(
    `${BASE}/studies/${studyId}/milestones/${milestoneId}${qs({ reason })}`,
  );
}

/**
 * Record that work started or finished. Actual dates are regulated (spec 9.1),
 * so `reason` is required; `force` records work genuinely done out of order.
 */
export function markMilestone(
  studyId: string,
  milestoneId: string,
  action: "start" | "complete",
  data: { on?: string; reason: string; force?: boolean },
) {
  return apiClient.post<Milestone>(
    `${BASE}/studies/${studyId}/milestones/${milestoneId}/${action}`,
    data,
  );
}

/** Clear a completion recorded in error, and re-derive the study's status. */
export function reopenMilestone(
  studyId: string,
  milestoneId: string,
  reason: string,
) {
  return apiClient.post<Milestone>(
    `${BASE}/studies/${studyId}/milestones/${milestoneId}/reopen`,
    { reason },
  );
}

export function fetchDerivedStatus(studyId: string) {
  return apiClient.get<DerivedStatus>(`${BASE}/studies/${studyId}/derived-status`);
}

// ── Milestone date-change requests ───────────────────────────────────────────

export function fetchDateChangeRequests(
  studyId: string,
  params: { status?: ChangeRequestStatus } = {},
) {
  return apiClient.get<MilestoneDateChangeRequest[]>(
    `${BASE}/studies/${studyId}/date-change-requests${qs(params)}`,
  );
}

export function submitDateChangeRequest(
  studyId: string,
  milestoneId: string,
  data: {
    requested_estimated_start?: string | null;
    requested_estimated_completion?: string | null;
    reason: string;
  },
) {
  return apiClient.post<MilestoneDateChangeRequest>(
    `${BASE}/studies/${studyId}/milestones/${milestoneId}/date-change-requests`,
    data,
  );
}

/**
 * Decide an open request. Approving applies the dates and keeps the row;
 * rejecting keeps it too, with the reason it was refused — the legacy shape
 * could express neither.
 */
export function decideDateChangeRequest(
  requestId: string,
  decision: "approve" | "reject",
  note?: string,
) {
  return apiClient.post<MilestoneDateChangeRequest>(
    `${BASE}/date-change-requests/${requestId}/${decision}`,
    { note: note ?? null },
  );
}

// ── Milestone dependencies ───────────────────────────────────────────────────

export function fetchMilestoneDependencies(studyId: string) {
  return apiClient.get<MilestoneDependency[]>(
    `${BASE}/studies/${studyId}/milestone-dependencies`,
  );
}

export function createMilestoneDependency(
  studyId: string,
  data: {
    predecessor_id: string;
    successor_id: string;
    relation_type?: MilestoneRelation;
    lag_days?: number;
  },
) {
  return apiClient.post<MilestoneDependency>(
    `${BASE}/studies/${studyId}/milestone-dependencies`,
    data,
  );
}

export function deleteMilestoneDependency(studyId: string, dependencyId: string) {
  return apiClient.delete<void>(
    `${BASE}/studies/${studyId}/milestone-dependencies/${dependencyId}`,
  );
}

// ── Milestone calendar ───────────────────────────────────────────────────────

export interface CalendarEntry {
  id: string;
  study_id: string;
  activity_id: string;
  status_id: string;
  sequence: number;
  is_core_milestone: boolean;
  date_estimated_start: string | null;
  date_estimated_completion: string | null;
  date_actual_start: string | null;
  date_actual_completion: string | null;
  user_responsible_id: string | null;
}

export function fetchMilestoneCalendar(
  params: {
    date_from?: string;
    date_to?: string;
    study_id?: string;
    user_responsible_id?: string;
  } = {},
) {
  return apiClient.get<CalendarEntry[]>(`${BASE}/milestones/calendar${qs(params)}`);
}

// ── Change orders ────────────────────────────────────────────────────────────

export type ChangeOrderStatus = "draft" | "approved" | "cancelled";

export interface ChangeOrderLine {
  id: string;
  change_order_id: string;
  description: string;
  price: string;
  sequence: number;
}

export interface ChangeOrder {
  id: string;
  study_id: string;
  name: string;
  total_value: string;
  status: ChangeOrderStatus;
  approved_by_id: string | null;
  approved_at: string | null;
  notes: string | null;
  version: number;
  lines: ChangeOrderLine[];
}

export interface ChangeOrderLineInput {
  description: string;
  price: string;
  sequence?: number;
}

export function fetchChangeOrders(
  params: { study_id?: string; status?: ChangeOrderStatus } = {},
) {
  return apiClient.get<ChangeOrder[]>(`${BASE}/change-orders${qs(params)}`);
}

export function createChangeOrder(
  studyId: string,
  data: { name: string; notes?: string | null; lines: ChangeOrderLineInput[] },
) {
  return apiClient.post<ChangeOrder>(
    `${BASE}/studies/${studyId}/change-orders`,
    data,
  );
}

export function updateChangeOrder(
  changeOrderId: string,
  data: {
    name?: string;
    notes?: string | null;
    lines?: ChangeOrderLineInput[];
    reason?: string;
    expected_version?: number;
  },
) {
  return apiClient.patch<ChangeOrder>(
    `${BASE}/change-orders/${changeOrderId}`,
    data,
  );
}

/**
 * Approving moves the study's value in the same transaction; cancelling takes
 * it back out. Both are kept on the record — "agreed and then undone" and
 * "never existed" are different facts.
 */
export function decideChangeOrder(
  changeOrderId: string,
  decision: "approve" | "cancel",
  reason: string,
) {
  return apiClient.post<ChangeOrder>(
    `${BASE}/change-orders/${changeOrderId}/${decision}`,
    { reason },
  );
}

export function deleteChangeOrder(changeOrderId: string, reason: string) {
  return apiClient.delete<void>(
    `${BASE}/change-orders/${changeOrderId}${qs({ reason })}`,
  );
}

// ── Invoice schedule ─────────────────────────────────────────────────────────

export interface InvoiceScheduleTemplate {
  id: string;
  code: string;
  name: string;
  percentage: string;
  sequence: number;
  status_to_invoice_at_id: string | null;
  is_default: boolean;
  is_active: boolean;
  study_type_ids: string[];
}

export interface InvoiceScheduleContainer {
  id: string;
  study_id: string;
  template_id: string | null;
  change_order_id: string | null;
  name: string;
  percentage: string;
  amount_to_invoice: string;
  status_to_invoice_at_id: string | null;
  /** Derived from the study's status. Not settable — see the backend service. */
  needs_invoicing: boolean;
  invoice_id: string | null;
  estimated_date: string | null;
  start_date: string | null;
  completion_date: string | null;
  sequence: number;
  notes: string | null;
  version: number;
}

export function fetchInvoiceScheduleTemplates(
  params: { study_type_id?: string; include_inactive?: boolean } = {},
) {
  return apiClient.get<InvoiceScheduleTemplate[]>(
    `${BASE}/invoice-schedule-templates${qs(params)}`,
  );
}

/** Whether the billing stages add up to 100% (spec 9.10). */
export function fetchInvoiceLadderCheck(params: { study_type_id?: string } = {}) {
  return apiClient.get<StatusLadderCheck>(
    `${BASE}/invoice-schedule-templates/ladder-check${qs(params)}`,
  );
}

export function createInvoiceScheduleTemplate(data: {
  code: string;
  name: string;
  percentage: string;
  sequence?: number;
  status_to_invoice_at_id?: string | null;
  study_type_ids?: string[];
}) {
  return apiClient.post<InvoiceScheduleTemplate>(
    `${BASE}/invoice-schedule-templates`,
    data,
  );
}

export function updateInvoiceScheduleTemplate(
  templateId: string,
  data: Partial<Omit<InvoiceScheduleTemplate, "id" | "code">>,
) {
  return apiClient.patch<InvoiceScheduleTemplate>(
    `${BASE}/invoice-schedule-templates/${templateId}`,
    data,
  );
}

export function deleteInvoiceScheduleTemplate(templateId: string) {
  return apiClient.delete<void>(`${BASE}/invoice-schedule-templates/${templateId}`);
}

export function fetchInvoiceSchedule(studyId: string) {
  return apiClient.get<InvoiceScheduleContainer[]>(
    `${BASE}/studies/${studyId}/invoice-schedule`,
  );
}

/**
 * Instantiate the billing stages for a study, or for one approved change
 * order. Idempotent — stages the study already has are left alone.
 */
export function generateInvoiceSchedule(studyId: string, changeOrderId?: string) {
  return apiClient.post<InvoiceScheduleContainer[]>(
    `${BASE}/studies/${studyId}/invoice-schedule/generate`,
    { change_order_id: changeOrderId ?? null },
  );
}

export function updateInvoiceScheduleContainer(
  containerId: string,
  data: {
    name?: string;
    estimated_date?: string | null;
    sequence?: number;
    notes?: string | null;
    reason?: string;
    expected_version?: number;
  },
) {
  return apiClient.patch<InvoiceScheduleContainer>(
    `${BASE}/invoice-schedule/${containerId}`,
    data,
  );
}

export function deleteInvoiceScheduleContainer(containerId: string, reason: string) {
  return apiClient.delete<void>(
    `${BASE}/invoice-schedule/${containerId}${qs({ reason })}`,
  );
}

// ── Invoicing ────────────────────────────────────────────────────────────────

/** One container waiting to be invoiced, with its study attached. */
export interface WorkQueueItem {
  container_id: string;
  study_id: string;
  study_number: string | null;
  study_title: string;
  sponsor_id: string | null;
  client_id: string | null;
  status_name: string | null;
  name: string;
  percentage: string;
  amount_to_invoice: string;
  estimated_date: string | null;
  currency: string;
}

export function fetchInvoiceQueue() {
  return apiClient.get<WorkQueueItem[]>(`${BASE}/invoice-queue`);
}

export interface InvoiceGenerateResult {
  invoice_id: string;
  invoice_number: string;
  invoice_status: string;
  amount_total: string;
  container_ids: string[];
}

/**
 * Raise one customer invoice covering the given containers.
 *
 * The journal and revenue account come from the caller, matching the sales
 * module: the person raising the invoice is the one who knows which journal it
 * belongs in.
 */
export function generateStudyInvoice(
  studyId: string,
  data: {
    journal_id: string;
    account_id: string;
    invoice_date: string;
    due_date?: string | null;
    container_ids?: string[];
    post?: boolean;
  },
) {
  return apiClient.post<InvoiceGenerateResult>(
    `${BASE}/studies/${studyId}/invoices`,
    data,
  );
}

// ── Revenue ──────────────────────────────────────────────────────────────────

/**
 * Recomputed on every read. No cached column exists behind any of these — the
 * legacy cache did not depend on the dates that bucket them, so editing a
 * milestone date left them wrong with nothing to invalidate.
 */
export interface StudyRevenue {
  study_id: string;
  as_of: string;
  currency: string;
  study_value: string;
  percent_complete: string;
  revenue_recognized: string;
  revenue_invoiced: string;
  revenue_variance: string;
  /** Earned but not yet billed. */
  wip: string;
  /** Billed but not yet earned — inferred from the variance. */
  deferred: string;
  /**
   * Real money held, as opposed to `deferred`, which merely infers "billed
   * ahead of the work". The legacy system could only ever see the inference.
   */
  unapplied_advance_balance: string;
}

export function fetchStudyRevenue(studyId: string, asOf?: string) {
  return apiClient.get<StudyRevenue>(
    `${BASE}/studies/${studyId}/revenue${qs({ as_of: asOf })}`,
  );
}

/** One accounting document attributable to this study — draft included,
 *  unlike `StudyRevenue.revenue_invoiced`, which only counts posted customer
 *  invoices. Backs the "show all invoices" button on the Accounting tab. */
export interface StudyInvoiceItem {
  id: string;
  number: string;
  invoice_type: "out_invoice" | "out_refund";
  partner_id: string;
  date: string;
  status: "draft" | "posted" | "paid" | "reversed";
  currency: string;
  amount_total: string;
  amount_residual: string;
  ref: string | null;
}

export function fetchStudyInvoices(studyId: string) {
  return apiClient.get<StudyInvoiceItem[]>(`${BASE}/studies/${studyId}/invoices`);
}

/** Re-read the study's value from its quotation. Audited, hence the reason. */
export function resyncBaseValue(studyId: string, reason: string) {
  return apiClient.post<Study>(`${BASE}/studies/${studyId}/resync-base-value`, {
    reason,
  });
}

// ── Costing assumptions ──────────────────────────────────────────────────────

export interface Assumption {
  id: string;
  study_id: string | null;
  study_type_id: string | null;
  text_body: string;
  is_default: boolean;
  sequence: number;
}

export function fetchAssumptions(
  params: {
    study_id?: string;
    study_type_id?: string;
    defaults_only?: boolean;
  } = {},
) {
  return apiClient.get<Assumption[]>(`${BASE}/assumptions${qs(params)}`);
}

export function createAssumption(data: {
  study_id?: string | null;
  study_type_id?: string | null;
  text_body: string;
  is_default?: boolean;
  sequence?: number;
}) {
  return apiClient.post<Assumption>(`${BASE}/assumptions`, data);
}

/** Copies, not references: editing a default must not restate an agreed quote. */
export function copyDefaultAssumptions(studyId: string) {
  return apiClient.post<Assumption[]>(
    `${BASE}/studies/${studyId}/assumptions/copy-defaults`,
    {},
  );
}

export function updateAssumption(
  assumptionId: string,
  data: { text_body?: string; study_type_id?: string | null; sequence?: number },
) {
  return apiClient.patch<Assumption>(`${BASE}/assumptions/${assumptionId}`, data);
}

export function deleteAssumption(assumptionId: string) {
  return apiClient.delete<void>(`${BASE}/assumptions/${assumptionId}`);
}

// ── Customer advances (spec 9.3) ─────────────────────────────────────────────

export type AdvanceStatus =
  | "open"
  | "partially_applied"
  | "applied"
  | "closed";

/** What an application of an advance was set against. */
export type AdvanceAppliedTo = "invoice" | "direct_recognition";

export interface AdvanceApplication {
  id: string;
  advance_id: string;
  applied_to: AdvanceAppliedTo;
  invoice_id: string | null;
  amount: string;
  applied_by_id: string;
  applied_at: string;
  move_id: string | null;
  notes: string | null;
}

/**
 * Money received from a sponsor before any invoice exists — a liability, not
 * income. Distinct from the `deferred` figure on the revenue response, which
 * merely infers "billed ahead of the work" from the variance.
 */
export interface CustomerAdvance {
  id: string;
  study_id: string;
  partner_id: string;
  amount: string;
  currency: string;
  received_date: string;
  reference: string | null;
  liability_account_id: string;
  move_id: string | null;
  remaining_balance: string;
  status: AdvanceStatus;
  notes: string | null;
  version: number;
  applications: AdvanceApplication[];
}

export function fetchAdvances(
  params: {
    study_id?: string;
    partner_id?: string;
    status?: AdvanceStatus;
    open_only?: boolean;
  } = {},
) {
  return apiClient.get<CustomerAdvance[]>(`${BASE}/advances${qs(params)}`);
}

/**
 * Record money received and post the receipt: DR bank, CR customer deposits.
 * The accounts and journal come from the caller — the person recording the
 * receipt is the one who knows which bank it landed in.
 */
export function recordAdvance(data: {
  study_id: string;
  partner_id?: string | null;
  amount: string;
  currency?: string | null;
  received_date: string;
  reference?: string | null;
  bank_account_id: string;
  liability_account_id: string;
  journal_id: string;
  notes?: string | null;
}) {
  return apiClient.post<CustomerAdvance>(`${BASE}/advances`, data);
}

export function updateAdvance(
  advanceId: string,
  data: {
    reference?: string | null;
    notes?: string | null;
    reason?: string;
    expected_version?: number;
  },
) {
  return apiClient.patch<CustomerAdvance>(`${BASE}/advances/${advanceId}`, data);
}

/**
 * Use part or all of an advance. `invoice` settles a customer invoice;
 * `direct_recognition` takes the money to income with no invoice raised. The
 * two are mutually exclusive because they credit different accounts.
 */
export function applyAdvance(
  advanceId: string,
  data: {
    applied_to: AdvanceAppliedTo;
    amount: string;
    applied_date: string;
    journal_id: string;
    invoice_id?: string | null;
    revenue_account_id?: string | null;
    notes?: string | null;
  },
) {
  return apiClient.post<CustomerAdvance>(`${BASE}/advances/${advanceId}/apply`, data);
}

/** Retire an advance whose remainder will never be applied. Posts nothing. */
export function closeAdvance(advanceId: string, reason: string) {
  return apiClient.post<CustomerAdvance>(`${BASE}/advances/${advanceId}/close`, {
    reason,
  });
}

// ── WIP / deferred-revenue posting (spec 7) ──────────────────────────────────
//
// Turns the "Revenue" block's `wip`/`deferred` figures above into a posted
// journal entry, through the same accounts-and-journal-named-by-the-caller
// shape advances already use. Single account for WIP, one for deferred, one
// for revenue — this port has no "invoice to a liability account" feature,
// so there is only ever one of each, unlike the legacy per-account tracking.

/** One company-wide settings row: the three accounts and the journal a
 * rebalance posts to. All nullable — unconfigured until someone sets them. */
export interface WipSettings {
  wip_account_id: string | null;
  deferred_revenue_account_id: string | null;
  default_revenue_account_id: string | null;
  journal_id: string | null;
}

/** One posted (or about-to-be-posted) rebalance for a study. */
export interface StudyWipEntry {
  id: string;
  study_id: string;
  move_id: string | null;
  as_of_date: string;
  wip_delta: string;
  deferred_delta: string;
  revenue_delta: string;
  created_at: string;
}

export type WipRebalanceOutcome = "posted" | "no_change" | "skipped";

export interface WipRebalanceResult {
  study_id: string;
  study_number: string | null;
  outcome: WipRebalanceOutcome;
  entry: StudyWipEntry | null;
  message: string | null;
}

export function fetchWipSettings() {
  return apiClient.get<WipSettings>(`${BASE}/wip/settings`);
}

export function updateWipSettings(data: Partial<WipSettings>) {
  return apiClient.put<WipSettings>(`${BASE}/wip/settings`, data);
}

export function fetchStudyWipEntries(studyId: string) {
  return apiClient.get<StudyWipEntry[]>(`${BASE}/studies/${studyId}/wip-entries`);
}

/** Posts the one entry that brings the ledger to this study's current
 * WIP/deferred figures, or returns `null` if it already matches. */
export function rebalanceStudyWip(studyId: string) {
  return apiClient.post<StudyWipEntry | null>(
    `${BASE}/studies/${studyId}/wip/rebalance`,
    {},
  );
}

/** Rebalances every active study for the company. Each study posts or skips
 * in its own transaction, so one study's error never loses the rest. */
export function rebalanceAllWip() {
  return apiClient.post<WipRebalanceResult[]>(`${BASE}/wip/rebalance`, {});
}

// ── Report runs (spec 7, 9.6) ────────────────────────────────────────────────

export type ReportType =
  | "wip_deferred_revenue"
  | "not_on_prior_run"
  | "predicted_revenue"
  | "predicted_quotation_sent"
  | "master_study_schedule"
  | "study_financial";

export type ReportStatus = "pending" | "running" | "succeeded" | "failed";
export type ReportFormat = "xlsx" | "pdf" | "csv";

export interface ReportRun {
  id: string;
  report_type: ReportType;
  params: Record<string, unknown>;
  status: ReportStatus;
  requested_by_id: string | null;
  requested_at: string;
  started_at: string | null;
  finished_at: string | null;
  error_message: string | null;
  output_format: ReportFormat | null;
  output_filename: string | null;
  row_count: number | null;
  previous_run_id: string | null;
  has_artifact: boolean;
}

/** One study's revenue, frozen when a report ran. Never updated. */
export interface RecognitionSnapshot {
  id: string;
  report_run_id: string;
  study_id: string;
  as_of_date: string;
  study_number: string | null;
  study_title: string | null;
  status_code: string | null;
  currency: string;
  study_value: string;
  base_study_value: string;
  percent_complete: string;
  revenue_recognized: string;
  base_revenue_recognized: string;
  revenue_invoiced: string;
  revenue_variance: string;
  unapplied_advance_balance: string;
  frozen_at: string;
}

export const REPORT_LABELS: Record<ReportType, string> = {
  wip_deferred_revenue: "WIP & Deferred Revenue",
  not_on_prior_run: "Not on prior run",
  predicted_revenue: "Predicted revenue",
  predicted_quotation_sent: "Predicted quotation sent",
  master_study_schedule: "Master Study Schedule",
  study_financial: "Study financial",
};

/**
 * What each report needs beyond `as_of_date`. Drives the request form, so a
 * caller cannot queue a run that is bound to fail for a missing parameter.
 */
export const REPORT_EXTRA_PARAMS: Record<
  ReportType,
  ("study" | "window" | "archived_only")[]
> = {
  wip_deferred_revenue: ["archived_only"],
  not_on_prior_run: [],
  predicted_revenue: ["window"],
  predicted_quotation_sent: [],
  master_study_schedule: ["archived_only"],
  study_financial: ["study"],
};

export function fetchReportRuns(
  params: { report_type?: ReportType; status?: ReportStatus; limit?: number } = {},
) {
  return apiClient.get<ReportRun[]>(`${BASE}/reports/runs${qs(params)}`);
}

export function fetchReportRun(runId: string) {
  return apiClient.get<ReportRun>(`${BASE}/reports/runs/${runId}`);
}

/**
 * Queue a report. `params.as_of_date` is required — the server refuses without
 * it, because a builder that defaulted it to today would make the same report
 * disagree with itself across a period end.
 */
export function queueReportRun(data: {
  report_type: ReportType;
  params: Record<string, unknown>;
  output_format?: ReportFormat;
  run_now?: boolean;
}) {
  return apiClient.post<ReportRun>(`${BASE}/reports/runs`, data);
}

/** Re-run a pending or failed run. A succeeded one is refused. */
export function executeReportRun(runId: string) {
  return apiClient.post<ReportRun>(`${BASE}/reports/runs/${runId}/execute`, {});
}

export function deleteReportRun(runId: string) {
  return apiClient.delete<void>(`${BASE}/reports/runs/${runId}`);
}

export function fetchRunSnapshots(runId: string) {
  return apiClient.get<RecognitionSnapshot[]>(
    `${BASE}/reports/runs/${runId}/snapshots`,
  );
}

/**
 * Fetch the stored artifact.
 *
 * Through `apiClient` rather than a plain anchor href: the endpoint is behind
 * the same permission as running reports, and an anchor carries no bearer token.
 */
export function downloadReportArtifact(runId: string) {
  return apiClient.getBlob(`${BASE}/reports/runs/${runId}/download`);
}

// ── Saved views (spec 6) ─────────────────────────────────────────────────────

export interface SavedView {
  id: string;
  user_id: string;
  screen_key: string;
  name: string;
  params: Record<string, unknown>;
  is_shared: boolean;
}

export function fetchSavedViews(params: { screen_key?: string } = {}) {
  return apiClient.get<SavedView[]>(`${BASE}/saved-views${qs(params)}`);
}

export function createSavedView(data: {
  screen_key: string;
  name: string;
  params: Record<string, unknown>;
  is_shared?: boolean;
}) {
  return apiClient.post<SavedView>(`${BASE}/saved-views`, data);
}

export function updateSavedView(
  viewId: string,
  data: { name?: string; params?: Record<string, unknown>; is_shared?: boolean },
) {
  return apiClient.patch<SavedView>(`${BASE}/saved-views/${viewId}`, data);
}

export function deleteSavedView(viewId: string) {
  return apiClient.delete<void>(`${BASE}/saved-views/${viewId}`);
}

// ── PPS (spec 4.4) ───────────────────────────────────────────────────────────

/** How a line's frequency values should be read. */
export type FrequencyMode = "daily" | "weekly" | "study_days";

export const FREQUENCY_HELP: Record<FrequencyMode, string> = {
  daily: "How many times per day (a single number).",
  weekly: "Which days of the week, 1 (Monday) to 7 (Sunday).",
  study_days: "Which numbered days of the study.",
};

export interface PpsSpeciesTime {
  id: string;
  program_id: string;
  species_id: string;
  minutes_per_animal: string;
}

export interface PpsProgram {
  id: string;
  code: string;
  name: string;
  is_active: boolean;
  species_times: PpsSpeciesTime[];
}

export interface PpsLine {
  id: string;
  study_id: string;
  program_id: string;
  frequency_mode: FrequencyMode;
  sequence: number;
  notes: string | null;
  version: number;
  frequencies: number[];
  time_slot_ids: string[];
  animal_group_ids: string[];
}

export interface PpsWorkloadLine {
  line_id: string;
  program_id: string;
  program_name: string | null;
  frequency_mode: FrequencyMode;
  animal_count: number;
  minutes_per_animal: string;
  occurrences_per_week: number;
  minutes_per_week: string;
}

export interface PpsWorkload {
  study_id: string;
  minutes_per_week: string;
  lines: PpsWorkloadLine[];
  /** Lines pinned to specific study days. They do not repeat weekly. */
  study_day_lines: number;
}

export function fetchPpsPrograms(params: { include_inactive?: boolean } = {}) {
  return apiClient.get<PpsProgram[]>(`${BASE}/pps-programs${qs(params)}`);
}

export function fetchPpsLines(studyId: string) {
  return apiClient.get<PpsLine[]>(`${BASE}/studies/${studyId}/pps`);
}

export function createPpsLine(
  studyId: string,
  data: {
    program_id: string;
    frequency_mode: FrequencyMode;
    frequencies: number[];
    time_slot_ids: string[];
    animal_group_ids: string[];
    sequence?: number;
    notes?: string | null;
  },
) {
  return apiClient.post<PpsLine>(`${BASE}/studies/${studyId}/pps`, data);
}

export function updatePpsLine(
  lineId: string,
  data: {
    frequency_mode?: FrequencyMode;
    frequencies?: number[];
    time_slot_ids?: string[];
    animal_group_ids?: string[];
    sequence?: number;
    notes?: string | null;
    expected_version?: number;
  },
) {
  return apiClient.patch<PpsLine>(`${BASE}/pps/${lineId}`, data);
}

export function deletePpsLine(lineId: string) {
  return apiClient.delete<void>(`${BASE}/pps/${lineId}`);
}

/** Technician-minutes per week. The reason per-animal times are recorded. */
export function fetchPpsWorkload(studyId: string) {
  return apiClient.get<PpsWorkload>(`${BASE}/studies/${studyId}/pps/workload`);
}

/**
 * Confirm the programme as Study Coordinator (`sc`) or Director (`sd`).
 * Re-authenticates — the legacy equivalent was a boolean with no signer.
 */
export function confirmPps(
  studyId: string,
  role: "sc" | "sd",
  data: { password: string; reason?: string },
) {
  return apiClient.post<Study>(
    `${BASE}/studies/${studyId}/pps/confirm/${role}`,
    data,
  );
}

export function withdrawPpsConfirmation(
  studyId: string,
  role: "sc" | "sd",
  reason: string,
) {
  return apiClient.post<Study>(
    `${BASE}/studies/${studyId}/pps/confirm/${role}/withdraw`,
    { reason },
  );
}

// ── Study attachments (spec 4.5) ─────────────────────────────────────────────

export interface StudyAttachment {
  id: string;
  study_id: string;
  name: string;
  document_type_code: string;
  version_no: number;
  supersedes_id: string | null;
  /** Exactly one per (study, document type). Superseded versions are kept. */
  is_current: boolean;
  mime_type: string | null;
  size_bytes: number;
  uploaded_by_id: string | null;
  is_reviewed: boolean;
  reviewed_by_id: string | null;
  date_reviewed: string | null;
  outcome_of_review: string | null;
  costing_value: string | null;
  is_invoiced: boolean;
  created_at: string | null;
}

export function fetchAttachments(
  studyId: string,
  params: { document_type_code?: string; include_superseded?: boolean } = {},
) {
  return apiClient.get<StudyAttachment[]>(
    `${BASE}/studies/${studyId}/attachments${qs(params)}`,
  );
}

export function fetchAttachmentHistory(attachmentId: string) {
  return apiClient.get<StudyAttachment[]>(
    `${BASE}/attachments/${attachmentId}/history`,
  );
}

/**
 * Upload a document. A second upload of the same type supersedes the first
 * rather than overwriting it — the previous version keeps its bytes.
 */
export function uploadAttachment(
  studyId: string,
  data: {
    file: File;
    document_type_code: string;
    name?: string;
    reason?: string;
  },
) {
  const form = new FormData();
  form.append("file", data.file);
  form.append("document_type_code", data.document_type_code);
  if (data.name) form.append("name", data.name);
  if (data.reason) form.append("reason", data.reason);
  return apiClient.postForm<StudyAttachment>(
    `${BASE}/studies/${studyId}/attachments`,
    form,
  );
}

export function downloadAttachment(attachmentId: string) {
  return apiClient.getBlob(`${BASE}/attachments/${attachmentId}/download`);
}

export function updateAttachment(
  attachmentId: string,
  data: { name?: string; document_type_code?: string; reason?: string },
) {
  return apiClient.patch<StudyAttachment>(
    `${BASE}/attachments/${attachmentId}`,
    data,
  );
}

export function reviewAttachment(
  attachmentId: string,
  data: {
    outcome_of_review?: string | null;
    costing_value?: string | null;
    is_invoiced?: boolean;
    date_reviewed?: string | null;
  },
) {
  return apiClient.post<StudyAttachment>(
    `${BASE}/attachments/${attachmentId}/review`,
    data,
  );
}

export function deleteAttachment(attachmentId: string, reason: string) {
  return apiClient.delete<void>(
    `${BASE}/attachments/${attachmentId}${qs({ reason })}`,
  );
}

// ── Data quality (spec 9.10) ─────────────────────────────────────────────────

export interface DataQualityCheck {
  code: string;
  title: string;
  /** "error" means a number will be wrong; "warning" means it looks untidy. */
  severity: "error" | "warning";
  explanation: string;
  count: number;
  rows: Record<string, unknown>[];
}

export function fetchDataQuality() {
  return apiClient.get<DataQualityCheck[]>(`${BASE}/data-quality`);
}

// ── Notifications (spec 5.6) ─────────────────────────────────────────────────

export type NotificationType =
  | "milestone_start_due"
  | "milestone_completion_due"
  | "milestone_overdue"
  | "date_change_requested"
  | "date_change_decided"
  | "invoice_ready";

export type DeliveryState = "pending" | "sent" | "failed" | "no_recipients";

export const NOTIFICATION_LABELS: Record<NotificationType, string> = {
  milestone_start_due: "Work due to start",
  milestone_completion_due: "Work due to finish",
  milestone_overdue: "Work overdue",
  date_change_requested: "Date change requested",
  date_change_decided: "Date change decided",
  invoice_ready: "Ready to invoice",
};

export interface NotificationSubscription {
  id: string;
  user_id: string;
  notification_type: NotificationType;
  /** Null means every study. */
  study_id: string | null;
  is_active: boolean;
}

export interface NotificationDelivery {
  id: string;
  notification_type: NotificationType;
  recipient_id: string | null;
  entity_type: string;
  entity_id: string;
  study_id: string | null;
  subject: string;
  state: DeliveryState;
  attempts: number;
  last_error: string | null;
  sent_at: string | null;
  created_at: string | null;
}

export function fetchSubscriptions() {
  return apiClient.get<NotificationSubscription[]>(
    `${BASE}/notifications/subscriptions`,
  );
}

/** Upserted: subscribing twice is the same intent, not a conflict. */
export function setSubscription(data: {
  notification_type: NotificationType;
  study_id?: string | null;
  is_active: boolean;
}) {
  return apiClient.put<NotificationSubscription>(
    `${BASE}/notifications/subscriptions`,
    data,
  );
}

export function fetchDeliveries(
  params: { state?: DeliveryState; study_id?: string; limit?: number } = {},
) {
  return apiClient.get<NotificationDelivery[]>(
    `${BASE}/notifications/deliveries${qs(params)}`,
  );
}

// ── Bulk operations (spec 9.8) ───────────────────────────────────────────────

export type BulkOperationKind =
  | "milestone_date_shift"
  | "milestone_responsible"
  | "study_field_update"
  | "regenerate_invoice_schedule";

export type BulkOperationStatus =
  | "previewed"
  | "applied"
  | "cancelled"
  | "failed";

export interface BulkPlanEntry {
  entity_type: string;
  id: string;
  study_id: string | null;
  label: string | null;
  changes: Record<string, { from: unknown; to: unknown }>;
}

export interface BulkOperation {
  id: string;
  kind: BulkOperationKind;
  status: BulkOperationStatus;
  params: Record<string, unknown>;
  plan: BulkPlanEntry[];
  /** Shared by every audit event the apply wrote. */
  batch_id: string;
  requested_by_id: string | null;
  previewed_at: string;
  applied_at: string | null;
  applied_by_id: string | null;
  affected_count: number;
  error_message: string | null;
  reason: string | null;
}

export function fetchBulkOperations(
  params: { status?: BulkOperationStatus; limit?: number } = {},
) {
  return apiClient.get<BulkOperation[]>(`${BASE}/bulk-operations${qs(params)}`);
}

/** Work out what a batch would do. Nothing is written to the target rows. */
export function previewBulkOperation(data: {
  kind: BulkOperationKind;
  params: Record<string, unknown>;
  reason?: string;
}) {
  return apiClient.post<BulkOperation>(`${BASE}/bulk-operations/preview`, data);
}

/** Replay the preview's plan. A preview older than 30 minutes is refused. */
export function applyBulkOperation(operationId: string) {
  return apiClient.post<BulkOperation>(
    `${BASE}/bulk-operations/${operationId}/apply`,
    {},
  );
}

export function cancelBulkOperation(operationId: string) {
  return apiClient.post<BulkOperation>(
    `${BASE}/bulk-operations/${operationId}/cancel`,
    {},
  );
}

// ── Substance links ──────────────────────────────────────────────────────────
// Booking an EXISTING Substance Tracker register row onto a study — never
// creating one. `SubstanceListItem`'s shape is shared verbatim with Substance
// Tracker's own list endpoint, since the search/link endpoints return the
// exact same rows. The booked-in list is its own shape, `StudySubstanceItem`,
// since each row also carries `amount_used` — this study's own slice of the
// ledger, not the substance's register-wide total.

export type { SubstanceListItem } from "@/lib/substance-tracker";

/** A substance already booked onto this study, plus how much of it THIS
 *  study has drawn (`amount_used`, in `amount_received_unit_id`'s unit) — a
 *  substance linked to several studies keeps each one's own total separate. */
export interface StudySubstanceItem {
  id: string;
  kind: SubstanceListItem["kind"];
  number: string;
  barcode: string;
  name: string | null;
  name_ref_id: string | null;
  dea_schedule: SubstanceListItem["dea_schedule"];
  batch_lot_number: string | null;
  date_received: string | null;
  expiration_date: string | null;
  storage_location_id: string | null;
  amount_received: string | null;
  amount_received_unit_id: string | null;
  is_active: boolean;
  version: number;
  amount_used: string;
}

/** Substances already booked in for this study. */
export function fetchStudySubstances(studyId: string) {
  return apiClient.get<StudySubstanceItem[]>(
    `${BASE}/studies/${studyId}/substances`,
  );
}

/** Substances this study could still be booked onto — the register minus
 *  whatever it already has. */
export function searchLinkableSubstances(studyId: string, q: string) {
  return apiClient.get<SubstanceListItem[]>(
    `${BASE}/studies/${studyId}/substances/search${qs({ q })}`,
  );
}

export function linkStudySubstance(studyId: string, substanceId: string) {
  return apiClient.post<SubstanceListItem>(
    `${BASE}/studies/${studyId}/substances`,
    { substance_id: substanceId },
  );
}

export function unlinkStudySubstance(studyId: string, substanceId: string) {
  return apiClient.delete<void>(
    `${BASE}/studies/${studyId}/substances/${substanceId}`,
  );
}
