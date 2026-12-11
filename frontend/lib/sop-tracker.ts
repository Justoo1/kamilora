import { ApiError, apiClient } from "@/lib/api-client";
import { listUserDirectory } from "@/lib/user-directory";

// Procedures data layer. Backend module is served at /sop_tracker (underscore).
// Phase 1 is read-only: browse documents (category board) + document detail.

// ── Shared ────────────────────────────────────────────────────────────────────

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

/** Version approval states (SopVersionState enum on the backend). */
export type VersionState =
  | "draft"
  // Reviewer sign-off, gated by FEATURE_SOP_REVIEWER — only ever reached
  // when the current user's region has the reviewer sub-feature on. See
  // SessionUser.feature_sop_reviewer_enabled.
  | "awaiting_owner"
  | "in_review"
  | "inqueue"
  | "approved"
  | "rejected"
  | "edit";

export type DocumentSort =
  | "name_asc"
  | "name_desc"
  | "created_at_asc"
  | "created_at_desc"
  | "code_asc";

// ── Custom filter builder (Odoo-style "Add Custom Filter") ─────────────────────

export type CustomFilterField =
  | "name"
  | "type_id"
  | "owner_id"
  | "review_status"
  | "active"
  | "created_at"
  | "effective_date";

export type CustomFilterOperator =
  | "equals"
  | "not_equals"
  | "contains"
  | "not_contains"
  | "before"
  | "after"
  | "is_empty"
  | "is_not_empty";

export interface CustomFilterCondition {
  field: CustomFilterField;
  operator: CustomFilterOperator;
  value?: string | null;
}

export interface CustomFilterPayload {
  conditions: CustomFilterCondition[];
  combinator: "and" | "or";
}

// ── Documents ─────────────────────────────────────────────────────────────────

export interface DocumentListItem {
  id: string;
  name: string;
  type_id: string;
  owner_id: string;
  type_count: number;
  /** "PREFIX:NNN:RR" — e.g. "AC:001:03". */
  code: string;
  can_modify: boolean;
  active: boolean;
  /** Manual display order within a document type's card column. Admin-only to set. */
  sequence: number;
  created_at: string;
  updated_at: string;
  /** True while an unarchive request awaits the owner's (or an admin's)
   * approval — the document is still inactive (active=false) until then. */
  pending_unarchive: boolean;
}

export interface DocumentTypeSummary {
  id: string;
  name: string;
  code_prefix: string;
  is_internal: boolean;
}

export interface ExternalUserSummary {
  id: string;
  email: string;
}

export interface DocumentResponse extends DocumentListItem {
  type: DocumentTypeSummary;
  /** Sprint-3 placeholder — always null for now. */
  most_current_version_id: string | null;
  /** Non-employee users granted read access to this document. */
  external_users: ExternalUserSummary[];
  pending_unarchive_reason: string | null;
  pending_unarchive_requested_by_id: string | null;
  pending_unarchive_requested_at: string | null;
  /** Reason from the most recently REJECTED unarchive request — display
   * only, cleared as soon as a new request is filed or one is approved. */
  last_unarchive_rejection_reason: string | null;
}

export interface DocumentArchiveHistoryItem {
  id: string;
  document_id: string;
  action: "archived" | "unarchive_requested" | "unarchive_approved" | "unarchive_rejected";
  reason: string | null;
  actor_id: string | null;
  created_at: string;
}

export interface DocumentTypeListItem {
  id: string;
  name: string;
  code_prefix: string;
  excluded_index: boolean;
  is_internal: boolean;
  last_type_count: number;
  created_at: string;
  updated_at: string;
}

// ── Versions ──────────────────────────────────────────────────────────────────

export interface VersionListItem {
  id: string;
  document_id: string;
  state: VersionState;
  /** The submitter: whoever raised the revision. */
  owner_id: string;
  /** The document's owner when the version was prepared ("Prepared by"). */
  document_owner_id?: string | null;
  approver_id: string | null;
  revision_count: number;
  rev_number: number;
  datetime_approved: string | null;
  date_effective: string | null;
  is_effective: boolean;
  duration: string;
  /** Old history kept for the record (set by the Odoo migration on versions
   *  older than the current and previous one); hidden behind a toggle. */
  is_archived?: boolean;
  created_at: string;
  updated_at: string;
  reason_for_change: string | null;
}

export interface VersionResponse extends VersionListItem {
  reason_for_change: string | null;
  reason_for_reject: string | null;
  is_rejected: boolean;
  is_master_reject: boolean;
  can_edit: boolean;
  locked: boolean;
  // The 6 content sections (sanitized HTML).
  content: string | null;
  definitions: string | null;
  safety: string | null;
  equipment_and_materials: string | null;
  references: string | null;
  attachments_appendices: string | null;
  code: string;
  submitter_signature_id: string | null;
  approver_signature_id: string | null;
  submitter_signature_image: string | null;
  approver_signature_image: string | null;
  // Only ever set when the region has FEATURE_SOP_REVIEWER on.
  reviewer_signature_id: string | null;
  reviewer_signature_image: string | null;
  // When each signature was made (the print shows it beside the signature).
  submitter_signed_at?: string | null;
  approver_signed_at?: string | null;
  reviewer_signed_at?: string | null;
  diff: string | null;
}

// ── Procedures ────────────────────────────────────────────────────────────────

export interface ProcedureNode {
  id: string;
  version_id: string;
  parent_id: string | null;
  name: string;
  content: string | null;
  sequence: number;
  depth: number;
  children: ProcedureNode[];
}

// ── Users (owner resolution) ──────────────────────────────────────────────────

export interface UserSummary {
  id: string;
  email: string;
  full_name: string | null;
  active: boolean;
}

// ── API functions ─────────────────────────────────────────────────────────────

export interface GetDocumentsParams {
  q?: string;
  type_id?: string;
  owner_id?: string;
  active?: boolean;
  review_status?: ReviewStatus;
  sort?: DocumentSort;
  is_internal?: boolean;
  /** JSON-encoded CustomFilterPayload — see CustomFilterBuilder. */
  custom_filter?: string;
  page?: number;
  size?: number;
}

export function getDocuments(params: GetDocumentsParams = {}) {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.type_id) qs.set("type_id", params.type_id);
  if (params.owner_id) qs.set("owner_id", params.owner_id);
  if (params.active !== undefined) qs.set("active", String(params.active));
  if (params.review_status) qs.set("review_status", params.review_status);
  if (params.sort) qs.set("sort", params.sort);
  if (params.is_internal !== undefined) qs.set("is_internal", String(params.is_internal));
  if (params.custom_filter) qs.set("custom_filter", params.custom_filter);
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.size !== undefined) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<DocumentListItem>>(
    `/sop_tracker/documents/${query ? `?${query}` : ""}`,
  );
}

/**
 * Fetch every page of a paginated endpoint. The backend caps `size` at 100, so
 * the board (which groups across all documents) pages through with this.
 */
export async function fetchAllPages<T>(
  fetcher: (page: number) => Promise<Page<T>>,
): Promise<T[]> {
  const first = await fetcher(1);
  const items = [...first.items];
  if (first.pages > 1) {
    const rest = await Promise.all(
      Array.from({ length: first.pages - 1 }, (_, i) => fetcher(i + 2)),
    );
    for (const p of rest) items.push(...p.items);
  }
  return items;
}

/** Page through every document matching the given filters (board view). */
/** Record-pager scope for the SOP boards → document page (components/shared/RecordPager). */
export const SOP_DOCUMENT_PAGER_SCOPE = "sop-tracker.documents";

export function getAllDocuments(params: Omit<GetDocumentsParams, "page" | "size"> = {}) {
  return fetchAllPages((page) => getDocuments({ ...params, page, size: 100 }));
}

export function getDocument(id: string) {
  return apiClient.get<DocumentResponse>(`/sop_tracker/documents/${id}`);
}

/** Every version of a document, in one Page. Pages through the API (capped at
 *  100 a page): a document migrated from Odoo with its full history can have
 *  more than 100 versions (one US SOP has 107). */
export async function getDocumentVersions(id: string): Promise<Page<VersionListItem>> {
  const items = await fetchAllPages((page) =>
    apiClient.get<Page<VersionListItem>>(
      `/sop_tracker/documents/${id}/versions/?size=100&page=${page}`,
    ),
  );
  return { items, total: items.length, page: 1, size: items.length, pages: 1 };
}

export function getVersion(versionId: string) {
  return apiClient.get<VersionResponse>(`/sop_tracker/versions/${versionId}`);
}

/** Backend-rendered PDF of a document version, opened via `window.open` on a blob URL. */
export function fetchSopVersionPdf(versionId: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(`/sop_tracker/versions/${versionId}/pdf?inline=${inline}`);
}

// ── Version attachments (Odoo: "Attached Files") ─────────────────────────────
// The files themselves — the checklist, the form — as opposed to the
// "Attachments & Appendices" rich-text section, which only lists them. Files
// belong to a revision; a new revision starts with the previous one's.

export interface VersionAttachment {
  id: string;
  version_id: string;
  name: string;
  mime_type: string | null;
  size_bytes: number;
  checksum_sha256: string | null;
  uploaded_by_id: string | null;
  uploaded_by_name: string | null;
  /** Came forward from the previous revision rather than uploaded to this one. */
  carried_forward: boolean;
  created_at: string;
}

/** Mirrors services/attachments.py::MAX_ATTACHMENT_BYTES. */
export const MAX_ATTACHMENT_BYTES = 2 * 1024 * 1024;

/** SOP attachments are PDF only. File picker hint only — the server checks
 *  the actual bytes (services/attachments.py::detect_file_type). */
export const ATTACHMENT_ACCEPT = ".pdf,application/pdf";

/** Why `file` can't be attached, said before the upload; null when it looks
 *  like a PDF. Worded like the server's refusal. */
export function attachmentTypeError(file: File): string | null {
  const dot = file.name.lastIndexOf(".");
  const ext = dot > 0 ? file.name.slice(dot + 1).toLowerCase() : "";
  if (ext === "pdf" || (!ext && file.type === "application/pdf")) return null;
  const picked = ext ? `This is a .${ext} file. ` : "";
  return `Only PDF files can be attached. ${picked}Save or export it as a PDF and attach that instead.`;
}

export function listVersionAttachments(versionId: string) {
  return apiClient.get<VersionAttachment[]>(
    `/sop_tracker/versions/${versionId}/attachments`,
  );
}

export function uploadVersionAttachment(versionId: string, file: File) {
  const form = new FormData();
  form.append("file", file);
  return apiClient.postForm<VersionAttachment>(
    `/sop_tracker/versions/${versionId}/attachments`,
    form,
  );
}

export function downloadVersionAttachment(attachmentId: string): Promise<Blob> {
  return apiClient.getBlob(`/sop_tracker/attachments/${attachmentId}/download`);
}

export function deleteVersionAttachment(attachmentId: string) {
  return apiClient.delete<void>(`/sop_tracker/attachments/${attachmentId}`);
}

export interface VersionsCompareResponse {
  diff: string;
}

export function compareVersions(versionIdA: string, versionIdB: string) {
  return apiClient.get<VersionsCompareResponse>(
    `/sop_tracker/versions/${versionIdA}/compare/${versionIdB}`,
  );
}

export function getVersionProcedures(versionId: string) {
  return apiClient.get<ProcedureNode[]>(
    `/sop_tracker/versions/${versionId}/procedures/`,
  );
}

/**
 * Document types — used to enrich category column titles AND to populate the
 * type picker on the New SOP form. Readable by anyone holding a SOP group: it
 * used to demand `sop_configuration` read, which meant a Document Admin with
 * no configuration group got an empty type dropdown and could not create a
 * document at all.
 */
export function getDocumentTypes() {
  return apiClient.get<Page<DocumentTypeListItem>>(
    `/sop_tracker/document_types/?size=100`,
  );
}

export interface DocumentTypeInput {
  name: string;
  code_prefix: string;
  excluded_index?: boolean;
  is_internal?: boolean;
}

export function createDocumentType(data: DocumentTypeInput) {
  return apiClient.post<DocumentTypeListItem>("/sop_tracker/document_types/", data);
}

export function updateDocumentType(id: string, data: Partial<DocumentTypeInput>) {
  return apiClient.put<DocumentTypeListItem>(`/sop_tracker/document_types/${id}`, data);
}

export function deleteDocumentType(id: string) {
  return apiClient.delete<void>(`/sop_tracker/document_types/${id}`);
}

export function getUser(id: string) {
  return apiClient.get<UserSummary>(`/users/${id}`);
}

/**
 * Active users in the tenant — backs every SOP owner picker, user filter and the
 * external-readers picker.
 *
 * Reads `/users/directory`, not `/users/all`. The latter needs read on the
 * `users` app, which is separate from every `sop_*` app — so someone could hold
 * every SOP group and still get an empty owner picker (NAP-202). The directory
 * needs no app right.
 *
 * `activeOnly` is asked for here rather than assumed by the endpoint because an
 * owner is accountable for the SOP and appears in reports: a deactivated account
 * cannot log in or act on the document, so it must not be selectable. Names
 * already shown on a record still resolve — those come from `getUser(id)`, not
 * from this list.
 */
export function listAllUsers(): Promise<UserSummary[]> {
  return listUserDirectory({ activeOnly: true });
}

/**
 * Turn a failed `listAllUsers` into a sentence, or null if it didn't fail.
 *
 * Every caller renders a picker or filter off this list, and an empty control
 * reads as "there is nobody" rather than "something went wrong", so none of them
 * should be swallowing the error.
 *
 * The 403 branch no longer means "you lack the Users app right" — the directory
 * does not ask for one (NAP-202). What is left that still 403s is an account
 * with no tenant, so the message says that instead of naming a permission the
 * user cannot be granted here.
 */
export function userListErrorMessage(error: unknown): string | null {
  if (!error) return null;
  if (error instanceof ApiError && error.status === 403) {
    return "Your account isn't linked to a company, so the user list is unavailable.";
  }
  return error instanceof Error ? error.message : "Couldn't load users.";
}

// ── Authoring ─────────────────────────────────────────────────────────────────

export interface DocumentCreateInput {
  name: string;
  type_id: string;
  /** Defaults to the current user on the backend when omitted. */
  owner_id?: string;
  /** Admin-only — the backend rejects this from non-admins with a 403. */
  sequence?: number;
}

export function createDocument(data: DocumentCreateInput) {
  return apiClient.post<DocumentResponse>("/sop_tracker/documents/", data);
}

export interface DocumentUpdateInput {
  name?: string;
  owner_id?: string;
  can_modify?: boolean;
  // `active` intentionally not settable here — archive/unarchive require a
  // reason and (for unarchive) owner approval, via the functions below.
  /** Admin-only — the backend rejects this from non-admins with a 403. */
  sequence?: number;
}

export function updateDocument(id: string, data: DocumentUpdateInput) {
  return apiClient.put<DocumentResponse>(`/sop_tracker/documents/${id}`, data);
}

export function deleteDocument(id: string) {
  return apiClient.delete<void>(`/sop_tracker/documents/${id}`);
}

/** Irreversible: zeroes revision_count/rev_number and clears reason_for_change
 * on every version of this document. */
export function resetDocumentRevisionCount(id: string) {
  return apiClient.post<DocumentResponse>(
    `/sop_tracker/documents/${id}/reset-revision-count`,
    {},
  );
}

/** Requires the `archive` permission (weaker than `deleteDocument`'s `delete`). */
export function archiveDocument(id: string, reason: string) {
  return apiClient.post<DocumentResponse>(`/sop_tracker/documents/${id}/archive`, { reason });
}

/** Files a pending unarchive request — does NOT activate the document. The
 * document owner (or an admin) must approve it via approveUnarchiveDocument. */
export function requestUnarchiveDocument(id: string, reason: string) {
  return apiClient.post<DocumentResponse>(`/sop_tracker/documents/${id}/unarchive`, { reason });
}

export function approveUnarchiveDocument(id: string) {
  return apiClient.post<DocumentResponse>(`/sop_tracker/documents/${id}/unarchive/approve`, {});
}

export function rejectUnarchiveDocument(id: string, reason: string) {
  return apiClient.post<DocumentResponse>(`/sop_tracker/documents/${id}/unarchive/reject`, { reason });
}

export function getDocumentArchiveHistory(
  id: string,
  params: { page?: number; size?: number } = {},
): Promise<Page<DocumentArchiveHistoryItem>> {
  const qs = new URLSearchParams();
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<DocumentArchiveHistoryItem>>(
    `/sop_tracker/documents/${id}/archive-history${query ? `?${query}` : ""}`,
  );
}

/** The 6 content sections plus an optional change reason. All sections required. */
export interface VersionCreateInput {
  content: string;
  definitions: string;
  safety: string;
  equipment_and_materials: string;
  references: string;
  attachments_appendices: string;
  reason_for_change?: string;
}

export function createVersion(documentId: string, data: VersionCreateInput) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/documents/${documentId}/versions/`,
    data,
  );
}

// ── Version lifecycle (e-signed transitions) ──────────────────────────────────

export interface SignPayload {
  /** base64 PNG data URL from the signature pad. */
  signature_image: string;
  /** 4–6 digit signature PIN (User.validation_pin). */
  pin: string;
}

/** The document's owner signs at submit (their signature is the author
 * signature). Anyone else submits with the PIN alone; the owner signs next. */
export function submitVersion(
  versionId: string,
  payload: { pin: string; signature_image?: string },
) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/submit`,
    payload,
  );
}

/** The document owner's author signature on a version someone else submitted
 * (state "awaiting_owner"). */
export function ownerSignVersion(versionId: string, payload: SignPayload) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/owner-sign`,
    payload,
  );
}

/** Reviewer sign-off — only reachable while state is "in_review" (i.e. only
 * in a region with the reviewer sub-feature on). */
export function reviewVersion(versionId: string, payload: SignPayload) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/review`,
    payload,
  );
}

export function approveVersion(versionId: string, payload: SignPayload) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/approve`,
    payload,
  );
}

export function rejectVersion(versionId: string, reason: string) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/reject`,
    { reason },
  );
}

export function resubmitVersion(versionId: string) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/resubmit`,
    {},
  );
}

// ── Signature PIN (account-level; shared via /users/me/pin) ────────────────────

export function setSignaturePin(currentPassword: string, newPin: string) {
  return apiClient.put<void>("/users/me/pin", {
    current_password: currentPassword,
    new_pin: newPin,
  });
}

export function clearSignaturePin() {
  return apiClient.delete<void>("/users/me/pin");
}

// ── Readings (acknowledgment inbox + compliance) ──────────────────────────────

/** Acknowledgment state of a reading. */
export type ReadStatus = "unread" | "updated" | "read";
/** Classification of the reading (new SOP / update to an old one / superseded). */
export type ReadingStatus = "new" | "update" | "old";

export interface ReadingListItem {
  id: string;
  user_id: string;
  version_id: string;
  document_id: string;
  /** Sent by the API so a row can be labelled without a per-row document
   *  fetch — that fetch swallowed its errors, so a document the row rule
   *  refused showed up as the literal word "Document". */
  document_name: string | null;
  version_code: string | null;
  status: ReadingStatus;
  read_status: ReadStatus;
  date_read: string | null;
  is_printed: boolean;
  has_viewed: boolean;
  viewed_at: string | null;
  active: boolean;
  created_at: string;
  updated_at: string;
  /** Files attached to the version being read (My Readings only). */
  attachment_count?: number;
}

export type ReadingResponse = ReadingListItem;

export interface GetMyReadingsParams {
  read_status?: ReadStatus;
  document_id?: string;
  active?: boolean;
  /** Version code ("QA:001:02") or document name. */
  q?: string;
  /** One document type. */
  type_id?: string;
  page?: number;
  size?: number;
}

export function getMyReadings(params: GetMyReadingsParams = {}) {
  const qs = new URLSearchParams();
  if (params.read_status) qs.set("read_status", params.read_status);
  if (params.document_id) qs.set("document_id", params.document_id);
  if (params.active !== undefined) qs.set("active", String(params.active));
  if (params.q) qs.set("q", params.q);
  if (params.type_id) qs.set("type_id", params.type_id);
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.size !== undefined) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<ReadingListItem>>(
    `/sop_tracker/readings/me/${query ? `?${query}` : ""}`,
  );
}

export function getReading(readingId: string) {
  return apiClient.get<ReadingResponse>(`/sop_tracker/readings/${readingId}`);
}

export function markReadingPrinted(readingId: string) {
  return apiClient.post<ReadingResponse>(
    `/sop_tracker/readings/${readingId}/mark-printed`,
    {},
  );
}

export function markReadingViewed(readingId: string) {
  return apiClient.post<ReadingResponse>(
    `/sop_tracker/readings/${readingId}/mark-viewed`,
    {},
  );
}

export interface MarkReadPayload {
  /** base64 PNG signature + 4–6 digit PIN — required on every sign-off. */
  signature_image: string;
  pin: string;
}

export function markReadingRead(readingId: string, payload: MarkReadPayload) {
  return apiClient.post<ReadingResponse>(
    `/sop_tracker/readings/${readingId}/mark-read`,
    payload,
  );
}

// Compliance grids.

export interface DocumentReadStatusItem {
  user_id: string;
  employee_id: string | null;
  employee_display_name: string | null;
  version_id: string;
  reading_id: string | null;
  read_status: ReadStatus;
  date_read: string | null;
}

export function getDocumentReadStatus(documentId: string) {
  return apiClient.get<Page<DocumentReadStatusItem>>(
    `/sop_tracker/documents/${documentId}/read-status?size=100`,
  );
}

const READ_STATUS_LABELS: Record<ReadStatus, string> = {
  unread: "Unread",
  updated: "Updated — must be read",
  read: "Read",
};

export function readStatusLabel(status: ReadStatus): string {
  return READ_STATUS_LABELS[status] ?? status;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

export interface ParsedCode {
  prefix: string;
  /** Sequential document number within the type, e.g. 1. */
  number: number;
  /** Latest approved revision encoded in the code; 0 ⇒ never approved. */
  rev: number;
  isApproved: boolean;
}

/** Parse a document code "PREFIX:NNN:RR" into its parts. */
export function parseCode(code: string): ParsedCode {
  const [prefix = code, num = "", rev = ""] = code.split(":");
  const number = Number.parseInt(num, 10) || 0;
  const revNum = Number.parseInt(rev, 10) || 0;
  return { prefix, number, rev: revNum, isApproved: revNum > 0 };
}

const VERSION_STATE_LABELS: Record<VersionState, string> = {
  draft: "Draft",
  awaiting_owner: "Awaiting Owner Signature",
  in_review: "In Review",
  inqueue: "In Queue",
  approved: "Approved",
  rejected: "Rejected",
  edit: "Editing",
};

export function versionStateLabel(state: VersionState): string {
  return VERSION_STATE_LABELS[state] ?? state;
}

// ── Procedures (authoring) ──────────────────────────────────────────────────────

export interface ProcedureCreateInput {
  name: string;
  content?: string | null;
  parent_id?: string | null;
  sequence?: number;
}

export interface ProcedureUpdateInput {
  name?: string;
  content?: string | null;
  sequence?: number;
}

export function createProcedure(versionId: string, data: ProcedureCreateInput) {
  return apiClient.post<ProcedureNode>(
    `/sop_tracker/versions/${versionId}/procedures/`,
    data,
  );
}

export function updateProcedure(procedureId: string, data: ProcedureUpdateInput) {
  return apiClient.put<ProcedureNode>(
    `/sop_tracker/procedures/${procedureId}`,
    data,
  );
}

export function deleteProcedure(procedureId: string) {
  return apiClient.delete<void>(`/sop_tracker/procedures/${procedureId}`);
}

export function moveProcedure(
  procedureId: string,
  data: { new_parent_id?: string | null; new_sequence: number },
) {
  return apiClient.post<ProcedureNode>(
    `/sop_tracker/procedures/${procedureId}/move`,
    data,
  );
}

// ── Version edit mode (post-approval tweaks) ────────────────────────────────────

export function enterEditMode(versionId: string) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/enter_edit`,
    {},
  );
}

export function exitEditMode(versionId: string) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/exit_edit`,
    {},
  );
}

// ── Version lock (approval freezes a revision; unlocking reopens it) ────────────

export function unlockVersion(versionId: string) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/unlock`,
    {},
  );
}

export function lockVersion(versionId: string) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/lock`,
    {},
  );
}

/**
 * Hand a modification request to a different author. This is the DMR's own
 * owner — the only user who may submit/edit/resubmit it — not the parent
 * document's owner, which `updateDocument` reassigns.
 */
/** Name a different document owner for one version: the person who signs it
 * as author and is printed beside "Prepared by". The submitter is untouched. */
export function updateVersionDocumentOwner(versionId: string, ownerId: string) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/document-owner`,
    { document_owner_id: ownerId },
  );
}

/** Hand a revision to a different submitter (Update Submitter on the version
 * panel): only the submitter may edit, submit or resubmit it. */
export function updateVersionOwner(versionId: string, ownerId: string) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/owner`,
    { owner_id: ownerId },
  );
}

/**
 * SOP-admin-only override of an approved version's effective date — to test
 * or force the 14-day grace period (see approve_version) without waiting on
 * a clock, or to correct a mis-set date.
 */
export function updateVersionEffectiveDate(versionId: string, dateEffective: string) {
  return apiClient.post<VersionResponse>(
    `/sop_tracker/versions/${versionId}/effective-date`,
    { date_effective: dateEffective },
  );
}

export interface VersionUpdateInput {
  content?: string;
  definitions?: string;
  safety?: string;
  equipment_and_materials?: string;
  references?: string;
  attachments_appendices?: string;
  reason_for_change?: string;
}

export function updateVersionContent(versionId: string, data: VersionUpdateInput) {
  // Backend registers PUT (not PATCH) for this route, even though the update
  // itself is partial (omitted fields are left untouched server-side).
  return apiClient.put<VersionResponse>(`/sop_tracker/versions/${versionId}`, data);
}

// ── External users on a document ────────────────────────────────────────────────

/** Replace the document's full set of external readers. Returns the new set. */
export function setDocumentExternalUsers(documentId: string, userIds: string[]) {
  return apiClient.post<ExternalUserSummary[]>(
    `/sop_tracker/documents/${documentId}/external_users`,
    { user_ids: userIds },
  );
}

export function removeDocumentExternalUser(documentId: string, userId: string) {
  return apiClient.delete<void>(
    `/sop_tracker/documents/${documentId}/external_users/${userId}`,
  );
}

// ── Reading groups (assignment: employees ↔ documents) ──────────────────────────

export interface ReadingGroupListItem {
  id: string;
  name: string;
  employee_count: number;
  document_count: number;
  created_at: string;
  updated_at: string;
}

export interface ReadingGroupResponse extends ReadingGroupListItem {
  employee_ids: string[];
  document_ids: string[];
}

export function getReadingGroups() {
  return apiClient.get<Page<ReadingGroupListItem>>(
    `/sop_tracker/reading_groups/?size=100`,
  );
}

export function getReadingGroup(id: string) {
  return apiClient.get<ReadingGroupResponse>(`/sop_tracker/reading_groups/${id}`);
}

export function createReadingGroup(name: string) {
  return apiClient.post<ReadingGroupResponse>("/sop_tracker/reading_groups/", { name });
}

export function updateReadingGroup(id: string, name: string) {
  return apiClient.put<ReadingGroupResponse>(`/sop_tracker/reading_groups/${id}`, {
    name,
  });
}

export function deleteReadingGroup(id: string) {
  return apiClient.delete<void>(`/sop_tracker/reading_groups/${id}`);
}

/** Replace the group's full employee set. */
export function setReadingGroupEmployees(id: string, employeeIds: string[]) {
  return apiClient.post<ReadingGroupResponse>(
    `/sop_tracker/reading_groups/${id}/employees`,
    { employee_ids: employeeIds },
  );
}

/** Replace the group's full document set. */
export function setReadingGroupDocuments(id: string, documentIds: string[]) {
  return apiClient.post<ReadingGroupResponse>(
    `/sop_tracker/reading_groups/${id}/documents`,
    { document_ids: documentIds },
  );
}

// ── Word exceptions (spell-check allowlist) ─────────────────────────────────────

export interface WordExceptionResponse {
  id: string;
  word: string;
  created_at: string;
  updated_at: string;
}

export function getWordExceptions() {
  return apiClient.get<WordExceptionResponse[]>(`/sop_tracker/word_exceptions/`);
}

export function createWordException(word: string) {
  return apiClient.post<WordExceptionResponse>("/sop_tracker/word_exceptions/", { word });
}

export function deleteWordException(id: string) {
  return apiClient.delete<void>(`/sop_tracker/word_exceptions/${id}`);
}

// ── Admin ───────────────────────────────────────────────────────────────────────

export function recomputeCodes() {
  return apiClient.post<Record<string, unknown>>(
    "/sop_tracker/admin/recompute-codes",
    {},
  );
}

// ── Reports (Sprint 5) ──────────────────────────────────────────────────────────

export type ReviewStatus = "current" | "due_soon" | "overdue";

export interface ReadingComplianceItem {
  user_id: string;
  user_email: string;
  document_id: string;
  document_name: string;
  document_code: string | null;
  version_id: string;
  date_effective: string;
  days_overdue: number;
  read_status: ReadStatus;
}

export interface VersionExpirationItem {
  document_id: string;
  document_name: string;
  document_code: string | null;
  owner_id: string;
  version_id: string;
  rev_number: number;
  date_effective: string;
  next_review_date: string;
  days_until_due: number;
  review_status: ReviewStatus;
}

export interface LatestApprovedItem {
  document_id: string;
  document_name: string;
  document_code: string | null;
  version_id: string;
  rev_number: number;
  datetime_approved: string | null;
  date_effective: string | null;
  is_effective: boolean;
  owner_id: string;
  owner_email: string;
}

export interface SopIndexDocument {
  id: string;
  name: string;
  code: string | null;
}

export interface SopIndexCategory {
  type_id: string;
  type_name: string;
  code_prefix: string;
  is_internal: boolean;
  documents: SopIndexDocument[];
}

export interface EmployeeReadingsItem {
  document_id: string;
  document_name: string;
  document_code: string | null;
  version_id: string;
  version_code: string | null;
  date_read: string | null;
  is_printed: boolean;
}

export interface EmployeeHistoryItem {
  document_id: string;
  document_name: string;
  document_code: string | null;
  version_id: string;
  version_code: string | null;
  status: ReadingStatus;
  read_status: ReadStatus;
  date_read: string | null;
  is_printed: boolean;
  active: boolean;
}

export interface EmployeeUnreadItem {
  document_id: string;
  document_name: string;
  document_code: string | null;
  version_id: string;
  version_code: string | null;
  read_status: ReadStatus;
  date_effective: string | null;
  days_overdue: number | null;
}

export interface ReadingComplianceParams {
  include_updated?: boolean;
  include_business_procedures?: boolean;
  user_id?: string;
  page?: number;
  size?: number;
}

export function getReadingComplianceReport(params: ReadingComplianceParams = {}) {
  const qs = new URLSearchParams();
  if (params.include_updated) qs.set("include_updated", "true");
  if (params.include_business_procedures)
    qs.set("include_business_procedures", "true");
  if (params.user_id) qs.set("user_id", params.user_id);
  qs.set("size", String(params.size ?? 100));
  if (params.page !== undefined) qs.set("page", String(params.page));
  return apiClient.get<Page<ReadingComplianceItem>>(
    `/sop_tracker/reports/reading-compliance?${qs.toString()}`,
  );
}

/** Backend-rendered PDF of the reading compliance report, grouped by user. */
export function fetchReadingCompliancePdf(
  params: Omit<ReadingComplianceParams, "page" | "size"> = {},
  inline = true,
): Promise<Blob> {
  const qs = new URLSearchParams();
  if (params.include_updated) qs.set("include_updated", "true");
  if (params.include_business_procedures)
    qs.set("include_business_procedures", "true");
  if (params.user_id) qs.set("user_id", params.user_id);
  qs.set("inline", String(inline));
  return apiClient.getBlob(
    `/sop_tracker/reports/reading-compliance/pdf?${qs.toString()}`,
  );
}

export interface VersionExpirationParams {
  month?: number;
  include_overdue?: boolean;
  page?: number;
  size?: number;
}

export function getVersionExpirationReport(params: VersionExpirationParams = {}) {
  const qs = new URLSearchParams();
  if (params.month !== undefined) qs.set("month", String(params.month));
  if (params.include_overdue) qs.set("include_overdue", "true");
  qs.set("size", String(params.size ?? 100));
  if (params.page !== undefined) qs.set("page", String(params.page));
  return apiClient.get<Page<VersionExpirationItem>>(
    `/sop_tracker/reports/version-expiration?${qs.toString()}`,
  );
}

/** Backend-rendered PDF of the SOPs-due-for-review report. */
export function fetchVersionExpirationPdf(
  params: Omit<VersionExpirationParams, "page" | "size"> = {},
  inline = true,
): Promise<Blob> {
  const qs = new URLSearchParams();
  if (params.month !== undefined) qs.set("month", String(params.month));
  if (params.include_overdue) qs.set("include_overdue", "true");
  qs.set("inline", String(inline));
  return apiClient.getBlob(
    `/sop_tracker/reports/version-expiration/pdf?${qs.toString()}`,
  );
}

export function getLatestApprovedReport() {
  return apiClient.get<Page<LatestApprovedItem>>(
    `/sop_tracker/reports/latest-approved?size=100`,
  );
}

export function getSopIndex(includeInternal = false) {
  const qs = includeInternal ? "?include_internal=true" : "";
  return apiClient.get<SopIndexCategory[]>(`/sop_tracker/reports/sop-index${qs}`);
}

/** Backend-rendered PDF of the live SOP index, opened via `window.open` on a blob URL. */
export function fetchSopIndexPdf(includeInternal = false, inline = true): Promise<Blob> {
  return apiClient.getBlob(
    `/sop_tracker/reports/sop-index/pdf?include_internal=${includeInternal}&inline=${inline}`,
  );
}

// ── SOP index snapshots (Reports > SOP index > Snapshots) ────────────────────

export interface SopIndexSnapshotDocumentItem {
  id: string;
  document_id: string | null;
  name: string;
  code: string | null;
}

export interface SopIndexSnapshotCategoryItem {
  id: string;
  type_id: string | null;
  type_name: string;
  code_prefix: string;
  is_internal: boolean;
  documents: SopIndexSnapshotDocumentItem[];
}

export interface SopIndexSnapshotListItem {
  id: string;
  name: string;
  include_internal: boolean;
  category_count: number;
  document_count: number;
  generated_by_id: string | null;
  last_printed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SopIndexSnapshotResponse {
  id: string;
  name: string;
  include_internal: boolean;
  generated_by_id: string | null;
  last_printed_at: string | null;
  created_at: string;
  updated_at: string;
  categories: SopIndexSnapshotCategoryItem[];
}

export function getSopIndexSnapshots() {
  return apiClient.get<Page<SopIndexSnapshotListItem>>(
    `/sop_tracker/reports/sop-index-snapshots?size=100`,
  );
}

export function getSopIndexSnapshot(snapshotId: string) {
  return apiClient.get<SopIndexSnapshotResponse>(
    `/sop_tracker/reports/sop-index-snapshots/${snapshotId}`,
  );
}

export function createSopIndexSnapshot(
  payload: { name?: string; include_internal?: boolean } = {},
) {
  return apiClient.post<SopIndexSnapshotResponse>(
    `/sop_tracker/reports/sop-index-snapshots`,
    payload,
  );
}

export function regenerateSopIndexSnapshot(snapshotId: string) {
  return apiClient.post<SopIndexSnapshotResponse>(
    `/sop_tracker/reports/sop-index-snapshots/${snapshotId}/regenerate`,
    {},
  );
}

export function markSopIndexSnapshotPrinted(snapshotId: string) {
  return apiClient.post<SopIndexSnapshotResponse>(
    `/sop_tracker/reports/sop-index-snapshots/${snapshotId}/mark-printed`,
    {},
  );
}

/**
 * Backend-rendered PDF of a snapshot, opened via `window.open` on a blob URL.
 * The endpoint marks the snapshot printed server-side, so callers don't need
 * a separate `markSopIndexSnapshotPrinted` call.
 */
export function fetchSopIndexSnapshotPdf(snapshotId: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(
    `/sop_tracker/reports/sop-index-snapshots/${snapshotId}/pdf?inline=${inline}`,
  );
}

export function deleteSopIndexSnapshot(snapshotId: string) {
  return apiClient.delete<void>(
    `/sop_tracker/reports/sop-index-snapshots/${snapshotId}`,
  );
}

export function getEmployeeReadings(employeeId: string) {
  return apiClient.get<Page<EmployeeReadingsItem>>(
    `/sop_tracker/reports/employee-readings/${employeeId}?size=100`,
  );
}

export function getEmployeeHistory(employeeId: string) {
  return apiClient.get<Page<EmployeeHistoryItem>>(
    `/sop_tracker/reports/employee-history/${employeeId}?size=100`,
  );
}

export function getEmployeeUnread(employeeId: string) {
  return apiClient.get<Page<EmployeeUnreadItem>>(
    `/sop_tracker/reports/employee-unread/${employeeId}?size=100`,
  );
}

/**
 * Backend-rendered PDF of an employee's SOP record — either the "Read SOPs"
 * (acknowledged only) or "Full History" section, opened via `window.open` on
 * a blob URL.
 */
export function fetchEmployeeRecordPdf(
  employeeId: string,
  section: "readings" | "history" = "readings",
  inline = true,
): Promise<Blob> {
  return apiClient.getBlob(
    `/sop_tracker/reports/employee-record/${employeeId}/pdf?section=${section}&inline=${inline}`,
  );
}

/**
 * Backend-rendered PDF acknowledging the SOPs an employee has actually
 * read (with a signature block), opened via `window.open` on a blob URL.
 */
export function fetchSopReadPdf(employeeId: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(
    `/sop_tracker/reports/sop-read/${employeeId}/pdf?inline=${inline}`,
  );
}

/**
 * Backend-rendered PDF of the SOP versions an employee has NOT yet
 * acknowledged, opened via `window.open` on a blob URL.
 */
export function fetchEmployeeUnreadPdf(employeeId: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(
    `/sop_tracker/reports/employee-unread/${employeeId}/pdf?inline=${inline}`,
  );
}
