/**
 * Budgets (Accounting → Budgets) and the Budget vs actual report: types that
 * mirror `backend/app/api/v1/accounting/schemas.py` (Budget* classes), the
 * fetchers, and the pure rules the screens share — line validation that
 * mirrors the API's, totals, the state → allowed actions map, and the rows of
 * the XLSX export. Kept out of `lib/accounting.ts`, which is long enough.
 */

import * as XLSX from "xlsx";

import { apiClient } from "@/lib/api-client";
import type { FieldErrors } from "@/lib/api-errors";
import type { AccountResponse, Page } from "@/lib/accounting";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";

// ── Vocabulary ────────────────────────────────────────────────────────────────

export type BudgetState = "draft" | "approved" | "cancelled";

export const BUDGET_STATE_LABELS: Record<BudgetState, string> = {
  draft: "Draft",
  approved: "Approved",
  cancelled: "Cancelled",
};

/** Chatter `res_model` of a budget. */
export const BUDGET_RES_MODEL = "acc_budgets";

/** Reload a budget's Activity (Chatter) panel after a mutation (CB-25). */
export function refreshBudgetActivity(id: string): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent(SYNAPSE_CHATTER_EVENT, { detail: { res_model: BUDGET_RES_MODEL, res_id: id } }),
  );
}

/** Account types a budget line may use. */
export const BUDGET_ACCOUNT_TYPES = ["income", "expense"] as const;
export type BudgetAccountType = (typeof BUDGET_ACCOUNT_TYPES)[number];

/** Lengths and bounds shared with the API (CB-07/10). */
export const BUDGET_LIMITS = {
  name: 128,
  notes: 2000,
  lineNote: 255,
  reason: 500,
  search: 200,
  maxLines: 500,
  /** `MAX_MONEY`: the most a Numeric(12, 2) holds. */
  maxAmount: 9_999_999_999.99,
} as const;

// ── Types ─────────────────────────────────────────────────────────────────────

export interface BudgetLine {
  id: string;
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: BudgetAccountType | string;
  account_active: boolean;
  /** Decimal string, 2 dp. */
  amount: string;
  note: string | null;
}

export interface BudgetListItem {
  id: string;
  name: string;
  date_from: string;
  date_to: string;
  state: BudgetState;
  line_count: number;
  total_income: string;
  total_expense: string;
  updated_at: string | null;
}

export interface Budget extends BudgetListItem {
  notes: string | null;
  lines: BudgetLine[];
  created_at: string | null;
}

export interface BudgetLineInput {
  account_id: string;
  amount: string;
  note: string | null;
}

export interface BudgetInput {
  name: string;
  date_from: string;
  date_to: string;
  notes: string | null;
  lines: BudgetLineInput[];
}

export interface BudgetDuplicateInput {
  name: string;
  date_from: string;
  date_to: string;
}

export interface BudgetBulkDeleteResult {
  deleted: number;
  failed: { id: string; label: string; reason: string }[];
}

export interface BudgetVsActualLine {
  line_id: string;
  account_id: string;
  account_code: string;
  account_name: string;
  note: string | null;
  budget: string;
  actual: string;
  /** actual − budget. */
  variance: string;
  /** actual ÷ budget × 100, 1 dp; null when the budget is 0. */
  pct_used: string | null;
  /** Under budget for an expense, over it for income. */
  favourable: boolean;
}

export interface BudgetVsActualSection {
  lines: BudgetVsActualLine[];
  budget: string;
  actual: string;
  variance: string;
  pct_used: string | null;
  favourable: boolean;
}

export interface BudgetVsActualReport {
  budget_id: string;
  budget_name: string;
  state: BudgetState;
  date_from: string;
  date_to: string;
  as_of_date: string;
  income: BudgetVsActualSection;
  expense: BudgetVsActualSection;
  net_budget: string;
  net_actual: string;
  net_variance: string;
}

export interface BudgetOption {
  id: string;
  name: string;
  date_from: string;
  date_to: string;
  state: BudgetState;
}

export interface BudgetListParams {
  q?: string;
  state?: BudgetState;
  sort?: string;
  page?: number;
  size?: number;
}

// ── Fetchers ──────────────────────────────────────────────────────────────────

const BASE = "/accounting/budgets";

function qs(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export function listBudgets(params: BudgetListParams = {}): Promise<Page<BudgetListItem>> {
  return apiClient.get<Page<BudgetListItem>>(`${BASE}${qs({ ...params })}`);
}

/** Every budget, newest period first, for a picker. */
export function fetchBudgetOptions(): Promise<BudgetOption[]> {
  return apiClient.get<BudgetOption[]>(`${BASE}/options`);
}

export function getBudget(id: string): Promise<Budget> {
  return apiClient.get<Budget>(`${BASE}/${id}`);
}

export function createBudget(data: BudgetInput): Promise<Budget> {
  return apiClient.post<Budget>(BASE, data);
}

export function updateBudget(id: string, data: Partial<BudgetInput>): Promise<Budget> {
  return apiClient.patch<Budget>(`${BASE}/${id}`, data);
}

export function deleteBudget(id: string): Promise<void> {
  return apiClient.delete<void>(`${BASE}/${id}`);
}

export function bulkDeleteBudgets(ids: string[]): Promise<BudgetBulkDeleteResult> {
  return apiClient.post<BudgetBulkDeleteResult>(`${BASE}/bulk-delete`, { ids });
}

export function approveBudget(id: string): Promise<Budget> {
  return apiClient.post<Budget>(`${BASE}/${id}/approve`, {});
}

export function resetBudgetToDraft(id: string, reason: string): Promise<Budget> {
  return apiClient.post<Budget>(`${BASE}/${id}/reset-to-draft`, { reason });
}

export function cancelBudget(id: string): Promise<Budget> {
  return apiClient.post<Budget>(`${BASE}/${id}/cancel`, {});
}

export function duplicateBudget(id: string, data: BudgetDuplicateInput): Promise<Budget> {
  return apiClient.post<Budget>(`${BASE}/${id}/duplicate`, data);
}

export function fetchBudgetReport(id: string, asOf?: string): Promise<BudgetVsActualReport> {
  return apiClient.get<BudgetVsActualReport>(`${BASE}/${id}/report${qs({ as_of_date: asOf })}`);
}

/** The Budget vs actual PDF (opens in the browser; see `openPdf`). */
export function fetchBudgetReportPdf(id: string, asOf?: string): Promise<Blob> {
  return apiClient.getBlob(`${BASE}/${id}/report/pdf${qs({ as_of_date: asOf })}`);
}

// ── Lifecycle ─────────────────────────────────────────────────────────────────

export interface BudgetActions {
  edit: boolean;
  delete: boolean;
  approve: boolean;
  resetToDraft: boolean;
  cancel: boolean;
  duplicate: boolean;
}

/** The one state → allowed actions map (CB-27), the same as the API's
 *  (`accounting/budgets.py`): only a draft is edited or deleted. */
export function budgetActions(state: BudgetState): BudgetActions {
  return {
    edit: state === "draft",
    delete: state === "draft",
    approve: state === "draft",
    resetToDraft: state !== "draft",
    cancel: state !== "cancelled",
    duplicate: true,
  };
}

/** Why a locked budget can't be edited, for a disabled control's tooltip. */
export function lockedReason(state: BudgetState): string | null {
  if (state === "approved") return "Approved budgets are locked. Set it back to draft to edit.";
  if (state === "cancelled") return "Cancelled budgets are read-only. Set it back to draft to edit.";
  return null;
}

// ── Lines ─────────────────────────────────────────────────────────────────────

export interface BudgetLineDraft {
  /** Local key, so a row keeps its identity while being edited. */
  key: string;
  account_id: string;
  amount: string;
  note: string;
}

const MONEY = /^\d+(\.\d{1,2})?$/;

/** Every problem with the lines at once, keyed like the API's
 *  (`lines.<index>.<field>`): an account on each row, once; an amount that
 *  is a number, not negative, at most 2 decimals and within the column. */
export function budgetLineProblems(lines: BudgetLineDraft[]): FieldErrors {
  const out: FieldErrors = {};
  if (lines.length > BUDGET_LIMITS.maxLines) {
    out.lines = `A budget can have at most ${BUDGET_LIMITS.maxLines} lines.`;
  }
  const seen = new Map<string, number>();
  lines.forEach((line, i) => {
    const row = `Row ${i + 1}`;
    if (!line.account_id) {
      out[`lines.${i}.account_id`] = `${row}: Account is required.`;
    } else if (seen.has(line.account_id)) {
      out[`lines.${i}.account_id`] =
        `${row}: this account is already on row ${(seen.get(line.account_id) ?? 0) + 1}.`;
    } else {
      seen.set(line.account_id, i);
    }
    const raw = line.amount.trim();
    if (!raw) out[`lines.${i}.amount`] = `${row}: Amount is required.`;
    else if (raw.startsWith("-")) out[`lines.${i}.amount`] = `${row}: Amount can't be negative.`;
    else if (!MONEY.test(raw)) {
      out[`lines.${i}.amount`] = Number.isNaN(Number(raw))
        ? `${row}: Amount must be a number.`
        : `${row}: Amount can have at most 2 decimal places.`;
    } else if (Number(raw) > BUDGET_LIMITS.maxAmount) {
      out[`lines.${i}.amount`] = `${row}: Amount must be 9,999,999,999.99 or less.`;
    }
    if (line.note.trim().length > BUDGET_LIMITS.lineNote) {
      out[`lines.${i}.note`] = `${row}: Note must be ${BUDGET_LIMITS.lineNote} characters or fewer.`;
    }
  });
  return out;
}

/** Income and expense totals of the lines as typed, in cents so 0.1 + 0.2
 *  adds up to 0.30 (unparseable amounts count as 0). */
export function budgetDraftTotals(
  lines: Pick<BudgetLineDraft, "account_id" | "amount">[],
  accountType: (accountId: string) => string | undefined,
): { income: number; expense: number } {
  let income = 0;
  let expense = 0;
  for (const line of lines) {
    const value = Number(line.amount);
    if (!line.amount.trim() || Number.isNaN(value)) continue;
    const cents = Math.round(value * 100);
    const type = accountType(line.account_id);
    if (type === "income") income += cents;
    else if (type === "expense") expense += cents;
  }
  return { income: income / 100, expense: expense / 100 };
}

/** Accounts a line may pick: active income and expense accounts, plus any
 *  archived one a line already holds (it may stay, it can't be added).
 *  Labelled "code · name", income first then expense, by code. */
export function budgetAccountOptions(
  accounts: Pick<AccountResponse, "id" | "code" | "name" | "type" | "is_active">[],
  keepIds: Iterable<string> = [],
): { value: string; label: string }[] {
  const keep = new Set(keepIds);
  const rank = (type: string) => (type === "income" ? 0 : 1);
  return accounts
    .filter(
      (a) =>
        (BUDGET_ACCOUNT_TYPES as readonly string[]).includes(a.type) &&
        (a.is_active || keep.has(a.id)),
    )
    .sort((a, b) => rank(a.type) - rank(b.type) || a.code.localeCompare(b.code))
    .map((a) => ({
      value: a.id,
      label: `${a.code} · ${a.name} (${a.type === "income" ? "Income" : "Expense"})${
        a.is_active ? "" : " — archived"
      }`,
    }));
}

/** The request body's lines: trimmed, the note null when empty. */
export function budgetLinesBody(lines: BudgetLineDraft[]): BudgetLineInput[] {
  return lines.map((l) => ({
    account_id: l.account_id,
    amount: l.amount.trim(),
    note: l.note.trim() || null,
  }));
}

/** The next period of the same length: the day after `to`, for as many days
 *  as `from`..`to` spans (a calendar year stays a calendar year). */
export function nextPeriod(from: string, to: string): { from: string; to: string } {
  const start = new Date(`${from}T00:00:00Z`);
  const end = new Date(`${to}T00:00:00Z`);
  const iso = (d: Date) => d.toISOString().slice(0, 10);
  const isWholeYears =
    from.slice(5) === "01-01" && to.slice(5) === "12-31" && Number(to.slice(0, 4)) >= Number(from.slice(0, 4));
  if (isWholeYears) {
    const years = Number(to.slice(0, 4)) - Number(from.slice(0, 4)) + 1;
    return {
      from: `${Number(from.slice(0, 4)) + years}-01-01`,
      to: `${Number(to.slice(0, 4)) + years}-12-31`,
    };
  }
  const days = Math.round((end.getTime() - start.getTime()) / 86_400_000);
  const nextFrom = new Date(end.getTime() + 86_400_000);
  const nextTo = new Date(nextFrom.getTime() + days * 86_400_000);
  return { from: iso(nextFrom), to: iso(nextTo) };
}

/** "40.0%" or "—" when there is no budget to measure against. */
export function formatPctUsed(value: string | null): string {
  if (value === null || value === undefined) return "—";
  return `${Number(value).toFixed(1)}%`;
}

// ── Budget vs actual: XLSX ────────────────────────────────────────────────────

type Cell = string | number | null;

/** The spreadsheet rows (title block, then Income and Expense with their
 *  totals, then the net). Numbers stay numbers so the sheet can sum them;
 *  dates are passed in already formatted the company's way. */
export function budgetVsActualSheetRows(
  report: BudgetVsActualReport,
  {
    companyName,
    formatDate,
  }: { companyName: string; formatDate: (iso: string) => string },
): Cell[][] {
  const pct = (v: string | null): Cell => (v === null ? null : Number(v));
  const rows: Cell[][] = [
    [companyName],
    ["Budget vs Actual"],
    ["Budget:", report.budget_name, BUDGET_STATE_LABELS[report.state]],
    ["Period:", `${formatDate(report.date_from)} to ${formatDate(report.date_to)}`],
    ["Actuals to:", formatDate(report.as_of_date)],
    [],
    ["Code", "Account", "Budget", "Actual", "Variance", "% used", "Note"],
  ];
  const section = (title: string, sec: BudgetVsActualSection) => {
    rows.push([title.toUpperCase()]);
    for (const l of sec.lines) {
      rows.push([
        l.account_code,
        l.account_name,
        Number(l.budget),
        Number(l.actual),
        Number(l.variance),
        pct(l.pct_used),
        l.note ?? null,
      ]);
    }
    rows.push([
      "",
      `Total ${title.toLowerCase()}`,
      Number(sec.budget),
      Number(sec.actual),
      Number(sec.variance),
      pct(sec.pct_used),
    ]);
    rows.push([]);
  };
  section("Income", report.income);
  section("Expense", report.expense);
  rows.push([
    "",
    "Net (income less expense)",
    Number(report.net_budget),
    Number(report.net_actual),
    Number(report.net_variance),
  ]);
  return rows;
}

/** "operating-2026": a name safe for a file. */
export function budgetFileSlug(name: string): string {
  return (
    name
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "") || "budget"
  );
}

export function exportBudgetVsActualToExcel(
  report: BudgetVsActualReport,
  options: { companyName: string; formatDate: (iso: string) => string },
): void {
  const ws = XLSX.utils.aoa_to_sheet(budgetVsActualSheetRows(report, options));
  ws["!cols"] = [{ wch: 12 }, { wch: 36 }, { wch: 16 }, { wch: 16 }, { wch: 16 }, { wch: 10 }, { wch: 30 }];
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Budget vs Actual");
  XLSX.writeFile(
    wb,
    `budget-vs-actual-${budgetFileSlug(report.budget_name)}-${report.as_of_date}.xlsx`,
  );
}
