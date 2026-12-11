/**
 * Document Management data layer — Word templates and the exports made from them.
 *
 * Types mirror `backend/app/api/v1/document_management/schemas.py` field for
 * field, `| null` included. Documents come back as Blobs: the Bearer token
 * lives in memory, not a cookie, so an authenticated download cannot be a
 * plain `<a href>`; `saveBlob` hands the bytes to the browser as a file.
 */

import { apiClient } from "@/lib/api-client";
import type { Page } from "@/lib/hr";

const BASE = "/document_management";

function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

// ── Templates ─────────────────────────────────────────────────────────────────

export type TemplateEntity = "study" | "deviation";

export const ENTITY_LABELS: Record<TemplateEntity, string> = {
  study: "Study",
  deviation: "Deviation",
};

export interface DocumentTemplate {
  id: string;
  entity: TemplateEntity;
  discriminator: string;
  discriminator_label: string;
  name: string;
  file_name: string;
  size_bytes: number;
  sha256: string;
  tags: string[];
  unknown_tags: string[];
  invalid_tags: string[];
  /** The Variables panel's answers: tag → field key, or "" to print nothing. */
  tag_map: Record<string, string>;
  /** Open tags the map does not answer (a template saved before mapping). */
  unresolved_tags: string[];
  sample_record_id: string | null;
  /** The record picked after the model, as the picker shows it. */
  sample_record: RecordOption | null;
  /** Matching tag → its field, as the file check gives it (single template). */
  known_fields?: Record<string, { key: string; label: string }>;
  uploaded_by_name: string | null;
  uploaded_at: string;
  created_at: string | null;
  updated_at: string | null;
}

/** A study or a deviation as the record pickers show it. */
export interface RecordOption {
  id: string;
  label: string;
  detail: string | null;
}

export interface TagCheck {
  entity: TemplateEntity;
  discriminator: string;
  discriminator_label: string;
  file_name: string;
  size_bytes: number;
  tags: string[];
  known: string[];
  unknown: string[];
  invalid: string[];
  /** Names looped over (`{% for x in name %}`): mapped only to a list. */
  loop_sources: string[];
  /** Open tag → the field it most likely means, preselected on the panel. */
  suggestions: Record<string, string>;
  /** Open tag → the text around its first use in the file. */
  snippets: Record<string, string>;
  /** Matching tag → the field it shows, numbered fields included; words a
   *  list fills for each item are left out. */
  known_fields: Record<string, { key: string; label: string }>;
  ok: boolean;
}

export type FieldKind = "text" | "rich" | "image" | "list" | "numbered";

export interface FieldInfo {
  key: string;
  label: string;
  kind: FieldKind;
}

export interface DiscriminatorInfo {
  entity: TemplateEntity;
  code: string;
  label: string;
  keys: string[];
  patterns: string[];
  html_keys: string[];
  image_keys: string[];
  list_keys: string[];
  note: string;
  /** What a variable can be mapped to, by label. */
  fields: FieldInfo[];
}

export interface SampleValues {
  record: RecordOption | null;
  values: Record<string, string>;
}

/** What each field of a document prints for one record (Manager only). */
export function fetchSampleValues(discriminator: string, recordId: string): Promise<SampleValues> {
  return apiClient.get<SampleValues>(
    `${BASE}/templates/sample${qs({ discriminator, record_id: recordId })}`,
  );
}

/** The tags the export cannot fill as written: unknown names, then tags that
 *  do not parse — what the Variables panel asks to be mapped. */
export function openTags(unknown: string[], invalid: string[]): string[] {
  return [...unknown, ...invalid.filter((t) => !unknown.includes(t))];
}

export interface Contract {
  discriminators: DiscriminatorInfo[];
}

export interface BulkActionResult {
  done: number;
  skipped: { id: string; reason: string }[];
}

export function fetchContract(): Promise<Contract> {
  return apiClient.get<Contract>(`${BASE}/templates/contract`);
}

export function fetchTemplates(params: { entity?: TemplateEntity | ""; page?: number; size?: number } = {}) {
  return apiClient.get<Page<DocumentTemplate>>(`${BASE}/templates${qs(params)}`);
}

export function fetchTemplate(id: string): Promise<DocumentTemplate> {
  return apiClient.get<DocumentTemplate>(`${BASE}/templates/${id}`);
}

function templateForm(input: {
  entity: TemplateEntity;
  discriminator: string;
  name?: string;
  file: File;
  tagMap?: Record<string, string>;
  sampleRecordId?: string | null;
}): FormData {
  const form = new FormData();
  form.set("entity", input.entity);
  form.set("discriminator", input.discriminator);
  if (input.name) form.set("name", input.name);
  form.set("file", input.file);
  if (input.tagMap) form.set("tag_map", JSON.stringify(input.tagMap));
  if (input.sampleRecordId) form.set("sample_record_id", input.sampleRecordId);
  return form;
}

/** Read a file's tags against the contract without saving it. */
export function checkTemplate(input: {
  entity: TemplateEntity;
  discriminator: string;
  file: File;
}): Promise<TagCheck> {
  return apiClient.postForm<TagCheck>(`${BASE}/templates/check`, templateForm(input));
}

/** Create a template (Odoo's Create). A kind that already has one is
 *  refused (409) with a message naming it; edit that one instead. */
export function createTemplate(input: {
  entity: TemplateEntity;
  discriminator: string;
  name?: string;
  file: File;
  tagMap?: Record<string, string>;
  sampleRecordId?: string | null;
}): Promise<DocumentTemplate> {
  return apiClient.postForm<DocumentTemplate>(`${BASE}/templates`, templateForm(input));
}

/** Edit a template from its form. Only what is passed changes; without a
 *  file the stored one is kept. */
export function updateTemplate(
  id: string,
  input: {
    name?: string;
    entity?: TemplateEntity;
    discriminator?: string;
    file?: File | null;
    tagMap?: Record<string, string>;
    /** null clears the record; undefined leaves it. */
    sampleRecordId?: string | null;
  },
): Promise<DocumentTemplate> {
  const form = new FormData();
  if (input.name !== undefined) form.set("name", input.name);
  if (input.entity) form.set("entity", input.entity);
  if (input.discriminator) form.set("discriminator", input.discriminator);
  if (input.file) form.set("file", input.file);
  if (input.tagMap) form.set("tag_map", JSON.stringify(input.tagMap));
  if (input.sampleRecordId !== undefined) form.set("sample_record_id", input.sampleRecordId ?? "");
  return apiClient.patchForm<DocumentTemplate>(`${BASE}/templates/${id}`, form);
}

// ── Odoo's form fields ↔ document kinds ───────────────────────────────────────
//
// Odoo's "Upload Word Template" form describes what a file is for with a model
// and three ticks: Change Order Template, Pharmacy Template, Is Deviation
// Report (+ Deviation Report Type). The backend stores one document kind
// instead. These two functions translate, so the form can look like Odoo's.

/** Odoo's "Select a Model" choices, under the names Odoo shows. */
export const MODEL_LABELS: Record<TemplateEntity, string> = {
  study: "Study",
  deviation: "Deviation Tracker",
};

/** Odoo's Deviation Report Type selection, in its order and with its labels. */
export const DEVIATION_REPORT_TYPES: { value: string; label: string }[] = [
  { value: "study_sop", label: "Study – SOP" },
  { value: "study_protocol", label: "Study – Protocol" },
  { value: "study_glp", label: "Study – GLP" },
  { value: "study_method", label: "Study – Method" },
  { value: "facility_sop", label: "Facility – SOP" },
  { value: "facility_protocol", label: "Facility – Protocol" },
  { value: "facility_glp", label: "Facility – GLP" },
  { value: "facility_method", label: "Facility – Method" },
];

export interface TemplateFormFields {
  model: TemplateEntity | "";
  isChangeOrder: boolean;
  isPharmacy: boolean;
  isDeviation: boolean;
  deviationReportType: string;
}

export const EMPTY_TEMPLATE_FIELDS: TemplateFormFields = {
  model: "",
  isChangeOrder: false,
  isPharmacy: false,
  isDeviation: false,
  deviationReportType: "",
};

export function fieldsFromKind(entity: TemplateEntity, discriminator: string): TemplateFormFields {
  return {
    model: entity,
    isChangeOrder: discriminator === "change_order",
    isPharmacy: discriminator === "formulation_sheet",
    isDeviation: discriminator.startsWith("deviation_"),
    deviationReportType: discriminator.startsWith("deviation_")
      ? discriminator.slice("deviation_".length)
      : "",
  };
}

/** The document kind the ticks describe, or the reason they describe none.
 *  Odoo accepted any combination; a Study template with neither box ticked
 *  went to a generic route that only ever worked for one study type, and was
 *  dropped in the rebuild. */
export function kindFromFields(
  fields: TemplateFormFields,
): { entity: TemplateEntity; discriminator: string } | { error: string } {
  if (!fields.model) return { error: "Select a model." };
  if (fields.model === "study") {
    if (fields.isDeviation) {
      return { error: "Deviation reports belong to the Deviation Tracker model." };
    }
    if (fields.isChangeOrder) return { entity: "study", discriminator: "change_order" };
    if (fields.isPharmacy) return { entity: "study", discriminator: "formulation_sheet" };
    return { error: "Tick Change Order Template or Pharmacy Template." };
  }
  if (fields.isChangeOrder || fields.isPharmacy) {
    return { error: "Change Order and Pharmacy templates belong to the Study model." };
  }

  if (!fields.isDeviation) return { error: "Tick Is Deviation Report." };
  if (!fields.deviationReportType) return { error: "Choose the Deviation Report Type." };
  return { entity: "deviation", discriminator: `deviation_${fields.deviationReportType}` };
}

export function deleteTemplate(id: string): Promise<void> {
  return apiClient.delete<void>(`${BASE}/templates/${id}`);
}

export function bulkDeleteTemplates(ids: string[]): Promise<BulkActionResult> {
  return apiClient.post<BulkActionResult>(`${BASE}/templates/bulk/delete`, { ids });
}

export function fetchTemplateFile(id: string): Promise<Blob> {
  return apiClient.getBlob(`${BASE}/templates/${id}/download`);
}

// ── Lookups (served by this module under its own read right) ─────────────────

export interface StudyOption {
  id: string;
  study_number: string | null;
  title: string;
}

export interface DeviationOption {
  id: string;
  deviation_number: string;
  state: string;
  classification: string | null;
  secondary_classification: string | null;
  discriminator: string | null;
  label: string | null;
}

export function lookupStudies(q: string, limit = 20): Promise<StudyOption[]> {
  return apiClient.get<StudyOption[]>(`${BASE}/lookups/studies${qs({ q, limit })}`);
}

export function lookupDeviations(q: string, limit = 20): Promise<DeviationOption[]> {
  return apiClient.get<DeviationOption[]>(`${BASE}/lookups/deviations${qs({ q, limit })}`);
}

// ── Exports ───────────────────────────────────────────────────────────────────

export interface TemplateState {
  discriminator: string;
  label: string;
  uploaded: boolean;
  /** Uploaded, and every variable matched or mapped. */
  ready: boolean;
  /** Ready, and this study is the template's Record: the study page shows
   *  this document's export button. */
  on_record: boolean;
}

export interface StudyExportSummary {
  study_id: string;
  study_number: string | null;
  title: string;
  sponsor_name: string | null;
  order_number: string | null;
  approved_change_orders: number;
  draft_change_orders: number;
  test_articles: number;
  reagents: number;
  templates: TemplateState[];
}

export interface SignatureState {
  meaning: string;
  label: string;
  signed: boolean;
  signed_at: string | null;
  signer_name: string | null;
  has_image: boolean;
}

export interface DeviationExportSummary {
  deviation_id: string;
  deviation_number: string;
  state: string;
  discriminator: string | null;
  label: string | null;
  template_uploaded: boolean;
  /** Uploaded, and every variable matched or mapped. */
  template_ready: boolean;
  /** Ready, and this deviation is the template's Record: the deviation page
   *  shows "Export Deviation To Word". */
  template_on_record: boolean;
  signatures: SignatureState[];
}

/** The Deviation Tracker's own names for its states, so the Exports card reads
 *  "Author Signed" as the deviation page does, not the stored "author_signed". */
export const DEVIATION_STATE_LABELS: Record<string, string> = {
  draft: "Draft",
  in_progress: "In Progress",
  reviewed: "Reviewed",
  author_signed: "Author Signed",
  completed: "Completed",
  cancelled: "Cancelled",
};

export function deviationStateLabel(state: string): string {
  return DEVIATION_STATE_LABELS[state] ?? state.replace(/_/g, " ");
}

export function fetchStudyExportSummary(studyId: string): Promise<StudyExportSummary> {
  return apiClient.get<StudyExportSummary>(`${BASE}/exports/studies/${studyId}`);
}

export function fetchDeviationExportSummary(deviationId: string): Promise<DeviationExportSummary> {
  return apiClient.get<DeviationExportSummary>(`${BASE}/exports/deviations/${deviationId}`);
}

/** Every export comes as the Word file or that same file as a PDF. */
export type ExportFormat = "docx" | "pdf";

export function exportChangeOrder(studyId: string, msaDate?: string, format: ExportFormat = "docx"): Promise<Blob> {
  return apiClient.getBlob(`${BASE}/exports/studies/${studyId}/change-order${qs({ msa_date: msaDate, format })}`);
}

export function exportFormulationSheet(studyId: string, format: ExportFormat = "docx"): Promise<Blob> {
  return apiClient.getBlob(`${BASE}/exports/studies/${studyId}/formulation-sheet${qs({ format })}`);
}

export function exportDeviationReport(deviationId: string, format: ExportFormat = "docx"): Promise<Blob> {
  return apiClient.getBlob(`${BASE}/exports/deviations/${deviationId}/report${qs({ format })}`);
}

/** Hand a fetched document to the browser as a download. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  // Let the click start before the URL is revoked.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** The file name the server would give: study or deviation number plus the kind. */
export function documentFileName(stem: string | null | undefined, kind: string, format: ExportFormat = "docx"): string {
  const cleaned = `${stem || "document"} ${kind}`.replace(/–/g, "-").replace(/[^A-Za-z0-9 ._()-]+/g, "_").trim();
  return `${cleaned}.${format}`;
}

export function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(0)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}
