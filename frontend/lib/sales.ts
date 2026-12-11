import { apiClient } from "@/lib/api-client";

// ── Types ────────────────────────────────────────────────────────────────────

/** `lost` is an outcome beside `sale` (won), with a reason and a date; a
 * manager can restore it. `cancel` stays an order withdrawn by us. */
export type SaleOrderState = "draft" | "sent" | "sale" | "cancel" | "lost";
export type SaleInvoiceStatus = "nothing" | "to_invoice" | "invoiced";

/** The states a quotation can still be marked lost from. */
export const OPEN_QUOTATION_STATES: readonly SaleOrderState[] = ["draft", "sent"];

export interface SaleTagSummary {
  id: string;
  name: string;
  color: string | null;
}

export interface SaleTag extends SaleTagSummary {
  usage_count: number;
}

export interface SaleLostReason {
  id: string;
  name: string;
  is_active: boolean;
  /** Quotations carrying this reason — what retiring it leaves behind. */
  usage_count: number;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface TaxSummary {
  id: string;
  name: string;
  amount: string;
}

export interface SaleOrderLine {
  id: string;
  sequence: number;
  product_id: string | null;
  description: string;
  qty: string;
  price_unit: string;
  discount: string;
  price_subtotal: string;
  price_tax: string;
  price_total: string;
  product_uom_id: string | null;
  /** What changed on this line against the previous version — printed under
   * the line on the proposal. */
  changes_note: string | null;
  taxes: TaxSummary[];
}

export interface SaleOrderInvoiceScheduleLine {
  id: string;
  order_id: string;
  sequence: number;
  /** A row of Projects' own Invoice Schedule Config — see the picker
   * that fetches them, `fetchInvoiceScheduleTemplates` in `lib/study-radar`. */
  stage_id: string;
  stage_name: string;
  percentage: string;
}

export interface SaleOrder {
  id: string;
  name: string | null;
  state: SaleOrderState;
  partner_id: string;
  partner_name: string;
  date_order: string;
  validity_date: string | null;
  is_locked: boolean;
  note: string | null;
  amount_untaxed: string;
  amount_tax: string;
  amount_total: string;
  currency: string;
  invoice_status: SaleInvoiceStatus;
  invoice_id: string | null;
  invoice_number: string | null;
  salesperson_id: string | null;
  salesperson_name: string | null;
  /** Flags this order as originating a Projects study. Only orders
   * flagged here carry an Invoice Schedule and are offered by a study's own
   * sale-order picker. */
  study_sale: boolean;
  /** Follows the state (Quotation 50 / Sent 70 / Won 100 / Lost 0) and can be
   * overtyped while the quotation is open. */
  probability: string;
  /** Stamped by Confirm — confirming is winning. */
  won_at: string | null;
  lost_at: string | null;
  lost_reason_id: string | null;
  lost_reason_name: string | null;
  /** The state Restore puts a lost quotation back into. */
  lost_from_state: SaleOrderState | null;
  additional_info: string | null;
  client_reference: string | null;
  /** Days, snapshotted from the customer when the quotation was raised. */
  payment_terms: number | null;
  tags: SaleTagSummary[];
  lines: SaleOrderLine[];
  invoice_schedule_lines: SaleOrderInvoiceScheduleLine[];
}

// ── Payloads ─────────────────────────────────────────────────────────────────

export interface SaleOrderLineCreatePayload {
  product_id?: string | null;
  description: string;
  qty?: string;
  /** Required and must be greater than zero — the API rejects 0. */
  price_unit: string;
  discount?: string;
  product_uom_id?: string | null;
  tax_ids?: string[];
  changes_note?: string | null;
}

export interface SaleOrderLineUpdatePayload {
  product_id?: string | null;
  description?: string;
  qty?: string;
  price_unit?: string;
  discount?: string;
  product_uom_id?: string | null;
  tax_ids?: string[];
  changes_note?: string | null;
}

export interface SaleOrderInvoiceScheduleLineCreatePayload {
  stage_id: string;
  stage_name: string;
  percentage: string;
}

export interface SaleOrderInvoiceScheduleLineUpdatePayload {
  stage_id?: string;
  stage_name?: string;
  percentage?: string;
}

export interface SaleOrderCreatePayload {
  partner_id: string;
  date_order: string;
  validity_date?: string | null;
  note?: string | null;
  currency?: string;
  salesperson_id?: string | null;
  study_sale?: boolean;
  probability?: string | null;
  additional_info?: string | null;
  client_reference?: string | null;
  /** Left out, the customer's own payment terms are copied in. */
  payment_terms?: number | null;
  tag_ids?: string[];
  lines?: SaleOrderLineCreatePayload[];
  invoice_schedule_lines?: SaleOrderInvoiceScheduleLineCreatePayload[];
}

export interface SaleOrderUpdatePayload {
  partner_id?: string;
  date_order?: string;
  validity_date?: string | null;
  note?: string | null;
  currency?: string;
  salesperson_id?: string | null;
  study_sale?: boolean;
  /** Only while the quotation is open; `null` returns it to what the state implies. */
  probability?: string | null;
  additional_info?: string | null;
  client_reference?: string | null;
  payment_terms?: number | null;
  tag_ids?: string[];
}

export interface SaleOrderMarkLostPayload {
  lost_reason_id: string;
  /** Logged on the quotation's thread beside the reason. */
  note?: string | null;
}

// ── API functions ─────────────────────────────────────────────────────────────

export interface FetchSaleOrdersParams {
  state?: SaleOrderState | SaleOrderState[];
  partner_id?: string;
  date_from?: string;
  date_to?: string;
  search?: string;
  page?: number;
  size?: number;
  /** A study's own picker passes `true`, so a plain commercial order can
   * never be attached to a study by accident. */
  study_sale?: boolean;
  /** Only quotations the signed-in user is the salesperson on. */
  mine?: boolean;
  salesperson_id?: string;
  /** Odoo's "Higher Probabilities" filter: ≥ 70. */
  min_probability?: number;
  tag_id?: string;
  /** Hide quotations carrying this tag, by name — "GRANT" for "Not A Grant". */
  without_tag?: string;
  /** A column key (see `SALE_ORDER_SORT_FIELDS`), optionally "-"-prefixed for
   *  descending — the same convention `chem_inventory`'s own `sort` uses. */
  sort?: string;
}

/** Backend `SALE_ORDER_SORT_COLUMNS` keys, label-ordered for the "Sort by"
 *  dropdown — kept in sync by hand since the set rarely changes. */
export const SALE_ORDER_SORT_FIELDS: { value: string; label: string }[] = [
  { value: "date_order", label: "Order Date" },
  { value: "name", label: "Reference" },
  { value: "state", label: "Status" },
  { value: "validity_date", label: "Validity Date" },
  { value: "amount_total", label: "Total" },
  { value: "invoice_status", label: "Invoice Status" },
  { value: "probability", label: "Probability" },
  { value: "client_reference", label: "Client Reference" },
  { value: "created_at", label: "Date Created" },
];

export async function fetchSaleOrders(params?: FetchSaleOrdersParams): Promise<Page<SaleOrder>> {
  const qs = new URLSearchParams();
  if (params?.search) qs.set("search", params.search);
  if (params?.partner_id) qs.set("partner_id", params.partner_id);
  if (params?.date_from) qs.set("date_from", params.date_from);
  if (params?.date_to) qs.set("date_to", params.date_to);
  if (params?.page) qs.set("page", String(params.page));
  if (params?.size) qs.set("size", String(params.size));
  if (params?.study_sale !== undefined) qs.set("study_sale", String(params.study_sale));
  if (params?.mine) qs.set("mine", "true");
  if (params?.salesperson_id) qs.set("salesperson_id", params.salesperson_id);
  if (params?.min_probability !== undefined) qs.set("min_probability", String(params.min_probability));
  if (params?.tag_id) qs.set("tag_id", params.tag_id);
  if (params?.without_tag) qs.set("without_tag", params.without_tag);
  if (params?.sort) qs.set("sort", params.sort);
  if (params?.state) {
    const states = Array.isArray(params.state) ? params.state : [params.state];
    states.forEach((s) => qs.append("state", s));
  }
  const query = qs.toString();
  return apiClient.get<Page<SaleOrder>>(`/sales/orders${query ? `?${query}` : ""}`);
}

export async function getSaleOrder(id: string): Promise<SaleOrder> {
  return apiClient.get<SaleOrder>(`/sales/orders/${id}`);
}

export async function createSaleOrder(data: SaleOrderCreatePayload): Promise<SaleOrder> {
  return apiClient.post<SaleOrder>("/sales/orders", data);
}

export async function updateSaleOrder(id: string, data: SaleOrderUpdatePayload): Promise<SaleOrder> {
  return apiClient.patch<SaleOrder>(`/sales/orders/${id}`, data);
}

export async function deleteSaleOrder(id: string): Promise<void> {
  return apiClient.delete<void>(`/sales/orders/${id}`);
}

export async function bulkDeleteSaleOrders(ids: string[]): Promise<{ deleted: number }> {
  return apiClient.post<{ deleted: number }>("/sales/orders/bulk-delete", { ids });
}

export async function confirmSaleOrder(id: string): Promise<SaleOrder> {
  return apiClient.post<SaleOrder>(`/sales/orders/${id}/confirm`, {});
}

export interface SaleOrderSendPreview {
  /** Null when the customer has no email on file — the compose panel asks for one. */
  to: string | null;
  subject: string;
  /** Rich-text (HTML). */
  body: string;
}

export interface SaleOrderSendPayload {
  to?: string | null;
  subject?: string | null;
  body?: string | null;
}

/** Defaults for the Send by Email compose panel — read-only, nothing is sent. */
export function fetchSendQuotationPreview(id: string): Promise<SaleOrderSendPreview> {
  return apiClient.get<SaleOrderSendPreview>(`/sales/orders/${id}/send/preview`);
}

export async function sendQuotation(id: string, data: SaleOrderSendPayload = {}): Promise<SaleOrder> {
  return apiClient.post<SaleOrder>(`/sales/orders/${id}/send`, data);
}

export async function cancelSaleOrder(id: string): Promise<SaleOrder> {
  return apiClient.post<SaleOrder>(`/sales/orders/${id}/cancel`, {});
}

export async function lockSaleOrder(id: string): Promise<SaleOrder> {
  return apiClient.post<SaleOrder>(`/sales/orders/${id}/lock`, {});
}

export async function unlockSaleOrder(id: string): Promise<SaleOrder> {
  return apiClient.post<SaleOrder>(`/sales/orders/${id}/unlock`, {});
}

export async function resetSaleOrderToDraft(id: string): Promise<SaleOrder> {
  return apiClient.post<SaleOrder>(`/sales/orders/${id}/reset-to-draft`, {});
}

// Outcomes
export async function markSaleOrderLost(id: string, data: SaleOrderMarkLostPayload): Promise<SaleOrder> {
  return apiClient.post<SaleOrder>(`/sales/orders/${id}/mark-lost`, data);
}

export async function bulkMarkSaleOrdersLost(
  ids: string[],
  data: SaleOrderMarkLostPayload,
): Promise<{ marked: number }> {
  return apiClient.post<{ marked: number }>("/sales/orders/bulk-mark-lost", { ids, ...data });
}

/** Manager-only (`restore`): back to the state the quotation was lost from. */
export async function restoreSaleOrder(id: string): Promise<SaleOrder> {
  return apiClient.post<SaleOrder>(`/sales/orders/${id}/restore`, {});
}

// Configuration: lost reasons
export async function fetchLostReasons(params?: { include_inactive?: boolean }): Promise<SaleLostReason[]> {
  const qs = params?.include_inactive ? "?include_inactive=true" : "";
  return apiClient.get<SaleLostReason[]>(`/sales/lost-reasons${qs}`);
}

export async function createLostReason(data: { name: string; is_active?: boolean }): Promise<SaleLostReason> {
  return apiClient.post<SaleLostReason>("/sales/lost-reasons", data);
}

export async function updateLostReason(
  id: string,
  data: { name?: string; is_active?: boolean },
): Promise<SaleLostReason> {
  return apiClient.patch<SaleLostReason>(`/sales/lost-reasons/${id}`, data);
}

export async function deleteLostReason(id: string): Promise<void> {
  return apiClient.delete<void>(`/sales/lost-reasons/${id}`);
}

// Configuration: tags
export async function fetchSaleTags(): Promise<SaleTag[]> {
  return apiClient.get<SaleTag[]>("/sales/tags");
}

export async function createSaleTag(data: { name: string; color?: string | null }): Promise<SaleTag> {
  return apiClient.post<SaleTag>("/sales/tags", data);
}

export async function updateSaleTag(
  id: string,
  data: { name?: string; color?: string | null },
): Promise<SaleTag> {
  return apiClient.patch<SaleTag>(`/sales/tags/${id}`, data);
}

export async function deleteSaleTag(id: string): Promise<void> {
  return apiClient.delete<void>(`/sales/tags/${id}`);
}

export function fetchSaleOrderPdf(id: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(`/sales/orders/${id}/pdf?inline=${inline}`);
}

// Invoice
export interface SaleOrderCreateInvoicePayload {
  journal_id: string;
  account_id: string;
  invoice_date: string;
  due_date?: string | null;
}

export async function createSaleOrderInvoice(orderId: string, data: SaleOrderCreateInvoicePayload): Promise<SaleOrder> {
  return apiClient.post<SaleOrder>(`/sales/orders/${orderId}/invoice`, data);
}

// Sale Order Lines
export async function addSaleOrderLine(orderId: string, data: SaleOrderLineCreatePayload): Promise<SaleOrderLine> {
  return apiClient.post<SaleOrderLine>(`/sales/orders/${orderId}/lines`, data);
}

export async function updateSaleOrderLine(orderId: string, lineId: string, data: SaleOrderLineUpdatePayload): Promise<SaleOrderLine> {
  return apiClient.patch<SaleOrderLine>(`/sales/orders/${orderId}/lines/${lineId}`, data);
}

export async function deleteSaleOrderLine(orderId: string, lineId: string): Promise<void> {
  return apiClient.delete<void>(`/sales/orders/${orderId}/lines/${lineId}`);
}

// Invoice Schedule Lines (Study Sale only)
export async function addSaleOrderInvoiceScheduleLine(
  orderId: string,
  data: SaleOrderInvoiceScheduleLineCreatePayload,
): Promise<SaleOrderInvoiceScheduleLine> {
  return apiClient.post<SaleOrderInvoiceScheduleLine>(
    `/sales/orders/${orderId}/invoice-schedule-lines`,
    data,
  );
}

export async function updateSaleOrderInvoiceScheduleLine(
  orderId: string,
  lineId: string,
  data: SaleOrderInvoiceScheduleLineUpdatePayload,
): Promise<SaleOrderInvoiceScheduleLine> {
  return apiClient.patch<SaleOrderInvoiceScheduleLine>(
    `/sales/orders/${orderId}/invoice-schedule-lines/${lineId}`,
    data,
  );
}

export async function deleteSaleOrderInvoiceScheduleLine(orderId: string, lineId: string): Promise<void> {
  return apiClient.delete<void>(`/sales/orders/${orderId}/invoice-schedule-lines/${lineId}`);
}

// ── Helpers ───────────────────────────────────────────────────────────────────

export const SALE_STATE_LABELS: Record<SaleOrderState, string> = {
  draft: "Quotation",
  sent: "Quotation Sent",
  sale: "Sales Order",
  cancel: "Cancelled",
  lost: "Lost",
};

export const SALE_STATE_COLORS: Record<SaleOrderState, string> = {
  draft:  "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  sent:   "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  sale:   "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  cancel: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
  // Grey, not red: lost is an ordinary outcome of selling, not an error.
  lost:   "bg-zinc-100 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300",
};

/** Probability as the list shows it: a whole percentage. */
export function formatProbability(value: string | number): string {
  const n = typeof value === "number" ? value : parseFloat(value);
  return Number.isFinite(n) ? `${Math.round(n)}%` : "—";
}
