// Facility study planner (docs/FACILITY_STUDY_PLANNER_DESIGN.md). A
// reservation's study design is read by the engine into a study model: groups,
// animal sets, dosing and procedures with timing rules, plus questions about
// anything assumed and count checks. The types mirror the engine's own
// (backend facility/planner/engine/model.py, describe.py) and Alf Botchway's
// Study Scheduler types they were ported from.
import { apiClient } from "@/lib/api-client";
import type { PlanTaskState } from "@/lib/facility";

export type PlanSeverity = "error" | "decision" | "note";
export type PlanStatus = "review" | "approved";
export type DesignSourceKind = "file" | "sale_order";

/** Labels for the codes the planner returns (CB-17). */
export const PLAN_STATUS_LABELS: Record<PlanStatus, string> = {
  review: "In review",
  approved: "Approved",
};
export const DESIGN_SOURCE_LABELS: Record<DesignSourceKind, string> = {
  file: "Uploaded file",
  sale_order: "Sales order",
};

export interface PlanSource {
  section: string;
  text: string;
}

export interface PlanAnswer {
  answer: string;
  by: string;
  at: string;
  default?: boolean;
}

export interface PlanQuestion {
  id: string;
  severity: PlanSeverity;
  text: string;
  source: PlanSource;
  options: string[];
  default: string | null;
  answer?: PlanAnswer | null;
}

export interface PlanCheck {
  id: string;
  what: string;
  stated: number | null;
  computed: number | null;
  ok: boolean;
  detail: string;
  readings: string[];
  /** The arithmetic behind the model's number, e.g. "192 animals × 7 samples each = 1344". */
  explain?: string;
  /** "typo" when the design's number is one digit away and no reading gives it. */
  likely?: string;
}

export interface PlanDose {
  value: number | null;
  unit: string | null;
  text: string;
  tbd: boolean;
}

export interface PlanGroup {
  number: number;
  label: string;
  article: string;
  dose: PlanDose;
  route: string;
  method: string;
  condition: string;
  footnote: string;
  extras: Record<string, string>;
  source: PlanSource;
}

export interface PlanCohort {
  key: string;
  label: string;
  kind: string;
  counts: Record<string, { M: number; F: number }>;
  end_day: number | null;
  end_kind: string;
  note: string;
  source: PlanSource;
}

export interface PlanDoseStep {
  first_day: number;
  last_day: number;
  dose: PlanDose;
}

export interface PlanInfusion {
  duration_h: number | null;
  continuous: boolean;
  hours_per_day: number | null;
  rate: string;
}

export interface PlanRegimen {
  groups: number[] | null;
  days: number[];
  per_day: number;
  continuous: boolean;
  segments: { first_day: number; last_day: number; label: string; treated: boolean }[];
  staggered: boolean;
  interval_h: number | null;
  cohort_days: Record<string, number>;
  recovery_days: number | null;
  steps: PlanDoseStep[];
  washout_days: number | null;
  conditional: string;
  phase: string;
  offset: number;
  infusion: PlanInfusion | null;
  method: string;
  source: PlanSource;
}

export type PlanRuleKind =
  | "daily"
  | "days"
  | "each_dose"
  | "pretest"
  | "weekly"
  | "weeks"
  | "every"
  | "near_end_dosing"
  | "necropsy"
  | "end"
  | "after_day"
  | "each_collection"
  | "preparations"
  | "once";

export interface PlanRule {
  kind: PlanRuleKind;
  days: number[];
  anchor: string;
  of_phase: string;
  start: string;
  end: string;
  slots: string[];
  relation: string;
  timepoints: (number | string)[];
  window: number[];
  except_collection_days: boolean;
  every_dose: boolean;
  weeks: number[];
  which: string[];
  day_who: Record<string, string[]>;
  every_n: number | null;
  phase: string;
  assumed: boolean;
  text: string;
}

export interface PlanSelector {
  groups: number[] | null;
  cohorts: string[] | null;
  exclude_cohorts: string[];
  sexes: string[] | null;
  n_per_group: number | null;
  n_per_sex_group: number | null;
  text: string;
}

export interface PlanProcedure {
  id: string;
  key: string;
  name: string;
  rules: PlanRule[];
  who: PlanSelector;
  details: Record<string, unknown>;
  source: PlanSource;
}

export interface PlanModel {
  title: string;
  glp: boolean | null;
  protocol: string;
  species: {
    name: string | null;
    label: string | null;
    strain: string | null;
    age: string | null;
    naive: boolean | null;
    source: PlanSource;
  };
  groups: PlanGroup[];
  cohorts: PlanCohort[];
  shared_animals: boolean;
  phases: Record<string, number[]>;
  regimens: PlanRegimen[];
  procedures: PlanProcedure[];
  milestones: {
    key: string;
    name: string;
    after: string;
    day: number | null;
    offset_days: number | null;
    event: string;
    source: PlanSource;
  }[];
  stated: Record<string, unknown>;
  questions: PlanQuestion[];
  checks: PlanCheck[];
  unread: PlanSource[];
  reader_version: number;
}

/** The engine's plain-English view of the model (rules described, totals counted). */
export interface PlanView {
  title: string;
  glp: boolean | null;
  species: {
    name: string | null;
    label: string | null;
    strain: string | null;
    age: string | null;
    source: PlanSource;
  };
  protocol: string;
  animals: { M: number; F: number };
  shared_animals: boolean;
  phases: Record<string, number[]>;
  groups: {
    number: number;
    label: string;
    article: string;
    dose: string;
    tbd: boolean;
    route: string;
    method: string;
    condition: string;
    footnote: string;
    extras: Record<string, string>;
    dose_days: number[];
  }[];
  cohorts: {
    key: string;
    label: string;
    kind: string;
    end_day: number | null;
    end_kind: string;
    counts: Record<string, { M: number; F: number }>;
    total: { M: number; F: number };
    note: string;
  }[];
  procedures: {
    id: string;
    key: string;
    name: string;
    who: string;
    when: string[];
    details: Record<string, unknown>;
    source: PlanSource;
  }[];
  milestones: {
    key: string;
    name: string;
    after: string;
    day: number | null;
    offset_days: number | null;
    event: string;
  }[];
  questions: PlanQuestion[];
  checks: PlanCheck[];
  unread: PlanSource[];
  regimens: {
    groups: number[] | null;
    days: number[];
    per_day: number;
    continuous: boolean;
    segments: { first_day: number; last_day: number; label: string; treated: boolean }[];
    staggered: boolean;
    method: string;
    steps: { first_day: number; last_day: number; dose: string }[];
    washout_days: number | null;
    conditional: string;
    phase: string;
    offset: number;
    infusion: PlanInfusion | null;
    interval_h: number | null;
    cohort_days: Record<string, number>;
    recovery_days: number | null;
  }[];
  notes: { heading: string; text: string }[];
  stated: Record<string, unknown>;
}

export interface StudyDesign {
  id: string;
  source_kind: DesignSourceKind;
  filename: string | null;
  file_size: number | null;
  sale_order_id: string | null;
  sale_order_name: string | null;
  source_choice: { additional_info: boolean; line_ids: string[] | null } | null;
  title: string | null;
  imported_by: string;
  imported_at: string;
}

export interface DesignAnalysis {
  id: string;
  status: PlanStatus;
  version: number;
  engine_version: number;
  engine_current: boolean;
  design_html: string;
  model: PlanModel;
  view: PlanView;
  open_errors: number;
  open_decisions: number;
  can_approve: boolean;
  approved_by: string | null;
  approved_at: string | null;
}

export interface StudyPlan {
  reservation_id: string;
  reservation_no: string;
  /** False once the reservation is done or cancelled. */
  editable: boolean;
  /** Made by New Planning: its dates, housing rooms and numbers are set when the plan is applied. */
  dates_from_plan: boolean;
  design: StudyDesign | null;
  analysis: DesignAnalysis | null;
  /** The plan last written into the reservation, if any. */
  applied: AppliedPlan | null;
}

// ── Phase 2: dates and applying the plan ───────────────────────────────────

/** One first dose, or one per group number ({"1": "2026-12-07"}). */
export type FirstDose = string | Record<string, string>;

export interface TaskMove {
  days: number;
  minutes: number;
}

export interface PlanSettings {
  dose_time?: string;
  am?: string;
  pm?: string;
  acclimation_days?: number;
  /** Tasks moved by hand, by the engine's task id. */
  moves?: Record<string, TaskMove>;
  /** Kept on an applied plan dosed in waves. */
  waves?: Wave[];
  waves_spread?: string[];
}

/** A slice of the study's animals with its own first dose (and so its own
 *  delivery, study days and necropsy). counts: animal set → group → sex → n. */
export interface Wave {
  name: string;
  first_dose: string;
  counts: Record<string, Record<string, Record<string, number>>>;
}

export interface WaveSummaryRow {
  wave: number;
  name: string;
  first_dose: string;
  arrive: string;
  main: number;
  spread: number;
  main_cages: number;
  spread_cages: number;
  dose_on_weekend: boolean;
  terminal_days: { date: string; animals: number; weekend: boolean; holiday: boolean }[];
  main_terminal_hours: number;
  spread_terminal_hours: number;
}

export interface WaveSummary {
  waves: WaveSummaryRow[];
  main_peak: number;
  main_peak_cages: number;
  spread_peak: number;
  spread_peak_cages: number;
  suite_max: number;
  first_arrival: string | null;
  last_end: string | null;
  weekend_terminal_days: string[];
  spread: string[];
}

export interface AppliedPlan {
  id: string;
  status: "saved" | "applied";
  analysis_version: number;
  first_dose: FirstDose;
  settings: PlanSettings;
  necropsy_exception: { reason: string; dates: string[] } | null;
  result: Record<string, number>;
  tasks: number;
  created_by: string;
  applied_at: string | null;
  /** The study model changed since: apply the plan again. */
  outdated?: boolean;
}

export interface PlanLine {
  key: string;
  name: string;
  detail: string;
  kind: string;
  skill: string;
  task_type_id: string | null;
  task_type_name: string | null;
  room_id: string | null;
  room_name: string | null;
  time: string;
  first_date: string;
  last_date: string;
  days: number;
  occurrences: number;
  animals: number;
  minutes: number;
}

export interface PlanTask {
  date: string;
  day: number;
  time: string | null;
  kind: string;
  name: string;
  detail: string;
  skill: string;
  animals: number;
  minutes: number;
  groups: number[];
  cohorts: string[];
  line_key: string | null;
  /** The engine's task id: what a move is keyed on. */
  uid: string;
  /** How it was moved by hand ("+1 day 30 min"), or empty. */
  moved: string;
  wave: number | null;
}

export interface PlanBlocker {
  code: "unmapped_kinds" | "outside_reservation" | "staffing" | string;
  /** Unique per blocker: several share the code "staffing". */
  key?: string;
  message: string;
  kinds?: string[];
  needed?: { from: string; to: string };
  /** outside_reservation: what fits. */
  fit?: {
    arrive: string;
    last: string;
    span_days: number;
    checkin: string;
    checkout: string;
    reservation_days: number;
    extend_to?: string;
    first_from?: string;
    first_until?: string;
  };
}

export interface PlanPreview {
  /** The animals' arrival and the last day of work on site (milestones aside). */
  span: { arrive: string; last: string } | null;
  analysis_version: number;
  model_status: PlanStatus;
  first_dose: FirstDose;
  settings: PlanSettings;
  settings_used: { dose_time: string; am: string; pm: string; acclimation_days: number | null };
  lines: PlanLine[];
  days: { date: string; day: number; tasks: number; minutes: number }[];
  tasks: PlanTask[];
  not_staff: { date: string; name: string; kind: string }[];
  necropsy: {
    offdays: { date: string; why: string; tasks: string[] }[];
    safe?: {
      dates: string[];
      weekdays: string[];
      necropsy_days: number;
      fits_reservation: boolean | null;
      /** When none fits: the check-out the first date shown needs. */
      extend_to: string | null;
    };
  };
  /** Present when the plan is dosed in waves. */
  waves: WaveSummary | null;
  /** Rooms and people for every task (phase 3). */
  staffing: PlanStaffing;
  /** People and rooms chosen by hand. */
  pins: PlanPins;
  blockers: PlanBlocker[];
  warnings: string[];
  can_apply: boolean;
}

export interface PlanApplyResult {
  plan: AppliedPlan;
  result: Record<string, number>;
}

export interface WorkKind {
  skill: string;
  task_type_id: string | null;
  task_type_name: string | null;
  /** A choice was saved (else the Task Type shown is only a suggestion, or none). */
  saved: boolean;
  suggested: boolean;
  /** The HR Training Skill of the Task Type chosen. */
  training_skill_id: string | null;
  /** The HR Training Skill suggested (same name, or a "Dose ..." skill for a route). */
  suggested_skill_id: string | null;
  suggested_skill_name: string | null;
  /** A dosing route ("Dosing (SC)"): used for dose tasks of that route, else "Dosing". */
  route: boolean;
  /** Made by hand on Kinds of Work and named by no procedure: it may be deleted. */
  custom: boolean;
  default_room_id: string | null;
  default_room_name: string | null;
  procedures: string[];
  /** Anyone in the technical pool may do it (Facility Technician group). */
  no_training: boolean;
  /** Its Training Skill doesn't depend on the species. */
  any_species: boolean;
  /** Restraint: always no training needed. */
  fixed_no_training: boolean;
}

export interface Holiday {
  id: string;
  day: string;
  name: string;
}

export const HOLIDAY_NAME_MAX = 120;

/** One of the region's public holidays, with what is already listed that day. */
export interface PublicHoliday {
  day: string;
  name: string;
  /** The name already listed on this day, which "Add" leaves as it is. */
  listed_as: string | null;
}

export interface PublicHolidays {
  /** The country this deployment serves (from its region), e.g. "Kenya". */
  country: string;
  country_code: string;
  year: number;
  holidays: PublicHoliday[];
}
export const NECROPSY_REASON_MAX = 500;

export interface PlanHistoryRow {
  version: number;
  reason: string;
  reason_label: string;
  note: string | null;
  changed_by: string;
  changed_at: string;
  questions: number;
  answers: number;
}

export interface SaleOrderDesignSource {
  order_id: string;
  order_name: string | null;
  client_reference: string | null;
  additional_info: string;
  lines: { id: string; sequence: number; description: string }[];
}

export interface ProcedureLibraryEntry {
  key: string;
  name: string;
  category: string;
  headings: string[];
  body: string[];
  default_rule: string;
  skill: string;
  room: string;
  per: string;
  minutes: Record<string, number>;
  setup: number;
  terminal: boolean;
  scope: string;
  prep: Record<string, unknown>;
  twin: string;
  not_if: string;
  within: string;
  /** Species for which a second person restrains the animal. */
  restrain?: string[];
  customised?: boolean;
  built_in?: boolean;
}

/** Field limits, the same as the backend's (facility/planner/design.py). */
export const PLAN_LIMITS = {
  answer: 500,
  note: 500,
  designBytes: 10 * 1024 * 1024,
} as const;

export const DESIGN_FILE_ACCEPT = ".docx,.pdf,.html,.htm,.txt";

const base = (reservationId: string) => `/facility/reservations/${reservationId}/plan`;

export function getStudyPlan(reservationId: string) {
  return apiClient.get<StudyPlan>(base(reservationId));
}

export function getStudyPlanHistory(reservationId: string) {
  return apiClient.get<PlanHistoryRow[]>(`${base(reservationId)}/history`);
}

export function getSaleOrderDesignSource(reservationId: string) {
  return apiClient.get<SaleOrderDesignSource>(`${base(reservationId)}/sale-order`);
}

export function uploadStudyDesign(reservationId: string, file: File) {
  const form = new FormData();
  form.append("file", file);
  return apiClient.postForm<StudyPlan>(`${base(reservationId)}/design/upload`, form);
}

export function importStudyDesignFromSaleOrder(
  reservationId: string,
  body: { additional_info: boolean; line_ids: string[] | null },
) {
  return apiClient.post<StudyPlan>(`${base(reservationId)}/design/sale-order`, body);
}

export function downloadStudyDesign(reservationId: string) {
  return apiClient.getBlob(`${base(reservationId)}/design/file`);
}

export function rereadStudyDesign(reservationId: string) {
  return apiClient.post<StudyPlan>(`${base(reservationId)}/reread`, {});
}

export function saveStudyModel(
  reservationId: string,
  model: PlanModel,
  version: number,
  note?: string,
) {
  return apiClient.put<StudyPlan>(`${base(reservationId)}/model`, { model, version, note });
}

export function answerPlanQuestion(
  reservationId: string,
  questionId: string,
  answer: string,
  version: number,
) {
  return apiClient.post<StudyPlan>(`${base(reservationId)}/answers`, {
    question_id: questionId,
    answer,
    version,
  });
}

export function acceptPlanDefaults(reservationId: string) {
  return apiClient.post<StudyPlan>(`${base(reservationId)}/accept-defaults`, {});
}

export function approveStudyModel(reservationId: string, version: number) {
  return apiClient.post<StudyPlan>(`${base(reservationId)}/approve`, { version });
}

export function listProcedureLibrary() {
  return apiClient.get<ProcedureLibraryEntry[]>("/facility/planner/library");
}

export function saveProcedureLibraryEntry(
  key: string,
  entry: Omit<ProcedureLibraryEntry, "customised" | "built_in">,
) {
  return apiClient.put<ProcedureLibraryEntry>(
    `/facility/planner/library/${encodeURIComponent(key)}`,
    { entry },
  );
}

export function resetProcedureLibraryEntry(key: string) {
  return apiClient.delete<void>(`/facility/planner/library/${encodeURIComponent(key)}`);
}


export interface PlanPins {
  /** slot key → user id */
  staff: Record<string, string>;
  /** task key → room id */
  rooms: Record<string, string>;
}

export type SlotStatus = "ok" | "gap" | "held" | "invalid" | "over_hours";

export const SLOT_STATUS_LABELS: Record<SlotStatus, string> = {
  ok: "Booked",
  gap: "Nobody free",
  held: "Double booked",
  invalid: "Can't do it",
  over_hours: "Over hours",
};

export interface PlanSlot {
  key: string;
  role: string;
  user_id: string | null;
  name: string | null;
  status: SlotStatus;
  reason: string | null;
  pinned: boolean;
  consultant?: boolean;
  train_only?: boolean;
  leave_requested?: boolean;
}

export interface StaffedEvent {
  key: string;
  kind: string;
  date: string;
  /** Minutes after midnight, local time. */
  start: number;
  end: number;
  title: string;
  details: string;
  animals: number;
  room_need: string;
  groups: number[];
  rooms: { id: string; name: string }[];
  room_pinned: boolean;
  slots: PlanSlot[];
}

export interface StaffingWarning {
  key: string;
  severity: "blocker" | "check" | "info";
  date: string | null;
  message: string;
}

export interface PlanStaffing {
  events: StaffedEvent[];
  housing: {
    rooms?: { id: string; name: string; capacity: number; groups: number[] }[];
    need?: number;
    start?: string;
    end?: string;
  };
  warnings: StaffingWarning[];
  workload: { user_id: string; name: string; hours: number; tasks: number; consultant?: boolean }[];
  slot_counts: Partial<Record<SlotStatus, number>>;
  species: string | null;
}

export type CandidateStatus = "ok" | "on_task" | "busy" | "unavailable";

export const CANDIDATE_STATUS_LABELS: Record<CandidateStatus, string> = {
  ok: "Free",
  on_task: "Already on this task",
  busy: "Busy",
  unavailable: "Can't",
};

export interface SlotCandidate {
  user_id: string;
  name: string;
  status: CandidateStatus;
  reason: string | null;
  consultant: boolean;
  train_only: boolean;
  /** "Prefers Mondays", "Asked to avoid this day"... (staff day preferences). */
  preference: string | null;
}

export interface PlanBody {
  first_dose?: FirstDose | null;
  waves?: Wave[] | null;
  waves_spread?: string[] | null;
  settings?: PlanSettings;
  pins?: PlanPins | null;
}

export function previewStudyPlan(reservationId: string, body: PlanBody) {
  return apiClient.post<PlanPreview>(`${base(reservationId)}/preview`, body);
}

export function applyStudyPlan(
  reservationId: string,
  body: PlanBody & { analysis_version: number; necropsy_reason?: string },
) {
  return apiClient.post<PlanApplyResult>(`${base(reservationId)}/apply`, body);
}

export function listStudyPlans(reservationId: string) {
  return apiClient.get<AppliedPlan[]>(`${base(reservationId)}/plans`);
}

export function listWorkKinds() {
  return apiClient.get<WorkKind[]>("/facility/planner/work-kinds");
}

export function saveWorkKind(body: {
  skill: string;
  /** An HR Training Skill: its Facility Task Type is made when it has none yet. */
  training_skill_id: string | null;
  default_room_id: string | null;
  no_training: boolean;
  any_species: boolean;
}) {
  return apiClient.put<WorkKind>("/facility/planner/work-kinds", body);
}

/** A kind of work made by hand; the Procedure Library assigns procedures to it. */
export function createWorkKind(body: {
  skill: string;
  training_skill_id: string | null;
  default_room_id: string | null;
  no_training: boolean;
  any_species: boolean;
  /** Procedures of the library moved to this kind (each has one kind of work). */
  procedure_keys: string[];
}) {
  return apiClient.post<WorkKind>("/facility/planner/work-kinds", body);
}

/** Delete kinds of work made by hand. */
export function deleteWorkKinds(skills: string[]) {
  return apiClient.post<{ deleted: number }>("/facility/planner/work-kinds/delete", { skills });
}

/** Save every kind of work not set yet as its suggested Training Skill. */
export function applyWorkKindSuggestions() {
  return apiClient.post<{ saved: number }>("/facility/planner/work-kinds/use-suggestions", {});
}

export function listHolidays() {
  return apiClient.get<Holiday[]>("/facility/planner/holidays");
}

export function createHoliday(body: { day: string; name: string }) {
  return apiClient.post<Holiday>("/facility/planner/holidays", body);
}

export function updateHoliday(id: string, body: { day?: string; name?: string }) {
  return apiClient.patch<Holiday>(`/facility/planner/holidays/${id}`, body);
}

/** This region's public holidays for a year (this year when omitted). */
export function listPublicHolidays(year?: number) {
  return apiClient.get<PublicHolidays>(
    `/facility/planner/holidays/public${year ? `?year=${year}` : ""}`,
  );
}

/** Add them, skipping days already listed. */
export function addPublicHolidays(year: number) {
  return apiClient.post<{ country: string; year: number; added: number; skipped: number }>(
    "/facility/planner/holidays/public",
    { year },
  );
}

export function deleteHolidays(ids: string[]) {
  return apiClient.post<{ deleted: number }>("/facility/planner/holidays/bulk-delete", { ids });
}

export function suggestWaves(
  reservationId: string,
  body: {
    per_wave: number;
    start: string;
    max_on_site?: number | null;
    suite_per_day?: number | null;
    spread?: string[] | null;
    settings?: PlanSettings;
  },
) {
  return apiClient.post<{ waves: Wave[]; summary: WaveSummary }>(`${base(reservationId)}/waves/suggest`, body);
}

export function planCandidates(
  reservationId: string,
  body: PlanBody & { event_key: string; role: string },
) {
  return apiClient.post<SlotCandidate[]>(`${base(reservationId)}/candidates`, body);
}

export type WeightLevel = "off" | "low" | "normal" | "high";

export const WEIGHT_LEVEL_LABELS: Record<WeightLevel, string> = {
  off: "Off",
  low: "Low",
  normal: "Normal",
  high: "High",
};

export interface PlannerSettings {
  room_turnaround_days: number;
  necropsy_suite_daily_limit: number;
  animals_per_prosector: number;
  routine_block_minutes: number;
  procedure_block_minutes: number;
  max_task_minutes_per_person: number;
  dose_time: string;
  am: string;
  pm: string;
  fairness: WeightLevel;
  stability: WeightLevel;
  continuity: WeightLevel;
  preferences: WeightLevel;
  /** HR's "approved to train" also qualifies a person. */
  train_counts: boolean;
}

export function getPlannerSettings() {
  return apiClient.get<PlannerSettings>("/facility/planner/settings");
}

export function savePlannerSettings(body: Partial<PlannerSettings>) {
  return apiClient.put<PlannerSettings>("/facility/planner/settings", body);
}

export interface RoomRule {
  id: string;
  room_id: string;
  room_name: string;
  room_type_name: string | null;
  task_type_id: string;
  task_type_name: string;
}

export function listRoomRules() {
  return apiClient.get<RoomRule[]>("/facility/planner/room-rules");
}

/** Allow Task Types in a room; returns the rules added (ones already there are left as they are). */
export function createRoomRules(body: { room_id: string; task_type_ids: string[] }) {
  return apiClient.post<RoomRule[]>("/facility/planner/room-rules", body);
}

/** Edit a room's rules: they become exactly these Task Types (none: the room takes any work). */
export function setRoomRules(roomId: string, taskTypeIds: string[]) {
  return apiClient.put<RoomRule[]>(`/facility/planner/room-rules/rooms/${roomId}`, { task_type_ids: taskTypeIds });
}

export function deleteRoomRules(ids: string[]) {
  return apiClient.post<{ deleted: number }>("/facility/planner/room-rules/bulk-delete", { ids });
}

// ── Phase 4: the technician side ───────────────────────────────────────────

export type { PlanTaskState };

export const PLAN_TASK_STATE_LABELS: Record<PlanTaskState, string> = {
  planned: "Planned",
  started: "Started",
  done: "Done",
  not_done: "Couldn't do",
  missed: "Missed",
};

export interface CodeLabel {
  code: string;
  label: string;
}

export interface PlanTaskCheckin {
  id: string;
  action: "started" | "done" | "not_done";
  action_label: string;
  user_id: string;
  name: string;
  assigned: boolean;
  reason: string | null;
  reason_label: string | null;
  note: string | null;
  recorded_by: string | null;
  at: string;
}

/** A planned task as the person looking at it sees it. */
export interface PlanTaskStatus {
  task_id: string;
  event_id: string | null;
  reservation_id: string;
  on_task: boolean;
  my_status: string | null;
  my_reason: { reason: string; label: string; note: string | null } | null;
  can_respond: boolean;
  can_record: boolean;
  state: PlanTaskState;
  state_label: string;
  progress_reason: string | null;
  due_by: string;
  checkins: PlanTaskCheckin[];
  decline_reasons: CodeLabel[];
  actions: CodeLabel[];
  not_done_reasons: CodeLabel[];
}

export interface PlanProgressRow {
  task_id: string;
  key: string;
  title: string;
  start: string;
  end: string;
  kind: string | null;
  state: PlanTaskState;
  state_label: string;
  progress_reason: string | null;
  progress_note: string | null;
  due_by: string;
  people: {
    user_id: string;
    name: string;
    status: string;
    reason: string | null;
    note: string | null;
    /** The staff check: leave, lost training, clashes... found since the plan was applied. */
    issues: StaffIssue[];
  }[];
}

export interface StaffIssue {
  severity: "problem" | "warning";
  kind: string;
  message: string;
}

export interface PlanProgress {
  tasks: PlanProgressRow[];
  /** "staff" = people on upcoming tasks with a problem from the staff check. */
  counts: Record<PlanTaskState | "declined" | "staff", number>;
}

export const RESPONSE_NOTE_MAX = 500;
export const PROGRESS_NOTE_MAX = 1000;

export function getPlanTaskStatus(taskId: string) {
  return apiClient.get<PlanTaskStatus>(`/facility/tasks/${taskId}/plan-status`);
}

export function getPlanTaskForEvent(eventId: string) {
  return apiClient.get<PlanTaskStatus>(`/facility/calendar-events/${eventId}/plan-task`);
}

export function respondToPlanTask(
  taskId: string,
  body: { answer: "accepted" | "declined"; reason?: string; note?: string },
) {
  return apiClient.post<PlanTaskStatus>(`/facility/tasks/${taskId}/respond`, body);
}

export function recordPlanTaskProgress(
  taskId: string,
  body: { action: "started" | "done" | "not_done"; reason?: string; note?: string; person_id?: string },
) {
  return apiClient.post<PlanTaskStatus>(`/facility/tasks/${taskId}/progress`, body);
}

export function getPlanProgress(reservationId: string) {
  return apiClient.get<PlanProgress>(`${base(reservationId)}/progress`);
}

export function getReplacementCandidates(reservationId: string, taskId: string) {
  return apiClient.get<SlotCandidate[]>(`${base(reservationId)}/tasks/${taskId}/candidates`);
}

export function replaceOnPlanTask(
  reservationId: string,
  body: { task_id: string; out_user_id: string; in_user_id: string },
) {
  return apiClient.post<PlanProgress>(`${base(reservationId)}/replace`, body);
}

// ── Phase 5: protocols, housing finder, workload ───────────────────────────

export type ProtocolKind = "protocol" | "amendment";
export type ProtocolChoice = "protocol" | "design";

export const PROTOCOL_KIND_LABELS: Record<ProtocolKind, string> = {
  protocol: "Protocol",
  amendment: "Amendment",
};
export const PROTOCOL_STATUS_LABELS: Record<string, string> = {
  compared: "To review",
  reviewed: "Reviewed",
  applied: "Changes taken",
};
export const DIFFERENCE_KIND_LABELS: Record<string, string> = {
  changed: "Changed",
  added: "In the protocol only",
  missing: "In the design only",
  removed: "Removed",
  info: "For information",
};

export interface ProtocolDifference {
  id: string;
  area: string;
  kind: string;
  title: string;
  design: string;
  protocol: string;
  default: ProtocolChoice;
  choice?: ProtocolChoice | null;
}

export interface StudyProtocol {
  id: string;
  number: number;
  kind: ProtocolKind;
  kind_label: string;
  filename: string;
  status: string;
  uploaded_at: string;
  uploaded_by: string | null;
  applied_at: string | null;
  applied_version: number | null;
  compared_version: number | null;
  notes: string[];
  choices: Record<string, ProtocolChoice>;
  questions: string[];
  differences?: ProtocolDifference[];
  model_version?: number;
}

export interface ProtocolList {
  latest: StudyProtocol | null;
  history: StudyProtocol[];
  kinds: CodeLabel[];
}

export const PROTOCOL_MAX_BYTES = 25 * 1024 * 1024;

export function listProtocols(reservationId: string) {
  return apiClient.get<ProtocolList>(`${base(reservationId)}/protocols`);
}

export function uploadProtocol(reservationId: string, file: File, kind: ProtocolKind) {
  const form = new FormData();
  form.append("file", file);
  form.append("kind", kind);
  return apiClient.postForm<ProtocolList>(`${base(reservationId)}/protocols`, form);
}

export function applyProtocol(
  reservationId: string,
  protocolId: string,
  body: { choices: Record<string, ProtocolChoice>; version?: number },
) {
  return apiClient.post<{ protocols: ProtocolList; plan: StudyPlan }>(
    `${base(reservationId)}/protocols/${protocolId}/apply`,
    body,
  );
}

export function downloadProtocol(reservationId: string, protocolId: string) {
  return apiClient.getBlob(`${base(reservationId)}/protocols/${protocolId}/file`);
}

export interface HousingFinderRoom {
  room_id: string;
  name: string;
  type: string | null;
  capacity: number;
  free_from: string;
  free_until: string | null;
  wait_days: number;
  next_booking: string | null;
}

export interface HousingFinder {
  start: string;
  days: number;
  animals: number | null;
  turnaround_days: number;
  housing_rooms_only: boolean;
  rooms: HousingFinderRoom[];
}

export function findHousingRoom(params: { start: string; days: number; animals?: number; species_id?: string }) {
  const qs = new URLSearchParams({ start: params.start, days: String(params.days) });
  if (params.animals) qs.set("animals", String(params.animals));
  if (params.species_id) qs.set("species_id", params.species_id);
  return apiClient.get<HousingFinder>(`/facility/planner/housing-finder?${qs.toString()}`);
}

export interface WorkloadPerson {
  user_id: string;
  name: string;
  booked: number[];
  tasks: number[];
  available: number[];
  over: number[];
}

export interface Workload {
  weeks: string[];
  people: WorkloadPerson[];
}

export function getWorkload(start: string, weeks: number) {
  return apiClient.get<Workload>(`/facility/planner/workload?start=${start}&weeks=${weeks}`);
}


// ── Staff availability: consultants and day preferences ─────────────────────

export const STAFF_NOTE_MAX = 200;
/** 0 = Monday, as the API counts. */
export const WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

export type PreferenceKind = "prefer" | "avoid";
export const PREFERENCE_KIND_LABELS: Record<PreferenceKind, string> = {
  prefer: "Prefers",
  avoid: "Would rather not",
};

export interface ConsultantTerms {
  user_id: string;
  name: string;
  available_from: string | null;
  available_to: string | null;
  weekdays: number[];
  last_resort: boolean;
  note: string | null;
  has_terms: boolean;
}

export interface StaffPreference {
  id: string;
  user_id: string;
  name: string;
  kind: PreferenceKind;
  weekday: number | null;
  day: string | null;
  note: string | null;
}

export interface StaffPreferenceList {
  preferences: StaffPreference[];
  people: { user_id: string; name: string }[];
}

export function listConsultants() {
  return apiClient.get<ConsultantTerms[]>("/facility/planner/consultants");
}

export function saveConsultantTerms(
  userId: string,
  body: Pick<ConsultantTerms, "available_from" | "available_to" | "weekdays" | "last_resort" | "note">,
) {
  return apiClient.put<ConsultantTerms>(`/facility/planner/consultants/${userId}`, body);
}

export function listStaffPreferences() {
  return apiClient.get<StaffPreferenceList>("/facility/planner/preferences");
}

export function addStaffPreference(body: {
  user_id: string;
  kind: PreferenceKind;
  weekday: number | null;
  day: string | null;
  note: string | null;
}) {
  return apiClient.post<StaffPreference>("/facility/planner/preferences", body);
}

export function deleteStaffPreferences(ids: string[]) {
  return apiClient.post<{ deleted: number }>("/facility/planner/preferences/bulk-delete", { ids });
}


// ── General facility work (phase 6) ─────────────────────────────────────────

export const WORK_NAME_MAX = 255;
export const WORK_NOTES_MAX = 2000;

export type WorkCategory = "cleaning" | "maintenance" | "check" | "other";
export const WORK_CATEGORY_LABELS: Record<WorkCategory, string> = {
  cleaning: "Cleaning",
  maintenance: "Maintenance",
  check: "Check",
  other: "Other",
};

export type WorkCalendarState = "none" | "current" | "changed";
export const WORK_CALENDAR_LABELS: Record<WorkCalendarState, string> = {
  none: "Not published",
  current: "In calendars",
  changed: "Changed since published",
};

export interface WorkTask {
  id: string;
  name: string;
  category: WorkCategory;
  room_id: string | null;
  room: string | null;
  start_date: string;
  end_date: string | null;
  weekdays: number[];
  start_time: string;
  end_time: string;
  duration_minutes: number;
  people_needed: number;
  blocks_room: boolean;
  notes: string | null;
  active: boolean;
  retired_at: string | null;
}

export interface WorkTaskSave {
  name: string;
  category: WorkCategory;
  room_id: string | null;
  start_date: string;
  end_date: string | null;
  weekdays: number[];
  start_time: string;
  duration_minutes: number;
  people_needed: number;
  blocks_room: boolean;
  notes: string | null;
}

export interface WorkBoardItem {
  task_id: string;
  name: string;
  category: WorkCategory;
  room: string | null;
  blocks_room: boolean;
  notes: string | null;
  day: string;
  start: string;
  end: string;
  needed: number;
  people: { user_id: string; name: string }[];
  gap: number;
  calendar: WorkCalendarState;
}

export interface WorkBoard {
  start: string;
  end: string;
  items: WorkBoardItem[];
  gaps: number;
  staff: number;
  to_publish: number;
}

export type WorkCandidateStatus = "ok" | "on_task" | "hours" | "busy" | "unavailable";
export const WORK_CANDIDATE_LABELS: Record<WorkCandidateStatus, string> = {
  ok: "Free",
  on_task: "On it",
  hours: "Over hours",
  busy: "Busy",
  unavailable: "Unavailable",
};

export interface WorkCandidate {
  user_id: string;
  name: string;
  status: WorkCandidateStatus;
  reason: string | null;
  consultant: boolean;
}

export interface WorkAuditEntry {
  id: string;
  occurred_at: string;
  user: string;
  action: string;
  summary: string;
  task_id: string | null;
}

export const WORK_AUDIT_ACTION_LABELS: Record<string, string> = {
  task_added: "Added",
  task_changed: "Changed",
  task_retired: "Retired",
  assigned: "Assigned",
  unassigned: "Taken off",
  filled: "Filled gaps",
  published: "Published",
};

export function listWorkTasks(p: { q?: string; state?: string; sort?: string }) {
  const qs = new URLSearchParams();
  if (p.q) qs.set("q", p.q);
  if (p.state) qs.set("state", p.state);
  if (p.sort) qs.set("sort", p.sort);
  const query = qs.toString();
  return apiClient.get<WorkTask[]>(`/facility/work/tasks${query ? `?${query}` : ""}`);
}

export function createWorkTask(body: WorkTaskSave) {
  return apiClient.post<WorkTask>("/facility/work/tasks", body);
}

export function updateWorkTask(id: string, body: WorkTaskSave) {
  return apiClient.put<WorkTask>(`/facility/work/tasks/${id}`, body);
}

export function retireWorkTasks(ids: string[]) {
  return apiClient.post<{ retired: number; assignments_removed: number; entries_cancelled: number }>(
    "/facility/work/tasks/retire",
    { ids },
  );
}

export function getWorkBoard(start: string, end: string, mine = false) {
  return apiClient.get<WorkBoard>(`/facility/work/board?start=${start}&end=${end}${mine ? "&mine=true" : ""}`);
}

export function getWorkCandidates(taskId: string, day: string) {
  return apiClient.get<WorkCandidate[]>(`/facility/work/tasks/${taskId}/days/${day}/people`);
}

export function assignWork(taskId: string, day: string, userId: string) {
  return apiClient.post<{ assigned: string; warning: string | null }>(
    `/facility/work/tasks/${taskId}/days/${day}/people`,
    { user_id: userId },
  );
}

export function unassignWork(taskId: string, day: string, userId: string) {
  return apiClient.post<{ removed: boolean }>(`/facility/work/tasks/${taskId}/days/${day}/people/remove`, {
    user_id: userId,
  });
}

export function fillWork(start: string, end: string) {
  return apiClient.post<{ added: number; gaps_left: number }>("/facility/work/fill", { start, end });
}

export function publishWork(start: string, end: string) {
  return apiClient.post<{ created: number; updated: number; unchanged: number; cancelled: number; asked_to_accept: number }>(
    "/facility/work/publish",
    { start, end },
  );
}

export function getWorkAudit(p: { q?: string; task_id?: string }) {
  const qs = new URLSearchParams();
  if (p.q) qs.set("q", p.q);
  if (p.task_id) qs.set("task_id", p.task_id);
  const query = qs.toString();
  return apiClient.get<WorkAuditEntry[]>(`/facility/work/audit${query ? `?${query}` : ""}`);
}


// ── New Planning ────────────────────────────────────────────────────────────

/** Start a plan from a Projects study: its reservation is made at once
 *  (or the unapplied one already made for it is reopened). */
export function startPlanning(studyId: string) {
  return apiClient.post<{ reservation_id: string; reservation_no: string; new: boolean }>(
    "/facility/planning/start",
    { study_id: studyId },
  );
}


// ── Room screens ────────────────────────────────────────────────────────────

export type RoomScreenStatus = "waiting" | "code_expired" | "enrolled" | "revoked";
export const ROOM_SCREEN_STATUS_LABELS: Record<RoomScreenStatus, string> = {
  waiting: "Waiting for the tablet",
  code_expired: "Code expired",
  enrolled: "Enrolled",
  revoked: "Revoked",
};

export interface RoomScreen {
  id: string;
  name: string;
  room_id: string;
  room_name: string;
  status: RoomScreenStatus;
  code_expires_at: string | null;
  enrolled_at: string | null;
  last_seen_at: string | null;
  revoked_at: string | null;
}

export function listRoomScreens() {
  return apiClient.get<RoomScreen[]>("/facility/room-screens");
}

/** Returns the one-time enrolment code (shown once). */
export function createRoomScreen(body: { room_id: string; name: string | null }) {
  return apiClient.post<{ screen: RoomScreen; code: string }>("/facility/room-screens", body);
}

export function newRoomScreenCode(id: string) {
  return apiClient.post<{ screen: RoomScreen; code: string }>(`/facility/room-screens/${id}/code`, {});
}

export function revokeRoomScreens(ids: string[]) {
  return apiClient.post<{ revoked: number }>("/facility/room-screens/revoke", { ids });
}

export interface RoomPinStatus {
  has_pin: boolean;
  set_at: string | null;
}

export function getMyRoomPin() {
  return apiClient.get<RoomPinStatus>("/facility/me/room-pin");
}

export function setMyRoomPin(pin: string) {
  return apiClient.put<RoomPinStatus>("/facility/me/room-pin", { pin });
}

export function removeMyRoomPin() {
  return apiClient.delete<RoomPinStatus>("/facility/me/room-pin");
}
