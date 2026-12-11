/**
 * Veterinary Care data layer.
 *
 * Mirrors `backend/app/api/v1/veterinary/schemas.py`. Case numbers (`VET00001`),
 * due dates, overdue, endpoint levels and dose schedules are all
 * server-computed — this layer never guesses any of them.
 */

import { ApiError, apiClient } from "@/lib/api-client";
import type { FetchRecordPage } from "@/lib/record-pager";

const BASE = "/veterinary";

/** Build a query string, dropping empty values so the URL stays readable. */
function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "" || value === false) continue;
    if (Array.isArray(value)) {
      for (const v of value) search.append(key, String(v));
      continue;
    }
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface NamedRef {
  id: string;
  name: string;
}

export interface BulkResult {
  done_ids: string[];
  failed: { id: string; reason: string }[];
}

// ── Vocabulary ───────────────────────────────────────────────────────────

export type CasePriority = "low" | "medium" | "high" | "urgent";
export type CaseState = "draft" | "submitted" | "in_progress" | "completed" | "cancelled";
export type CaseOutcome = "resolved" | "ongoing" | "euthanized" | "died" | "transferred";
export type CaseSource = "manual" | "observation" | "round" | "endpoint_alert";
export type CaseAction = "submit" | "start" | "complete" | "cancel" | "reset" | "take";
export type TreatmentRoute = "po" | "sc" | "im" | "iv" | "ip" | "topical" | "ophthalmic" | "other";
export type TreatmentFrequency = "once" | "sid" | "bid" | "tid" | "qid" | "q_hours" | "prn";
export type PlanStatus = "active" | "completed" | "discontinued";
export type DoseStatus = "due" | "given" | "missed" | "skipped" | "refused";
export type Severity = "mild" | "moderate" | "severe";
export type ObservationStatus = "open" | "no_action" | "escalated";
export type EndpointLevel = "normal" | "warn" | "critical";
export type RoundStatus = "open" | "completed" | "missed";
export type CheckStatus = "pending" | "normal" | "abnormal" | "not_seen";

export const PRIORITY_LABELS: Record<CasePriority, string> = {
  low: "Low",
  medium: "Medium",
  high: "High",
  urgent: "Urgent",
};
export const PRIORITY_ORDER: CasePriority[] = ["low", "medium", "high", "urgent"];

export const STATE_LABELS: Record<CaseState, string> = {
  draft: "Draft",
  submitted: "Submitted",
  in_progress: "In Progress",
  completed: "Completed",
  cancelled: "Cancelled",
};
export const STATE_ORDER: CaseState[] = ["draft", "submitted", "in_progress", "completed", "cancelled"];

export const OUTCOME_LABELS: Record<CaseOutcome, string> = {
  resolved: "Resolved",
  ongoing: "Ongoing / chronic",
  euthanized: "Euthanized",
  died: "Died",
  transferred: "Transferred",
};

export const SOURCE_LABELS: Record<CaseSource, string> = {
  manual: "Request",
  observation: "Cage-side report",
  round: "Health round",
  endpoint_alert: "Endpoint alert",
};

export const ROUTE_LABELS: Record<TreatmentRoute, string> = {
  po: "PO (oral)",
  sc: "SC (subcutaneous)",
  im: "IM (intramuscular)",
  iv: "IV (intravenous)",
  ip: "IP (intraperitoneal)",
  topical: "Topical",
  ophthalmic: "Ophthalmic",
  other: "Other",
};

export const FREQUENCY_LABELS: Record<TreatmentFrequency, string> = {
  once: "Once",
  sid: "SID · once daily",
  bid: "BID · twice daily",
  tid: "TID · three times daily",
  qid: "QID · four times daily",
  q_hours: "Every N hours",
  prn: "PRN · as needed",
};

export const DEFAULT_DOSE_TIMES: Record<TreatmentFrequency, string[]> = {
  once: ["08:00"],
  sid: ["08:00"],
  bid: ["08:00", "18:00"],
  tid: ["08:00", "13:00", "18:00"],
  qid: ["07:00", "11:00", "15:00", "19:00"],
  q_hours: ["08:00"],
  prn: [],
};

export const DOSE_STATUS_LABELS: Record<DoseStatus, string> = {
  due: "Due",
  given: "Given",
  missed: "Missed",
  skipped: "Skipped",
  refused: "Refused",
};

export const SEVERITY_LABELS: Record<Severity, string> = {
  mild: "Mild",
  moderate: "Moderate",
  severe: "Severe",
};

export const OBSERVATION_STATUS_LABELS: Record<ObservationStatus, string> = {
  open: "Awaiting triage",
  no_action: "No action",
  escalated: "Escalated",
};

export const PLAN_STATUS_LABELS: Record<PlanStatus, string> = {
  active: "Active",
  completed: "Completed",
  discontinued: "Discontinued",
};

export const ENDPOINT_LEVEL_LABELS: Record<EndpointLevel, string> = {
  normal: "Normal",
  warn: "Watch",
  critical: "Critical",
};

export const ROUND_STATUS_LABELS: Record<RoundStatus, string> = {
  open: "Open",
  completed: "Completed",
  missed: "Missed",
};

export const CHECK_STATUS_LABELS: Record<CheckStatus, string> = {
  pending: "Pending",
  normal: "Normal",
  abnormal: "Abnormal",
  not_seen: "Not seen",
};

// ── Input limits ─────────────────────────────────────────────────────────
// Each matches its column / API schema (CB-07, CB-10), so the input refuses
// what the server would.

/** The API's code for "this weight looks wrong for the animal — save it only
 *  once the person confirms it" (veterinary `services/animals.py::check_weight`). */
export const WEIGHT_CONFIRM_CODE = "weight_needs_confirmation";

/** True when the error is a weight the person may confirm and save anyway. */
export function needsWeightConfirmation(err: unknown): boolean {
  return err instanceof ApiError && err.code === WEIGHT_CONFIRM_CODE;
}

/** A finished case has no due countdown: it no longer owes anything. */
export function isClosedCase(state: CaseState): boolean {
  return state === "completed" || state === "cancelled";
}

export const VET_LIMITS = {
  caseTitle: 255,
  longText: 20000,
  reason: 1000,
  note: 2000,
  careTypeName: 80,
  signName: 80,
  signCategory: 40,
  drugName: 255,
  doseUnit: 20,
  search: 200,
  /** Numeric(12, 4) */
  maxDose: 99999999.9999,
  /** Numeric(14, 4), grams */
  maxGrams: 9999999999.9999,
  /** Numeric(8, 2), hours */
  maxHours: 999999.99,
  maxSlaHours: 1440,
  maxSequence: 2147483647,
} as const;

/** Decimal places in a numeric string ("1.250" → 3); 0 for integers. */
export function decimalPlaces(value: string): number {
  const dot = value.indexOf(".");
  return dot === -1 ? 0 : value.length - dot - 1;
}

// ── Animals ──────────────────────────────────────────────────────────────

export interface AnimalOption {
  id: string;
  name: string;
  chip_id: string | null;
  species: string | null;
  sex: string | null;
  location: string | null;
  room_id: string | null;
  room: string | null;
  study: NamedRef | null;
  is_active: boolean;
}

export interface WeightPoint {
  weighed_on: string;
  grams: string;
  bcs_score: string | null;
}

export interface AnimalSummary extends AnimalOption {
  strain: string | null;
  date_of_birth: string | null;
  age_days: number | null;
  source: string | null;
  study_director: NamedRef | null;
  weights: WeightPoint[];
  current_weight_grams: string | null;
  baseline_weight_grams: string | null;
  weight_change_pct: string | null;
  weight_alert: EndpointLevel;
  latest_bcs: string | null;
  endpoint_level: EndpointLevel | null;
  endpoint_total: number | null;
  open_case_count: number;
  active_treatment_count: number;
}

export function fetchAnimalOptions(params: {
  q?: string;
  room_id?: string;
  location_id?: string;
  ids?: string[];
  limit?: number;
}) {
  return apiClient.get<AnimalOption[]>(`${BASE}/animals/options${qs(params)}`);
}
/** The record types offered for this animal, under Veterinary Care's read right. */
export function fetchAnimalRecordTypes(id: string) {
  return apiClient.get<string[]>(`${BASE}/animals/${id}/record-types`);
}
export function fetchAnimalSummary(id: string) {
  return apiClient.get<AnimalSummary>(`${BASE}/animals/${id}/summary`);
}
/**
 * An animal's health records, by kind ("vaccinations", "physical-exams": the
 * names Test System Management's API uses for the same records). They are
 * that module's records, entered here under this module's rights; with a
 * `caseId`, a record added is linked to that case.
 */
export function vetRecordApi(path: string, caseId?: string) {
  const base = (animalId: string) => `${BASE}/animals/${animalId}/records/${path}`;
  return {
    list: (animalId: string) => apiClient.get<Record<string, unknown>[]>(base(animalId)),
    create: (animalId: string, body: unknown) =>
      apiClient.post<Record<string, unknown>>(`${base(animalId)}${qs({ case_id: caseId })}`, body),
    update: (animalId: string, id: string, body: unknown) =>
      apiClient.patch<Record<string, unknown>>(`${base(animalId)}/${id}`, body),
    remove: (animalId: string, id: string) => apiClient.delete<void>(`${base(animalId)}/${id}`),
    /** Countersign a physical exam. */
    review: (animalId: string, id: string) =>
      apiClient.post<Record<string, unknown>>(`${base(animalId)}/${id}/review`, {}),
  };
}

export function fetchLocationOptions(q?: string) {
  return apiClient.get<NamedRef[]>(`${BASE}/locations/options${qs({ q })}`);
}
export function fetchRoomOptions() {
  return apiClient.get<NamedRef[]>(`${BASE}/rooms/options`);
}
export function fetchVetOptions() {
  return apiClient.get<NamedRef[]>(`${BASE}/vets/options`);
}
export function fetchStudyOptions(q?: string) {
  return apiClient.get<NamedRef[]>(`${BASE}/studies/options${qs({ q })}`);
}
export interface MedicineOption {
  id: string;
  name: string;
  number: string;
}
export function fetchMedicineOptions(q?: string) {
  return apiClient.get<MedicineOption[]>(`${BASE}/medicines/options${qs({ q })}`);
}

// ── Configuration ────────────────────────────────────────────────────────

export interface CareType {
  id: string;
  code: string;
  name: string;
  icon: string | null;
  color: string | null;
  default_priority: CasePriority;
  sla_hours: number | null;
  is_clinical: boolean;
  sequence: number;
  active: boolean;
}
export type CareTypeInput = Omit<CareType, "id" | "code"> & { code?: string };

export function fetchCareTypes(includeInactive = false, q?: string) {
  return apiClient.get<CareType[]>(`${BASE}/care-types${qs({ include_inactive: includeInactive, q })}`);
}
export function createCareType(data: Partial<CareTypeInput>) {
  return apiClient.post<CareType>(`${BASE}/care-types`, data);
}
export function updateCareType(id: string, data: Partial<CareTypeInput>) {
  return apiClient.patch<CareType>(`${BASE}/care-types/${id}`, data);
}
export function deleteCareType(id: string) {
  return apiClient.delete<void>(`${BASE}/care-types/${id}`);
}

export interface ClinicalSign {
  id: string;
  name: string;
  category: string;
  default_severity: Severity;
  is_critical: boolean;
  sequence: number;
  active: boolean;
}
export function fetchClinicalSigns(includeInactive = false, q?: string) {
  return apiClient.get<ClinicalSign[]>(`${BASE}/clinical-signs${qs({ include_inactive: includeInactive, q })}`);
}
export function createClinicalSign(data: Partial<ClinicalSign>) {
  return apiClient.post<ClinicalSign>(`${BASE}/clinical-signs`, data);
}
export function updateClinicalSign(id: string, data: Partial<ClinicalSign>) {
  return apiClient.patch<ClinicalSign>(`${BASE}/clinical-signs/${id}`, data);
}
export function deleteClinicalSign(id: string) {
  return apiClient.delete<void>(`${BASE}/clinical-signs/${id}`);
}

export interface VetSettings {
  endpoint_warn_score: number;
  endpoint_critical_score: number;
  weight_loss_warn_pct: string;
  weight_loss_critical_pct: string;
  round_due_time: string;
  notify_study_director: boolean;
  default_assignee: NamedRef | null;
}
export interface VetSettingsInput {
  endpoint_warn_score?: number;
  endpoint_critical_score?: number;
  weight_loss_warn_pct?: string;
  weight_loss_critical_pct?: string;
  round_due_time?: string;
  notify_study_director?: boolean;
  default_assignee_id?: string | null;
}
export function fetchSettings() {
  return apiClient.get<VetSettings>(`${BASE}/settings`);
}
export function updateSettings(data: VetSettingsInput) {
  return apiClient.patch<VetSettings>(`${BASE}/settings`, data);
}

export interface RoundRoom {
  id: string;
  room: NamedRef;
  due_time: string | null;
  active: boolean;
  animal_count: number;
}
export function fetchRoundRooms(q?: string) {
  return apiClient.get<RoundRoom[]>(`${BASE}/round-rooms${qs({ q })}`);
}
export function createRoundRoom(data: { room_id: string; due_time?: string | null }) {
  return apiClient.post<{ id: string }>(`${BASE}/round-rooms`, data);
}
export function updateRoundRoom(id: string, data: { due_time?: string | null; active?: boolean }) {
  return apiClient.patch<{ id: string }>(`${BASE}/round-rooms/${id}`, data);
}
export function deleteRoundRoom(id: string) {
  return apiClient.delete<void>(`${BASE}/round-rooms/${id}`);
}

// ── Cases ────────────────────────────────────────────────────────────────

export interface CaseAnimal {
  id: string;
  name: string;
  species: string | null;
  sex: string | null;
  location: string | null;
}

export interface CaseCareType {
  id: string;
  name: string;
  code: string;
  icon: string | null;
  color: string | null;
  is_clinical: boolean;
}

export interface CaseListItem {
  id: string;
  number: string;
  title: string | null;
  description: string;
  care_type: CaseCareType;
  priority: CasePriority;
  state: CaseState;
  source: CaseSource;
  request_date: string;
  due_at: string | null;
  is_overdue: boolean;
  days_since_request: number;
  requested_by: NamedRef | null;
  assigned_to: NamedRef | null;
  animals: CaseAnimal[];
  study: NamedRef | null;
  completed_at: string | null;
  outcome: CaseOutcome | null;
}

export interface VetCase extends CaseListItem {
  expected_duration_hours: string | null;
  scheduled_at: string | null;
  progress_notes: string | null;
  diagnosis: string | null;
  completion_notes: string | null;
  submitted_at: string | null;
  started_at: string | null;
  completed_by: NamedRef | null;
  room: NamedRef | null;
  animal_source: string | null;
  available_actions: CaseAction[];
  can_edit: boolean;
  /** Why Delete is refused (clinical record attached, completed), or null. */
  delete_blocker: string | null;
  /** "Meloxicam — VETDEMO-01" for each active plan. */
  active_treatments: string[];
  created_at: string | null;
  updated_at: string | null;
}

export interface CaseListParams {
  q?: string;
  state?: string;
  priority?: CasePriority | "";
  care_type_id?: string;
  assigned_to?: string;
  requested_by?: string;
  overdue?: boolean;
  unassigned?: boolean;
  animal_id?: string;
  study_id?: string;
  date_from?: string;
  date_to?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export function fetchCases(params: CaseListParams) {
  return apiClient.get<Page<CaseListItem>>(`${BASE}/cases${qs(params)}`);
}
export function fetchCase(id: string) {
  return apiClient.get<VetCase>(`${BASE}/cases/${id}`);
}

/** Record-pager scope for the case list / board → case page (components/shared/RecordPager). */
export const CASE_PAGER_SCOPE = "veterinary.cases";

/** One page of the case list's ids, in its order — lets the record pager step past the loaded page. */
export const fetchCasePagerPage: FetchRecordPage = (query, page, size) =>
  fetchCases({ ...(query as CaseListParams), page, size }).then((r) => ({
    ids: r.items.map((c) => c.id),
    total: r.total,
  }));

/** Record-pager scope for Endpoint Watch → an animal's clinical history. */
export const ANIMAL_PAGER_SCOPE = "veterinary.animals";

/** Record-pager scope for the day's Health Rounds → a round's checklist. */
export const ROUND_PAGER_SCOPE = "veterinary.rounds";

export interface CaseCreateInput {
  care_type_id: string;
  animal_ids: string[];
  description: string;
  title?: string | null;
  priority?: CasePriority | null;
  request_date?: string | null;
  assigned_to_id?: string | null;
  expected_duration_hours?: string | null;
  scheduled_at?: string | null;
  room_id?: string | null;
  study_id?: string | null;
  submit?: boolean;
}
export function createCase(data: CaseCreateInput) {
  return apiClient.post<VetCase>(`${BASE}/cases`, data);
}
export type CaseUpdateInput = Partial<Omit<CaseCreateInput, "submit">> & {
  progress_notes?: string | null;
  diagnosis?: string | null;
};
export function updateCase(id: string, data: CaseUpdateInput) {
  return apiClient.patch<VetCase>(`${BASE}/cases/${id}`, data);
}
export function transitionCase(
  id: string,
  data: {
    action: Exclude<CaseAction, "take">;
    outcome?: CaseOutcome | null;
    completion_notes?: string | null;
    diagnosis?: string | null;
    stop_treatments?: boolean;
    /** Required to cancel or reopen (reset). */
    reason?: string | null;
  },
) {
  return apiClient.post<VetCase>(`${BASE}/cases/${id}/transition`, data);
}
export function takeCase(id: string) {
  return apiClient.post<VetCase>(`${BASE}/cases/${id}/take`, {});
}
export function deleteCase(id: string) {
  return apiClient.delete<void>(`${BASE}/cases/${id}`);
}
export function bulkDeleteCases(ids: string[]) {
  return apiClient.post<BulkResult>(`${BASE}/cases/bulk-delete`, { ids });
}
export function bulkAssignCases(ids: string[], assigned_to_id: string) {
  return apiClient.post<BulkResult>(`${BASE}/cases/bulk-assign`, { ids, assigned_to_id });
}

// ── Dashboard ────────────────────────────────────────────────────────────

export interface CountByKey {
  key: string;
  label: string;
  count: number;
}
export interface RoundProgress {
  round_id: string;
  room: NamedRef;
  status: RoundStatus;
  total: number;
  checked: number;
  abnormal: number;
  due_at: string | null;
}
export interface Dashboard {
  pending_count: number;
  completed_today: number;
  my_tasks: number;
  urgent_tasks: number;
  overdue_tasks: number;
  unassigned_count: number;
  open_observations: number;
  doses_due_now: number;
  doses_missed_today: number;
  endpoint_watch: number;
  rounds: RoundProgress[];
  my_queue: CaseListItem[];
  attention: CaseListItem[];
  by_care_type: CountByKey[];
  trend: { date: string; opened: number; completed: number }[];
}
export function fetchDashboard() {
  return apiClient.get<Dashboard>(`${BASE}/dashboard`);
}

// ── Exam notes ───────────────────────────────────────────────────────────

export interface ExamNoteInput {
  test_system_id?: string | null;
  exam_at?: string | null;
  subjective?: string | null;
  objective?: string | null;
  assessment?: string | null;
  plan?: string | null;
  temperature_c?: string | null;
  heart_rate?: number | null;
  respiratory_rate?: number | null;
  weight_grams?: string | null;
  bcs_score?: string | null;
  sign?: boolean;
  /** Signature PIN — required with `sign` (signing re-authenticates the author). */
  pin?: string;
  /** The person has checked a weight the API flagged as implausible. */
  confirm_weight?: boolean;
}
export interface ExamNote {
  id: string;
  case_id: string;
  test_system_id: string | null;
  exam_at: string;
  subjective: string | null;
  objective: string | null;
  assessment: string | null;
  plan: string | null;
  temperature_c: string | null;
  heart_rate: number | null;
  respiratory_rate: number | null;
  weight_grams: string | null;
  bcs_score: string | null;
  animal: NamedRef | null;
  author: NamedRef | null;
  signed_by: NamedRef | null;
  signed_at: string | null;
  amends_id: string | null;
  amended_by_ids: string[];
  weight_recorded: boolean;
  created_at: string | null;
}
export function fetchNotes(caseId: string) {
  return apiClient.get<ExamNote[]>(`${BASE}/cases/${caseId}/notes`);
}
export function createNote(caseId: string, data: ExamNoteInput) {
  return apiClient.post<ExamNote>(`${BASE}/cases/${caseId}/notes`, data);
}
export function updateNote(id: string, data: ExamNoteInput) {
  return apiClient.patch<ExamNote>(`${BASE}/notes/${id}`, data);
}
export function signNote(id: string, pin: string) {
  return apiClient.post<ExamNote>(`${BASE}/notes/${id}/sign`, { pin });
}
export function amendNote(id: string, data: ExamNoteInput) {
  return apiClient.post<ExamNote>(`${BASE}/notes/${id}/amend`, data);
}
export function deleteNote(id: string) {
  return apiClient.delete<void>(`${BASE}/notes/${id}`);
}

// ── Treatments ───────────────────────────────────────────────────────────

export interface TreatmentPlan {
  id: string;
  case_id: string;
  case_number: string;
  animal: NamedRef;
  drug_name: string;
  substance_id: string | null;
  dose: string | null;
  dose_unit: string | null;
  route: TreatmentRoute;
  frequency: TreatmentFrequency;
  interval_hours: number | null;
  dose_times: string[];
  start_date: string;
  end_date: string | null;
  instructions: string | null;
  prescribed_by: NamedRef | null;
  status: PlanStatus;
  discontinued_reason: string | null;
  doses_given: number;
  doses_missed: number;
  doses_total: number;
  created_at: string | null;
}
export interface TreatmentPlanInput {
  test_system_id: string;
  drug_name: string;
  substance_id?: string | null;
  dose?: string | null;
  dose_unit?: string | null;
  route: TreatmentRoute;
  frequency: TreatmentFrequency;
  interval_hours?: number | null;
  dose_times?: string[] | null;
  start_date: string;
  end_date?: string | null;
  instructions?: string | null;
}
export interface Dose {
  id: string;
  plan_id: string;
  due_at: string;
  status: DoseStatus;
  given_at: string | null;
  given_by: NamedRef | null;
  actual_dose: string | null;
  note: string | null;
  is_overdue: boolean;
}
export interface BoardDose extends Dose {
  drug_name: string;
  dose: string | null;
  dose_unit: string | null;
  route: TreatmentRoute;
  instructions: string | null;
  animal: NamedRef;
  location: string | null;
  room: NamedRef | null;
  case_id: string;
  case_number: string;
}
export function fetchPlans(caseId: string) {
  return apiClient.get<TreatmentPlan[]>(`${BASE}/cases/${caseId}/plans`);
}
export function createPlan(caseId: string, data: TreatmentPlanInput) {
  return apiClient.post<TreatmentPlan>(`${BASE}/cases/${caseId}/plans`, data);
}
export function updatePlan(id: string, data: { dose?: string | null; dose_unit?: string | null; end_date?: string | null; instructions?: string | null }) {
  return apiClient.patch<TreatmentPlan>(`${BASE}/plans/${id}`, data);
}
export function discontinuePlan(id: string, reason: string) {
  return apiClient.post<TreatmentPlan>(`${BASE}/plans/${id}/discontinue`, { reason });
}
export function fetchPlanDoses(planId: string) {
  return apiClient.get<Dose[]>(`${BASE}/plans/${planId}/doses`);
}
export function recordPrnDose(planId: string, data: { actual_dose?: string | null; note?: string | null }) {
  return apiClient.post<Dose>(`${BASE}/plans/${planId}/prn`, data);
}
export function fetchDoseBoard(params: { day?: string; room_id?: string; status?: DoseStatus | ""; q?: string }) {
  return apiClient.get<BoardDose[]>(`${BASE}/doses/board${qs(params)}`);
}
export function recordDose(id: string, data: { status: DoseStatus; actual_dose?: string | null; note?: string | null }) {
  return apiClient.post<Dose>(`${BASE}/doses/${id}/record`, data);
}

// ── Observations ─────────────────────────────────────────────────────────

export interface Observation {
  id: string;
  observed_at: string;
  reported_by: NamedRef | null;
  animals: CaseAnimal[];
  location: NamedRef | null;
  room: NamedRef | null;
  signs: ClinicalSign[];
  severity: Severity;
  notes: string | null;
  status: ObservationStatus;
  case: NamedRef | null;
  resolved_by: NamedRef | null;
  resolved_at: string | null;
  resolution_note: string | null;
  has_critical_sign: boolean;
}
export interface ObservationInput {
  animal_ids?: string[];
  location_id?: string | null;
  room_id?: string | null;
  sign_ids?: string[];
  severity?: Severity | null;
  notes?: string | null;
}
export function fetchObservations(params: {
  status?: ObservationStatus | "";
  severity?: Severity | "";
  animal_id?: string;
  q?: string;
  sort?: string;
  page?: number;
  size?: number;
}) {
  return apiClient.get<Page<Observation>>(`${BASE}/observations${qs(params)}`);
}
export function createObservation(data: ObservationInput) {
  return apiClient.post<Observation>(`${BASE}/observations`, data);
}
export function escalateObservation(
  id: string,
  data: { care_type_id?: string | null; priority?: CasePriority | null; assigned_to_id?: string | null; description?: string | null },
) {
  return apiClient.post<VetCase>(`${BASE}/observations/${id}/escalate`, data);
}
export function dismissObservation(id: string, note?: string) {
  return apiClient.post<Observation>(`${BASE}/observations/${id}/dismiss`, { note });
}

// ── Endpoint scores ──────────────────────────────────────────────────────

export interface EndpointScore {
  id: string;
  test_system_id: string;
  case_id: string | null;
  scored_at: string;
  scored_by: NamedRef | null;
  appearance: number;
  behaviour: number;
  hydration: number;
  respiration: number;
  body_condition: number;
  weight_loss: number;
  baseline_weight_grams: string | null;
  current_weight_grams: string | null;
  weight_loss_pct: string | null;
  moribund: boolean;
  cannot_reach_food_water: boolean;
  total: number;
  level: EndpointLevel;
  notes: string | null;
  escalated_case: NamedRef | null;
  /** Set when a critical score alerted the animal's Study Director. */
  study_director_alerted?: NamedRef | null;
}
export interface EndpointScoreInput {
  test_system_id: string;
  case_id?: string | null;
  appearance: number;
  behaviour: number;
  hydration: number;
  respiration: number;
  body_condition: number;
  current_weight_grams?: string | null;
  moribund?: boolean;
  cannot_reach_food_water?: boolean;
  notes?: string | null;
  confirm_weight?: boolean;
}
export function createEndpointScore(data: EndpointScoreInput) {
  return apiClient.post<EndpointScore>(`${BASE}/endpoint-scores`, data);
}
export function fetchEndpointScores(animalId: string) {
  return apiClient.get<EndpointScore[]>(`${BASE}/animals/${animalId}/endpoint-scores`);
}
export interface EndpointWatchRow {
  animal: AnimalOption;
  latest: EndpointScore;
}
export function fetchEndpointWatch(q?: string) {
  return apiClient.get<EndpointWatchRow[]>(`${BASE}/endpoint-watch${qs({ q })}`);
}

/** The six scored parameters, with what 0–3 means for each. Shown on the
 *  score sheet so two technicians score the same animal the same way. */
export const ENDPOINT_PARAMETERS = [
  {
    key: "appearance",
    label: "Appearance",
    levels: ["Normal, well groomed", "Coat slightly unkempt", "Coat rough, hunched at times", "Persistently hunched, piloerect"],
  },
  {
    key: "behaviour",
    label: "Behaviour",
    levels: ["Bright, alert, responsive", "Slightly subdued", "Reluctant to move, isolated", "Unresponsive or distressed"],
  },
  {
    key: "hydration",
    label: "Hydration",
    levels: ["Normal skin tent", "Skin tent slightly slow", "Sunken eyes, tent > 2 s", "Severe dehydration"],
  },
  {
    key: "respiration",
    label: "Respiration",
    levels: ["Normal", "Slightly increased rate", "Laboured at rest", "Gasping / open-mouth"],
  },
  {
    key: "body_condition",
    label: "Body condition",
    levels: ["BCS 3+ (ideal)", "BCS 2.5", "BCS 2", "BCS ≤ 1.5"],
  },
] as const;
export type EndpointParameterKey = (typeof ENDPOINT_PARAMETERS)[number]["key"];

// ── Rounds ───────────────────────────────────────────────────────────────

export interface RoundCheck {
  id: string;
  animal: AnimalOption;
  location: string | null;
  status: CheckStatus;
  checked_by: NamedRef | null;
  checked_at: string | null;
  note: string | null;
  observation_id: string | null;
}
export interface Round {
  id: string;
  room: NamedRef;
  round_date: string;
  due_at: string | null;
  status: RoundStatus;
  completed_by: NamedRef | null;
  completed_at: string | null;
  total: number;
  checked: number;
  abnormal: number;
  checks: RoundCheck[];
}
export function fetchRounds(day?: string, q?: string) {
  return apiClient.get<Round[]>(`${BASE}/rounds${qs({ day, q })}`);
}
export function fetchRound(id: string) {
  return apiClient.get<Round>(`${BASE}/rounds/${id}`);
}
export function roundAllNormal(id: string, checkIds?: string[]) {
  return apiClient.post<Round>(`${BASE}/rounds/${id}/all-normal`, { check_ids: checkIds ?? null });
}
export function recordRoundCheck(
  checkId: string,
  data: { status: Exclude<CheckStatus, "pending">; note?: string | null; sign_ids?: string[]; severity?: Severity | null },
) {
  return apiClient.post<Round>(`${BASE}/round-checks/${checkId}`, data);
}

// ── History / reports ────────────────────────────────────────────────────

export interface TimelineEntry {
  at: string;
  kind: "case_opened" | "case_closed" | "exam" | "treatment" | "treatment_stopped" | "observation" | "weight" | "endpoint" | "record";
  title: string;
  detail: string | null;
  actor: string | null;
  case_id: string | null;
  level: string | null;
  /** On a health record: which Records table holds it ("vaccinations"). */
  record_kind?: string | null;
}
export interface AnimalHistory {
  animal: AnimalSummary;
  timeline: TimelineEntry[];
  endpoint_scores: EndpointScore[];
}
export function fetchAnimalHistory(id: string) {
  return apiClient.get<AnimalHistory>(`${BASE}/animals/${id}/history`);
}
export function fetchAnimalHistoryPdf(id: string) {
  return apiClient.getBlob(`${BASE}/animals/${id}/history/pdf`);
}

export interface ReportSummary {
  date_from: string;
  date_to: string;
  total_cases: number;
  completed_cases: number;
  open_cases: number;
  sla_met_pct: number | null;
  median_hours_to_start: number | null;
  median_hours_to_complete: number | null;
  by_state: CountByKey[];
  by_care_type: CountByKey[];
  by_assignee: CountByKey[];
  by_outcome: CountByKey[];
  by_month: { month: string; opened: number; completed: number }[];
  top_signs: CountByKey[];
  top_drugs: CountByKey[];
  dose_compliance_pct: number | null;
  observations: number;
  escalated_observations: number;
}
export function fetchReportSummary(params: { date_from?: string; date_to?: string }) {
  return apiClient.get<ReportSummary>(`${BASE}/reports/summary${qs(params)}`);
}
export function fetchCasesCsv(params: { date_from?: string; date_to?: string }) {
  return apiClient.getBlob(`${BASE}/reports/cases-csv${qs(params)}`);
}

// ── Formatting ───────────────────────────────────────────────────────────

/** 9850 → "9.85 kg"; 312 → "312 g". */
export function formatGrams(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const g = Number(value);
  if (!Number.isFinite(g)) return "—";
  return g >= 1000 ? `${(g / 1000).toFixed(2)} kg` : `${g.toFixed(g < 10 ? 1 : 0)} g`;
}

export function formatAge(days: number | null): string {
  if (days === null || days < 0) return "—";
  if (days < 60) return `${days} d`;
  if (days < 730) return `${Math.round(days / 30.4)} mo`;
  return `${(days / 365.25).toFixed(1)} y`;
}

export function formatDoseLine(p: { drug_name: string; dose: string | null; dose_unit: string | null; route: TreatmentRoute }) {
  const dose = p.dose ? `${Number(p.dose)} ${p.dose_unit ?? ""}`.trim() : "";
  return [p.drug_name, dose, p.route.toUpperCase()].filter(Boolean).join(" · ");
}
