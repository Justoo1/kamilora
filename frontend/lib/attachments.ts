import { ApiError, apiClient } from "@/lib/api-client";

// ── Types ─────────────────────────────────────────────────────────────────────

export interface AttachmentAuthor {
  id: string;
  full_name: string | null;
  email: string | null;
  picture: string | null;
}

export interface Attachment {
  id: string;
  res_model: string;
  res_id: string;
  res_name: string | null;
  file_name: string;
  mime_type: string;
  size_bytes: number;
  uploaded_by: AttachmentAuthor | null;
  created_at: string;
}

// ── API ─────────────────────────────────────────────────────────────────────

export function listAttachments(
  resModel: string,
  resId: string,
): Promise<Attachment[]> {
  const qs = new URLSearchParams({ res_model: resModel, res_id: resId });
  return apiClient.get<Attachment[]>(`/attachments?${qs.toString()}`);
}

export function uploadAttachment(
  resModel: string,
  resId: string,
  file: File,
): Promise<Attachment> {
  const form = new FormData();
  form.set("res_model", resModel);
  form.set("res_id", resId);
  form.set("file", file);
  return apiClient.postForm<Attachment>("/attachments", form);
}

export function deleteAttachment(attachmentId: string): Promise<void> {
  return apiClient.delete<void>(`/attachments/${attachmentId}`);
}

export function downloadAttachment(attachmentId: string): Promise<Blob> {
  return apiClient.getBlob(`/attachments/${attachmentId}/download`);
}

// ── Settings → Technical admin list (platform admins only) ──────────────────

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export function fetchAllAttachments(params: {
  q?: string;
  sort?: string;
  page?: number;
  size?: number;
}): Promise<Page<Attachment>> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.page) qs.set("page", String(params.page));
  if (params.size) qs.set("size", String(params.size));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiClient.get<Page<Attachment>>(`/attachments/admin${suffix}`);
}

export function bulkDeleteAttachments(ids: string[]): Promise<void> {
  return apiClient.post<void>("/attachments/admin/bulk-delete", { ids });
}

/** Every column on the row — the admin form view. */
export interface AttachmentDetail extends Attachment {
  updated_at: string;
  storage_backend: string;
  storage_key: string;
  checksum_sha256: string;
}

export function fetchAttachmentDetail(id: string): Promise<AttachmentDetail> {
  return apiClient.get<AttachmentDetail>(`/attachments/admin/${id}`);
}

/** Human-readable size: "12 KB", "3.4 MB". */
export function formatAttachmentSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Same shape as `chatterErrorMessage` (`lib/chatter.ts`) — a field-level
 *  action name completes the sentence, e.g. "upload that file". */
export function attachmentErrorMessage(
  error: unknown,
  action = "load the attachments",
): string {
  if (error instanceof ApiError) {
    if (error.status === 401) {
      return "Your session has expired. Sign in again to continue.";
    }
    if (error.status === 403) {
      return `You don't have permission to ${action}. Ask an administrator for access to this record.`;
    }
    if (error.status === 404) {
      return `Couldn't ${action} — this record isn't available to you, or it has been removed.`;
    }
    if (error.status === 413) {
      return "That file is too large to upload.";
    }
    if (error.status === 400 || error.status === 422) {
      return error.message || `Couldn't ${action}.`;
    }
    if (error.status >= 500) {
      return `The server couldn't ${action} (error ${error.status}). Try again shortly.`;
    }
    if (error.message) return error.message;
  }
  return `Couldn't ${action}. Check your connection and try again.`;
}
