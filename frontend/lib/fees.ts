/**
 * Fees data layer: configuration (fee items, structures, settings), a
 * student's fees (optional items, discounts, bills, receipts), billing a
 * term, bills, payments and receipts, reports and reminders. Mirrors
 * `backend/app/api/v1/fees/schemas.py`.
 *
 * Money arrives as numbers already rounded to 2 dp and goes back as strings
 * with at most 2 decimal places (the server refuses more rather than
 * rounding). `formatMoney` is the one way to show an amount.
 */

import { apiClient } from "@/lib/api-client";
import type { BulkDeleteResult, Page, Ref } from "@/lib/school";

export type { BulkDeleteFailure, BulkDeleteResult, Page, Ref } from "@/lib/school";

const BASE = "/fees";

/** Query string from an object, dropping empty values. */
export function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "" || value === false) continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

/** Chatter models (audit trails). */
export const STRUCTURE_RES_MODEL = "fee_structures";
export const BILL_RES_MODEL = "fee_bills";
export const RECEIPT_RES_MODEL = "fee_receipts";

/** Column lengths and bounds, for `maxLength`/`max` on inputs (CB-07, CB-10). */
export const FEE_LIMITS = {
  itemName: 100,
  itemDescription: 255,
  structureNotes: 255,
  discountName: 100,
  lineDescription: 255,
  reference: 100,
  payerName: 120,
  reason: 500,
  search: 200,
  dueDays: 365,
  reminderDays: 365,
  reminderMax: 20,
  maxMoney: 9_999_999_999.99,
} as const;

// ── Vocabulary ────────────────────────────────────────────────────────────────

export type BillKind = "term" | "extra";
export const BILL_KIND_LABELS: Record<BillKind, string> = {
  term: "Term bill",
  extra: "Extra bill",
};

export type BillState = "draft" | "unpaid" | "partly_paid" | "paid" | "cancelled";
export const BILL_STATES: BillState[] = ["draft", "unpaid", "partly_paid", "paid", "cancelled"];
export const BILL_STATE_LABELS: Record<BillState, string> = {
  draft: "Draft",
  unpaid: "Unpaid",
  partly_paid: "Partly paid",
  paid: "Paid",
  cancelled: "Cancelled",
};
export const BILL_STATE_TONE: Record<BillState, "neutral" | "warn" | "info" | "good"> = {
  draft: "neutral",
  unpaid: "warn",
  partly_paid: "info",
  paid: "good",
  cancelled: "neutral",
};
/** The bills list's state filter: the states, plus open (unpaid or partly
 *  paid) and overdue. */
export type BillStateFilter = BillState | "open" | "overdue";
export const BILL_STATE_FILTERS: { value: BillStateFilter; label: string }[] = [
  { value: "open", label: "Open" },
  { value: "overdue", label: "Overdue" },
  ...BILL_STATES.map((s) => ({ value: s, label: BILL_STATE_LABELS[s] })),
];

export type ReceiptStatus = "posted" | "void";
export const RECEIPT_STATUS_LABELS: Record<ReceiptStatus, string> = {
  posted: "Posted",
  void: "Void",
};

export type DiscountKind = "percent" | "fixed";
export const DISCOUNT_KIND_LABELS: Record<DiscountKind, string> = {
  percent: "Percent",
  fixed: "Fixed amount",
};

export type ReminderKind = "manual" | "automatic";
export const REMINDER_KIND_LABELS: Record<ReminderKind, string> = {
  manual: "Sent by hand",
  automatic: "Automatic",
};

export type SkipReason =
  | "no_guardian"
  | "guardian_archived"
  | "already_billed"
  | "no_structure"
  | "nothing_to_bill"
  | "not_selected";
export const SKIP_REASON_LABELS: Record<SkipReason, string> = {
  no_guardian: "No primary guardian",
  guardian_archived: "Guardian archived",
  already_billed: "Already billed",
  no_structure: "No fee structure",
  nothing_to_bill: "Nothing to bill",
  not_selected: "Not selected",
};

// ── Money ─────────────────────────────────────────────────────────────────────

/** "GHS 1,250.00"; "—" for nothing. Always 2 dp, grouped. */
export function formatMoney(value: number | null | undefined, currency?: string): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const text = value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return currency ? `${currency} ${text}` : text;
}

/** Whole cents of an amount, so sums don't drift (0.1 + 0.2). */
export function toCents(value: number | string | null | undefined): number {
  if (value === null || value === undefined || value === "") return 0;
  const n = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(n)) return 0;
  return Math.round(n * 100);
}

export function fromCents(cents: number): number {
  return cents / 100;
}

/** A money input's text as the API wants it ("1250.5" → "1250.50"); null
 *  for empty or not a number. */
export function moneyText(value: string | number | null | undefined): string | null {
  if (value === null || value === undefined) return null;
  const text = String(value).trim().replace(/,/g, "");
  if (!text) return null;
  const n = Number(text);
  if (!Number.isFinite(n)) return null;
  return n.toFixed(2);
}

/** "25%", "12.5%". */
export function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${Number(value.toFixed(2))}%`;
}

/** How a discount reads: "25% off Tuition", "GHS 200.00 off the whole bill". */
export function describeDiscount(
  d: { kind: DiscountKind; value: number; fee_item: Ref | null },
  currency?: string,
): string {
  const amount = d.kind === "percent" ? formatPercent(d.value) : formatMoney(d.value, currency);
  return `${amount} off ${d.fee_item ? d.fee_item.name : "the whole bill"}`;
}

/** Spread a payment over bills the way the server will: in the order given
 *  (oldest due first), each bill up to what it owes. Returns the parts and
 *  what is left over (more than owed: the server refuses it). */
export function planAllocation(
  bills: { id: string; balance: number }[],
  amount: number,
): { parts: { id: string; amount: number }[]; left: number } {
  let left = toCents(amount);
  const parts: { id: string; amount: number }[] = [];
  for (const bill of bills) {
    if (left <= 0) break;
    const owed = toCents(bill.balance);
    if (owed <= 0) continue;
    const take = Math.min(owed, left);
    parts.push({ id: bill.id, amount: fromCents(take) });
    left -= take;
  }
  return { parts, left: fromCents(left) };
}

/** Bills oldest due first (no due date last), then by date. */
export function oldestDueFirst<T extends { due_date: string | null; date: string }>(
  bills: T[],
): T[] {
  return [...bills].sort((a, b) => {
    const da = a.due_date ?? "9999-12-31";
    const db = b.due_date ?? "9999-12-31";
    if (da !== db) return da < db ? -1 : 1;
    return a.date < b.date ? -1 : a.date > b.date ? 1 : 0;
  });
}

/** Collection rate as text: "82.5%"; "—" when nothing was billed. */
export function formatRate(rate: number | null | undefined): string {
  return rate === null || rate === undefined ? "—" : `${rate.toFixed(1)}%`;
}

// ── Options ───────────────────────────────────────────────────────────────────

export interface JournalOption {
  id: string;
  name: string;
  code: string;
  type: string;
}

export interface AccountOption {
  id: string;
  code: string;
  name: string;
}

export const fetchJournalOptions = (kind?: "sales" | "payment") =>
  apiClient.get<JournalOption[]>(`${BASE}/options/journals${qs({ kind })}`);
export const fetchIncomeAccounts = () =>
  apiClient.get<AccountOption[]>(`${BASE}/options/income-accounts`);
export const fetchPaymentJournals = () =>
  apiClient.get<JournalOption[]>(`${BASE}/options/payment-journals`);

// ── Settings ──────────────────────────────────────────────────────────────────

export interface FeeSettings {
  sales_journal: JournalOption | null;
  payment_journals: JournalOption[];
  due_days: number;
  reminders_enabled: boolean;
  reminder_first_after_days: number;
  reminder_repeat_days: number;
  reminder_max_count: number;
  currency: string;
  emails: { bills: boolean; receipts: boolean; reminders: boolean };
}

export interface FeeSettingsInput {
  sales_journal_id: string | null;
  payment_journal_ids: string[];
  due_days: number;
  reminders_enabled: boolean;
  reminder_first_after_days: number;
  reminder_repeat_days: number;
  reminder_max_count: number;
}

export const getSettings = () => apiClient.get<FeeSettings>(`${BASE}/settings`);
export const updateSettings = (body: FeeSettingsInput) =>
  apiClient.put<FeeSettings>(`${BASE}/settings`, body);

// ── Fee items ─────────────────────────────────────────────────────────────────

export interface FeeItem {
  id: string;
  name: string;
  income_account: AccountOption;
  description: string | null;
  is_active: boolean;
  usage_count: number;
}

export interface FeeItemInput {
  name: string;
  income_account_id: string;
  description?: string | null;
  is_active?: boolean;
}

export const listItems = (p: { includeInactive?: boolean; q?: string } = {}) =>
  apiClient.get<FeeItem[]>(
    `${BASE}/items${qs({ include_inactive: p.includeInactive, q: p.q })}`,
  );
export const createItem = (body: FeeItemInput) => apiClient.post<FeeItem>(`${BASE}/items`, body);
export const updateItem = (id: string, body: Partial<FeeItemInput>) =>
  apiClient.patch<FeeItem>(`${BASE}/items/${id}`, body);
export const deleteItem = (id: string) => apiClient.delete<void>(`${BASE}/items/${id}`);
export const bulkDeleteItems = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/items/bulk-delete`, { ids });

// ── Fee structures ────────────────────────────────────────────────────────────

export interface StructureLine {
  id: string;
  fee_item: Ref;
  amount: number;
  term: Ref | null;
  new_students_only: boolean;
  is_optional: boolean;
}

export interface StructureListItem {
  id: string;
  title: string;
  academic_year: Ref;
  grade_level: Ref;
  programme: Ref | null;
  notes: string | null;
  line_count: number;
  base_per_term: number;
}

export interface Structure extends StructureListItem {
  lines: StructureLine[];
}

export interface StructureLineInput {
  fee_item_id: string;
  amount: string;
  term_id: string | null;
  new_students_only: boolean;
  is_optional: boolean;
}

export interface StructureInput {
  academic_year_id: string;
  grade_level_id: string;
  programme_id: string | null;
  notes: string | null;
  lines: StructureLineInput[];
}

export interface StructureListParams {
  q?: string;
  academic_year_id?: string;
  grade_level_id?: string;
  programme_id?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export const listStructures = (p: StructureListParams = {}) =>
  apiClient.get<Page<StructureListItem>>(`${BASE}/structures${qs(p)}`);
export const getStructure = (id: string) =>
  apiClient.get<Structure>(`${BASE}/structures/${id}`);
export const createStructure = (body: StructureInput) =>
  apiClient.post<Structure>(`${BASE}/structures`, body);
export const updateStructure = (id: string, body: StructureInput) =>
  apiClient.put<Structure>(`${BASE}/structures/${id}`, body);
export const deleteStructure = (id: string) =>
  apiClient.delete<void>(`${BASE}/structures/${id}`);
export const bulkDeleteStructures = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/structures/bulk-delete`, { ids });
export const copyStructure = (id: string, academicYearId: string) =>
  apiClient.post<Structure>(`${BASE}/structures/${id}/copy`, {
    academic_year_id: academicYearId,
  });

/** Copying a whole year's structures (School's year-end screen, step 4). */
export interface YearCopyItem {
  structure_id: string;
  name: string;
  lines: number;
  total: number;
  status: "copy" | "exists" | "skip";
  reason: string | null;
}

export interface YearCopyPreview {
  from_year: string;
  to_year: string;
  structures: YearCopyItem[];
}

export interface YearCopyResult {
  copied: { structure_id: string; name: string }[];
  skipped: { name: string; reason: string }[];
}

export const fetchYearCopyPreview = (fromYearId: string, toYearId: string) =>
  apiClient.get<YearCopyPreview>(
    `${BASE}/structures/copy-year?from_year_id=${encodeURIComponent(fromYearId)}&to_year_id=${encodeURIComponent(toYearId)}`,
  );
export const copyYearStructures = (fromYearId: string, toYearId: string) =>
  apiClient.post<YearCopyResult>(`${BASE}/structures/copy-year`, {
    from_year_id: fromYearId,
    to_year_id: toYearId,
  });

/** What a student billed every term pays on these lines: lines for every
 *  term, not optional, not new students only. */
export function basePerTerm(lines: { amount: string | number; term_id?: string | null; term?: Ref | null; is_optional: boolean; new_students_only: boolean }[]): number {
  let cents = 0;
  for (const line of lines) {
    const everyTerm = line.term_id === undefined ? !line.term : !line.term_id;
    if (everyTerm && !line.is_optional && !line.new_students_only) cents += toCents(line.amount);
  }
  return fromCents(cents);
}

/** The item–term pairs that appear more than once ("every term" clashes
 *  with any term), as line indexes, for the structure form to mark. */
export function duplicateLines(
  lines: { fee_item_id: string; term_id: string | null }[],
): Set<number> {
  const out = new Set<number>();
  for (let i = 0; i < lines.length; i++) {
    for (let j = i + 1; j < lines.length; j++) {
      const a = lines[i];
      const b = lines[j];
      if (!a.fee_item_id || a.fee_item_id !== b.fee_item_id) continue;
      if (!a.term_id || !b.term_id || a.term_id === b.term_id) {
        out.add(i);
        out.add(j);
      }
    }
  }
  return out;
}

// ── A student's fees ──────────────────────────────────────────────────────────

export interface StudentRef {
  id: string;
  student_number: string;
  full_name: string;
}

export interface GuardianRef {
  id: string;
  name: string;
  email: string | null;
  is_primary: boolean;
}

export interface Discount {
  id: string;
  student_id: string;
  name: string;
  kind: DiscountKind;
  value: number;
  fee_item: Ref | null;
  academic_year: Ref | null;
  is_active: boolean;
}

export interface DiscountInput {
  student_id: string;
  name: string;
  kind: DiscountKind;
  value: string;
  fee_item_id: string | null;
  academic_year_id: string | null;
  is_active: boolean;
}

export interface StudentFeesListItem {
  id: string;
  student_number: string;
  full_name: string;
  status: string;
  school_class: Ref | null;
  guardian: Ref | null;
  billed: number;
  paid: number;
  balance: number;
  overdue: number;
}

export interface StudentFees {
  student: StudentRef;
  status: string;
  school_class: Ref | null;
  academic_year: Ref | null;
  guardians: GuardianRef[];
  currency: string;
  billed: number;
  paid: number;
  balance: number;
  overdue: number;
  /** Paid online but not on a bill yet (Phase 10): to apply or refund. */
  credit_held: number;
  bills: BillListItem[];
  receipts: ReceiptListItem[];
  discounts: Discount[];
}

export interface StudentOptions {
  academic_year: Ref;
  items: Ref[];
  available: Ref[];
}

export interface StudentListParams {
  q?: string;
  class_id?: string;
  owing?: boolean;
  overdue?: boolean;
  include_left?: boolean;
  sort?: string;
  page?: number;
  size?: number;
}

export const listStudents = (p: StudentListParams = {}) =>
  apiClient.get<Page<StudentFeesListItem>>(`${BASE}/students${qs(p)}`);
export const getStudentFees = (id: string) =>
  apiClient.get<StudentFees>(`${BASE}/students/${id}`);
export const getStudentOptions = (id: string, academicYearId?: string) =>
  apiClient.get<StudentOptions>(
    `${BASE}/students/${id}/options${qs({ academic_year_id: academicYearId })}`,
  );
export const setStudentOptions = (id: string, academicYearId: string, itemIds: string[]) =>
  apiClient.put<StudentOptions>(`${BASE}/students/${id}/options`, {
    academic_year_id: academicYearId,
    fee_item_ids: itemIds,
  });
export const listStudentReminders = (id: string) =>
  apiClient.get<Reminder[]>(`${BASE}/students/${id}/reminders`);
export const studentStatementUrl = (
  id: string,
  p: { date_from?: string; date_to?: string; inline?: boolean } = {},
) => `${BASE}/students/${id}/statement/pdf${qs(p)}`;
export const guardianStatementUrl = (
  partnerId: string,
  p: { date_from?: string; date_to?: string; inline?: boolean } = {},
) => `${BASE}/guardians/${partnerId}/statement/pdf${qs(p)}`;

export const createDiscount = (body: DiscountInput) =>
  apiClient.post<Discount>(`${BASE}/discounts`, body);
export const updateDiscount = (id: string, body: Partial<Omit<DiscountInput, "student_id">>) =>
  apiClient.patch<Discount>(`${BASE}/discounts/${id}`, body);
export const deleteDiscount = (id: string) => apiClient.delete<void>(`${BASE}/discounts/${id}`);

// ── Billing a term ────────────────────────────────────────────────────────────

export interface BillingRunInput {
  term_id: string;
  grade_level_ids?: string[];
  class_ids?: string[];
  due_date?: string | null;
  leave_as_drafts?: boolean;
  student_ids?: string[] | null;
}

export interface PreviewLine {
  fee_item: Ref;
  description: string;
  amount: number;
  price_unit: number;
  discount_percent: number;
  fixed_discount: number;
  net: number;
}

export interface PreviewStudent {
  student: StudentRef;
  school_class: Ref;
  guardian: Ref;
  new_student: boolean;
  lines: PreviewLine[];
  total: number;
}

export interface PreviewSkipped {
  student: StudentRef;
  school_class: Ref | null;
  reason: SkipReason;
  message: string;
}

export interface BillingPreview {
  term: Ref;
  academic_year: Ref;
  bill_date: string;
  due_date: string;
  currency: string;
  students: PreviewStudent[];
  skipped: PreviewSkipped[];
  total: number;
}

export interface BillingResult {
  created: number;
  posted: number;
  total: number;
  bill_ids: string[];
  skipped: PreviewSkipped[];
  failed: { student: StudentRef; message: string }[];
}

export const previewBilling = (body: BillingRunInput) =>
  apiClient.post<BillingPreview>(`${BASE}/billing/preview`, body);
export const confirmBilling = (body: BillingRunInput) =>
  apiClient.post<BillingResult>(`${BASE}/billing/confirm`, body);

/** Skipped students grouped by reason, in the order the reasons are listed. */
export function skippedByReason(skipped: PreviewSkipped[]): [SkipReason, PreviewSkipped[]][] {
  const order = Object.keys(SKIP_REASON_LABELS) as SkipReason[];
  const groups = new Map<SkipReason, PreviewSkipped[]>();
  for (const s of skipped) {
    const list = groups.get(s.reason) ?? [];
    list.push(s);
    groups.set(s.reason, list);
  }
  return order.filter((r) => groups.has(r)).map((r) => [r, groups.get(r)!]);
}

// ── Bills ─────────────────────────────────────────────────────────────────────

export interface BillListItem {
  id: string;
  number: string;
  kind: BillKind;
  state: BillState;
  student: StudentRef;
  school_class: Ref | null;
  term: Ref | null;
  academic_year: Ref | null;
  guardian: Ref;
  invoice_id: string;
  date: string;
  due_date: string | null;
  currency: string;
  total: number;
  paid: number;
  balance: number;
  overdue: boolean;
  emailed_at: string | null;
}

export interface BillLine {
  id: string;
  fee_item_id: string | null;
  description: string;
  account: AccountOption | null;
  price_unit: number;
  discount: number;
  subtotal: number;
}

export interface BillPayment {
  payment_id: string;
  number: string | null;
  receipt_id: string | null;
  receipt_number: string | null;
  date: string;
  amount: number;
  journal: string | null;
  state: string;
}

export interface Bill extends BillListItem {
  lines: BillLine[];
  payments: BillPayment[];
  cancel_reason: string | null;
  cancelled_at: string | null;
  created_by: string | null;
  created_at: string | null;
}

export interface BillListParams {
  q?: string;
  state?: BillStateFilter;
  kind?: BillKind;
  term_id?: string;
  class_id?: string;
  academic_year_id?: string;
  student_id?: string;
  guardian_id?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export interface ExtraBillInput {
  student_id: string;
  term_id: string | null;
  date: string | null;
  due_date: string | null;
  lines: { fee_item_id: string; description: string | null; amount: string }[];
  leave_as_draft: boolean;
}

export interface BillLineInput {
  fee_item_id: string;
  description: string | null;
  price_unit: string;
  discount: string;
}

export const listBills = (p: BillListParams = {}) =>
  apiClient.get<Page<BillListItem>>(`${BASE}/bills${qs(p)}`);
export const getBill = (id: string) => apiClient.get<Bill>(`${BASE}/bills/${id}`);
export const createExtraBill = (body: ExtraBillInput) =>
  apiClient.post<Bill>(`${BASE}/bills/extra`, body);
export const updateBillLines = (id: string, lines: BillLineInput[], dueDate?: string | null) =>
  apiClient.put<Bill>(`${BASE}/bills/${id}/lines`, { lines, due_date: dueDate ?? null });
export const postBill = (id: string) => apiClient.post<Bill>(`${BASE}/bills/${id}/post`, {});
export const cancelBill = (id: string, reason: string) =>
  apiClient.post<Bill>(`${BASE}/bills/${id}/cancel`, { reason });
export const deleteBill = (id: string) => apiClient.delete<void>(`${BASE}/bills/${id}`);
export const bulkDeleteBills = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/bills/bulk-delete`, { ids });
export const emailBill = (id: string) =>
  apiClient.post<EmailResult>(`${BASE}/bills/${id}/email`, {});
export const billPdfUrl = (id: string, inline = true) =>
  `${BASE}/bills/${id}/pdf${qs({ inline: inline ? undefined : "false" })}`;

/** A bill line's amount after its discount, to the cent. */
export function lineNet(priceUnit: number | string, discount: number | string): number {
  const cents = toCents(priceUnit);
  const pct = Number(discount) || 0;
  return fromCents(Math.round(cents * (1 - pct / 100)));
}

// ── Payments and receipts ─────────────────────────────────────────────────────

export interface EmailResult {
  queued: number;
  no_address: number;
}

export interface PaymentInput {
  student_id: string;
  date: string;
  journal_id: string;
  amount: string;
  reference: string | null;
  payer_name: string | null;
  bill_ids: string[];
}

export interface Allocation {
  id: string;
  bill_id: string;
  bill_number: string;
  term: Ref | null;
  amount: number;
  payment_id: string;
  payment_number: string | null;
  payment_state: string;
}

export interface ReceiptListItem {
  id: string;
  number: string;
  date: string;
  student: StudentRef;
  journal: Ref;
  amount: number;
  currency: string;
  reference: string | null;
  payer_name: string | null;
  status: ReceiptStatus;
  emailed_at: string | null;
  /** Set when the receipt was made by a payment taken online. */
  online_transaction_id: string | null;
}

export interface Receipt extends ReceiptListItem {
  allocations: Allocation[];
  void_reason: string | null;
  voided_at: string | null;
  voided_by: string | null;
  created_by: string | null;
  created_at: string | null;
  student_balance: number;
}

export interface ReceiptListParams {
  q?: string;
  student_id?: string;
  journal_id?: string;
  status?: ReceiptStatus;
  date_from?: string;
  date_to?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export const recordPayment = (body: PaymentInput) =>
  apiClient.post<Receipt>(`${BASE}/payments`, body);
export const listReceipts = (p: ReceiptListParams = {}) =>
  apiClient.get<Page<ReceiptListItem>>(`${BASE}/receipts${qs(p)}`);
export const getReceipt = (id: string) => apiClient.get<Receipt>(`${BASE}/receipts/${id}`);
export const voidReceipt = (id: string, reason: string) =>
  apiClient.post<Receipt>(`${BASE}/receipts/${id}/void`, { reason });
export const emailReceipt = (id: string) =>
  apiClient.post<EmailResult>(`${BASE}/receipts/${id}/email`, {});
export const receiptPdfUrl = (id: string, inline = true) =>
  `${BASE}/receipts/${id}/pdf${qs({ inline: inline ? undefined : "false" })}`;

// ── Dashboard and reports ─────────────────────────────────────────────────────

export interface DashboardClassRow {
  school_class: Ref | null;
  students: number;
  billed: number;
  collected: number;
  outstanding: number;
  collection_rate: number | null;
}

export interface FeesDashboard {
  term: Ref | null;
  academic_year: Ref | null;
  currency: string;
  bills: number;
  billed: number;
  collected: number;
  outstanding: number;
  collection_rate: number | null;
  draft_bills: number;
  by_class: DashboardClassRow[];
  recent_receipts: ReceiptListItem[];
  overdue_bills: number;
  overdue_students: number;
  overdue_amount: number;
}

export const getDashboard = (termId?: string) =>
  apiClient.get<FeesDashboard>(`${BASE}/dashboard${qs({ term_id: termId })}`);

export interface OutstandingRow {
  student: StudentRef;
  guardian: Ref | null;
  bills: number;
  billed: number;
  paid: number;
  outstanding: number;
  overdue: number;
  oldest_due: string | null;
  reminders: number;
  last_reminded_at: string | null;
}

export interface OutstandingGroup {
  school_class: Ref | null;
  rows: OutstandingRow[];
  billed: number;
  paid: number;
  outstanding: number;
  overdue: number;
}

export interface OutstandingReport {
  as_of: string;
  currency: string;
  groups: OutstandingGroup[];
  students: number;
  billed: number;
  paid: number;
  outstanding: number;
  overdue: number;
}

export interface OutstandingParams {
  as_of?: string;
  class_id?: string;
  term_id?: string;
  q?: string;
}

export const getOutstanding = (p: OutstandingParams = {}) =>
  apiClient.get<OutstandingReport>(`${BASE}/reports/outstanding${qs(p)}`);
export const outstandingPdfUrl = (p: OutstandingParams = {}) =>
  `${BASE}/reports/outstanding/pdf${qs(p)}`;
export const outstandingXlsxUrl = (p: OutstandingParams = {}) =>
  `${BASE}/reports/outstanding/xlsx${qs(p)}`;

export interface CollectionRow {
  id: string;
  number: string;
  date: string;
  student: StudentRef;
  amount: number;
  reference: string | null;
  payer_name: string | null;
}

export interface CollectionsReport {
  date_from: string;
  date_to: string;
  currency: string;
  journals: { journal: Ref; count: number; total: number; rows: CollectionRow[] }[];
  count: number;
  total: number;
}

export interface CollectionsParams {
  date_from: string;
  date_to: string;
  journal_id?: string;
}

export const getCollections = (p: CollectionsParams) =>
  apiClient.get<CollectionsReport>(`${BASE}/reports/collections${qs(p)}`);
export const collectionsPdfUrl = (p: CollectionsParams) =>
  `${BASE}/reports/collections/pdf${qs(p)}`;
export const collectionsXlsxUrl = (p: CollectionsParams) =>
  `${BASE}/reports/collections/xlsx${qs(p)}`;

// ── Reminders ─────────────────────────────────────────────────────────────────

export interface Reminder {
  id: string;
  student: StudentRef;
  amount: number;
  sent_to: string;
  sent_at: string;
  kind: ReminderKind;
  bills: string[];
  sent_by: string | null;
}

export interface ReminderSendResult {
  queued: number;
  skipped: { student: StudentRef; reason: string }[];
}

export const listReminders = (p: { student_id?: string; kind?: ReminderKind; page?: number; size?: number } = {}) =>
  apiClient.get<Page<Reminder>>(`${BASE}/reminders${qs(p)}`);
export const sendReminders = (studentIds: string[]) =>
  apiClient.post<ReminderSendResult>(`${BASE}/reminders/send`, { student_ids: studentIds });
