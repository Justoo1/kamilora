import { apiClient } from "@/lib/api-client";
import type { Page } from "@/lib/accounting";

// ── Types (mirror backend/app/api/v1/accounting/schemas.py) ──────────────────

export interface OutstandingCreditItem {
  line_id: string;
  move_id: string;
  move_name: string;
  ref: string | null;
  date: string;
  due_date: string | null;
  partner_id: string | null;
  open_amount: string;
  /** payment | credit_note | other */
  source: "payment" | "credit_note" | "other";
  currency: string;
  suggested_amount: string;
}

export interface AppliedCreditItem {
  partial_id: string;
  counterpart_line_id: string;
  move_name: string | null;
  ref: string | null;
  date: string;
  amount: string;
  matching_code: string | null;
  source: "payment" | "credit_note" | "other";
  created_by: string | null;
  created_at: string;
}

export interface JournalItemResponse {
  id: string;
  move_id: string;
  move_name: string;
  move_state: "draft" | "posted";
  journal_id: string;
  journal_name: string;
  account_id: string;
  account_code: string;
  account_name: string;
  partner_id: string | null;
  partner_name: string | null;
  name: string;
  ref: string | null;
  date: string;
  due_date: string | null;
  debit: string;
  credit: string;
  balance: string;
  amount_residual: string;
  reconciled: boolean;
  matching_number: string | null;
}

export interface JournalItemsParams {
  date_from?: string;
  date_to?: string;
  account_id?: string;
  partner_id?: string;
  journal_id?: string;
  state?: "posted" | "draft" | "all";
  matching?: string;
  unreconciled?: boolean;
  receivable?: boolean;
  payable?: boolean;
  overdue?: boolean;
  q?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export interface MatchingGroupLine {
  id: string;
  move_id: string;
  account_id: string;
  partner_id: string | null;
  debit: string;
  credit: string;
  amount_residual: string;
  reconciled: boolean;
  matching_number: string | null;
}

export interface ReconciliationLogEntry {
  id: string;
  action: "reconcile" | "unreconcile";
  line_ids: string[];
  partial_ids: string[];
  matching_code: string | null;
  amount: string;
  reason: string | null;
  user_id: string | null;
  created_at: string;
}

export const OUTSTANDING_SOURCE_LABELS: Record<OutstandingCreditItem["source"], string> = {
  payment: "Payment",
  credit_note: "Credit note",
  other: "Other",
};

// ── Fetchers ──────────────────────────────────────────────────────────────────

export function fetchOutstandingCredits(invoiceId: string): Promise<OutstandingCreditItem[]> {
  return apiClient.get<OutstandingCreditItem[]>(
    `/accounting/invoices/${invoiceId}/outstanding`,
  );
}

export function applyOutstandingCredits(
  invoiceId: string,
  data: { line_ids: string[]; amount?: string },
) {
  return apiClient.post(`/accounting/invoices/${invoiceId}/outstanding/apply`, data);
}

export function fetchAppliedCredits(invoiceId: string): Promise<AppliedCreditItem[]> {
  return apiClient.get<AppliedCreditItem[]>(`/accounting/invoices/${invoiceId}/reconciled`);
}

export function unreconcile(data: {
  partial_ids?: string[];
  line_ids?: string[];
  full_reconcile_id?: string;
  reason: string;
}): Promise<void> {
  return apiClient.post(`/accounting/unreconcile`, data) as Promise<void>;
}

export function fetchMatchingGroup(code: string): Promise<MatchingGroupLine[]> {
  return apiClient.get<MatchingGroupLine[]>(
    `/accounting/matching/${encodeURIComponent(code)}`,
  );
}

export function fetchJournalItems(params: JournalItemsParams): Promise<Page<JournalItemResponse>> {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    qs.set(key, String(value));
  }
  return apiClient.get<Page<JournalItemResponse>>(`/accounting/journal-items?${qs}`);
}

export function fetchJournalItem(id: string): Promise<JournalItemResponse> {
  return apiClient.get<JournalItemResponse>(`/accounting/journal-items/${id}`);
}

export function fetchJournalItemMatchingGroup(id: string): Promise<MatchingGroupLine[]> {
  return apiClient.get<MatchingGroupLine[]>(`/accounting/journal-items/${id}/matching-group`);
}

export function fetchReconciliationLog(params?: {
  user_id?: string;
  matching_code?: string;
  limit?: number;
  offset?: number;
}): Promise<ReconciliationLogEntry[]> {
  const qs = new URLSearchParams();
  if (params?.user_id) qs.set("user_id", params.user_id);
  if (params?.matching_code) qs.set("matching_code", params.matching_code);
  if (params?.limit != null) qs.set("limit", String(params.limit));
  if (params?.offset != null) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs}` : "";
  return apiClient.get<ReconciliationLogEntry[]>(`/accounting/reconciliation-log${suffix}`);
}
