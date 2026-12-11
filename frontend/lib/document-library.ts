import { apiClient } from "@/lib/api-client";

// Types mirror backend/app/api/v1/document_library/schemas.py.

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface Person {
  id: string;
  full_name: string | null;
  email: string | null;
  picture: string | null;
}

export type AccessLevel = "read" | "write" | "manage";

export const ACCESS_LEVEL_LABELS: Record<AccessLevel, string> = {
  read: "Read",
  write: "Write",
  manage: "Manage",
};

export const ACCESS_LEVEL_HINTS: Record<AccessLevel, string> = {
  read: "See and download",
  write: "Also upload, new versions, rename, tag, move, lock and trash",
  manage: "Also sub-folders, access, restore from trash and the access log",
};

const RANK: Record<AccessLevel, number> = { read: 1, write: 2, manage: 3 };

/** True when `level` is at least `needed`. */
export function atLeast(level: AccessLevel | null | undefined, needed: AccessLevel): boolean {
  return !!level && RANK[level] >= RANK[needed];
}

export type DocumentState = "active" | "trashed" | "purged";

export const DOCUMENT_STATE_LABELS: Record<DocumentState, string> = {
  active: "Active",
  trashed: "In trash",
  purged: "Purged",
};

export const ACCESS_ACTION_LABELS: Record<string, string> = {
  download: "Downloaded",
  preview: "Previewed",
  ai_read: "Quoted by AI Assistant",
};

// ── Folders ──────────────────────────────────────────────────────────────────

export interface FolderCrumb {
  id: string;
  name: string;
}

export interface FolderNode {
  id: string;
  parent_id: string | null;
  name: string;
  /** The caller's access; null when shown only as the path to a folder below. */
  level: AccessLevel | null;
  is_system: boolean;
  inherit_access: boolean;
  study_id: string | null;
}

export interface FolderDetail extends FolderNode {
  description: string | null;
  path: FolderCrumb[];
  created_by: Person | null;
  created_at: string | null;
  subfolder_count: number;
  document_count: number;
}

export interface FolderAccessEntry {
  group_id: string;
  group_name: string;
  app_name: string;
  level: AccessLevel;
}

export interface FolderAccess {
  inherit_access: boolean;
  inherited_from: FolderCrumb | null;
  entries: FolderAccessEntry[];
}

export interface GroupOption {
  id: string;
  name: string;
  app_name: string;
}

export const FOLDER_NAME_MAX = 255;
export const LONG_TEXT_MAX = 4000;
export const TAG_NAME_MAX = 64;

export function getFolderTree(): Promise<FolderNode[]> {
  return apiClient.get<FolderNode[]>("/document_library/folders/tree");
}

export function getFolder(id: string): Promise<FolderDetail> {
  return apiClient.get<FolderDetail>(`/document_library/folders/${id}`);
}

export function createFolder(body: {
  parent_id: string | null;
  name: string;
  description?: string | null;
}): Promise<FolderDetail> {
  return apiClient.post<FolderDetail>("/document_library/folders", body);
}

export function updateFolder(
  id: string,
  body: { name?: string; description?: string | null; parent_id?: string | null },
): Promise<FolderDetail> {
  return apiClient.patch<FolderDetail>(`/document_library/folders/${id}`, body);
}

export function deleteFolder(id: string): Promise<void> {
  return apiClient.delete<void>(`/document_library/folders/${id}`);
}

export function getFolderAccess(id: string): Promise<FolderAccess> {
  return apiClient.get<FolderAccess>(`/document_library/folders/${id}/access`);
}

export function setFolderAccess(
  id: string,
  body: { inherit_access: boolean; entries: { group_id: string; level: AccessLevel }[] },
): Promise<FolderAccess> {
  return apiClient.put<FolderAccess>(`/document_library/folders/${id}/access`, body);
}

export function getGroupOptions(q = ""): Promise<GroupOption[]> {
  const qs = q ? `?q=${encodeURIComponent(q)}` : "";
  return apiClient.get<GroupOption[]>(`/document_library/groups/options${qs}`);
}

/** "Quality Assurance / Audits / AUD-2026-0001" for every folder in the tree. */
export function folderPaths(folders: FolderNode[]): Map<string, string> {
  const byId = new Map(folders.map((f) => [f.id, f]));
  const paths = new Map<string, string>();
  const pathOf = (folder: FolderNode, seen: Set<string>): string => {
    const cached = paths.get(folder.id);
    if (cached) return cached;
    const parent = folder.parent_id ? byId.get(folder.parent_id) : undefined;
    const path =
      parent && !seen.has(parent.id)
        ? `${pathOf(parent, new Set([...seen, folder.id]))} / ${folder.name}`
        : folder.name;
    paths.set(folder.id, path);
    return path;
  };
  for (const folder of folders) pathOf(folder, new Set());
  return paths;
}

// ── Tags ─────────────────────────────────────────────────────────────────────

export interface Tag {
  id: string;
  category_id: string;
  name: string;
  color: number | null;
}

export interface TagCategory {
  id: string;
  name: string;
  sequence: number;
  tags: Tag[];
}

/** Odoo's tag palette, by index (0-11). */
export const TAG_COLORS: { label: string; className: string }[] = [
  { label: "Grey", className: "bg-muted text-muted-foreground" },
  { label: "Red", className: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300" },
  { label: "Orange", className: "bg-orange-50 text-orange-700 dark:bg-orange-950 dark:text-orange-300" },
  { label: "Yellow", className: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300" },
  { label: "Cyan", className: "bg-cyan-50 text-cyan-700 dark:bg-cyan-950 dark:text-cyan-300" },
  { label: "Purple", className: "bg-purple-50 text-purple-700 dark:bg-purple-950 dark:text-purple-300" },
  { label: "Almond", className: "bg-stone-100 text-stone-700 dark:bg-stone-900 dark:text-stone-300" },
  { label: "Teal", className: "bg-teal-50 text-teal-700 dark:bg-teal-950 dark:text-teal-300" },
  { label: "Blue", className: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300" },
  { label: "Raspberry", className: "bg-pink-50 text-pink-700 dark:bg-pink-950 dark:text-pink-300" },
  { label: "Green", className: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300" },
  { label: "Violet", className: "bg-violet-50 text-violet-700 dark:bg-violet-950 dark:text-violet-300" },
];

export function tagColorClass(color: number | null): string {
  return TAG_COLORS[color ?? 0]?.className ?? TAG_COLORS[0].className;
}

export function getTagCategories(): Promise<TagCategory[]> {
  return apiClient.get<TagCategory[]>("/document_library/tag-categories");
}

export function createTagCategory(body: { name: string; sequence?: number }): Promise<TagCategory> {
  return apiClient.post<TagCategory>("/document_library/tag-categories", body);
}

export function updateTagCategory(
  id: string,
  body: { name?: string; sequence?: number },
): Promise<TagCategory> {
  return apiClient.patch<TagCategory>(`/document_library/tag-categories/${id}`, body);
}

export function deleteTagCategory(id: string): Promise<void> {
  return apiClient.delete<void>(`/document_library/tag-categories/${id}`);
}

export function createTag(body: {
  category_id: string;
  name: string;
  color?: number | null;
}): Promise<Tag> {
  return apiClient.post<Tag>("/document_library/tags", body);
}

export function updateTag(id: string, body: { name?: string; color?: number | null }): Promise<Tag> {
  return apiClient.patch<Tag>(`/document_library/tags/${id}`, body);
}

export function deleteTag(id: string): Promise<void> {
  return apiClient.delete<void>(`/document_library/tags/${id}`);
}

// ── Documents ────────────────────────────────────────────────────────────────

export interface DocumentVersion {
  id: string;
  version_no: number;
  file_name: string;
  mime_type: string;
  size_bytes: number;
  checksum_sha256: string;
  change_note: string | null;
  uploaded_by: Person | null;
  uploaded_at: string;
  purged: boolean;
}

export interface DocumentLink {
  id: string;
  document_id: string;
  res_model: string;
  res_label: string;
  res_id: string;
  res_name: string | null;
  pinned_version_no: number | null;
  linked_by: Person | null;
  linked_at: string;
}

export interface DocumentListItem {
  id: string;
  folder_id: string;
  folder_name: string;
  name: string;
  state: DocumentState;
  owner: Person | null;
  tags: Tag[];
  version_no: number | null;
  file_name: string | null;
  mime_type: string | null;
  size_bytes: number | null;
  updated_at: string | null;
  locked_by: Person | null;
  trashed_at: string | null;
  trashed_by: Person | null;
  trash_reason: string | null;
  /** When it may be purged; null while study-related (waits for the study). */
  purgeable_at: string | null;
  /** The retention rule that applies, in words (Configuration → Retention). */
  retention_rule: string;
}

export interface DocumentDetail extends DocumentListItem {
  description: string | null;
  path: FolderCrumb[];
  level: AccessLevel;
  legal_hold: boolean;
  locked_at: string | null;
  study_related: boolean;
  current_version: DocumentVersion | null;
  versions: DocumentVersion[];
  links: DocumentLink[];
  created_at: string | null;
  source: string;
}

export interface AccessLogEntry {
  id: string;
  action: string;
  user: Person | null;
  version_no: number;
  occurred_at: string;
  ip_address: string | null;
  via_res_model: string | null;
  via_res_id: string | null;
  /** The record it was opened from, e.g. "Audit AUD-2026-0002". */
  via_label: string | null;
}

export interface Limits {
  max_file_bytes: number;
  allowed_types: string;
}

export interface ListDocumentsParams {
  folder_id?: string;
  recursive?: boolean;
  q?: string;
  tag_id?: string;
  state?: "active" | "trashed";
  sort?: string;
  page?: number;
  size?: number;
}

export function listDocuments(params: ListDocumentsParams): Promise<Page<DocumentListItem>> {
  const qs = new URLSearchParams();
  if (params.folder_id) qs.set("folder_id", params.folder_id);
  if (params.recursive) qs.set("recursive", "true");
  if (params.q) qs.set("q", params.q);
  if (params.tag_id) qs.set("tag_id", params.tag_id);
  if (params.state) qs.set("state", params.state);
  if (params.sort) qs.set("sort", params.sort);
  if (params.page) qs.set("page", String(params.page));
  if (params.size) qs.set("size", String(params.size));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiClient.get<Page<DocumentListItem>>(`/document_library/documents${suffix}`);
}

export function getDocument(id: string): Promise<DocumentDetail> {
  return apiClient.get<DocumentDetail>(`/document_library/documents/${id}`);
}

export function getLimits(): Promise<Limits> {
  return apiClient.get<Limits>("/document_library/limits");
}

export function uploadDocument(body: {
  folder_id: string;
  file: File;
  name?: string;
  description?: string;
  tag_ids?: string[];
}): Promise<DocumentDetail> {
  const form = new FormData();
  form.set("folder_id", body.folder_id);
  form.set("file", body.file);
  if (body.name) form.set("name", body.name);
  if (body.description) form.set("description", body.description);
  for (const tagId of body.tag_ids ?? []) form.append("tag_ids", tagId);
  return apiClient.postForm<DocumentDetail>("/document_library/documents", form);
}

export function uploadVersion(
  id: string,
  body: { file: File; change_note: string },
): Promise<DocumentDetail> {
  const form = new FormData();
  form.set("file", body.file);
  form.set("change_note", body.change_note);
  return apiClient.postForm<DocumentDetail>(`/document_library/documents/${id}/versions`, form);
}

export function updateDocument(
  id: string,
  body: { name?: string; description?: string | null; tag_ids?: string[] },
): Promise<DocumentDetail> {
  return apiClient.patch<DocumentDetail>(`/document_library/documents/${id}`, body);
}

export function moveDocument(id: string, folderId: string): Promise<DocumentDetail> {
  return apiClient.post<DocumentDetail>(`/document_library/documents/${id}/move`, {
    folder_id: folderId,
  });
}

export function lockDocument(id: string): Promise<DocumentDetail> {
  return apiClient.post<DocumentDetail>(`/document_library/documents/${id}/lock`, {});
}

export function unlockDocument(id: string): Promise<DocumentDetail> {
  return apiClient.post<DocumentDetail>(`/document_library/documents/${id}/unlock`, {});
}

export function trashDocument(id: string, reason: string): Promise<DocumentDetail> {
  return apiClient.post<DocumentDetail>(`/document_library/documents/${id}/trash`, { reason });
}

export function restoreDocument(id: string): Promise<DocumentDetail> {
  return apiClient.post<DocumentDetail>(`/document_library/documents/${id}/restore`, {});
}

export function purgeDocument(id: string): Promise<void> {
  return apiClient.post<void>(`/document_library/documents/${id}/purge`, {});
}

export function bulkMove(ids: string[], folderId: string): Promise<{ count: number }> {
  return apiClient.post<{ count: number }>("/document_library/documents/bulk-move", {
    ids,
    folder_id: folderId,
  });
}

export function bulkTrash(ids: string[], reason: string): Promise<{ count: number }> {
  return apiClient.post<{ count: number }>("/document_library/documents/bulk-trash", {
    ids,
    reason,
  });
}

export function bulkTag(
  ids: string[],
  add: string[],
  remove: string[],
): Promise<{ count: number }> {
  return apiClient.post<{ count: number }>("/document_library/documents/bulk-tag", {
    ids,
    add_tag_ids: add,
    remove_tag_ids: remove,
  });
}

export function getAccessLog(id: string, page: number, size = 25): Promise<Page<AccessLogEntry>> {
  return apiClient.get<Page<AccessLogEntry>>(
    `/document_library/documents/${id}/access-log?page=${page}&size=${size}`,
  );
}

/** Word and Excel types, previewed as a PDF the server makes from the file. */
export const OFFICE_PREVIEW = new Set([
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "application/msword",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "application/vnd.ms-excel",
]);

/** Types that open in the browser: PDF and images as they are, Word and
 *  Excel as a PDF made from them (the backend refuses the rest). */
export const PREVIEWABLE = new Set(["application/pdf", "image/png", "image/jpeg", ...OFFICE_PREVIEW]);

/** What the file pickers offer: the library takes Word, Excel and PDF only. */
export const UPLOAD_ACCEPT = ".pdf,.doc,.docx,.xls,.xlsx";

/** A file the library will refuse by its name, so the user hears it before
 *  the upload — the server still decides from the file's content. */
export function typeProblem(file: File): string | null {
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  return ["pdf", "doc", "docx", "xls", "xlsx"].includes(ext)
    ? null
    : `${file.name} isn't a Word, Excel or PDF file.`;
}

/** The record a document was opened from, recorded in its access log. */
export interface ViaRecord {
  resModel: string;
  resId: string;
}

/** The bytes of one version. Each call is written to the access log. */
export function fetchVersion(
  documentId: string,
  versionId: string,
  kind: "download" | "preview",
  via?: ViaRecord,
): Promise<Blob> {
  const qs = via
    ? `?${new URLSearchParams({ via_res_model: via.resModel, via_res_id: via.resId }).toString()}`
    : "";
  return apiClient.getBlob(
    `/document_library/documents/${documentId}/versions/${versionId}/${kind}${qs}`,
  );
}

/** Download one version to the user's computer under its file name. */
export async function downloadVersion(
  documentId: string,
  version: { id: string; file_name: string },
  via?: ViaRecord,
): Promise<void> {
  const blob = await fetchVersion(documentId, version.id, "download", via);
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = version.file_name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** "12 KB", "3.4 MB". */
export function formatSize(bytes: number | null | undefined): string {
  if (bytes == null) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** "PDF", "Word", "Excel"… for a list column. */
export function fileKind(mime: string | null | undefined): string {
  if (!mime) return "—";
  const kinds: Record<string, string> = {
    "application/pdf": "PDF",
    "application/msword": "Word",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word",
    "application/vnd.ms-excel": "Excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "Excel",
    "application/vnd.ms-powerpoint": "PowerPoint",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "PowerPoint",
    "application/vnd.ms-outlook": "E-mail",
    "message/rfc822": "E-mail",
    "text/csv": "CSV",
    "text/plain": "Text",
    "text/rtf": "RTF",
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/tiff": "TIFF",
    "application/zip": "ZIP",
  };
  return kinds[mime] ?? mime;
}

export function personName(person: Person | null | undefined): string {
  return person?.full_name || person?.email || "—";
}

// ── A record's "Linked documents" ────────────────────────────────────────────

export interface LinkedDocument {
  link_id: string;
  document_id: string;
  name: string;
  state: DocumentState;
  /** The version the record shows: pinned at signature, or the latest. */
  version_id: string | null;
  version_no: number | null;
  latest_version_no: number | null;
  pinned: boolean;
  file_name: string | null;
  mime_type: string | null;
  size_bytes: number | null;
  uploaded_by: Person | null;
  uploaded_at: string | null;
  linked_by: Person | null;
  linked_at: string;
}

export interface RecordDocuments {
  can_edit: boolean;
  /** "closed", "completed"… when the record's links are frozen. */
  locked_reason: string | null;
  can_upload: boolean;
  documents: LinkedDocument[];
}

export function getRecordDocuments(resModel: string, resId: string): Promise<RecordDocuments> {
  const qs = new URLSearchParams({ res_model: resModel, res_id: resId });
  return apiClient.get<RecordDocuments>(`/document_library/links?${qs.toString()}`);
}

export function uploadToRecord(resModel: string, resId: string, file: File): Promise<RecordDocuments> {
  const form = new FormData();
  form.set("res_model", resModel);
  form.set("res_id", resId);
  form.set("file", file);
  return apiClient.postForm<RecordDocuments>("/document_library/links/upload", form);
}

export function linkDocument(documentId: string, resModel: string, resId: string): Promise<DocumentLink> {
  return apiClient.post<DocumentLink>("/document_library/links", {
    document_id: documentId,
    res_model: resModel,
    res_id: resId,
  });
}

export function unlinkDocument(linkId: string): Promise<void> {
  return apiClient.delete<void>(`/document_library/links/${linkId}`);
}

// ── Retention settings ───────────────────────────────────────────────────────

export interface RetentionSettings {
  /** The settings' audit trail; null until first saved. */
  id: string | null;
  trash_retention_days: number;
  /** null: study documents are kept until the study is released. */
  study_retention_years: number | null;
  can_edit: boolean;
  updated_by: Person | null;
  updated_at: string | null;
}

export const TRASH_DAYS_MAX = 3650;
export const STUDY_YEARS_MAX = 100;

export function getRetentionSettings(): Promise<RetentionSettings> {
  return apiClient.get<RetentionSettings>("/document_library/settings");
}

export function updateRetentionSettings(body: {
  trash_retention_days: number;
  study_retention_years: number | null;
}): Promise<RetentionSettings> {
  return apiClient.put<RetentionSettings>("/document_library/settings", body);
}
