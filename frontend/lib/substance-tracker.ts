/**
 * Substance Tracker data layer.
 *
 * Its own module, its own API prefix, its own permission app — matching the
 * backend, and matching the legacy system, where `substance_tracker` was a
 * separate Odoo module that merely declared `depends: ['study_tracker']`.
 *
 * The only thing crossing the boundary is `study_id`: material can be allocated
 * to a study, and the Projects detail page links across. Nothing in Study
 * Radar's data layer imports from here.
 */

import { apiClient } from "@/lib/api-client";

const BASE = "/substance_tracker";

/** Build a query string, dropping empty values so the URL stays readable. */
function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

/** A pick list this module owns. Projects has its own, for study design. */
export type ReferenceDomain =
  | "unit"
  | "container"
  | "storage_location"
  | "storage_condition"
  | "storage_option"
  | "receipt_condition"
  | "fate"
  | "controlled_substance_name";

export interface ReferenceValue {
  id: string;
  domain: string;
  /** Stable identifier. All logic keys on this, never on `label`. */
  code: string;
  label: string;
  sequence: number;
  is_active: boolean;
  /** Used today only by the `container` domain — copied onto a substance's
   *  own `container_description` when that container is picked. */
  description: string | null;
  extra: Record<string, unknown>;
}

export function fetchReferenceValues(
  params: { domain?: ReferenceDomain; include_inactive?: boolean; q?: string } = {},
) {
  return apiClient.get<ReferenceValue[]>(`${BASE}/reference-values${qs(params)}`);
}

export interface ReferenceValueCreateInput {
  domain: ReferenceDomain;
  code: string;
  label: string;
  sequence?: number;
  is_active?: boolean;
  description?: string | null;
  extra?: Record<string, unknown>;
}

export type ReferenceValueUpdateInput = Partial<
  Pick<
    ReferenceValueCreateInput,
    "label" | "sequence" | "is_active" | "description" | "extra"
  >
>;

export function createReferenceValue(data: ReferenceValueCreateInput) {
  return apiClient.post<ReferenceValue>(`${BASE}/reference-values`, data);
}

export function updateReferenceValue(id: string, data: ReferenceValueUpdateInput) {
  return apiClient.patch<ReferenceValue>(`${BASE}/reference-values/${id}`, data);
}

export function deleteReferenceValue(id: string) {
  return apiClient.delete<void>(`${BASE}/reference-values/${id}`);
}

//
// One set of types for what the legacy `substance_tracker` module split across
// four near-identical entities. Only the numbering prefix and the controlled
// extras actually differ, so `kind` carries the difference.

export type SubstanceKind =
  | "test_article"
  | "reagent"
  | "controlled"
  | "veterinary";

/** DEA schedules. Controlled substances only — nothing else may carry one. */
export type DeaSchedule = "i" | "ii" | "iii" | "iv" | "v";

export interface SubstanceConcentration {
  id: string;
  substance_id: string;
  value: string;
  unit_id: string;
}

/**
 * What the usage log says is left.
 *
 * Computed on read from the ledger, never stored. The legacy field was stored
 * AND depended on the study link, so material drawn for work belonging to no
 * study was invisible to it.
 */
export interface CustodyBalance {
  amount_received: string;
  total_removed: string;
  amount_remaining: string;
  /** Containers currently out on the bench. */
  open_checkouts: number;
  /** More has left the container than ever entered it. Shown, never hidden. */
  is_overdrawn: boolean;
}

export interface SubstanceListItem {
  id: string;
  kind: SubstanceKind;
  number: string;
  barcode: string;
  name: string | null;
  name_ref_id: string | null;
  dea_schedule: DeaSchedule | null;
  batch_lot_number: string | null;
  date_received: string | null;
  expiration_date: string | null;
  storage_location_id: string | null;
  is_active: boolean;
  version: number;
}

export interface Substance extends SubstanceListItem {
  /** How wide the printed label renders, as a percentage of its slot (1-100). */
  barcode_print_size: number;
  manufacturer_id: string | null;
  client_id: string | null;
  catalog_number: string | null;
  /** When the substance was last re-tested (e.g. a stability/potency
   *  re-check for material held past its original test date). */
  retested_date: string | null;
  amount_received: string | null;
  amount_received_unit_id: string | null;
  substance_and_container_weight: string | null;
  container_weight_unit_id: string | null;
  container_id: string | null;
  container_description: string | null;
  receipt_condition_id: string | null;
  storage_condition_id: string | null;
  fate_id: string | null;
  is_radiolabeled: boolean;
  isotope: string | null;
  specific_activity: string | null;
  test_article_concentration: string | null;
  /** FKs into `maintenance`'s equipment register -- the balance this
   *  substance is normally weighed on, independent of any one checkout
   *  (see `SubstanceUsage.balance_used_equipment_id` for a per-checkout one). */
  balance_used_equipment_id: string | null;
  physical_characterization: string | null;
  expiration_based_on: string | null;
  final_disposition: string | null;
  is_exclude_from_mss: boolean;
  comments: string | null;

  storage_option_ids: string[];
  study_ids: string[];
  concentrations: SubstanceConcentration[];
  balance: CustodyBalance | null;
}

export interface SubstanceCreateInput {
  kind: SubstanceKind;
  /** Blank/omitted auto-generates a checked, unique EAN-13 — the same thing
   *  leaving it out always did. Supply one to use it instead. */
  barcode?: string | null;
  /** How wide the printed label renders, as a percentage of its slot (1-100).
   *  Defaults to 100 server-side when omitted. */
  barcode_print_size?: number;
  name?: string | null;
  /** Controlled substances pick from the curated list instead of typing. */
  name_ref_id?: string | null;
  dea_schedule?: DeaSchedule | null;
  retested_date?: string | null;
  amount_received?: string | null;
  amount_received_unit_id?: string | null;
  batch_lot_number?: string | null;
  catalog_number?: string | null;
  container_id?: string | null;
  /** Copied in from the chosen container's own `description` when it's
   *  picked (still editable afterward) — see `ReferenceValue.description`. */
  container_description?: string | null;
  storage_condition_id?: string | null;
  storage_location_id?: string | null;
  receipt_condition_id?: string | null;
  date_received?: string | null;
  expiration_date?: string | null;
  storage_option_ids?: string[];
  study_ids?: string[];
  /** FKs into `maintenance`'s equipment register. */
  balance_used_equipment_id?: string | null;
}

export type SubstanceUpdateInput = Partial<Omit<SubstanceCreateInput, "kind">> & {
  fate_id?: string | null;
  final_disposition?: string | null;
  is_active?: boolean;
  expected_version?: number;
};

export interface SubstanceUsage {
  id: string;
  substance_id: string;
  study_id: string | null;
  study_number: string | null;
  datetime_out: string;
  starting_weight: string;
  /** Null while the container is still out — a distinct, reportable state. */
  ending_weight: string | null;
  datetime_in: string | null;
  performed_by_user_id: string;
  /** FKs into `maintenance`'s equipment register -- the balance this
   *  particular checkout was weighed on. */
  balance_used_equipment_id: string | null;
  notes: string | null;
  amount_removed: string;
  is_open: boolean;
}

export interface SubstanceUsageCreateInput {
  study_id?: string | null;
  study_number?: string | null;
  datetime_out: string;
  starting_weight: string;
  ending_weight?: string | null;
  datetime_in?: string | null;
  balance_used_equipment_id?: string | null;
  notes?: string | null;
}

export interface SubstanceLabel {
  substance_id: string;
  number: string;
  name: string;
  barcode: string;
  /** False for migrated records carrying the legacy generator's bad barcodes. */
  barcode_is_valid: boolean;
  barcode_print_size: number;
  batch_lot_number: string | null;
  expiration_date: string | null;
}

export interface SubstanceListParams {
  kind?: SubstanceKind;
  q?: string;
  study_id?: string;
  storage_location_id?: string;
  expiring_before?: string;
  disposed?: boolean;
  include_inactive?: boolean;
  /** A column key (see `SUBSTANCE_SORT_FIELDS`), optionally "-"-prefixed for
   *  descending — the same convention `chem_inventory`'s own `sort` uses. */
  sort?: string;
  page?: number;
  size?: number;
}

/** Backend `SUBSTANCE_SORT_COLUMNS` keys, label-ordered for the "Sort by"
 *  dropdown — kept in sync by hand since the set rarely changes. */
export const SUBSTANCE_SORT_FIELDS: { value: string; label: string }[] = [
  { value: "kind", label: "Register" },
  { value: "number", label: "Number" },
  { value: "name", label: "Name" },
  { value: "dea_schedule", label: "DEA Schedule" },
  { value: "batch_lot_number", label: "Batch/Lot Number" },
  { value: "catalog_number", label: "Catalog Number" },
  { value: "date_received", label: "Date Received" },
  { value: "expiration_date", label: "Expiration Date" },
  { value: "created_at", label: "Date Entered" },
];

export interface Page<T> {
  items: T[];
  total: number;
  pages: number;
  page: number;
  size: number;
}

export function fetchSubstances(
  params: SubstanceListParams = {},
): Promise<Page<SubstanceListItem>> {
  return apiClient.get<Page<SubstanceListItem>>(`${BASE}/substances${qs(params)}`);
}

/** One study in the substance forms' study picker. */
export interface StudyLookup {
  id: string;
  study_number: string | null;
  title: string;
}

/** Studies to link a substance to, by number or title; or, with `ids`, exactly
 *  those studies, to name the links a substance already has. Served under this
 *  app's own read right, so a Pharmacy user needs no Projects role. */
export function lookupStudies(params: { q?: string; ids?: string[] } = {}): Promise<StudyLookup[]> {
  const search = new URLSearchParams();
  if (params.q) search.set("q", params.q);
  for (const id of params.ids ?? []) search.append("ids", id);
  return apiClient.get<StudyLookup[]>(`${BASE}/lookups/studies?${search.toString()}`);
}

export function fetchSubstance(id: string) {
  return apiClient.get<Substance>(`${BASE}/substances/${id}`);
}

/** Resolve a scanned barcode. 404s when nothing carries it. */
export function scanSubstance(barcode: string) {
  return apiClient.get<Substance>(`${BASE}/substances/scan${qs({ barcode })}`);
}

export function createSubstance(data: SubstanceCreateInput) {
  return apiClient.post<Substance>(`${BASE}/substances`, data);
}

export function updateSubstance(id: string, data: SubstanceUpdateInput) {
  return apiClient.patch<Substance>(`${BASE}/substances/${id}`, data);
}

export function deleteSubstance(id: string, reason: string) {
  return apiClient.delete<void>(`${BASE}/substances/${id}${qs({ reason })}`);
}

export function bulkDeleteSubstances(ids: string[], reason: string) {
  return apiClient.post<{ deleted: number }>(`${BASE}/substances/bulk-delete`, {
    ids,
    reason,
  });
}

/** Retire a substance without being able to destroy it. Idempotent. */
export function archiveSubstance(id: string) {
  return apiClient.post<Substance>(`${BASE}/substances/${id}/archive`, {});
}

export function unarchiveSubstance(id: string) {
  return apiClient.post<Substance>(`${BASE}/substances/${id}/unarchive`, {});
}

export function fetchCustodyRecords(id: string, openOnly = false) {
  return apiClient.get<SubstanceUsage[]>(
    `${BASE}/substances/${id}/custody${qs({ open_only: openOnly || undefined })}`,
  );
}

export function fetchCustodyBalance(id: string) {
  return apiClient.get<CustodyBalance>(`${BASE}/substances/${id}/balance`);
}

export function recordCustody(id: string, data: SubstanceUsageCreateInput) {
  return apiClient.post<SubstanceUsage>(`${BASE}/substances/${id}/custody`, data);
}

/** Close out a checkout, or correct one. There is no delete, by design. */
export function updateCustodyRecord(
  id: string,
  usageId: string,
  data: Partial<SubstanceUsageCreateInput>,
) {
  return apiClient.patch<SubstanceUsage>(
    `${BASE}/substances/${id}/custody/${usageId}`,
    data,
  );
}

export function fetchSubstanceLabel(id: string) {
  return apiClient.get<SubstanceLabel>(`${BASE}/substances/${id}/label`);
}

/** The printed label as a PDF — one barcode, same data as `fetchSubstanceLabel`. */
export function fetchSubstanceLabelBlob(
  id: string,
  fmt: "a4" | "ql800" = "a4",
): Promise<Blob> {
  return apiClient.getBlob(`${BASE}/substances/${id}/label/pdf?fmt=${fmt}`);
}

/** A label sheet for several selected substances at once. */
export function fetchSubstanceLabelsBulkBlob(
  ids: string[],
  fmt: "a4" | "ql800" = "a4",
): Promise<Blob> {
  return apiClient.postBlob(`${BASE}/substances/labels/pdf`, { ids, fmt });
}

// ── Bulk import ───────────────────────────────────────────────────────────────

/** What the import does, or did, with one row of the file. */
export interface SubstanceImportRow {
  row: number;
  /** "create" or "error" (left out; the messages say why). A substance's
   *  number is server-assigned, so there is no "skip" (reference-exists) case. */
  action: "create" | "error";
  kind: string | null;
  name: string | null;
  batch_lot_number: string | null;
  messages: string[];
  /** Set once imported. */
  substance_id: string | null;
}

/** The preview, or the import's result — one shape for both. */
export interface SubstanceImportResult {
  imported: boolean;
  total_rows: number;
  to_create: number;
  to_skip: number;
  errors: number;
  /** Storage/container/unit labels the file gives that match nothing — that
   *  field is left blank on import. */
  unknown_reference_values: string[];
  ignored_columns: string[];
  rows: SubstanceImportRow[];
}

export function fetchSubstanceImportTemplate(): Promise<Blob> {
  return apiClient.getBlob(`${BASE}/substances/import/template`);
}

function importForm(file: File): FormData {
  const form = new FormData();
  form.append("file", file);
  return form;
}

/** Check a file and say what importing it would do. Writes nothing. */
export function previewSubstanceImport(file: File): Promise<SubstanceImportResult> {
  return apiClient.postForm<SubstanceImportResult>(
    `${BASE}/substances/import/preview`,
    importForm(file),
  );
}

/** Import the file's good rows; failing rows are left out. */
export function importSubstances(file: File): Promise<SubstanceImportResult> {
  return apiClient.postForm<SubstanceImportResult>(
    `${BASE}/substances/import`,
    importForm(file),
  );
}

/** The four registers, in the order the navigation lists them. */
export const SUBSTANCE_KINDS: { kind: SubstanceKind; label: string }[] = [
  { kind: "test_article", label: "Test Articles" },
  { kind: "reagent", label: "Reagents" },
  { kind: "controlled", label: "Controlled Substances" },
  { kind: "veterinary", label: "Veterinary Medicines" },
];

export const SUBSTANCE_KIND_LABELS: Record<SubstanceKind, string> = {
  test_article: "Test Article",
  reagent: "Reagent",
  controlled: "Controlled Substance",
  veterinary: "Veterinary Medicine",
};

export const DEA_SCHEDULE_LABELS: Record<DeaSchedule, string> = {
  i: "Schedule I",
  ii: "Schedule II",
  iii: "Schedule III",
  iv: "Schedule IV",
  v: "Schedule V",
};
