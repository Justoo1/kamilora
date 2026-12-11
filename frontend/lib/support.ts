import { apiClient } from "@/lib/api-client";
import type { ChatterMessage } from "@/lib/chatter";
import type { FetchRecordPage } from "@/lib/record-pager";

// ── Types ─────────────────────────────────────────────────────────────────────

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export type SupportTicketStatus = "open" | "resolved" | "closed";
export type SlackSyncStatus = "pending" | "posted" | "failed";

/** Display labels — never render the raw enum code (CB-17). */
export const SUPPORT_TICKET_STATUS_LABELS: Record<SupportTicketStatus, string> = {
  open: "Open",
  resolved: "Resolved",
  closed: "Closed",
};

export const SLACK_SYNC_STATUS_LABELS: Record<SlackSyncStatus, string> = {
  pending: "Syncing",
  posted: "Synced",
  failed: "Sync failed",
};

/** Column lengths, mirrored on the inputs as `maxLength` (CB-10). */
export const TICKET_SUBJECT_MAX = 255;

export interface TicketListItem {
  id: string;
  subject: string;
  status: SupportTicketStatus;
  slack_sync_status: SlackSyncStatus;
  created_at: string;
  updated_at: string;
}

export type TicketDetail = TicketListItem;

export interface TicketCreate {
  subject: string;
  body: string;
}

export interface GetTicketsParams {
  status?: SupportTicketStatus;
  /** Free-text search over subject and description. */
  q?: string;
  /** Column key, `-`-prefixed for descending (`lib/list-sort.ts::sortParam`). */
  sort?: string;
  page?: number;
  size?: number;
}

// ── API ─────────────────────────────────────────────────────────────────────

export function listMyTickets(params: GetTicketsParams = {}): Promise<Page<TicketListItem>> {
  const qs = new URLSearchParams();
  if (params.status) qs.set("status", params.status);
  if (params.q?.trim()) qs.set("q", params.q.trim());
  if (params.sort) qs.set("sort", params.sort);
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<TicketListItem>>(`/support/tickets${query ? `?${query}` : ""}`);
}

/** Record-pager scope for My Tickets → ticket page (components/shared/RecordPager). */
export const SUPPORT_TICKET_PAGER_SCOPE = "support.tickets";

/** One page of My Tickets' ids, in its order — lets the record pager step past the loaded page. */
export const fetchTicketPagerPage: FetchRecordPage = (query, page, size) =>
  listMyTickets({ ...(query as GetTicketsParams), page, size }).then((r) => ({
    ids: r.items.map((t) => t.id),
    total: r.total,
  }));

export function createTicket(data: TicketCreate): Promise<TicketDetail> {
  return apiClient.post<TicketDetail>("/support/tickets", data);
}

export function getTicket(id: string): Promise<TicketDetail> {
  return apiClient.get<TicketDetail>(`/support/tickets/${id}`);
}

export function updateTicketStatus(
  id: string,
  status: SupportTicketStatus,
): Promise<TicketDetail> {
  return apiClient.patch<TicketDetail>(`/support/tickets/${id}`, { status });
}

export function listTicketMessages(
  id: string,
  params?: { limit?: number; before?: string },
): Promise<ChatterMessage[]> {
  const qs = new URLSearchParams();
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.before) qs.set("before", params.before);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiClient.get<ChatterMessage[]>(`/support/tickets/${id}/messages${suffix}`);
}

export function postTicketReply(id: string, body: string): Promise<ChatterMessage> {
  return apiClient.post<ChatterMessage>(`/support/tickets/${id}/messages`, { body });
}

export function uploadAttachment(file: File): Promise<{ url: string }> {
  const form = new FormData();
  form.append("file", file);
  return apiClient.postForm<{ url: string }>("/support/attachments", form);
}
