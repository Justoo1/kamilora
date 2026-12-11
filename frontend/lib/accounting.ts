import { apiClient } from "@/lib/api-client";
import type { FetchRecordPage } from "@/lib/record-pager";

// ── Types ────────────────────────────────────────────────────────────────────

export type InvoiceStatus = "draft" | "posted" | "paid" | "reversed" | "cancelled";
export type InvoiceType = "out_invoice" | "in_invoice" | "out_refund" | "in_refund";

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface InvoiceListItem {
  id: string;
  number: string;
  invoice_type: InvoiceType;
  partner_id: string;
  date: string;
  due_date: string | null;
  status: InvoiceStatus;
  currency: string;
  amount_total: string;
  amount_residual: string;
  ref: string | null;
  /** Resolved by the list endpoint so a page needn't fetch each partner. */
  partner_name?: string | null;
}

// ── Labels (CB-17: never render a raw enum value) ─────────────────────────────

export const INVOICE_STATUS_LABELS: Record<InvoiceStatus, string> = {
  draft: "Draft",
  posted: "Posted",
  paid: "Paid",
  reversed: "Reversed",
  cancelled: "Cancelled",
};

export const INVOICE_TYPE_LABELS: Record<InvoiceType, string> = {
  out_invoice: "Customer Invoice",
  in_invoice: "Vendor Bill",
  out_refund: "Customer Credit Note",
  in_refund: "Vendor Credit Note",
};

export const PAYMENT_RECORD_STATE_LABELS: Record<string, string> = {
  draft: "Draft",
  posted: "Posted",
  cancelled: "Cancelled",
};

export const BANK_STATEMENT_STATE_LABELS: Record<string, string> = {
  draft: "Draft",
  open: "Open",
  reconciled: "Reconciled",
  cancelled: "Cancelled",
};

export const ACCOUNT_TYPE_LABELS: Record<string, string> = {
  asset: "Asset",
  liability: "Liability",
  equity: "Equity",
  income: "Income",
  expense: "Expense",
};

export const JOURNAL_TYPE_LABELS: Record<string, string> = {
  sales: "Sales",
  purchase: "Purchase",
  cash: "Cash",
  bank: "Bank",
  miscellaneous: "Miscellaneous",
  "credit card": "Credit Card",
};

export const TAX_USE_LABELS: Record<string, string> = {
  sale: "Sales",
  purchase: "Purchases",
  none: "None",
};

export const TAX_AMOUNT_TYPE_LABELS: Record<string, string> = {
  percent: "Percentage",
  fixed: "Fixed",
  division: "Percentage of price (tax included)",
};

// ── Input bounds (mirror backend/app/api/v1/accounting/schemas.py) ────────────

/** Largest amount any money field accepts (backend MAX_MONEY). */
export const MAX_AMOUNT = 9_999_999_999.99;
/** Largest quantity a line accepts (backend MAX_QUANTITY). */
export const MAX_QUANTITY = 9_999_999_999.9999;

/** Number of decimals typed into a numeric input string ("1.234" → 3). */
export function decimalsIn(value: string): number {
  const dot = value.indexOf(".");
  return dot === -1 ? 0 : value.length - dot - 1;
}

/** Trim a stored decimal for display without padding: "2.000000" → "2", "1.500000" → "1.5". */
export function formatQuantity(value: string | number, maxDp = 6): string {
  const n = typeof value === "string" ? parseFloat(value) : value;
  if (!Number.isFinite(n)) return "0";
  return n.toLocaleString("en-US", { maximumFractionDigits: maxDp });
}

export interface PartnerSummary {
  id: string;
  name: string;
  payment_terms?: number | null;
}

export type CashFlowSection = "operating" | "investing" | "financing" | "unclassified";

export interface AccountResponse {
  id: string;
  code: string;
  name: string;
  type: string;
  is_reconcilable: boolean;
  is_active: boolean;
  notes?: string | null;
  cash_flow_section?: CashFlowSection | null;
  // Net balance (debit - credit) over posted move lines, as a decimal string.
  balance?: string;
}

export interface AccountCreate {
  code: string;
  name: string;
  type: string;
  is_reconcilable: boolean;
  notes?: string | null;
  cash_flow_section?: CashFlowSection | null;
}

export interface AccountUpdatePayload {
  name?: string;
  is_reconcilable?: boolean;
  is_active?: boolean;
  notes?: string | null;
  cash_flow_section?: CashFlowSection | null;
}

export interface InvoiceLineCreate {
  account_id: string;
  description: string;
  quantity: string;
  price_unit: string;
  discount?: string;
  tax_ids?: string[];
  /** NAP-141 — what the line is for. Optional; services have no product. */
  product_id?: string | null;
  /**
   * Which stock transfers this line settles, and how much of each. A bill
   * clears Stock Input, an invoice clears Stock Output. Omit for lines that
   * have nothing to do with stock — they post exactly as they always did.
   */
  settlements?: { stock_move_id: string; quantity: string }[];
}

export interface InvoiceCreatePayload {
  partner_id: string;
  journal_id: string;
  date: string;
  due_date?: string | null;
  invoice_type: "out_invoice";
  currency: string;
  ref?: string | null;
  po_number?: string | null;
  study_number?: string | null;
  note?: string | null;
  lines: InvoiceLineCreate[];
}

// ── Helpers ──────────────────────────────────────────────────────────────────

const CURRENCY_SYMBOLS: Record<string, string> = {
  USD: "$",
  EUR: "€",
  GBP: "£",
  JPY: "¥",
  CAD: "CA$",
  AUD: "A$",
  CHF: "Fr",
  CNY: "¥",
  INR: "₹",
  AED: "AED",
  KES: "KSh",
  GHS: "GH₵",
  ZAR: "R",
  NZD: "NZ$",
  SGD: "S$",
  HKD: "HK$",
  MXN: "MX$",
  BRL: "R$",
  SEK: "kr",
  NOK: "kr",
  DKK: "kr",
};

export function formatCurrency(
  amount: string | number,
  currency: string,
  decimalPlaces = 2,
): string {
  const symbol = CURRENCY_SYMBOLS[currency.toUpperCase()] ?? currency;
  const num = typeof amount === "string" ? parseFloat(amount) : amount;
  return `${symbol}${num.toLocaleString("en-US", {
    minimumFractionDigits: decimalPlaces,
    maximumFractionDigits: decimalPlaces,
  })}`;
}

/**
 * Normalize a decimal string for display inside a numeric <input>: round to
 * `maxDp` places and drop trailing zeros, e.g. "19200.000000" → "19200",
 * "4.500000" → "4.5". Returns "" for non-numeric input.
 *
 * Used as a stopgap until the global number/currency-format system lands; it
 * keeps stored 6-dp decimals from rendering as a wall of zeros in form fields.
 */
export function cleanDecimalInput(value: string | number, maxDp = 2): string {
  const n = typeof value === "string" ? parseFloat(value) : value;
  if (isNaN(n)) return "";
  return String(parseFloat(n.toFixed(maxDp)));
}

/** @deprecated Measures "today" in the browser's zone. Use `OverdueBadge` /
 *  `isPastDue(due, settings.timezone)` from `lib/format.ts` (CB-03). */
export function isOverdue(due_date: string | null): boolean {
  if (!due_date) return false;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return new Date(due_date) < today;
}

// ── Pagination ────────────────────────────────────────────────────────────────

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

// ── API calls ─────────────────────────────────────────────────────────────────

export interface GetInvoicesParams {
  status?: string;
  partner_id?: string;
  page?: number;
  size?: number;
}

export function getInvoices(params: GetInvoicesParams = {}): Promise<Page<InvoiceListItem>> {
  const qs = new URLSearchParams();
  if (params.status) qs.set("status", params.status);
  if (params.partner_id) qs.set("partner_id", params.partner_id);
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<InvoiceListItem>>(
    `/accounting/invoices${query ? `?${query}` : ""}`,
  );
}

export function getBills(params: GetInvoicesParams = {}): Promise<Page<InvoiceListItem>> {
  const qs = new URLSearchParams();
  if (params.status) qs.set("status", params.status);
  if (params.partner_id) qs.set("partner_id", params.partner_id);
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<InvoiceListItem>>(
    `/accounting/bills${query ? `?${query}` : ""}`,
  );
}

export function getPartner(id: string): Promise<PartnerSummary> {
  return apiClient.get<PartnerSummary>(`/partners/${id}`);
}

// ── Invoice detail types ──────────────────────────────────────────────────────

export interface InvoiceLine {
  id: string;
  invoice_id: string;
  account_id: string;
  description: string;
  quantity: string;
  price_unit: string;
  discount: string;
  subtotal: string;
  price_tax?: string;
  price_total?: string;
  tax_ids?: string[];
}

export interface InvoiceResponse extends InvoiceListItem {
  company_id: string;
  journal_id: string;
  move_id: string | null;
  source_invoice_id: string | null;
  amount_untaxed: string;
  ref: string | null;
  po_number: string | null;
  study_number: string | null;
  note: string | null;
  lines: InvoiceLine[];
  created_at: string;
  updated_at: string;
}

/** Persisted state of a payment record (distinct from the invoice-derived
 *  settlement state {@link PaymentState} used by InvoiceStatusBadge). */
export type PaymentRecordState = "draft" | "posted" | "cancelled";

export interface PaymentResponse {
  id: string;
  company_id: string;
  partner_id: string;
  journal_id: string;
  invoice_id: string | null;
  move_id: string | null;
  date: string;
  amount: string;
  currency: string;
  ref: string | null;
  state: PaymentRecordState;
  is_reconciled: boolean;
  created_at: string;
}

export interface JournalResponse {
  id: string;
  company_id: string;
  name: string;
  code: string;
  type: string;
  default_debit_account_id: string | null;
  default_credit_account_id: string | null;
  // Total turnover (SUM of debits) over posted move lines, as a decimal string.
  balance?: string;
  created_at: string;
}

export type PaymentState = "draft" | "unpaid" | "partial" | "paid" | "reversed" | "cancelled";

export function getPaymentState(
  status: InvoiceStatus,
  amountTotal: string,
  amountResidual: string,
): PaymentState {
  if (status === "draft") return "draft";
  if (status === "cancelled") return "cancelled";
  if (status === "reversed") return "reversed";
  if (status === "paid") return "paid";
  const total = parseFloat(amountTotal);
  const residual = parseFloat(amountResidual);
  if (residual <= 0) return "paid";
  if (residual < total) return "partial";
  return "unpaid";
}

// ── Invoice detail API calls ──────────────────────────────────────────────────

export function fetchInvoice(id: string): Promise<InvoiceResponse> {
  return apiClient.get<InvoiceResponse>(`/accounting/invoices/${id}`);
}

/** The printed PDF — shared by Invoice, Bill and Credit Note (one endpoint,
 *  `invoice_type`-aware on the backend). `inline=true` (the default) opens in
 *  the browser rather than forcing a download. */
export function fetchInvoicePdf(id: string, inline = true): Promise<Blob> {
  return apiClient.getBlob(`/accounting/invoices/${id}/pdf?inline=${inline}`);
}

export function confirmInvoice(id: string): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/invoices/${id}/post`, {});
}

export function deleteInvoice(id: string): Promise<void> {
  return apiClient.delete<void>(`/accounting/invoices/${id}`);
}

/** Reason is a recorded audit value (CLAUDE.md) for Reset to Draft / Cancel. */
export interface ResetOrCancelData {
  reason: string;
}

export function resetInvoiceToDraft(id: string, data: ResetOrCancelData): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/invoices/${id}/reset-to-draft`, data);
}

export function cancelInvoice(id: string, data: ResetOrCancelData): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/invoices/${id}/cancel`, data);
}

export interface ReverseInvoiceData {
  date: string;
  ref?: string;
  journal_id?: string;
}

export function reverseInvoice(id: string, data: ReverseInvoiceData): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/invoices/${id}/reverse`, data);
}

export interface RegisterPaymentData {
  partner_id: string;
  journal_id: string;
  /** Invoice/bill being settled. Omit for standalone/unallocated payments. */
  invoice_id?: string;
  /** AR/AP account to settle against. Derived from the invoice journal if omitted. */
  credit_account_id?: string;
  date: string;
  amount: string;
  currency: string;
  ref?: string;
}

export function registerPayment(data: RegisterPaymentData): Promise<PaymentResponse> {
  return apiClient.post<PaymentResponse>(`/accounting/payments`, data);
}

/** A payment has no reset-to-draft of its own (it posts immediately on
 *  registration) — this is its only undo: unreconciles whatever it settled
 *  and reopens that invoice, same as cancelling it by hand would. */
export function cancelPayment(
  paymentId: string,
  reason: string,
): Promise<PaymentResponse> {
  return apiClient.post<PaymentResponse>(`/accounting/payments/${paymentId}/cancel`, {
    reason,
  });
}

/** Only a cancelled payment can be deleted — cancel it first. */
export function deletePayment(paymentId: string): Promise<void> {
  return apiClient.delete<void>(`/accounting/payments/${paymentId}`);
}

/** Removes the match against whatever this payment settled — the payment
 *  stays posted (its journal entry is untouched) and is freed to be applied
 *  to a different document, the same as any other outstanding credit.
 *  Distinct from `cancelPayment`, which voids the payment outright. */
export function unreconcilePayment(
  paymentId: string,
  reason: string,
): Promise<PaymentResponse> {
  return apiClient.post<PaymentResponse>(
    `/accounting/payments/${paymentId}/unreconcile`,
    { reason },
  );
}

/** Applies a free (unreconciled) payment to an invoice/bill directly from
 *  the payment's own page — the reverse of `unreconcilePayment`. No reason:
 *  this only ever moves money toward a match, the same as applying any
 *  other outstanding credit, which asks for none either. */
export function reconcilePayment(
  paymentId: string,
  invoiceId: string,
): Promise<PaymentResponse> {
  return apiClient.post<PaymentResponse>(
    `/accounting/payments/${paymentId}/reconcile`,
    { invoice_id: invoiceId },
  );
}

export async function fetchInvoicePayments(invoiceId: string): Promise<PaymentResponse[]> {
  const qs = new URLSearchParams({ invoice_id: invoiceId, size: "100" });
  const page = await apiClient.get<Page<PaymentResponse>>(`/accounting/payments?${qs}`);
  return page.items;
}

export function fetchJournals(): Promise<JournalResponse[]> {
  return apiClient.get<JournalResponse[]>(`/accounting/journals`);
}

export function fetchAccounts(): Promise<AccountResponse[]> {
  return apiClient.get<AccountResponse[]>(`/accounting/accounts`);
}

/** Record-pager scope for the Chart of Accounts → account page (the list is loaded whole). */
export const ACCOUNT_PAGER_SCOPE = "accounting.accounts";

export function fetchAccountsFiltered(active?: boolean): Promise<AccountResponse[]> {
  const qs = active !== undefined ? `?active=${active}` : "";
  return apiClient.get<AccountResponse[]>(`/accounting/accounts${qs}`);
}

export function createAccount(data: AccountCreate): Promise<AccountResponse> {
  return apiClient.post<AccountResponse>(`/accounting/accounts`, data);
}

export function deleteAccount(id: string): Promise<void> {
  return apiClient.delete<void>(`/accounting/accounts/${id}`);
}

export function updateAccount(id: string, data: AccountUpdatePayload): Promise<AccountResponse> {
  return apiClient.patch<AccountResponse>(`/accounting/accounts/${id}`, data);
}

export function createInvoice(data: InvoiceCreatePayload): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/invoices`, data);
}

export interface GetInvoicesParamsExtended extends GetInvoicesParams {
  date_from?: string;
  date_to?: string;
  /** Free-text search: number, reference or partner name. */
  q?: string;
  /** Column key, "-"-prefixed for descending — see INVOICE_SORT_FIELDS. */
  sort?: string;
}

/** Sort keys the invoice / bill / credit-note lists accept. */
export type InvoiceSortField =
  | "number" | "ref" | "partner" | "date" | "due_date"
  | "amount_total" | "amount_residual" | "status" | "invoice_type";

export function getInvoicesFiltered(params: GetInvoicesParamsExtended = {}): Promise<Page<InvoiceListItem>> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.status) qs.set("status", params.status);
  if (params.partner_id) qs.set("partner_id", params.partner_id);
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<InvoiceListItem>>(
    `/accounting/invoices${query ? `?${query}` : ""}`,
  );
}

export function getBillsFiltered(params: GetInvoicesParamsExtended = {}): Promise<Page<InvoiceListItem>> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.status) qs.set("status", params.status);
  if (params.partner_id) qs.set("partner_id", params.partner_id);
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<InvoiceListItem>>(
    `/accounting/bills${query ? `?${query}` : ""}`,
  );
}

// Record-pager scopes for the registers → detail pages (components/shared/RecordPager).
// One per detail route: invoices and bills share a detail component but not a route.
export const INVOICE_PAGER_SCOPE = "accounting.invoices";
export const BILL_PAGER_SCOPE = "accounting.bills";

/** One page of the invoice register's ids, in its order — lets the record pager step past the loaded page. */
export const fetchInvoicePagerPage: FetchRecordPage = (query, page, size) =>
  getInvoicesFiltered({ ...(query as GetInvoicesParamsExtended), page, size }).then((r) => ({
    ids: r.items.map((i) => i.id),
    total: r.total,
  }));

/** One page of the vendor-bill register's ids, in its order. */
export const fetchBillPagerPage: FetchRecordPage = (query, page, size) =>
  getBillsFiltered({ ...(query as GetInvoicesParamsExtended), page, size }).then((r) => ({
    ids: r.items.map((i) => i.id),
    total: r.total,
  }));

export function fetchBill(id: string): Promise<InvoiceResponse> {
  return apiClient.get<InvoiceResponse>(`/accounting/bills/${id}`);
}

export function confirmBill(id: string): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/bills/${id}/post`, {});
}

export function deleteBill(id: string): Promise<void> {
  return apiClient.delete<void>(`/accounting/bills/${id}`);
}

export function resetBillToDraft(id: string, data: ResetOrCancelData): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/bills/${id}/reset-to-draft`, data);
}

export function cancelBill(id: string, data: ResetOrCancelData): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/bills/${id}/cancel`, data);
}

export function reverseBill(id: string, data: ReverseInvoiceData): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/bills/${id}/reverse`, data);
}

export interface BillCreatePayload {
  partner_id: string;
  journal_id: string;
  date: string;
  due_date?: string | null;
  invoice_type: "in_invoice";
  currency: string;
  ref?: string | null;
  po_number?: string | null;
  study_number?: string | null;
  note?: string | null;
  lines: InvoiceLineCreate[];
}

export function createBill(data: BillCreatePayload): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/bills`, data);
}

// ── Invoice / Bill update ─────────────────────────────────────────────────────

export interface InvoiceUpdatePayload {
  partner_id?: string;
  journal_id?: string;
  date?: string;
  due_date?: string | null;
  currency?: string;
  ref?: string | null;
  po_number?: string | null;
  study_number?: string | null;
  note?: string | null;
  lines?: InvoiceLineCreate[];
}

export function updateInvoice(id: string, data: InvoiceUpdatePayload): Promise<InvoiceResponse> {
  return apiClient.patch<InvoiceResponse>(`/accounting/invoices/${id}`, data);
}

export function updateBill(id: string, data: InvoiceUpdatePayload): Promise<InvoiceResponse> {
  return apiClient.patch<InvoiceResponse>(`/accounting/bills/${id}`, data);
}

// ── Credit Notes ──────────────────────────────────────────────────────────────

export interface CreditNoteCreatePayload {
  partner_id: string;
  journal_id: string;
  date: string;
  due_date?: string | null;
  invoice_type: "out_refund" | "in_refund";
  source_invoice_id?: string | null;
  currency: string;
  ref?: string | null;
  po_number?: string | null;
  study_number?: string | null;
  note?: string | null;
  lines: InvoiceLineCreate[];
}

export function createCreditNote(
  data: CreditNoteCreatePayload,
): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/credit-notes`, data);
}

export function getCreditNotes(
  params: GetInvoicesParamsExtended & { invoice_type?: string } = {},
): Promise<Page<InvoiceListItem>> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.status) qs.set("status", params.status);
  if (params.partner_id) qs.set("partner_id", params.partner_id);
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.invoice_type) qs.set("invoice_type", params.invoice_type);
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<InvoiceListItem>>(
    `/accounting/credit-notes${query ? `?${query}` : ""}`,
  );
}

/** Record-pager scope for the credit-note register → credit-note page. */
export const CREDIT_NOTE_PAGER_SCOPE = "accounting.credit-notes";

/** One page of the credit-note register's ids, in its order. */
export const fetchCreditNotePagerPage: FetchRecordPage = (query, page, size) =>
  getCreditNotes({ ...(query as Parameters<typeof getCreditNotes>[0]), page, size }).then((r) => ({
    ids: r.items.map((i) => i.id),
    total: r.total,
  }));

export function fetchCreditNote(id: string): Promise<InvoiceResponse> {
  return apiClient.get<InvoiceResponse>(`/accounting/credit-notes/${id}`);
}

export function confirmCreditNote(id: string): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/credit-notes/${id}/post`, {});
}

export function deleteCreditNote(id: string): Promise<void> {
  return apiClient.delete<void>(`/accounting/credit-notes/${id}`);
}

export function resetCreditNoteToDraft(id: string, data: ResetOrCancelData): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/credit-notes/${id}/reset-to-draft`, data);
}

export function cancelCreditNote(id: string, data: ResetOrCancelData): Promise<InvoiceResponse> {
  return apiClient.post<InvoiceResponse>(`/accounting/credit-notes/${id}/cancel`, data);
}

export function updateCreditNote(
  id: string,
  data: InvoiceUpdatePayload,
): Promise<InvoiceResponse> {
  return apiClient.patch<InvoiceResponse>(`/accounting/credit-notes/${id}`, data);
}

// ── Journal management ────────────────────────────────────────────────────────

export interface JournalCreate {
  name: string;
  code: string;
  type: string;
  default_debit_account_id?: string | null;
  default_credit_account_id?: string | null;
}

export interface JournalUpdatePayload {
  name?: string;
  default_debit_account_id?: string | null;
  default_credit_account_id?: string | null;
}

export function createJournal(data: JournalCreate): Promise<JournalResponse> {
  return apiClient.post<JournalResponse>(`/accounting/journals`, data);
}

export function updateJournal(id: string, data: JournalUpdatePayload): Promise<JournalResponse> {
  return apiClient.patch<JournalResponse>(`/accounting/journals/${id}`, data);
}

export function deleteJournal(id: string): Promise<void> {
  return apiClient.delete<void>(`/accounting/journals/${id}`);
}

// ── Journal Entries ───────────────────────────────────────────────────────────

export interface AccountMoveLineResponse {
  id: string;
  move_id: string;
  account_id: string;
  partner_id: string | null;
  name: string;
  debit: string;
  credit: string;
  reconciled: boolean;
}

export interface AccountMoveResponse {
  id: string;
  company_id: string;
  name: string;
  journal_id: string;
  partner_id: string | null;
  /** Counterparty (customer/vendor) name resolved from partner_id. */
  partner_name: string | null;
  date: string;
  state: string;
  move_type: string;
  ref: string | null;
  /** For refund moves: number of the original invoice/bill this entry reverses. */
  source_number: string | null;
  /** Source document this entry was generated from (for deep-linking). */
  // receipt / delivery: the transfer a stock posting came from.
  document_type: "invoice" | "bill" | "credit_note" | "payment" | "receipt" | "delivery" | null;
  document_id: string | null;
  lines: AccountMoveLineResponse[];
  created_at: string;
}

/** Build the detail-page href for a journal entry's source document. */
export function journalEntryDocumentHref(
  entry: Pick<AccountMoveResponse, "document_type" | "document_id">,
): string | null {
  if (!entry.document_id) return null;
  switch (entry.document_type) {
    case "invoice":
      return `/accounting/invoices/${entry.document_id}`;
    case "bill":
      return `/accounting/bills/${entry.document_id}`;
    case "credit_note":
      return `/accounting/credit-notes/${entry.document_id}`;
    case "payment":
      return `/accounting/payments`;
    // A stock posting's transfer (NAP-140).
    case "receipt":
      return `/inventory/receipts/${entry.document_id}`;
    case "delivery":
      return `/inventory/deliveries/${entry.document_id}`;
    default:
      return null;
  }
}

export interface GetJournalEntriesParams {
  move_type?: string;
  state?: string;
  partner_id?: string;
  /** Only entries in this journal — how "Inventory Valuation" is picked out. */
  journal_id?: string;
  /** Leave this journal out — how "Miscellaneous" keeps stock entries out. */
  exclude_journal_id?: string;
  /** Free-text search: entry number, reference or contact name. */
  q?: string;
  /** name | date | journal | partner | ref | move_type | state, "-" for desc. */
  sort?: string;
  page?: number;
  size?: number;
}

export function getJournalEntries(
  params: GetJournalEntriesParams = {},
): Promise<Page<AccountMoveResponse>> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.move_type) qs.set("move_type", params.move_type);
  if (params.state) qs.set("state", params.state);
  if (params.partner_id) qs.set("partner_id", params.partner_id);
  if (params.journal_id) qs.set("journal_id", params.journal_id);
  if (params.exclude_journal_id) qs.set("exclude_journal_id", params.exclude_journal_id);
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<AccountMoveResponse>>(
    `/accounting/journal-entries${query ? `?${query}` : ""}`,
  );
}

export function fetchJournalEntry(id: string): Promise<AccountMoveResponse> {
  return apiClient.get<AccountMoveResponse>(`/accounting/journal-entries/${id}`);
}

export interface JournalEntryLineCreatePayload {
  account_id: string;
  name?: string;
  debit?: string;
  credit?: string;
  partner_id?: string | null;
}

export interface JournalEntryCreatePayload {
  journal_id: string;
  date: string;
  ref?: string | null;
  lines: JournalEntryLineCreatePayload[];
}

/** Create and post a manual/miscellaneous journal entry. Lines must balance
 *  (total debit == total credit) and there must be at least two of them. */
export function createJournalEntry(
  payload: JournalEntryCreatePayload,
): Promise<AccountMoveResponse> {
  return apiClient.post<AccountMoveResponse>(`/accounting/journal-entries`, payload);
}

// ── Dashboard fetch ───────────────────────────────────────────────────────────

export interface AccountingDashboardData {
  postedInvoices: InvoiceListItem[];
  postedBills: InvoiceListItem[];
  recentInvoices: InvoiceListItem[];
  recentBills: InvoiceListItem[];
}

export async function fetchAccountingDashboard(): Promise<AccountingDashboardData> {
  // Settlement figures (paid / unpaid splits) need both still-open ("posted")
  // and fully-settled ("paid") documents — a paid invoice leaves "posted", so
  // fetching only "posted" would hide every payment already collected.
  const [
    openInvoices, paidInvoices,
    openBills, paidBills,
    recentInvPage, recentBillPage,
  ] = await Promise.all([
    fetchAllPages((page) => getInvoices({ status: "posted", page, size: 100 })),
    fetchAllPages((page) => getInvoices({ status: "paid", page, size: 100 })),
    fetchAllPages((page) => getBills({ status: "posted", page, size: 100 })),
    fetchAllPages((page) => getBills({ status: "paid", page, size: 100 })),
    getInvoices({ page: 1, size: 5 }),
    getBills({ page: 1, size: 5 }),
  ]);
  return {
    postedInvoices: [...openInvoices, ...paidInvoices],
    postedBills: [...openBills, ...paidBills],
    recentInvoices: recentInvPage.items,
    recentBills: recentBillPage.items,
  };
}

// ── Payments ──────────────────────────────────────────────────────────────────

export interface PaymentListItem {
  id: string;
  partner_id: string;
  journal_id: string;
  invoice_id: string | null;
  date: string;
  amount: string;
  currency: string;
  ref: string | null;
  state: PaymentRecordState;
  payment_type: string | null;
  move_name: string | null;
  is_reconciled: boolean;
  partner_name?: string | null;
  created_at: string;
}

export interface GetPaymentsParams {
  /** Free-text search: payment number, memo or partner name. */
  q?: string;
  /** ref | partner | date | amount | journal | state, "-" for desc. */
  sort?: string;
  partner_id?: string;
  payment_type?: string;
  state?: string;
  date_from?: string;
  date_to?: string;
  page?: number;
  size?: number;
}

export function getPayments(params: GetPaymentsParams = {}): Promise<Page<PaymentListItem>> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.partner_id) qs.set("partner_id", params.partner_id);
  if (params.payment_type) qs.set("payment_type", params.payment_type);
  if (params.state) qs.set("state", params.state);
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<PaymentListItem>>(
    `/accounting/payments${query ? `?${query}` : ""}`,
  );
}

export function fetchPayment(id: string): Promise<PaymentListItem> {
  return apiClient.get<PaymentListItem>(`/accounting/payments/${id}`);
}

// ── Client-side analytics (frontend-only aggregation) ─────────────────────────
//
// The backend exposes per-account balances (on AccountResponse) and full journal
// entries (with lines) but no ledger / dashboard / reporting endpoints. These
// helpers derive those views on the client from the existing endpoints. If they
// become a performance bottleneck at scale, the clean follow-up is dedicated
// backend endpoints (GET /accounts/{id}/move-lines, GET /accounting/general-ledger).

export type AccountClass = "asset" | "liability" | "equity" | "income" | "expense";

/** Account classes whose natural (positive) balance is credit-side. */
const CREDIT_NORMAL: ReadonlySet<string> = new Set(["liability", "equity", "income"]);

/**
 * The account's natural-sign balance: assets/expenses keep the raw debit−credit
 * figure; liabilities/equity/income are flipped so a healthy balance reads positive.
 */
export function naturalBalance(account: Pick<AccountResponse, "type" | "balance">): number {
  const raw = parseFloat(account.balance ?? "0");
  return CREDIT_NORMAL.has(account.type) ? -raw : raw;
}

/** Fetch every journal entry (all pages) for client-side ledger / chart building. */
export function fetchAllJournalEntries(): Promise<AccountMoveResponse[]> {
  return fetchAllPages((page) => getJournalEntries({ page, size: 100 }));
}

export interface ClassTotals {
  /** Natural (positive) totals per class. */
  assets: number;
  liabilities: number;
  equity: number;
  income: number; // revenue
  expense: number;
  /** revenue − expense (current-year earnings, not yet closed to equity). */
  netIncome: number;
}

export function computeClassTotals(accounts: AccountResponse[]): ClassTotals {
  const t = { assets: 0, liabilities: 0, equity: 0, income: 0, expense: 0 };
  for (const a of accounts) {
    const nat = naturalBalance(a);
    switch (a.type) {
      case "asset": t.assets += nat; break;
      case "liability": t.liabilities += nat; break;
      case "equity": t.equity += nat; break;
      case "income": t.income += nat; break;
      case "expense": t.expense += nat; break;
    }
  }
  return { ...t, netIncome: t.income - t.expense };
}

export interface LedgerLine {
  id: string;
  moveId: string;
  date: string;
  ref: string; // move name, e.g. "INV/2026/00001"
  journalName: string;
  label: string;
  partnerId: string | null;
  debit: number;
  credit: number;
  runningBalance: number;
}

export interface AccountLedger {
  lines: LedgerLine[];
  totalDebit: number;
  totalCredit: number;
  balance: number;
  count: number;
}

/**
 * Build one account's posted journal items in chronological order with a
 * running balance (cumulative debit − credit).
 */
export function buildAccountLedger(
  entries: AccountMoveResponse[],
  accountId: string,
  journalsById: Map<string, string>,
): AccountLedger {
  const rows: Omit<LedgerLine, "runningBalance">[] = [];
  for (const e of entries) {
    if (e.state !== "posted") continue;
    for (const l of e.lines) {
      if (l.account_id !== accountId) continue;
      rows.push({
        id: l.id,
        moveId: e.id,
        date: e.date,
        ref: e.name,
        journalName: journalsById.get(e.journal_id) ?? "",
        label: l.name,
        partnerId: l.partner_id ?? e.partner_id,
        debit: parseFloat(l.debit || "0"),
        credit: parseFloat(l.credit || "0"),
      });
    }
  }
  rows.sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  let running = 0;
  let totalDebit = 0;
  let totalCredit = 0;
  const lines: LedgerLine[] = rows.map((r) => {
    running += r.debit - r.credit;
    totalDebit += r.debit;
    totalCredit += r.credit;
    return { ...r, runningBalance: running };
  });
  return { lines, totalDebit, totalCredit, balance: running, count: lines.length };
}

export interface GeneralLedgerLine {
  id: string;
  moveId: string;
  date: string;
  ref: string;
  accountId: string;
  accountCode: string;
  accountName: string;
  label: string;
  journalName: string;
  partnerId: string | null;
  debit: number;
  credit: number;
}

/** Flatten every posted move line across all accounts, enriched for the General Ledger. */
export function flattenLedgerLines(
  entries: AccountMoveResponse[],
  accountsById: Map<string, AccountResponse>,
  journalsById: Map<string, string>,
): GeneralLedgerLine[] {
  const out: GeneralLedgerLine[] = [];
  for (const e of entries) {
    if (e.state !== "posted") continue;
    for (const l of e.lines) {
      const acct = accountsById.get(l.account_id);
      out.push({
        id: l.id,
        moveId: e.id,
        date: e.date,
        ref: e.name,
        accountId: l.account_id,
        accountCode: acct?.code ?? "",
        accountName: acct?.name ?? "",
        label: l.name,
        journalName: journalsById.get(e.journal_id) ?? "",
        partnerId: l.partner_id ?? e.partner_id,
        debit: parseFloat(l.debit || "0"),
        credit: parseFloat(l.credit || "0"),
      });
    }
  }
  out.sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
  return out;
}

export interface MonthBucket {
  key: string; // "2026-06"
  label: string; // "Jun"
  rev: number;
  exp: number;
}

const MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/**
 * Aggregate posted income/expense activity into the last `months` calendar
 * months, anchored to the most recent posted entry (so the chart shows real
 * data regardless of the current clock).
 */
export function computeMonthlyRevExp(
  entries: AccountMoveResponse[],
  accountClassById: Map<string, string>,
  months = 6,
): MonthBucket[] {
  const posted = entries.filter((e) => e.state === "posted");
  // Anchor month = latest posted entry's month, else current month.
  let anchor = posted.reduce<string>((max, e) => (e.date > max ? e.date : max), "");
  if (!anchor) anchor = new Date().toISOString().slice(0, 10);
  const [ay, am] = [parseInt(anchor.slice(0, 4), 10), parseInt(anchor.slice(5, 7), 10)];

  const order: string[] = [];
  const buckets: Record<string, MonthBucket> = {};
  for (let i = months - 1; i >= 0; i--) {
    // month index (0-based) counting back i months from the anchor
    const total = ay * 12 + (am - 1) - i;
    const y = Math.floor(total / 12);
    const m = total % 12; // 0-based
    const key = `${y}-${String(m + 1).padStart(2, "0")}`;
    order.push(key);
    buckets[key] = { key, label: MONTH_LABELS[m], rev: 0, exp: 0 };
  }

  for (const e of posted) {
    const key = e.date.slice(0, 7);
    const bucket = buckets[key];
    if (!bucket) continue;
    for (const l of e.lines) {
      const klass = accountClassById.get(l.account_id);
      const debit = parseFloat(l.debit || "0");
      const credit = parseFloat(l.credit || "0");
      if (klass === "income") bucket.rev += credit - debit;
      else if (klass === "expense") bucket.exp += debit - credit;
    }
  }
  return order.map((k) => buckets[k]);
}

// ── Tax Groups ────────────────────────────────────────────────────────────────

export interface TaxGroupResponse {
  id: string;
  company_id: string;
  name: string;
  sequence: number;
  created_at: string;
}

export interface TaxGroupCreatePayload {
  name: string;
  sequence?: number;
}

export interface TaxGroupUpdatePayload {
  name?: string;
  sequence?: number;
}

export function fetchTaxGroups(): Promise<TaxGroupResponse[]> {
  return apiClient.get<TaxGroupResponse[]>(`/accounting/tax-groups`);
}

export function createTaxGroup(data: TaxGroupCreatePayload): Promise<TaxGroupResponse> {
  return apiClient.post<TaxGroupResponse>(`/accounting/tax-groups`, data);
}

export function updateTaxGroup(id: string, data: TaxGroupUpdatePayload): Promise<TaxGroupResponse> {
  return apiClient.patch<TaxGroupResponse>(`/accounting/tax-groups/${id}`, data);
}

export function deleteTaxGroup(id: string): Promise<void> {
  return apiClient.delete<void>(`/accounting/tax-groups/${id}`);
}

// ── Taxes ─────────────────────────────────────────────────────────────────────

export type TaxTypeUse = "sale" | "purchase" | "none";
export type TaxAmountType = "percent" | "fixed" | "division";

export interface TaxResponse {
  id: string;
  company_id: string;
  name: string;
  description: string | null;
  type_tax_use: TaxTypeUse;
  amount_type: TaxAmountType;
  amount: string;
  price_include: boolean;
  include_base_amount: boolean;
  active: boolean;
  sequence: number;
  tax_group_id: string | null;
  account_id: string | null;
  refund_account_id: string | null;
  created_at: string;
}

export interface TaxCreatePayload {
  name: string;
  description?: string | null;
  type_tax_use?: TaxTypeUse;
  amount_type?: TaxAmountType;
  amount: string;
  price_include?: boolean;
  include_base_amount?: boolean;
  sequence?: number;
  tax_group_id?: string | null;
  account_id?: string | null;
  refund_account_id?: string | null;
}

export interface TaxUpdatePayload extends Partial<TaxCreatePayload> {
  active?: boolean;
}

export function fetchTaxes(includeInactive?: boolean): Promise<TaxResponse[]> {
  const qs = includeInactive ? "?include_inactive=true" : "";
  return apiClient.get<TaxResponse[]>(`/accounting/taxes${qs}`);
}

export function createTax(data: TaxCreatePayload): Promise<TaxResponse> {
  return apiClient.post<TaxResponse>(`/accounting/taxes`, data);
}

export function updateTax(id: string, data: TaxUpdatePayload): Promise<TaxResponse> {
  return apiClient.patch<TaxResponse>(`/accounting/taxes/${id}`, data);
}

export function deleteTax(id: string): Promise<void> {
  return apiClient.delete<void>(`/accounting/taxes/${id}`);
}

// ── Bank Reconciliation ───────────────────────────────────────────────────────

export type BankStatementState = "draft" | "open" | "reconciled" | "cancelled";

export interface MatchedMoveLine {
  move_line_id: string;
  move_id: string;
  move_ref: string;
  amount: string;
  partner_name: string | null;
}

export interface BankStatementLineResponse {
  id: string;
  statement_id: string;
  sequence: number;
  date: string;
  payment_ref: string | null;
  partner_id: string | null;
  partner_name: string | null;
  amount: string;
  running_balance: string | null;
  narration: string | null;
  is_reconciled: boolean;
  matched_move_lines: MatchedMoveLine[];
}

export interface BankStatementListItem {
  id: string;
  company_id: string;
  journal_id: string;
  name: string;
  date: string;
  balance_start: string;
  balance_end_statement: string;
  state: BankStatementState;
  line_count: number;
  reconciled_count: number;
  balance_end_real: string;
  created_at: string;
}

export interface BankStatementResponse extends BankStatementListItem {
  lines: BankStatementLineResponse[];
}

export interface OutstandingEntryResponse {
  move_line_id: string;
  move_id: string;
  move_ref: string;
  date: string | null;
  partner_id: string | null;
  partner_name: string | null;
  account_id: string;
  account_name: string;
  debit: string;
  credit: string;
  net_amount: string;
}

export interface WriteOffInput {
  account_id: string;
  amount: string;
  description: string;
}

export interface ReconcileInput {
  move_line_ids: string[];
  writeoff?: WriteOffInput;
}

export interface CsvImportResponse {
  created: number;
  skipped: number;
  errors: string[];
}

export interface AutoMatchResponse {
  matched: number;
  skipped: number;
}

export interface BankStatementCreatePayload {
  journal_id: string;
  date: string;
  balance_start: string;
  balance_end_statement: string;
  name?: string;
}

export interface BankStatementUpdatePayload {
  name?: string;
  date?: string;
  balance_start?: string;
  balance_end_statement?: string;
}

export interface BankStatementLineCreatePayload {
  date: string;
  payment_ref?: string;
  partner_id?: string;
  amount: string;
  running_balance?: string;
  narration?: string;
}

export interface BankStatementLineUpdatePayload {
  date?: string;
  payment_ref?: string;
  partner_id?: string;
  amount?: string;
  narration?: string;
}

// Statement CRUD
export function createBankStatement(
  data: BankStatementCreatePayload
): Promise<BankStatementResponse> {
  return apiClient.post<BankStatementResponse>(`/accounting/bank-statements`, data);
}

export function listBankStatements(params?: {
  journal_id?: string;
  state?: BankStatementState;
  /** Free-text search: statement name or journal name. */
  q?: string;
  /** name | date | journal | balance_start | balance_end_statement | state. */
  sort?: string;
  page?: number;
  size?: number;
}): Promise<Page<BankStatementListItem>> {
  const qs = new URLSearchParams();
  if (params?.q) qs.set("q", params.q);
  if (params?.sort) qs.set("sort", params.sort);
  if (params?.journal_id) qs.set("journal_id", params.journal_id);
  if (params?.state) qs.set("state", params.state);
  if (params?.page) qs.set("page", String(params.page));
  if (params?.size) qs.set("size", String(params.size));
  const q = qs.toString();
  return apiClient.get<Page<BankStatementListItem>>(
    `/accounting/bank-statements${q ? `?${q}` : ""}`
  );
}

/** Record-pager scope for the bank-statement register → reconciliation page. */
export const BANK_STATEMENT_PAGER_SCOPE = "accounting.bank-statements";

/** One page of the bank-statement register's ids, in its order. */
export const fetchBankStatementPagerPage: FetchRecordPage = (query, page, size) =>
  listBankStatements({ ...(query as Parameters<typeof listBankStatements>[0]), page, size }).then((r) => ({
    ids: r.items.map((s) => s.id),
    total: r.total,
  }));

export function getBankStatement(id: string): Promise<BankStatementResponse> {
  return apiClient.get<BankStatementResponse>(`/accounting/bank-statements/${id}`);
}

export function updateBankStatement(
  id: string,
  data: BankStatementUpdatePayload
): Promise<BankStatementResponse> {
  return apiClient.patch<BankStatementResponse>(
    `/accounting/bank-statements/${id}`,
    data
  );
}

export function deleteBankStatement(id: string): Promise<void> {
  return apiClient.delete<void>(`/accounting/bank-statements/${id}`);
}

// CSV Import
export function importStatementCsv(
  statementId: string,
  file: File
): Promise<CsvImportResponse> {
  const formData = new FormData();
  formData.append("file", file);
  return apiClient.postForm<CsvImportResponse>(
    `/accounting/bank-statements/${statementId}/import-csv`,
    formData
  );
}

// Lines
export function createStatementLine(
  statementId: string,
  data: BankStatementLineCreatePayload
): Promise<BankStatementLineResponse> {
  return apiClient.post<BankStatementLineResponse>(
    `/accounting/bank-statements/${statementId}/lines`,
    data
  );
}

export function updateStatementLine(
  lineId: string,
  data: BankStatementLineUpdatePayload
): Promise<BankStatementLineResponse> {
  return apiClient.patch<BankStatementLineResponse>(
    `/accounting/bank-statements/lines/${lineId}`,
    data
  );
}

export function deleteStatementLine(lineId: string): Promise<void> {
  return apiClient.delete<void>(`/accounting/bank-statements/lines/${lineId}`);
}

// Outstanding entries
export function getOutstandingEntries(
  journalId: string,
  params?: { date_from?: string; date_to?: string }
): Promise<OutstandingEntryResponse[]> {
  const qs = new URLSearchParams({ journal_id: journalId });
  if (params?.date_from) qs.set("date_from", params.date_from);
  if (params?.date_to) qs.set("date_to", params.date_to);
  return apiClient.get<OutstandingEntryResponse[]>(
    `/accounting/bank-statements/outstanding?${qs}`
  );
}

// Reconciliation
export function reconcileStatementLine(
  lineId: string,
  data: ReconcileInput
): Promise<BankStatementLineResponse> {
  return apiClient.post<BankStatementLineResponse>(
    `/accounting/bank-statements/lines/${lineId}/reconcile`,
    data
  );
}

export function undoReconciliation(
  lineId: string
): Promise<BankStatementLineResponse> {
  return apiClient.delete<BankStatementLineResponse>(
    `/accounting/bank-statements/lines/${lineId}/reconcile`
  );
}

/** A likely ledger entry for an open bank line, with why (bank_suggestions.py). */
export interface BankMatchSuggestion {
  move_line_id: string;
  move_id: string;
  move_ref: string;
  date: string | null;
  partner_name: string | null;
  net_amount: string;
  score: number;
  exact_amount: boolean;
  reasons: string[];
}

export interface BankLineSuggestions {
  line_id: string;
  suggestions: BankMatchSuggestion[];
}

/** Suggestions only — matching stays reconcileStatementLine, by the person. */
export function getBankMatchSuggestions(statementId: string): Promise<BankLineSuggestions[]> {
  return apiClient.get<BankLineSuggestions[]>(
    `/accounting/bank-statements/${statementId}/suggestions`,
  );
}

export function autoMatchStatement(id: string): Promise<AutoMatchResponse> {
  return apiClient.post<AutoMatchResponse>(
    `/accounting/bank-statements/${id}/auto-match`,
    {}
  );
}

export function validateStatement(id: string): Promise<BankStatementResponse> {
  return apiClient.post<BankStatementResponse>(
    `/accounting/bank-statements/${id}/validate`,
    {}
  );
}

export function resetStatementToDraft(
  id: string
): Promise<BankStatementResponse> {
  return apiClient.post<BankStatementResponse>(
    `/accounting/bank-statements/${id}/reset`,
    {}
  );
}

// ── Global Search ──────────────────────────────────────────────────────────────

export type AccountingSearchCategory =
  | "invoice"
  | "bill"
  | "credit_note"
  | "account"
  | "journal"
  | "partner";

export interface AccountingSearchResult {
  category: AccountingSearchCategory;
  id: string;
  label: string;
  sublabel: string | null;
}

export interface AccountingSearchResponse {
  results: AccountingSearchResult[];
}

export function searchAccounting(q: string): Promise<AccountingSearchResponse> {
  return apiClient.get<AccountingSearchResponse>(
    `/accounting/search?q=${encodeURIComponent(q)}`,
  );
}

// ── Report response types ─────────────────────────────────────────────────────

export interface BalanceSheetAccount {
  account_id: string;
  account_code: string;
  account_name: string;
  balance: number;
}

export interface BalanceSheetSection {
  accounts: BalanceSheetAccount[];
  total: number;
}

export interface BalanceSheetReport {
  as_of_date: string;
  current_assets: BalanceSheetSection;
  non_current_assets: BalanceSheetSection;
  total_assets: number;
  current_liabilities: BalanceSheetSection;
  non_current_liabilities: BalanceSheetSection;
  total_liabilities: number;
  equity: BalanceSheetSection;
  current_year_earnings: number;
  total_equity: number;
  total_liabilities_and_equity: number;
}

export interface PLAccount {
  account_id: string;
  account_code: string;
  account_name: string;
  balance: number;
}

export interface PLSection {
  accounts: PLAccount[];
  total: number;
}

export interface ProfitAndLossReport {
  date_from: string;
  date_to: string;
  operating_revenue: PLSection;
  cost_of_sales: PLSection;
  gross_profit: number;
  operating_expenses: PLSection;
  operating_income: number;
  other_income: PLSection;
  other_expenses: PLSection;
  income_before_tax: number;
  income_tax: PLSection;
  net_profit: number;
}

export interface TrialBalanceAccount {
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: string;
  opening_debit: number;
  opening_credit: number;
  period_debit: number;
  period_credit: number;
  closing_debit: number;
  closing_credit: number;
}

export interface TrialBalanceTotals {
  opening_debit: number;
  opening_credit: number;
  period_debit: number;
  period_credit: number;
  closing_debit: number;
  closing_credit: number;
}

export interface TrialBalanceReport {
  date_from: string;
  date_to: string;
  accounts: TrialBalanceAccount[];
  totals: TrialBalanceTotals;
}

export interface GLLine {
  date: string;
  move_name: string;
  partner_name: string | null;
  description: string | null;
  debit: number;
  credit: number;
  balance: number;
}

export interface GLAccount {
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: string;
  opening_balance: number;
  total_debit: number;
  total_credit: number;
  closing_balance: number;
  lines: GLLine[];
}

export interface GeneralLedgerReportResponse {
  date_from: string;
  date_to: string;
  accounts: GLAccount[];
}

export interface CashFlowAccountLine {
  account_id: string;
  account_code: string;
  account_name: string;
  amount: number;
}

export interface CashFlowSectionResult {
  key: CashFlowSection;
  label: string;
  lines: CashFlowAccountLine[];
  total: number;
}

export interface CashFlowReport {
  date_from: string;
  date_to: string;
  sections: CashFlowSectionResult[];
  opening_cash_balance: number;
  closing_cash_balance: number;
  net_cash_change: number;
}

export interface PartnerAgeingRow {
  partner_id: string;
  partner_name: string;
  current: number;
  bucket_1_30: number;
  bucket_31_60: number;
  bucket_61_90: number;
  bucket_91_plus: number;
  total: number;
}

export interface PartnerAgeingReport {
  as_of_date: string;
  report_type: string;
  partners: PartnerAgeingRow[];
  totals: PartnerAgeingRow;
}

export interface PartnerLedgerLine {
  date: string;
  move_name: string;
  journal_name: string;
  account_code: string;
  account_name: string;
  description: string | null;
  debit: number;
  credit: number;
  balance: number;
}

export interface PartnerLedgerPartner {
  partner_id: string;
  partner_name: string;
  opening_balance: number;
  total_debit: number;
  total_credit: number;
  closing_balance: number;
  lines: PartnerLedgerLine[];
}

export interface PartnerLedgerReport {
  date_from: string;
  date_to: string;
  partners: PartnerLedgerPartner[];
}

// ── Report fetch functions ────────────────────────────────────────────────────

export function fetchBalanceSheetReport(asOfDate: string): Promise<BalanceSheetReport> {
  return apiClient.get<BalanceSheetReport>(
    `/accounting/reports/balance-sheet?as_of_date=${asOfDate}`,
  );
}

export function fetchProfitAndLossReport(
  dateFrom: string,
  dateTo: string,
): Promise<ProfitAndLossReport> {
  return apiClient.get<ProfitAndLossReport>(
    `/accounting/reports/profit-and-loss?date_from=${dateFrom}&date_to=${dateTo}`,
  );
}

export function fetchTrialBalanceReport(
  dateFrom: string,
  dateTo: string,
): Promise<TrialBalanceReport> {
  return apiClient.get<TrialBalanceReport>(
    `/accounting/reports/trial-balance?date_from=${dateFrom}&date_to=${dateTo}`,
  );
}

export function fetchGeneralLedgerReport(
  dateFrom: string,
  dateTo: string,
  accountIds?: string[],
): Promise<GeneralLedgerReportResponse> {
  const params = new URLSearchParams({ date_from: dateFrom, date_to: dateTo });
  accountIds?.forEach((id) => params.append("account_ids", id));
  return apiClient.get<GeneralLedgerReportResponse>(
    `/accounting/reports/general-ledger?${params.toString()}`,
  );
}

export function fetchCashFlowReport(
  dateFrom: string,
  dateTo: string,
): Promise<CashFlowReport> {
  return apiClient.get<CashFlowReport>(
    `/accounting/reports/cash-flow?date_from=${dateFrom}&date_to=${dateTo}`,
  );
}

export function fetchPartnerAgeingReport(
  asOfDate: string,
  reportType: "receivable" | "payable",
  opts?: { partnerId?: string; dateFrom?: string },
): Promise<PartnerAgeingReport> {
  const qs = new URLSearchParams({ as_of_date: asOfDate, report_type: reportType });
  if (opts?.partnerId) qs.set("partner_id", opts.partnerId);
  if (opts?.dateFrom) qs.set("date_from", opts.dateFrom);
  return apiClient.get<PartnerAgeingReport>(
    `/accounting/reports/partner-ageing?${qs.toString()}`,
  );
}

export function fetchPartnerLedgerReport(
  dateFrom: string,
  dateTo: string,
  partnerId?: string,
): Promise<PartnerLedgerReport> {
  const params = new URLSearchParams({ date_from: dateFrom, date_to: dateTo });
  if (partnerId) params.set("partner_id", partnerId);
  return apiClient.get<PartnerLedgerReport>(
    `/accounting/reports/partner-ledger?${params.toString()}`,
  );
}
