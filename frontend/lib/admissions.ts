/**
 * Admissions data layer: the settings of the application form, applications
 * and what may happen to them, their documents, enrolling, and the public
 * form's own calls. Mirrors `backend/app/api/v1/admissions/schemas.py`.
 *
 * One label map per enum (CB-17): lists, badges and messages use these,
 * never the raw value.
 */

import { apiClient } from "@/lib/api-client";
import type { Page, Ref } from "@/lib/school";

export type { Page, Ref } from "@/lib/school";

const BASE = "/admissions";

/** Query string from an object, dropping empty values. */
function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

/** Permission app; the screens sit in the School sidebar. */
export const ADMISSIONS_APP = "admissions";
/** Chatter model (audit trail) of an application. */
export const APPLICATION_RES_MODEL = "adm_applications";

/** Column lengths and bounds, for `maxLength`/`max` on inputs (CB-07, CB-10). */
export const ADM_LIMITS = {
  search: 200,
  namePart: 100,
  person: 255,
  phone: 32,
  email: 254,
  address: 255,
  city: 100,
  school: 200,
  notes: 5000,
  occupation: 128,
  intake: 100,
  instructions: 4000,
  declaration: 2000,
  docLabel: 120,
  decisionNote: 1000,
  studentNumber: 32,
  documentKinds: 8,
  notifyEmails: 10,
  documentsPerApplication: 12,
  fileBytes: 5 * 1024 * 1024,
  /** A date of birth further back than this is a mistyped year. */
  maxAgeYears: 30,
} as const;

/** What a document may be: a JPEG or PNG picture, or a PDF. */
export const DOCUMENT_ACCEPT = "image/jpeg,image/png,application/pdf";
export const DOCUMENT_MIMES = ["image/jpeg", "image/png", "application/pdf"];

/** Why a chosen file can't be sent, or null when it can (the server checks again). */
export function documentProblem(file: File): string | null {
  if (!DOCUMENT_MIMES.includes(file.type)) return "Choose a JPEG or PNG picture, or a PDF.";
  if (file.size > ADM_LIMITS.fileBytes) return `${file.name} is larger than 5 MB.`;
  if (file.size === 0) return "The file is empty.";
  return null;
}

// ── Enums and their labels ────────────────────────────────────────────────────

export const APPLICATION_STATUSES = [
  "submitted",
  "under_review",
  "offered",
  "waitlisted",
  "declined",
  "withdrawn",
  "enrolled",
] as const;
export type ApplicationStatus = (typeof APPLICATION_STATUSES)[number];

export const STATUS_LABELS: Record<ApplicationStatus, string> = {
  submitted: "Submitted",
  under_review: "Under review",
  offered: "Offered",
  waitlisted: "Waiting list",
  declined: "Declined",
  withdrawn: "Withdrawn",
  enrolled: "Enrolled",
};

/** Badge colours (Tailwind classes), one per status. */
export const STATUS_TONES: Record<ApplicationStatus, string> = {
  submitted: "bg-sky-500/10 text-sky-700 dark:text-sky-300 border-sky-500/25",
  under_review: "bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/25",
  offered: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/25",
  waitlisted: "bg-violet-500/10 text-violet-700 dark:text-violet-300 border-violet-500/25",
  declined: "bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-500/25",
  withdrawn: "bg-slate-500/10 text-slate-700 dark:text-slate-300 border-slate-500/25",
  enrolled: "bg-teal-500/10 text-teal-700 dark:text-teal-300 border-teal-500/25",
};

/** Statuses the family is emailed about when that notification is on. */
export const TOLD_TO_FAMILY: ApplicationStatus[] = ["offered", "waitlisted", "declined"];

export type ApplicationSource = "online" | "office";
export const SOURCE_LABELS: Record<ApplicationSource, string> = {
  online: "Online",
  office: "Entered by the office",
};

export type Gender = "male" | "female";
export const GENDER_LABELS: Record<Gender, string> = { male: "Male", female: "Female" };

export const RELATIONSHIPS = ["mother", "father", "guardian", "grandparent", "sibling", "other"] as const;
export type Relationship = (typeof RELATIONSHIPS)[number];
export const RELATIONSHIP_LABELS: Record<Relationship, string> = {
  mother: "Mother",
  father: "Father",
  guardian: "Guardian",
  grandparent: "Grandparent",
  sibling: "Sibling",
  other: "Other",
};

/** Verbs of the `admissions` permission app. */
export type AdmissionsVerb = "read" | "create" | "update" | "delete" | "decide" | "enrol" | "configure";

// ── Application fee (Phase 10) ────────────────────────────────────────────────

export type FeeState = "not_required" | "unpaid" | "paid" | "waived";
export const FEE_STATE_LABELS: Record<FeeState, string> = {
  not_required: "No fee",
  unpaid: "Unpaid",
  paid: "Paid",
  waived: "Waived",
};
export const FEE_STATES: FeeState[] = ["unpaid", "paid", "waived", "not_required"];

// ── Settings ──────────────────────────────────────────────────────────────────

export interface DocumentKind {
  key: string;
  label: string;
  required: boolean;
}

export interface AdmissionSettings {
  is_open: boolean;
  intake_label: string | null;
  academic_year: Ref | null;
  opens_on: string | null;
  closes_on: string | null;
  /** Empty means every active grade level. */
  grade_levels: Ref[];
  instructions: string | null;
  declaration: string | null;
  documents: DocumentKind[];
  notify_emails: string[];
  /** Whether a family could apply right now, and if not, why. */
  accepting: boolean;
  not_accepting_reason: string | null;
  /** The form's address on the company's site, when the site is switched on. */
  apply_url: string | null;
  /** Charged on applications sent from the website; null = no fee (Phase 10). */
  application_fee: number | null;
  fee_income_account: Ref | null;
  /** An unpaid fee keeps the application from review. */
  fee_before_review: boolean;
  /** The school takes payments online (Fees → Configuration → Online payments). */
  online_payments_ready: boolean;
}

export interface AdmissionSettingsInput {
  is_open: boolean;
  intake_label: string | null;
  academic_year_id: string | null;
  opens_on: string | null;
  closes_on: string | null;
  grade_level_ids: string[];
  instructions: string | null;
  declaration: string | null;
  /** `key` is kept for a document already saved, left out for a new one. */
  documents: { key?: string | null; label: string; required: boolean }[];
  notify_emails: string[];
  application_fee: string | null;
  fee_income_account_id: string | null;
  fee_before_review: boolean;
}

/** Shown on the form when the school has not written its own. */
export const DEFAULT_DECLARATION =
  "I confirm that the information given in this application is true and complete, and that I am the child's parent or legal guardian.";

export interface AdmissionOptions {
  grade_levels: Ref[];
  academic_years: Ref[];
  current_year_id: string | null;
  /** Income accounts an application fee can be booked to. */
  income_accounts: Ref[];
}

export interface ClassOption {
  id: string;
  name: string;
  academic_year: string;
  grade_level_id: string;
  /** Places left, or null when the class has no capacity set. */
  places_left: number | null;
}

export const waiveApplicationFee = (id: string, reason: string) =>
  apiClient.post<Application>(`${BASE}/applications/${id}/waive-fee`, { reason });
export const fetchSettings = () => apiClient.get<AdmissionSettings>(`${BASE}/settings`);
export const saveSettings = (body: AdmissionSettingsInput) => apiClient.put<AdmissionSettings>(`${BASE}/settings`, body);
export const fetchOptions = () => apiClient.get<AdmissionOptions>(`${BASE}/options`);
/** The application fees income account (4180), added when the chart has none. */
export const setupFeeAccount = () => apiClient.post<Ref>(`${BASE}/settings/fee-account`, {});
export const fetchClassOptions = (academicYearId?: string | null) =>
  apiClient.get<ClassOption[]>(`${BASE}/classes${qs({ academic_year_id: academicYearId })}`);

// ── Applications ──────────────────────────────────────────────────────────────

export interface Guardian {
  name: string;
  relationship: Relationship;
  phone: string | null;
  email: string | null;
  address: string | null;
  occupation: string | null;
}

export interface ApplicationListItem {
  id: string;
  reference: string;
  status: ApplicationStatus;
  source: ApplicationSource;
  child_name: string;
  date_of_birth: string;
  grade_level: Ref;
  intake_label: string | null;
  guardian_name: string | null;
  contact_email: string | null;
  contact_phone: string | null;
  document_count: number;
  created_at: string;
  status_changed_at: string | null;
  fee_state: FeeState;
  fee_amount: number | null;
}

export interface ApplicationDocument {
  id: string;
  doc_key: string;
  label: string;
  file_name: string;
  mime_type: string;
  size_bytes: number;
  created_at: string;
}

/** Someone with the same name and date of birth. */
export interface PossibleDuplicate {
  kind: "application" | "student";
  id: string;
  label: string;
  detail: string;
}

/** A status the application can move to next, and the verb that step needs. */
export interface NextStep {
  status: ApplicationStatus;
  label: string;
  verb: AdmissionsVerb;
  needs_note: boolean;
  /** Why the step can't be taken yet (an unpaid application fee). */
  blocked: string | null;
}

export interface Application extends ApplicationListItem {
  academic_year: Ref | null;
  first_name: string;
  middle_name: string | null;
  last_name: string;
  gender: Gender | null;
  previous_school: string | null;
  address: string | null;
  city: string | null;
  medical_notes: string | null;
  guardians: Guardian[];
  declared_by: string | null;
  declared_at: string | null;
  notes: string | null;
  /** What the family was told with the latest decision. */
  decision_note: string | null;
  decided_by: Ref | null;
  decided_at: string | null;
  /** The School student it became ("STU00012 Kofi Owusu"). */
  student: Ref | null;
  created_by: Ref | null;
  updated_at: string | null;
  documents: ApplicationDocument[];
  /** Documents the form asks for that this application does not have. */
  missing_documents: string[];
  possible_duplicates: PossibleDuplicate[];
  next_steps: NextStep[];
  /** False once enrolled: the record is then read-only. */
  editable: boolean;
  can_enrol: boolean;
  fee_paid_at: string | null;
  fee_waived_reason: string | null;
  fee_transaction_id: string | null;
  /** The online payment's reference. */
  fee_reference: string | null;
  can_waive_fee: boolean;
}

export interface GuardianInput {
  name: string;
  relationship: Relationship;
  phone: string | null;
  email: string | null;
  address: string | null;
  occupation: string | null;
}

export interface ApplicationInput {
  grade_level_id: string;
  first_name: string;
  middle_name: string | null;
  last_name: string;
  gender: Gender | null;
  date_of_birth: string;
  previous_school: string | null;
  address: string | null;
  city: string | null;
  medical_notes: string | null;
  /** One or two; the first is the one the school writes to. */
  guardians: GuardianInput[];
  notes?: string | null;
}

export interface ApplicationFilters {
  q?: string;
  status?: ApplicationStatus | "";
  grade_level_id?: string;
  source?: ApplicationSource | "";
  fee_state?: FeeState | "";
  sort?: string;
  page?: number;
  size?: number;
}

export interface StatusCount {
  status: ApplicationStatus;
  count: number;
}

export interface BulkFailure {
  id: string;
  label: string;
  reason: string;
}

/** `done` is how many were changed or deleted. */
export interface BulkResult {
  done: number;
  failed: BulkFailure[];
}

export interface EnrolInput {
  class_id: string | null;
  admission_date: string | null;
  /** Left empty, the next student number is drawn. */
  student_number: string | null;
}

export interface EnrolResult {
  application: Application;
  student: Ref;
  student_number: string;
  class_name: string | null;
  /** "Ama Owusu (new contact)", "Kofi Owusu (already a contact)", or why one could not be added. */
  guardians: string[];
  documents_moved: number;
}

export const fetchApplications = (filters: ApplicationFilters = {}) =>
  apiClient.get<Page<ApplicationListItem>>(`${BASE}/applications${qs(filters)}`);
export const fetchStatusCounts = () => apiClient.get<StatusCount[]>(`${BASE}/applications/counts`);
export const fetchApplication = (id: string) => apiClient.get<Application>(`${BASE}/applications/${id}`);
export const createApplication = (body: ApplicationInput) => apiClient.post<Application>(`${BASE}/applications`, body);
export const updateApplication = (id: string, body: Partial<ApplicationInput>) =>
  apiClient.patch<Application>(`${BASE}/applications/${id}`, body);
export const changeStatus = (id: string, status: ApplicationStatus, note?: string | null) =>
  apiClient.post<Application>(`${BASE}/applications/${id}/status`, { status, note: note || null });
export const bulkChangeStatus = (ids: string[], status: ApplicationStatus, note?: string | null) =>
  apiClient.post<BulkResult>(`${BASE}/applications/bulk-status`, { ids, status, note: note || null });
export const enrolApplication = (id: string, body: EnrolInput) =>
  apiClient.post<EnrolResult>(`${BASE}/applications/${id}/enrol`, body);
export const deleteApplication = (id: string) => apiClient.delete<void>(`${BASE}/applications/${id}`);
export const bulkDeleteApplications = (ids: string[]) =>
  apiClient.post<BulkResult>(`${BASE}/applications/bulk-delete`, { ids });

/** Add a document: one of the kinds the form asks for (`docKey`), or an extra one with its own `label`. */
export function uploadDocument(id: string, file: File, kind: { docKey?: string; label?: string }) {
  const form = new FormData();
  form.append("file", file);
  if (kind.docKey) form.append("doc_key", kind.docKey);
  if (kind.label) form.append("label", kind.label);
  return apiClient.postForm<Application>(`${BASE}/applications/${id}/documents`, form);
}
export const downloadDocument = (id: string, documentId: string) =>
  apiClient.getBlob(`${BASE}/applications/${id}/documents/${documentId}/download`);
export const deleteDocument = (id: string, documentId: string) =>
  apiClient.delete<Application>(`${BASE}/applications/${id}/documents/${documentId}`);

/** The steps of `application` the signed-in user holds the verb for. */
export function stepsFor(application: Pick<Application, "next_steps">, can: (verb: AdmissionsVerb) => boolean): NextStep[] {
  return application.next_steps.filter((step) => can(step.verb));
}

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

// ── The public form (no sign-in; called on the site's own address) ────────────

export interface PublicInfo {
  school: string;
  open: boolean;
  /** Why it is not open, in words for a family. */
  message: string | null;
  intake: string | null;
  opens_on: string | null;
  closes_on: string | null;
  instructions: string | null;
  declaration: string;
  grade_levels: Ref[];
  documents: DocumentKind[];
  max_file_mb: number;
  /** Proof the form was opened, and when; sent back with the application. */
  token: string;
  turnstile_site_key: string | null;
  /** The fee an application sent from the site is charged; null = no fee. */
  application_fee?: number | null;
  currency?: string | null;
  /** The fee can be paid online from the status page (else at the school). */
  fee_payable_online?: boolean;
}

export interface PublicApplicationInput extends Omit<ApplicationInput, "notes"> {
  declaration_accepted: boolean;
  /** The name typed under the declaration. */
  declared_by: string;
  token: string;
  /** The field people never see. */
  website: string | null;
  turnstile_token: string | null;
}

export interface PublicApplyResult {
  reference: string;
  child_name: string;
  /** Path on the site of the family's own status page. */
  status_path: string;
  emailed_to: string | null;
}

export interface PublicStatus {
  reference: string;
  child_name: string;
  grade_level: string;
  intake: string | null;
  status: ApplicationStatus;
  status_label: string;
  message: string;
  note: string | null;
  submitted_on: string;
  updated_on: string | null;
  /** The application fee, when one is charged (Phase 10). */
  fee: PublicFee | null;
}

export interface PublicFee {
  state: FeeState;
  amount: number;
  currency: string;
  can_pay_online: boolean;
  test_mode: boolean;
  payer_bears_charge: boolean;
  charge_percent: number;
  /** The payment the family just came back from. */
  payment: {
    reference: string;
    status: "pending" | "paid" | "failed" | "abandoned" | "problem";
    total: number;
    currency: string;
  } | null;
}

/** What the site's own server replies with when a call is refused. */
export interface PublicFailure {
  status: number;
  message: string;
  /** Messages by field: `first_name`, `guardians.0.email`, `doc_<key>`. */
  fields: Record<string, string>;
}

function failureOf(status: number, body: unknown): PublicFailure {
  const root = body && typeof body === "object" ? (body as Record<string, unknown>) : {};
  const detail = root.detail && typeof root.detail === "object" ? (root.detail as Record<string, unknown>) : root;
  const details = detail.details && typeof detail.details === "object" ? (detail.details as Record<string, unknown>) : detail;
  const fields = details.fields && typeof details.fields === "object" ? (details.fields as Record<string, string>) : {};
  const message =
    typeof detail.message === "string" ? detail.message : typeof root.detail === "string" ? root.detail : null;
  if (status === 429) {
    return { status, message: "Too many applications have been sent from here. Please try again in a few minutes.", fields: {} };
  }
  if (status === 413) return { status, message: "The files are too large to send together. Send smaller files.", fields: {} };
  return { status, message: message ?? "The application couldn't be sent. Please try again.", fields };
}

/** Send the public form: the application as JSON plus one file per document key. */
export async function sendPublicApplication(
  body: PublicApplicationInput,
  files: Record<string, File>,
): Promise<{ ok: true; result: PublicApplyResult } | { ok: false; failure: PublicFailure }> {
  const form = new FormData();
  form.append("payload", JSON.stringify(body));
  for (const [key, file] of Object.entries(files)) form.append(`doc_${key}`, file);
  try {
    const res = await fetch("/api/admissions/public/apply", { method: "POST", body: form });
    const data = await res.json().catch(() => null);
    if (res.ok) return { ok: true, result: data as PublicApplyResult };
    return { ok: false, failure: failureOf(res.status, data) };
  } catch {
    return {
      ok: false,
      failure: { status: 0, message: "The application couldn't be sent. Check your connection and try again.", fields: {} },
    };
  }
}
