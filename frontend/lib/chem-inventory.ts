/**
 * Chemical Inventory data layer.
 *
 * A single-model, simplified sibling of Substance Tracker: one `Chemical`
 * register plus five small pick-lists this module owns outright (fate,
 * storage condition, storage option, receipt condition, container). Storage
 * location and unit are not duplicated here — both FKs point at Substance
 * Tracker's shared `st_reference_value` table, so those two dropdowns are
 * populated from `lib/substance-tracker.ts`'s `fetchReferenceValues`
 * (`domain: "storage_location"` / `"unit"`), not from anything in this file.
 */

import { apiClient } from "@/lib/api-client";

const BASE = "/chem_inventory";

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

// ── Lookups (this module's own five) ────────────────────────────────────────

export interface LookupValue {
  id: string;
  name: string;
}

export interface LookupCreateInput {
  name: string;
}

export type LookupUpdateInput = Partial<LookupCreateInput>;

export interface ContainerValue extends LookupValue {
  description: string | null;
  container_weight: string | null;
  container_weight_unit_id: string | null;
}

export interface ContainerCreateInput extends LookupCreateInput {
  description?: string | null;
  container_weight?: string | null;
  container_weight_unit_id?: string | null;
}

export type ContainerUpdateInput = Partial<ContainerCreateInput>;

/** The five lookup endpoint stems, keyed to how `lib`/config pages name them. */
export const LOOKUP_ENDPOINTS = {
  fate: "fates",
  storage_condition: "storage-conditions",
  storage_option: "storage-options",
  receipt_condition: "receipt-conditions",
  container: "containers",
} as const;

export type LookupKind = keyof typeof LOOKUP_ENDPOINTS;

export function fetchLookup(kind: LookupKind) {
  return apiClient.get<LookupValue[]>(`${BASE}/${LOOKUP_ENDPOINTS[kind]}`);
}

export function createLookup(kind: LookupKind, data: LookupCreateInput) {
  return apiClient.post<LookupValue>(`${BASE}/${LOOKUP_ENDPOINTS[kind]}`, data);
}

export function updateLookup(kind: LookupKind, id: string, data: LookupUpdateInput) {
  return apiClient.patch<LookupValue>(`${BASE}/${LOOKUP_ENDPOINTS[kind]}/${id}`, data);
}

export function deleteLookup(kind: LookupKind, id: string) {
  return apiClient.delete<void>(`${BASE}/${LOOKUP_ENDPOINTS[kind]}/${id}`);
}

export function bulkDeleteLookup(kind: LookupKind, ids: string[]) {
  return apiClient.post<{ deleted: number }>(
    `${BASE}/${LOOKUP_ENDPOINTS[kind]}/bulk-delete`,
    { ids },
  );
}

export function fetchContainers() {
  return apiClient.get<ContainerValue[]>(`${BASE}/containers`);
}

export function createContainer(data: ContainerCreateInput) {
  return apiClient.post<ContainerValue>(`${BASE}/containers`, data);
}

export function updateContainer(id: string, data: ContainerUpdateInput) {
  return apiClient.patch<ContainerValue>(`${BASE}/containers/${id}`, data);
}

// ── Safety information ───────────────────────────────────────────────────────

export const SAFETY_FIELDS = [
  "hazardous_to_health",
  "seriously_harmful",
  "environmentally_hazardous",
  "corrosive",
  "flammable",
  "gas_under_pressure",
  "explosive",
  "oxidizing",
  "toxic",
  "radioactive",
  "drug",
  "drug_precursor",
  "controlled_substance",
] as const;

export type SafetyField = (typeof SAFETY_FIELDS)[number];

export const SAFETY_FIELD_LABELS: Record<SafetyField, string> = {
  hazardous_to_health: "Hazardous to Health",
  seriously_harmful: "Seriously Harmful",
  environmentally_hazardous: "Environmentally Hazardous",
  corrosive: "Corrosive",
  flammable: "Flammable",
  gas_under_pressure: "Gas Under Pressure",
  explosive: "Explosive",
  oxidizing: "Oxidizing",
  toxic: "Toxic",
  radioactive: "Radioactive",
  drug: "Drug",
  drug_precursor: "Drug Precursor",
  controlled_substance: "Controlled Substance",
};

export type SafetyFlags = Record<SafetyField, boolean>;

// ── Chemicals ────────────────────────────────────────────────────────────────

export interface ChemicalListItem {
  id: string;
  chemical_number: string;
  name: string;
  barcode: string;
  date_open_start: string | null;
  date_received: string | null;
  department: string | null;
  active: boolean;
  version: number;
  created_at: string;
  /** "DD-Mon-YY" reading of `created_at`, computed server-side. */
  entered_date: string;
}

export interface Chemical extends ChemicalListItem, SafetyFlags {
  barcode_print_size: number;
  user_id: string | null;
  manufacturer_id: string | null;
  client_id: string | null;

  batch_lot_number: string | null;
  expiration_date: string | null;
  expiration_based_on: string | null;

  amount_received: string | null;
  amount_received_unit_id: string | null;
  chemical_and_container_weight: string | null;
  chemical_and_container_weight_unit_id: string | null;
  chemical_concentration: string | null;
  test_article_concentration: string | null;

  /** FKs into `maintenance`'s equipment register. */
  balance_used_equipment_id: string | null;

  physical_characterization: string | null;
  final_disposition: string | null;

  fate_id: string | null;
  storage_condition_id: string | null;
  storage_location_id: string | null;
  receipt_condition_id: string | null;
  container_id: string | null;
  container_description: string | null;

  comments: string | null;
  is_exclude_from_mss: boolean;

  storage_option_ids: string[];
}

export interface ChemicalCreateInput extends Partial<SafetyFlags> {
  name: string;
  /** Blank/omitted auto-generates a checked, unique barcode. */
  barcode?: string | null;
  barcode_print_size?: number;

  user_id?: string | null;
  department?: string | null;
  manufacturer_id?: string | null;
  client_id?: string | null;

  batch_lot_number?: string | null;
  date_open_start?: string | null;
  date_received?: string | null;
  expiration_date?: string | null;
  expiration_based_on?: string | null;

  amount_received?: string | null;
  amount_received_unit_id?: string | null;
  chemical_and_container_weight?: string | null;
  chemical_and_container_weight_unit_id?: string | null;
  chemical_concentration?: string | null;
  test_article_concentration?: string | null;
  balance_used_equipment_id?: string | null;

  physical_characterization?: string | null;
  final_disposition?: string | null;

  fate_id?: string | null;
  /** Required — the register's own two required-on-create fields. */
  storage_condition_id: string;
  storage_location_id: string;
  receipt_condition_id?: string | null;
  container_id?: string | null;
  container_description?: string | null;

  comments?: string | null;
  is_exclude_from_mss?: boolean;

  /** Required — at least one. */
  storage_option_ids: string[];
}

export type ChemicalUpdateInput = Partial<
  Omit<ChemicalCreateInput, "storage_condition_id" | "storage_location_id">
> & {
  storage_condition_id?: string | null;
  storage_location_id?: string | null;
  active?: boolean;
  expected_version?: number;
};

export interface ChemicalListParams {
  q?: string;
  /** Defaults to true server-side — omit both to see only active rows. */
  active?: boolean;
  /** A column key (see `CHEMICAL_SORT_FIELDS`), optionally "-"-prefixed for
   *  descending — the same convention `products`' own `sort` param uses. */
  sort?: string;
  page?: number;
  size?: number;
}

/** Backend `CHEMICAL_SORT_COLUMNS` keys, label-ordered for the "Sort by"
 *  dropdown — kept in sync by hand since the set rarely changes. */
export const CHEMICAL_SORT_FIELDS: { value: string; label: string }[] = [
  { value: "date_received", label: "Date Received" },
  { value: "created_at", label: "Date Entered" },
  { value: "name", label: "Name" },
  { value: "chemical_number", label: "Chemical Number" },
  { value: "department", label: "Department" },
  { value: "expiration_date", label: "Expiration Date" },
  { value: "amount_received", label: "Amount Received" },
  { value: "active", label: "Active Status" },
];

export interface Page<T> {
  items: T[];
  total: number;
  pages: number;
  page: number;
  size: number;
}

export function fetchChemicals(
  params: ChemicalListParams = {},
): Promise<Page<ChemicalListItem>> {
  return apiClient.get<Page<ChemicalListItem>>(`${BASE}/chemicals${qs(params)}`);
}

export function fetchChemical(id: string) {
  return apiClient.get<Chemical>(`${BASE}/chemicals/${id}`);
}

export function createChemical(data: ChemicalCreateInput) {
  return apiClient.post<Chemical>(`${BASE}/chemicals`, data);
}

export function updateChemical(id: string, data: ChemicalUpdateInput) {
  return apiClient.patch<Chemical>(`${BASE}/chemicals/${id}`, data);
}

export function deleteChemical(id: string) {
  return apiClient.delete<void>(`${BASE}/chemicals/${id}`);
}

export function bulkDeleteChemicals(ids: string[]) {
  return apiClient.post<{ deleted: number }>(`${BASE}/chemicals/bulk-delete`, { ids });
}

/** Retire a chemical without being able to destroy it. Idempotent. */
export function archiveChemical(id: string) {
  return apiClient.post<Chemical>(`${BASE}/chemicals/${id}/archive`, {});
}

export function unarchiveChemical(id: string) {
  return apiClient.post<Chemical>(`${BASE}/chemicals/${id}/unarchive`, {});
}

/** A barcode label sheet for one or more selected chemicals. */
export function fetchChemicalLabelsBlob(
  ids: string[],
  fmt: "a4" | "ql800" = "a4",
): Promise<Blob> {
  return apiClient.postBlob(`${BASE}/chemicals/barcode-labels`, { ids, fmt });
}

// ── Reports ──────────────────────────────────────────────────────────────────

/** The chemical register, printed — same filters as the list page itself. */
export function fetchChemicalListReportBlob(
  params: { q?: string; active?: boolean; sort?: string } = {},
): Promise<Blob> {
  return apiClient.getBlob(`${BASE}/reports/chemical-list${qs(params)}`);
}

// ── Bulk import ───────────────────────────────────────────────────────────────

/** What the import does, or did, with one row of the file. */
export interface ChemicalImportRow {
  row: number;
  /** "create" or "error" (left out; the messages say why). A chemical's
   *  number and barcode are both server-assigned, so there is no "skip"
   *  (reference-exists) case. */
  action: "create" | "error";
  name: string | null;
  messages: string[];
  /** Set once imported. */
  chemical_id: string | null;
}

/** The preview, or the import's result — one shape for both. */
export interface ChemicalImportResult {
  imported: boolean;
  total_rows: number;
  to_create: number;
  errors: number;
  /** Storage location/unit labels the file gives that match nothing — that
   *  field is left blank on import, not an error. */
  unknown_lookup_values: string[];
  ignored_columns: string[];
  rows: ChemicalImportRow[];
}

export function fetchChemicalImportTemplate(): Promise<Blob> {
  return apiClient.getBlob(`${BASE}/chemicals/import/template`);
}

function importForm(file: File): FormData {
  const form = new FormData();
  form.append("file", file);
  return form;
}

/** Check a file and say what importing it would do. Writes nothing. */
export function previewChemicalImport(file: File): Promise<ChemicalImportResult> {
  return apiClient.postForm<ChemicalImportResult>(
    `${BASE}/chemicals/import/preview`,
    importForm(file),
  );
}

/** Import the file's good rows; failing rows are left out. */
export function importChemicals(file: File): Promise<ChemicalImportResult> {
  return apiClient.postForm<ChemicalImportResult>(
    `${BASE}/chemicals/import/confirm`,
    importForm(file),
  );
}
