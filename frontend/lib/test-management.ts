import { apiClient } from "@/lib/api-client";
import type { Page } from "@/lib/hr";

// Types mirror `backend/app/api/v1/test_management/schemas.py` field for field,
// `| null` included. Every figure marked "derived" below is computed by the
// backend on each read and is deliberately not stored — see derived.py.

export type Sex = "male" | "female";
export type TriState = "yes" | "no" | "na";
export type WeightUnit = "grams" | "kilograms";
export type VaccineType = "rabies" | "distemper_parvo";
export type IntervalUnit = "days" | "weeks" | "months" | "years";
export type PainCategory = "b" | "c" | "d" | "e";
export type SubstanceType = "controlled" | "veterinary" | "test_article";
export type ExamAppearance = "normal" | "abnormal";

export interface NamedRef {
  id: string;
  name: string;
}

// ── Configuration ─────────────────────────────────────────────────────────────

export interface SpeciesPolicy {
  id: string;
  species_id: string;
  species: NamedRef | null;
  // Null means the question has never been asked, which is not the same as a
  // configured zero. The forms keep the two apart.
  rest_days_after_study: number | null;
  rest_days_after_routine_check: number | null;
  physical_interval_months: number | null;
  /** What this module calls the species — "Marmoset" over HR's "Non-Human
   *  Primate". Null keeps HR's name. */
  display_name: string | null;
  /** How this species' weights are shown. Null reads as kilograms. */
  weight_unit: WeightUnit | null;
  /** Which vaccine types this species is given. Null means the question has
   *  not been asked and every type applies; an empty list means none do. */
  applicable_vaccines: VaccineType[] | null;
  /** The health-record types this species is not given, by their API names
   *  ("vaccinations" for a rodent). Empty: every type applies. */
  not_applicable_record_types?: string[];
}

export interface Strain {
  id: string;
  species_id: string;
  species: NamedRef | null;
  name: string;
  is_active: boolean;
}

export interface ExamPart {
  id: string;
  name: string;
  sequence: number;
  is_active: boolean;
}

// ── Test systems ──────────────────────────────────────────────────────────────

export interface TestSystemListItem {
  id: string;
  name: string;
  species: NamedRef | null;
  strain: NamedRef | null;
  sex: Sex | null;
  date_of_birth: string | null;
  date_of_arrival: string | null;
  date_of_death: string | null;
  chip_id: string | null;
  po_number: string | null;
  is_active: boolean;
  /** What the animal is kept FOR — Breeder, Stock, Stud. Not availability. */
  status: NamedRef | null;
  /** Where it is housed now. Cage Movements is how it got there. */
  location: NamedRef | null;
  /** How this animal's species shows weights; the stored value is grams. */
  weight_unit: WeightUnit;
  // Derived.
  age_years: number | null;
  age_months: number | null;
  current_weight_grams: string | null;
  /** Between the two most recent weighings. Null with fewer than two. */
  body_weight_percent_change: string | null;
  /** The soonest vaccination or physical due; null when nothing is scheduled. */
  next_due_on: string | null;
  next_due_label: string | null;
  is_alive: boolean;
  is_available: boolean;
  unavailable_reason: string | null;
}

export interface TestSystem extends TestSystemListItem {
  vendor: NamedRef | null;
  maternal_chip_id: string | null;
  paternal_chip_id: string | null;
  /** Null is "not recorded", which is not "no". */
  born_in_house: boolean | null;
  is_protein_dosed: TriState | null;
  is_surgery_attempted: TriState | null;
  temperament: string | null;
  additional_notes: string | null;
  // Derived.
  times_dosed: number;
  /** Counted from Blood Collection rows. */
  times_bled: number;
  highest_pain_category: PainCategory | null;
  last_physical_on: string | null;
  physical_due_on: string | null;
  next_vaccination_due_on: string | null;
}

export interface TestSystemCreate {
  name?: string | null;
  species_id: string;
  strain_id?: string | null;
  sex?: Sex | null;
  status_id?: string | null;
  location_id?: string | null;
  maternal_chip_id?: string | null;
  paternal_chip_id?: string | null;
  born_in_house?: boolean | null;
  date_of_birth?: string | null;
  date_of_arrival?: string | null;
  date_of_death?: string | null;
  vendor_id?: string | null;
  po_number?: string | null;
  chip_id?: string | null;
  is_protein_dosed?: TriState | null;
  is_surgery_attempted?: TriState | null;
  temperament?: string | null;
  additional_notes?: string | null;
}

export type TestSystemUpdate = Partial<TestSystemCreate> & { is_active?: boolean };

// ── Records ───────────────────────────────────────────────────────────────────

export interface Weight {
  id: string;
  test_system_id: string;
  // Stored once, in grams. `value_entered` is derived from it in the unit the
  // number was typed in, so a weighing entered as 12.5 kg reads back as 12.5.
  grams: string;
  value_entered: string;
  unit_entered: WeightUnit;
  weighed_on: string;
  recorded_by: NamedRef | null;
  scale_reference: string | null;
  /** Body condition score, 1–5 in half steps. */
  bcs_score: string | null;
  comment: string | null;
  /** Against the previous weighing by date. Null on the earliest. */
  change_grams: string | null;
  change_percent: string | null;
}

export interface Temperature {
  id: string;
  test_system_id: string;
  degrees_c: string;
  taken_on: string;
  recorded_by: NamedRef | null;
  device_reference: string | null;
  comment: string | null;
}

export interface StudyAssignment {
  id: string;
  test_system_id: string;
  study_number: string;
  study_date: string | null;
  study_reference_id: string | null;
  /** The linked Projects study — "S-2026-001 · Tox 12" — if any. */
  study: NamedRef | null;
  sponsor: NamedRef | null;
  dose_route: string | null;
  substance_type: SubstanceType | null;
  substance_id: string | null;
  /** The linked Substance Tracker article — "CS-0001 · Ketamine" — if any. */
  substance: NamedRef | null;
  substance_name: string | null;
  initiated_on: string | null;
  closed_on: string | null;
  pain_category: PainCategory | null;
  is_routine_check: boolean;
}

export interface Vaccination {
  id: string;
  test_system_id: string;
  /** Which vaccine, from the list in Configuration. No id on a row filed
   *  under one of Odoo's two types and never linked; null when none was named. */
  vaccine: { id: string | null; name: string } | null;
  vaccine_type: VaccineType | null;
  given_on: string;
  /** Only on rows whose due date was worked out from a duration. */
  interval_count: number | null;
  interval_unit: IntervalUnit | null;
  /** Null on a one-off: nothing is coming due. */
  next_due_on: string | null;
  administered_by: NamedRef | null;
  comment: string | null;
}

export interface ExamFinding {
  id: string;
  part_id: string;
  part: NamedRef | null;
  appearance: ExamAppearance;
  description: string | null;
}

export interface PhysicalExam {
  id: string;
  test_system_id: string;
  examined_on: string;
  examiner: NamedRef | null;
  assisted_by: NamedRef | null;
  reviewed_by: NamedRef | null;
  reviewed_on: string | null;
  comment: string | null;
  /** Per-part findings of exams recorded before the form had its own fields. */
  findings: ExamFinding[];
  is_reviewed: boolean;
  body_condition: string | null;
  mucous_membrane: string | null;
  hydration: string | null;
  heart_rate: string | null;
  respiratory_rate: string | null;
  integumentary: string | null;
  face: string | null;
  ears: string | null;
  eyes: string | null;
  respiratory_system: string | null;
  cardiovascular_system: string | null;
  lymph_nodes: string | null;
  abdominal_palpation: string | null;
  musculoskeletal: string | null;
  reproductive_system: string | null;
}

export interface DentalRecord {
  id: string;
  test_system_id: string;
  recorded_on: string;
  reason: string | null;
  comment: string | null;
}

export interface BloodWork {
  id: string;
  test_system_id: string;
  drawn_on: string;
  /** Millilitres. A running total governs how soon the animal may be bled
   *  again, which a free-text note cannot answer. */
  quantity_ml: string | null;
  vein_used: string | null;
  purpose: string | null;
  comment: string | null;
  drawn_by: NamedRef | null;
}

// ── Dashboard, intake, import ─────────────────────────────────────────────────

export interface SpeciesBoardRow {
  species_id: string;
  species_name: string;
  weight_unit: WeightUnit;
  total: number;
  alive: number;
  available: number;
  male: number;
  female: number;
  /** The addon's own name for the same figure. */
  num_of_female: number;
  available_male: number;
  available_female: number;
  min_weight_grams: string | null;
  max_weight_grams: string | null;
  male_min_weight_grams: string | null;
  male_max_weight_grams: string | null;
  female_min_weight_grams: string | null;
  female_max_weight_grams: string | null;
  /** Of the available animals in each group, how many have never been
   *  weighed: the ones the range above leaves out. */
  unweighed: number;
  male_unweighed: number;
  female_unweighed: number;
  // False means nobody has set a rest period for this species, and
  // availability is treating it as none.
  has_policy: boolean;
}

export interface DueItem {
  kind: "vaccination" | "physical";
  label: string;
  record_id: string | null;
  test_system_id: string;
  test_system_name: string;
  species_id: string;
  due_on: string;
  days_until_due: number;
  is_overdue: boolean;
}

export interface IntakePreview {
  line_id: string;
  order_name: string;
  order_state: string;
  product_name: string;
  is_test_system: boolean;
  already_created: boolean;
  quantity: number;
  species_id: string | null;
  sex: Sex | null;
  vendor_id: string | null;
  can_create: boolean;
  // The sentence to show in place of the button. Null when the button is live.
  blocked_reason: string | null;
}

export interface ImportRowOutcome {
  row_number: number;
  match_value: string | null;
  test_system_id: string | null;
  test_system_name: string | null;
  weighed_on: string | null;
  grams: string | null;
  action: "create" | "update" | "error";
  error: string | null;
}

export interface ImportOutcome {
  total_rows: number;
  to_create: number;
  to_update: number;
  errors: number;
  rows: ImportRowOutcome[];
}

// ── Fetchers ──────────────────────────────────────────────────────────────────

const BASE = "/test_management";

export interface ListTestSystemsParams {
  page?: number;
  size?: number;
  q?: string;
  /** Arrived on or after / on or before, as ISO dates. */
  arrived_from?: string;
  arrived_to?: string;
  species_id?: string;
  sex?: Sex;
  include_archived?: boolean;
  /** Archived animals only: the list's Archived tab. */
  archived_only?: boolean;
  alive_only?: boolean;
  available_only?: boolean;
  /** Dead animals only: the list's Deceased tab. */
  dead_only?: boolean;
  /** Only animals with something due by then, overdue included. */
  due_within_days?: number;
  /** A column key, `-`-prefixed for descending (lib/list-sort.ts). The
   *  server sorts because the list is paged. */
  sort?: string;
}

/** The list's sortable columns, as the backend names them. */
export type TestSystemSort =
  | "name"
  | "current_weight"
  | "date_of_birth"
  | "age"
  | "location"
  | "sex"
  | "status"
  | "species"
  | "chip_id"
  | "next_due"
  | "date_of_death"
  | "date_of_arrival"
  | "po_number";

export function getTestSystems(params: ListTestSystemsParams = {}) {
  const query = new URLSearchParams();
  query.set("page", String(params.page ?? 1));
  query.set("size", String(params.size ?? 50));
  if (params.q) query.set("q", params.q);
  if (params.arrived_from) query.set("arrived_from", params.arrived_from);
  if (params.arrived_to) query.set("arrived_to", params.arrived_to);
  if (params.species_id) query.set("species_id", params.species_id);
  if (params.sex) query.set("sex", params.sex);
  if (params.include_archived) query.set("include_archived", "true");
  if (params.archived_only) query.set("archived_only", "true");
  if (params.alive_only) query.set("alive_only", "true");
  if (params.available_only) query.set("available_only", "true");
  if (params.dead_only) query.set("dead_only", "true");
  if (params.due_within_days !== undefined) query.set("due_within_days", String(params.due_within_days));
  if (params.sort) query.set("sort", params.sort);
  return apiClient.get<Page<TestSystemListItem>>(`${BASE}/test-systems?${query}`);
}

export function getTestSystem(id: string) {
  return apiClient.get<TestSystem>(`${BASE}/test-systems/${id}`);
}

export function createTestSystem(body: TestSystemCreate) {
  return apiClient.post<TestSystem>(`${BASE}/test-systems`, body);
}

export function updateTestSystem(id: string, body: TestSystemUpdate) {
  return apiClient.patch<TestSystem>(`${BASE}/test-systems/${id}`, body);
}

export function deleteTestSystem(id: string) {
  return apiClient.delete<void>(`${BASE}/test-systems/${id}`);
}

// Child records. Each is scoped to its animal in the path, and the backend
// re-checks that the animal belongs to the caller's company on every call.

function child<T>(path: string) {
  return {
    list: (testSystemId: string) =>
      apiClient.get<T[]>(`${BASE}/test-systems/${testSystemId}/${path}`),
    create: (testSystemId: string, body: unknown) =>
      apiClient.post<T>(`${BASE}/test-systems/${testSystemId}/${path}`, body),
    update: (testSystemId: string, id: string, body: unknown) =>
      apiClient.patch<T>(`${BASE}/test-systems/${testSystemId}/${path}/${id}`, body),
    remove: (testSystemId: string, id: string) =>
      apiClient.delete<void>(`${BASE}/test-systems/${testSystemId}/${path}/${id}`),
  };
}

export const weights = child<Weight>("weights");
export const temperatures = child<Temperature>("temperatures");
export const studyAssignments = child<StudyAssignment>("study-assignments");
export const vaccinations = child<Vaccination>("vaccinations");
export const physicalExams = child<PhysicalExam>("physical-exams");
export const dentalRecords = child<DentalRecord>("dental-records");
export const bloodWork = child<BloodWork>("blood-work");

/** The health-record types this deployment keeps, for Configuration. */
export function getEnabledRecordTypes() {
  return apiClient.get<string[]>(`${BASE}/record-types`);
}

/** The health-record types offered for this animal, by their API names: the
 *  ones the deployment has switched on (FEATURE_TB_TEST_TAB and the rest),
 *  without those its species is not given unless it has records of them. */
export function getRecordTypes(testSystemId: string) {
  return apiClient.get<string[]>(`${BASE}/test-systems/${testSystemId}/record-types`);
}

/** Countersign an exam. Its own route because it is a duty separate from
 *  recording: the backend refuses it on your own exam whatever role you hold. */
export function reviewPhysicalExam(testSystemId: string, examId: string) {
  return apiClient.post<PhysicalExam>(
    `${BASE}/test-systems/${testSystemId}/physical-exams/${examId}/review`,
    {},
  );
}

// Configuration.

/** Projects' active studies and Substance Tracker's active articles, as
 *  the study-record form offers them. Served under this module's read right:
 *  a technician without access to those apps still says which study the
 *  animal was on. */
export interface StudyOption {
  id: string;
  study_number: string | null;
  title: string;
  label: string;
}

export interface SubstanceOption {
  id: string;
  number: string;
  name: string | null;
  kind: string;
  label: string;
}

/** Contacts for the Client picker on a study record, under this module's
 *  read right: the Contacts app's own list needs a Contacts role. */
export function getClientOptions() {
  return apiClient.get<NamedRef[]>(`${BASE}/client-options`);
}

export function getStudyOptions() {
  return apiClient.get<StudyOption[]>(`${BASE}/study-options`);
}

export function getSubstanceOptions() {
  return apiClient.get<SubstanceOption[]>(`${BASE}/substance-options`);
}

/** A product in the catalogue, as the Test System Products tab sees it. */
export interface ProductOption {
  id: string;
  name: string;
  default_code: string | null;
  is_test_system: boolean;
  species_id: string | null;
  species: NamedRef | null;
  sex: "male" | "female" | null;
}

/** The products flagged as live animals — only those, never the whole catalogue. */
export function getTestSystemProducts() {
  return apiClient.get<ProductOption[]>(`${BASE}/test-system-products`);
}

/** Add a product to the list, set its species and sex, or take it off. This
 *  module's own route, under `configure`: the Products app's update needed a
 *  Products role too, which a Test System Super User may not hold. */
export function updateTestSystemProduct(
  id: string,
  changes: { is_test_system?: boolean; species_id?: string | null; sex?: "male" | "female" | null },
) {
  return apiClient.patch<ProductOption>(`${BASE}/test-system-products/${id}`, changes);
}

/** Products by name or code, to add one to the list above. */
export function searchProductOptions(q: string) {
  return apiClient.get<ProductOption[]>(`${BASE}/product-options?q=${encodeURIComponent(q)}`);
}

export function getSpeciesPolicies() {
  return apiClient.get<SpeciesPolicy[]>(`${BASE}/species-policies`);
}

export function upsertSpeciesPolicy(body: {
  species_id: string;
  rest_days_after_study?: number | null;
  rest_days_after_routine_check?: number | null;
  physical_interval_months?: number | null;
  applicable_vaccines?: VaccineType[] | null;
  not_applicable_record_types?: string[];
}) {
  return apiClient.put<SpeciesPolicy>(`${BASE}/species-policies`, body);
}

/** Delete an unused species, from Species Policies. HR owns the list, so
 *  this needs HR's right to delete one; refused, naming the use, while
 *  anything in Kamilora uses it. */
export function deleteSpecies(speciesId: string) {
  return apiClient.delete<void>(`${BASE}/species/${speciesId}`);
}

export function deleteSpeciesPolicy(id: string) {
  return apiClient.delete<void>(`${BASE}/species-policies/${id}`);
}

export function getStrains(params: { species_id?: string; include_inactive?: boolean } = {}) {
  const query = new URLSearchParams();
  if (params.species_id) query.set("species_id", params.species_id);
  if (params.include_inactive) query.set("include_inactive", "true");
  return apiClient.get<Strain[]>(`${BASE}/strains?${query}`);
}

export function createStrain(body: { species_id: string; name: string }) {
  return apiClient.post<Strain>(`${BASE}/strains`, body);
}

export function updateStrain(
  id: string,
  body: { name?: string; species_id?: string; is_active?: boolean },
) {
  return apiClient.patch<Strain>(`${BASE}/strains/${id}`, body);
}

export function deleteStrain(id: string) {
  return apiClient.delete<void>(`${BASE}/strains/${id}`);
}

export function getExamParts(includeInactive = false) {
  return apiClient.get<ExamPart[]>(
    `${BASE}/exam-parts${includeInactive ? "?include_inactive=true" : ""}`,
  );
}

export function createExamPart(body: { name: string; sequence?: number }) {
  return apiClient.post<ExamPart>(`${BASE}/exam-parts`, body);
}

export function updateExamPart(
  id: string,
  body: { name?: string; sequence?: number; is_active?: boolean },
) {
  return apiClient.patch<ExamPart>(`${BASE}/exam-parts/${id}`, body);
}

export function deleteExamPart(id: string) {
  return apiClient.delete<void>(`${BASE}/exam-parts/${id}`);
}

// Dashboard.

export function getSpeciesBoard() {
  return apiClient.get<SpeciesBoardRow[]>(`${BASE}/dashboard/species`);
}

export function getDueItems(withinDays = 14) {
  return apiClient.get<DueItem[]>(`${BASE}/dashboard/due?within_days=${withinDays}`);
}

// Intake from a purchase order line.

export function getIntakePreview(lineId: string) {
  return apiClient.get<IntakePreview>(
    `${BASE}/intake/purchase-order-lines/${lineId}`,
  );
}

export function createFromPurchaseLine(lineId: string) {
  return apiClient.post<TestSystem[]>(
    `${BASE}/intake/purchase-order-lines/${lineId}`,
    {},
  );
}

// Weight import. Multipart, so it does not go through the JSON helpers.

/** The sheet to fill in for a weight import: the headings it reads and an
 *  example row, dated in the company's format. */
export function fetchWeightImportTemplate(): Promise<Blob> {
  return apiClient.getBlob(`${BASE}/weights/import/template`);
}

export async function importWeights(
  file: File,
  opts: { matchBy: "chip_id" | "number"; unit: WeightUnit; preview: boolean },
) {
  const form = new FormData();
  form.append("file", file);
  form.append("match_by", opts.matchBy);
  form.append("unit", opts.unit);
  return apiClient.postForm<ImportOutcome>(
    `${BASE}/weights/import${opts.preview ? "/preview" : ""}`,
    form,
  );
}

// ── Display helpers ───────────────────────────────────────────────────────────

/** Grams to a kilogram string. Blank for an animal nobody has weighed —
 *  distinct from an animal that weighs nothing. */
export function weightKg(grams: string | null, decimals = 2): string {
  if (grams === null) return "";
  const value = Number(grams) / 1000;
  return Number.isFinite(value) ? value.toFixed(decimals) : "";
}

/**
 * A stored weight in the unit its species is shown in — "469.3 g" for a
 * marmoset, "12.50 kg" for a dog. Blank for an animal nobody has weighed.
 *
 * Grams to one decimal, kilograms to two: that is the precision the scales
 * read to, and what the staff wrote on the sheets.
 */
export function formatWeight(grams: string | null, unit: WeightUnit): string {
  if (grams === null) return "";
  const value = Number(grams);
  if (!Number.isFinite(value)) return "";
  return unit === "grams" ? `${value.toFixed(1)} g` : `${(value / 1000).toFixed(2)} kg`;
}

/** Signed, as the users asked: "+11.0 g", "−5.6 g", "+2.40%". */
export function signed(value: string | null, suffix: string, decimals: number): string {
  if (value === null) return "";
  const n = Number(value);
  if (!Number.isFinite(n)) return "";
  const sign = n > 0 ? "+" : n < 0 ? "−" : "";
  return `${sign}${Math.abs(n).toFixed(decimals)}${suffix}`;
}

export const BCS_SCORES = ["1", "1.5", "2", "2.5", "3", "3.5", "4", "4.5", "5"] as const;

const NORMAL_ABNORMAL = [
  { value: "normal", label: "Normal" },
  { value: "abnormal", label: "Abnormal" },
] as const;

/**
 * The physical exam form's selects, in its order (Nii, 2026-10-09; options
 * from the Odoo form). Body condition is the users' 1–5 in half steps — the
 * Odoo list skipped 3.5, the users' own BCS list has it.
 */
export const EXAM_SELECTS = [
  {
    name: "body_condition",
    label: "Body Condition",
    options: BCS_SCORES.map((v) => ({ value: v, label: v })),
  },
  {
    name: "mucous_membrane",
    label: "Mucous Membrane",
    options: [
      { value: "pink", label: "Pink" },
      { value: "pale", label: "Pale" },
      { value: "other", label: "Other" },
    ],
  },
  {
    name: "hydration",
    label: "Hydration",
    options: [
      { value: "normal", label: "Normal" },
      { value: "tacky", label: "Tacky" },
      { value: "other", label: "Other" },
    ],
  },
  { name: "integumentary", label: "Integumentary", options: NORMAL_ABNORMAL },
  { name: "face", label: "Face", options: NORMAL_ABNORMAL },
  { name: "ears", label: "Ears", options: NORMAL_ABNORMAL },
  { name: "eyes", label: "Eyes", options: NORMAL_ABNORMAL },
  { name: "respiratory_system", label: "Respiratory System", options: NORMAL_ABNORMAL },
  { name: "cardiovascular_system", label: "Cardiovascular System", options: NORMAL_ABNORMAL },
  { name: "lymph_nodes", label: "Lymph Nodes", options: NORMAL_ABNORMAL },
  { name: "abdominal_palpation", label: "Abdominal Palpation", options: NORMAL_ABNORMAL },
  { name: "musculoskeletal", label: "Musculoskeletal", options: NORMAL_ABNORMAL },
  { name: "reproductive_system", label: "Reproductive System", options: NORMAL_ABNORMAL },
] as const;

/** What the exam form sends besides the date, people and comment. */
export type ExamValues = {
  [K in (typeof EXAM_SELECTS)[number]["name"]]: string | null;
} & { heart_rate: number | null; respiratory_rate: number | null };

export function ageLabel(item: {
  age_years: number | null;
  age_months: number | null;
}): string {
  if (item.age_years === null || item.age_months === null) return "";
  // Odoo's own wording ("2 yrs 1 mths"), which is what the staff read today.
  return `${item.age_years} yrs ${item.age_months} mths`;
}

export const PAIN_CATEGORY_LABELS: Record<PainCategory, string> = {
  b: "B",
  c: "C",
  d: "D",
  e: "E",
};

export const VACCINE_LABELS: Record<VaccineType, string> = {
  rabies: "Rabies",
  distemper_parvo: "Distemper/Parvo",
};

export const TRISTATE_LABELS: Record<TriState, string> = {
  yes: "Yes",
  no: "No",
  na: "N/A",
};

// ── Catalogues added with the full colony record ──────────────────────────────

export interface ColonyStatus {
  id: string;
  name: string;
  sequence: number;
  is_active: boolean;
}

export interface Location {
  id: string;
  name: string;
  room_id: string | null;
  notes: string | null;
  is_active: boolean;
}

// ── The nine shared-shape record types ────────────────────────────────────────

export interface Worming {
  id: string;
  test_system_id: string;
  wormed_on: string;
  duration_count: number | null;
  duration_unit: IntervalUnit | null;
  medication: string | null;
  comment: string | null;
  performed_by: NamedRef | null;
  /** Derived from the date and duration. Null when no duration was given. */
  next_due_on: string | null;
}

export interface TbReading {
  id?: string;
  hours: 24 | 48 | 72;
  observation: string | null;
  grading: string | null;
}

export interface ProcedureType {
  id: string;
  name: string;
  sequence: number;
  is_active: boolean;
}

/** A vaccine the colony gives: Rabies, Distemper/Parvo, Bordetella. */
export interface Vaccine {
  id: string;
  name: string;
  sequence: number;
  is_active: boolean;
}

export interface TbTest {
  id: string;
  test_system_id: string;
  tested_on: string;
  medication: string | null;
  /** The injection site, not a cage — the form calls it Location. */
  location: string | null;
  lot_number: string | null;
  expiration_date: string | null;
  dose: string | null;
  readings: TbReading[];
  comment: string | null;
  performed_by: NamedRef | null;
}

export interface FecalTest {
  id: string;
  test_system_id: string;
  tested_on: string;
  result: string | null;
  comments: string | null;
}

export interface AnimalProcedure {
  id: string;
  test_system_id: string;
  performed_on: string;
  procedure_type: string | null;
  procedure_type_id: string | null;
  reason: string | null;
  performed_by: NamedRef | null;
}

export interface Supplementation {
  id: string;
  test_system_id: string;
  given_on: string;
  supplement_given: string | null;
  comment: string | null;
}

export interface VeterinaryTreatment {
  id: string;
  test_system_id: string;
  treated_on: string;
  prescribed: string | null;
  frequency: string | null;
  reason: string | null;
  comment: string | null;
  treated_by: NamedRef | null;
}

export interface BirthRecord {
  id: string;
  test_system_id: string;
  born_on: string;
  sire: string | null;
  total_birth: number | null;
  number: number | null;
  born_stillborn: boolean | null;
  found_dead: number | null;
  euthanized: number | null;
  comment: string | null;
}

export interface CageMovement {
  id: string;
  test_system_id: string;
  moved_on: string;
  move_from: NamedRef | null;
  move_to: NamedRef | null;
  reason: string | null;
}

export interface NotableEvent {
  id: string;
  test_system_id: string;
  occurred_on: string;
  notable_event: string;
  comments: string | null;
  recorded_by: NamedRef | null;
}

export const wormings = child<Worming>("wormings");
export const tbTests = child<TbTest>("tb-tests");
export const fecalTests = child<FecalTest>("fecal-tests");
export const procedures = child<AnimalProcedure>("procedures");
export const supplementations = child<Supplementation>("supplementations");
export const veterinaryTreatments =
  child<VeterinaryTreatment>("veterinary-treatments");
export const birthRecords = child<BirthRecord>("birth-records");
export const cageMovements = child<CageMovement>("cage-movements");
export const notableEvents = child<NotableEvent>("notable-events");

// ── Catalogue fetchers ────────────────────────────────────────────────────────

export function getColonyStatuses(includeInactive = false) {
  return apiClient.get<ColonyStatus[]>(
    `${BASE}/colony-statuses${includeInactive ? "?include_inactive=true" : ""}`,
  );
}

export function createColonyStatus(body: { name: string; sequence?: number }) {
  return apiClient.post<ColonyStatus>(`${BASE}/colony-statuses`, body);
}

export function updateColonyStatus(
  id: string,
  body: { name?: string; sequence?: number; is_active?: boolean },
) {
  return apiClient.patch<ColonyStatus>(`${BASE}/colony-statuses/${id}`, body);
}

export function deleteColonyStatus(id: string) {
  return apiClient.delete<void>(`${BASE}/colony-statuses/${id}`);
}

export function getVaccines(includeInactive = false) {
  return apiClient.get<Vaccine[]>(
    `${BASE}/vaccines${includeInactive ? "?include_inactive=true" : ""}`,
  );
}
export function createVaccine(body: { name: string; sequence?: number }) {
  return apiClient.post<Vaccine>(`${BASE}/vaccines`, body);
}
export function updateVaccine(
  id: string,
  body: Partial<{ name: string; sequence: number; is_active: boolean }>,
) {
  return apiClient.patch<Vaccine>(`${BASE}/vaccines/${id}`, body);
}
export function deleteVaccine(id: string) {
  return apiClient.delete<void>(`${BASE}/vaccines/${id}`);
}

export function getProcedureTypes(includeInactive = false) {
  return apiClient.get<ProcedureType[]>(
    `${BASE}/procedure-types${includeInactive ? "?include_inactive=true" : ""}`,
  );
}
export function createProcedureType(body: { name: string; sequence?: number }) {
  return apiClient.post<ProcedureType>(`${BASE}/procedure-types`, body);
}
export function updateProcedureType(
  id: string,
  body: { name?: string; sequence?: number; is_active?: boolean },
) {
  return apiClient.patch<ProcedureType>(`${BASE}/procedure-types/${id}`, body);
}
export function deleteProcedureType(id: string) {
  return apiClient.delete<void>(`${BASE}/procedure-types/${id}`);
}

export function getLocations(includeInactive = false) {
  return apiClient.get<Location[]>(
    `${BASE}/locations${includeInactive ? "?include_inactive=true" : ""}`,
  );
}

/** Creatable by anyone with `create`, not just `configure` — a cage is added
 *  inline from the animal form by whoever is housing the animal. */
export function createLocation(body: {
  name: string;
  room_id?: string | null;
  notes?: string | null;
}) {
  return apiClient.post<Location>(`${BASE}/locations`, body);
}

export function updateLocation(
  id: string,
  body: { name?: string; notes?: string | null; is_active?: boolean },
) {
  return apiClient.patch<Location>(`${BASE}/locations/${id}`, body);
}

export function deleteLocation(id: string) {
  return apiClient.delete<void>(`${BASE}/locations/${id}`);
}

/** Percentage change between the two most recent weighings, for display.
 *  Blank when there are fewer than two — one weighing is a point. */
export function weightChangeLabel(value: string | null): string {
  if (value === null) return "";
  const n = Number(value);
  if (!Number.isFinite(n)) return "";
  return `${n > 0 ? "+" : ""}${n.toFixed(2)}%`;
}

// ── Record reports ───────────────────────────────────────────────────────────
//
// The reports the colony staff listed (the users' update list, 2026-09-14), served by one
// endpoint as the on-screen preview (JSON) or a file. The same rows go to
// every format, so what is checked on screen is what goes on paper.

export interface ReportInfo {
  key: string;
  title: string;
  description: string;
  /** Which filters mean something here: the census is a snapshot of today,
   *  so it takes a species but no date range; Due Dates takes a look-ahead
   *  in days instead of dates. */
  filters: { species: boolean; dates: boolean; window: boolean };
  /** The Reports page's section for its card. */
  section: "colony" | "health" | "group";
  /** Whether this person may open it. Odoo's two group reports are listed
   *  to everyone, so their page can name the group to anyone without it. */
  allowed: boolean;
  group: string | null;
}

/** ISO date, number, text or blank — the renderers get the typed values. */
export type ReportCell = string | number | boolean | null;

export interface ReportSheet {
  name: string;
  headers: string[];
  /** What the report was of — species, dates — printed above the table. */
  preamble: string[];
  rows: ReportCell[][];
}

export interface ReportData {
  key: string;
  title: string;
  row_count: number;
  sheets: ReportSheet[];
}

export interface ReportFilters {
  species_id?: string;
  date_from?: string;
  date_to?: string;
  /** Days to look ahead, for a report of what is coming due. */
  within_days?: number;
}

export type ReportFileFormat = "csv" | "xlsx" | "pdf";

function reportQuery(filters: ReportFilters, extra: Record<string, string> = {}) {
  const query = new URLSearchParams();
  if (filters.species_id) query.set("species_id", filters.species_id);
  if (filters.date_from) query.set("date_from", filters.date_from);
  if (filters.date_to) query.set("date_to", filters.date_to);
  if (filters.within_days !== undefined) query.set("within_days", String(filters.within_days));
  for (const [k, v] of Object.entries(extra)) query.set(k, v);
  return query.toString();
}

export function getReports() {
  return apiClient.get<ReportInfo[]>(`${BASE}/reports`);
}

export function getReport(key: string, filters: ReportFilters) {
  return apiClient.get<ReportData>(`${BASE}/reports/${key}?${reportQuery(filters)}`);
}

/** The path `apiClient.getBlob` fetches for a download. A PDF opened in a
 *  tab asks for `inline`, which keeps the filename header off the response
 *  (download managers hijack a fetch that names a file). */
export function reportFilePath(
  key: string,
  filters: ReportFilters,
  format: ReportFileFormat,
  { inline = false }: { inline?: boolean } = {},
) {
  const extra: Record<string, string> = { format };
  if (inline) extra.inline = "true";
  return `${BASE}/reports/${key}?${reportQuery(filters, extra)}`;
}
