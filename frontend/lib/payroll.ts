/**
 * Payroll data layer: settings, PAYE band sets, employee pay profiles, pay
 * runs and payslips, and the run's documents. Mirrors
 * `backend/app/api/v1/payroll/schemas.py` (permission app `hr_payroll`).
 *
 * Money arrives as numbers already rounded to 2 places; `formatMoney` is
 * the one way to show it. Money and rates go back as strings of at most 2
 * decimal places, so nothing is rounded on the way.
 */

import { apiClient } from "@/lib/api-client";
import type { FieldErrors } from "@/lib/api-errors";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";

const BASE = "/payroll";

/** The permission app every payroll screen checks. */
export const PAYROLL_APP = "hr_payroll";

// ── Shared shapes ─────────────────────────────────────────────────────────────

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface Ref {
  id: string;
  name: string;
}

export interface BulkDeleteFailure {
  id: string;
  label: string;
  reason: string;
}

export interface BulkDeleteResult {
  deleted: number;
  failed: BulkDeleteFailure[];
}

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

/** Chatter models (audit trails). */
export const RUN_RES_MODEL = "pay_runs";
export const PROFILE_RES_MODEL = "pay_employee_profiles";
export const SETTINGS_RES_MODEL = "pay_settings";
export const BAND_SET_RES_MODEL = "pay_tax_band_sets";

/** Reload a record's audit trail after a change. */
export function refreshChatter(resModel: string, resId: string): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent(SYNAPSE_CHATTER_EVENT, { detail: { res_model: resModel, res_id: resId } }),
  );
}

/** Column lengths and bounds, for `maxLength` on inputs (CB-07, CB-10). */
export const PAY_LIMITS = {
  taxId: 32,
  ssnitNumber: 32,
  bankName: 128,
  bankBranch: 128,
  bankAccount: 64,
  mobileMoney: 32,
  componentName: 64,
  components: 50,
  bandSetName: 100,
  bands: 30,
  notes: 500,
  reason: 500,
  search: 200,
  /** The largest amount a money column holds (core.validators.MAX_MONEY). */
  maxMoney: 9_999_999_999.99,
} as const;

// ── Vocabulary ────────────────────────────────────────────────────────────────

export type PaymentMethod = "bank" | "mobile_money" | "cash";
export const PAYMENT_METHODS: PaymentMethod[] = ["bank", "mobile_money", "cash"];
export const PAYMENT_METHOD_LABELS: Record<PaymentMethod, string> = {
  bank: "Bank",
  mobile_money: "Mobile money",
  cash: "Cash",
};

export type RunState = "draft" | "posted" | "paid" | "cancelled";
export const RUN_STATE_LABELS: Record<RunState, string> = {
  draft: "Draft",
  posted: "Posted",
  paid: "Paid",
  cancelled: "Cancelled",
};
export const RUN_STATE_TONE: Record<RunState, "neutral" | "good" | "warn" | "info"> = {
  draft: "warn",
  posted: "info",
  paid: "good",
  cancelled: "neutral",
};

export type ComponentKind = "allowance" | "deduction";
export const COMPONENT_KIND_LABELS: Record<ComponentKind, string> = {
  allowance: "Allowance",
  deduction: "Deduction",
};

export type AmountType = "fixed" | "percent";
export const AMOUNT_TYPE_LABELS: Record<AmountType, string> = {
  fixed: "Fixed amount",
  percent: "% of basic salary",
};

// ── Formatting ────────────────────────────────────────────────────────────────

/** 1234.5 → "1,234.50"; with a currency → "GHS 1,234.50"; null → "—". */
export function formatMoney(value: number | null | undefined, currency?: string): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const text = value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return currency ? `${currency} ${text}` : text;
}

/** 5.5 → "5.5%"; 13 → "13%". */
export function formatRate(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const n = Number(value);
  if (Number.isNaN(n)) return "—";
  return `${Number(n.toFixed(2))}%`;
}

/** A money or rate number as an input's text: 2 places, no separators. */
export function decimalText(value: number | null | undefined): string {
  return value === null || value === undefined ? "" : value.toFixed(2);
}

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

/** "2026-02-01" → "February 2026". */
export function monthLabel(iso: string | null | undefined): string {
  if (!iso) return "—";
  const [y, m] = iso.split("-").map(Number);
  if (!y || !m) return "—";
  return `${MONTHS[m - 1]} ${y}`;
}

/** "2026-02-01" → "2026-02", the value of an `<input type="month">`. */
export function toMonthInput(iso: string | null | undefined): string {
  return iso ? iso.slice(0, 7) : "";
}

/** "2026-02" → "2026-02-01"; "" → null. */
export function fromMonthInput(value: string): string | null {
  return /^\d{4}-\d{2}$/.test(value) ? `${value}-01` : null;
}

/** The last day of a month, as "YYYY-MM-DD", from "YYYY-MM" or "YYYY-MM-DD". */
export function lastDayOfMonth(value: string): string {
  const [y, m] = value.split("-").map(Number);
  const day = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return `${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

/** The month after "YYYY-MM" as "YYYY-MM". */
export function nextMonth(value: string): string {
  const [y, m] = value.split("-").map(Number);
  return m === 12 ? `${y + 1}-01` : `${y}-${String(m + 1).padStart(2, "0")}`;
}

// ── Settings ──────────────────────────────────────────────────────────────────

export interface AccountRef {
  id: string;
  code: string;
  name: string;
}

export interface PayrollSettings {
  id: string;
  ssnit_enabled: boolean;
  paye_enabled: boolean;
  ssnit_employee_rate: number;
  ssnit_employer_rate: number;
  ssnit_tier1_rate: number;
  ssnit_tier2_rate: number;
  ssnit_cap: number | null;
  journal: Ref | null;
  salaries_expense_account: AccountRef | null;
  employer_ssnit_expense_account: AccountRef | null;
  paye_payable_account: AccountRef | null;
  tier1_payable_account: AccountRef | null;
  tier2_payable_account: AccountRef | null;
  deductions_payable_account: AccountRef | null;
  net_payable_account: AccountRef | null;
  missing: string[];
}

/** The settings' account fields, in the order the form shows them. */
export const ACCOUNT_FIELDS = [
  { key: "salaries_expense_account", label: "Salaries expense", help: "Debited with gross pay." },
  {
    key: "employer_ssnit_expense_account",
    label: "Employer SSNIT expense",
    help: "Debited with the employer's 13%.",
  },
  { key: "paye_payable_account", label: "PAYE payable", help: "Credited with PAYE, owed to GRA." },
  { key: "tier1_payable_account", label: "SSNIT Tier 1 payable", help: "Owed to SSNIT." },
  { key: "tier2_payable_account", label: "SSNIT Tier 2 payable", help: "Owed to the Tier 2 trustee." },
  {
    key: "deductions_payable_account",
    label: "Other deductions payable",
    help: "Credited with every other deduction (loans, provident fund…).",
  },
  { key: "net_payable_account", label: "Net salaries payable", help: "Credited with net pay until it is paid." },
] as const;

export type AccountField = (typeof ACCOUNT_FIELDS)[number]["key"];

export interface SettingsInput {
  ssnit_enabled: boolean;
  paye_enabled: boolean;
  ssnit_employee_rate: string;
  ssnit_employer_rate: string;
  ssnit_tier1_rate: string;
  ssnit_tier2_rate: string;
  ssnit_cap: string | null;
  journal_id: string | null;
  salaries_expense_account_id: string | null;
  employer_ssnit_expense_account_id: string | null;
  paye_payable_account_id: string | null;
  tier1_payable_account_id: string | null;
  tier2_payable_account_id: string | null;
  deductions_payable_account_id: string | null;
  net_payable_account_id: string | null;
}

export interface AccountOption {
  id: string;
  code: string;
  name: string;
  type: string;
}

export interface JournalOption {
  id: string;
  code: string;
  name: string;
  type: string;
}

export interface PayrollOptions {
  accounts: AccountOption[];
  journals: JournalOption[];
  payment_journals: JournalOption[];
}

export const getSettings = () => apiClient.get<PayrollSettings>(`${BASE}/settings`);
export const updateSettings = (body: SettingsInput) =>
  apiClient.put<PayrollSettings>(`${BASE}/settings`, body);
export const setupAccounts = () =>
  apiClient.post<PayrollSettings>(`${BASE}/settings/setup-accounts`, {});
export const getOptions = () => apiClient.get<PayrollOptions>(`${BASE}/options`);

/** A rate 0–100 with at most 2 decimals, or why not. */
export function rateProblem(label: string, raw: string): string | null {
  if (!raw.trim()) return `${label} is required.`;
  if (!/^\d+(\.\d{1,2})?$/.test(raw.trim())) return `${label} must be a number with at most 2 decimal places.`;
  if (Number(raw) > 100) return `${label} must be 100 or less.`;
  return null;
}

/** Money ≥ 0 with at most 2 decimals, within the column, or why not. */
export function moneyProblem(label: string, raw: string, { required = true } = {}): string | null {
  if (!raw.trim()) return required ? `${label} is required.` : null;
  if (!/^\d+(\.\d{1,2})?$/.test(raw.trim())) return `${label} must be an amount with at most 2 decimal places.`;
  if (Number(raw) > PAY_LIMITS.maxMoney) return `${label} is too large.`;
  return null;
}

/** Every problem with the SSNIT rates and cap, keyed by API field. Tier 1 +
 *  Tier 2 must add up to the employee and employer rates together. */
export function settingsProblems(form: {
  ssnit_employee_rate: string;
  ssnit_employer_rate: string;
  ssnit_tier1_rate: string;
  ssnit_tier2_rate: string;
  ssnit_cap: string;
}): FieldErrors {
  const out: FieldErrors = {};
  const labels = {
    ssnit_employee_rate: "Employee rate",
    ssnit_employer_rate: "Employer rate",
    ssnit_tier1_rate: "Tier 1 rate",
    ssnit_tier2_rate: "Tier 2 rate",
  } as const;
  for (const [key, label] of Object.entries(labels)) {
    const p = rateProblem(label, form[key as keyof typeof labels]);
    if (p) out[key] = p;
  }
  if (Object.keys(out).length === 0) {
    // Compare in hundredths, so 5.5 + 13 = 13.5 + 5 exactly.
    const cents = (s: string) => Math.round(Number(s) * 100);
    const contributions = cents(form.ssnit_employee_rate) + cents(form.ssnit_employer_rate);
    const tiers = cents(form.ssnit_tier1_rate) + cents(form.ssnit_tier2_rate);
    if (contributions !== tiers) {
      out.ssnit_tier2_rate = `Tier 1 and Tier 2 rates must add up to the employee and employer rates together (${formatRate(contributions / 100)}).`;
    }
  }
  const cap = moneyProblem("Monthly cap", form.ssnit_cap, { required: false });
  if (cap) out.ssnit_cap = cap;
  else if (form.ssnit_cap.trim() && Number(form.ssnit_cap) <= 0) {
    out.ssnit_cap = "Monthly cap must be greater than zero, or left blank for no cap.";
  }
  return out;
}

// ── PAYE band sets ────────────────────────────────────────────────────────────

export interface Band {
  sequence: number;
  width: number | null;
  rate: number;
  lower: number;
  upper: number | null;
}

export interface BandSet {
  id: string;
  name: string;
  effective_from: string;
  notes: string | null;
  bands: Band[];
  runs: number;
  is_current: boolean;
}

export interface BandInput {
  width: string | null;
  rate: string;
}

export interface BandSetInput {
  name: string;
  effective_from: string;
  notes: string | null;
  bands: BandInput[];
}

export const listBandSets = () => apiClient.get<BandSet[]>(`${BASE}/tax-bands`);
export const getBandSet = (id: string) => apiClient.get<BandSet>(`${BASE}/tax-bands/${id}`);
export const createBandSet = (body: BandSetInput) => apiClient.post<BandSet>(`${BASE}/tax-bands`, body);
export const updateBandSet = (id: string, body: BandSetInput) =>
  apiClient.put<BandSet>(`${BASE}/tax-bands/${id}`, body);
export const deleteBandSet = (id: string) => apiClient.delete<void>(`${BASE}/tax-bands/${id}`);

/** Where each band starts and ends, from the widths typed so far. A blank or
 *  invalid width ends the running total (the rows after it show no range). */
export function bandRanges(widths: string[]): { lower: number | null; upper: number | null }[] {
  let lower: number | null = 0;
  return widths.map((raw, index) => {
    const last = index === widths.length - 1;
    const width = raw.trim() === "" ? null : Number(raw);
    const start = lower;
    if (last || start === null) {
      lower = null;
      return { lower: start, upper: null };
    }
    if (width === null || Number.isNaN(width) || width <= 0) {
      lower = null;
      return { lower: start, upper: null };
    }
    const upper = Math.round((start + width) * 100) / 100;
    lower = upper;
    return { lower: start, upper };
  });
}

/** Every problem with a band table, keyed as the API keys them
 *  (`bands.0.width`): every band but the last needs an amount above zero; the
 *  last is open-ended; rates 0–100. */
export function bandProblems(bands: BandInput[]): FieldErrors {
  const out: FieldErrors = {};
  if (bands.length === 0) {
    out.bands = "Add at least one band.";
    return out;
  }
  const last = bands.length - 1;
  bands.forEach((band, index) => {
    const n = index + 1;
    const width = (band.width ?? "").trim();
    if (index < last) {
      if (!width) out[`bands.${index}.width`] = `Band ${n}: enter the amount of income in this band.`;
      else {
        const p = moneyProblem(`Band ${n} amount`, width);
        if (p) out[`bands.${index}.width`] = p;
        else if (Number(width) <= 0) out[`bands.${index}.width`] = `Band ${n}: the amount must be greater than zero.`;
      }
    } else if (width) {
      out[`bands.${index}.width`] = "The last band covers the rest of the income: leave its amount blank.";
    }
    const rate = rateProblem(`Band ${n} rate`, band.rate);
    if (rate) out[`bands.${index}.rate`] = rate;
  });
  return out;
}

/** The tax on `taxable` under a band table (each band's tax rounded half up,
 *  as the server does) — for the band form's worked example. */
export function payeOn(taxable: number, bands: { width: number | null; rate: number }[]): number {
  let remaining = Math.max(taxable, 0);
  let total = 0;
  for (const band of bands) {
    if (remaining <= 0) break;
    const portion = band.width === null ? remaining : Math.min(remaining, band.width);
    total += roundHalfUp((portion * band.rate) / 100);
    remaining = Math.round((remaining - portion) * 100) / 100;
  }
  return Math.round(total * 100) / 100;
}

/** Round to 2 places, half up (as the server's Decimal ROUND_HALF_UP). */
export function roundHalfUp(value: number): number {
  const sign = value < 0 ? -1 : 1;
  // toPrecision trims float noise (2.675 is 2.67499999… as a double).
  const scaled = Number((Math.abs(value) * 100).toPrecision(12));
  return (sign * Math.round(scaled)) / 100;
}

// ── Pay profiles ──────────────────────────────────────────────────────────────

export interface SalaryComponent {
  id: string;
  kind: ComponentKind;
  name: string;
  amount_type: AmountType;
  amount: number;
  taxable: boolean;
  before_tax: boolean;
  start_month: string | null;
  end_month: string | null;
}

export interface ComponentInput {
  kind: ComponentKind;
  name: string;
  amount_type: AmountType;
  amount: string;
  taxable: boolean;
  before_tax: boolean;
  start_month: string | null;
  end_month: string | null;
}

export interface Profile {
  id: string;
  employee: Ref;
  employee_number: string | null;
  department: string | null;
  job_title: string | null;
  employee_active: boolean;
  basic_salary: number;
  tax_id: string | null;
  ssnit_number: string | null;
  payment_method: PaymentMethod;
  bank_name: string | null;
  bank_branch: string | null;
  bank_account_number: string | null;
  mobile_money_number: string | null;
  ssnit_exempt: boolean;
  paye_exempt: boolean;
  on_payroll: boolean;
  components: SalaryComponent[];
  created_at: string | null;
  updated_at: string | null;
}

export interface ProfileListItem {
  id: string;
  employee: Ref;
  employee_number: string | null;
  department: string | null;
  employee_active: boolean;
  basic_salary: number;
  payment_method: PaymentMethod;
  on_payroll: boolean;
  ssnit_exempt: boolean;
  paye_exempt: boolean;
  allowances: number;
  deductions: number;
}

export interface EmployeeOption {
  id: string;
  name: string;
  employee_number: string | null;
  department: string | null;
}

export interface ProfileInput {
  basic_salary: string;
  tax_id: string | null;
  ssnit_number: string | null;
  payment_method: PaymentMethod;
  bank_name: string | null;
  bank_branch: string | null;
  bank_account_number: string | null;
  mobile_money_number: string | null;
  ssnit_exempt: boolean;
  paye_exempt: boolean;
  on_payroll: boolean;
  components: ComponentInput[];
}

export interface ProfileListParams {
  q?: string;
  on_payroll?: boolean;
  payment_method?: PaymentMethod;
  sort?: string;
  page?: number;
  size?: number;
}

export const listProfiles = (p: ProfileListParams) =>
  apiClient.get<Page<ProfileListItem>>(`${BASE}/profiles${qs(p)}`);
export const getProfile = (id: string) => apiClient.get<Profile>(`${BASE}/profiles/${id}`);
export const employeeOptions = (q?: string, limit = 20) =>
  apiClient.get<EmployeeOption[]>(`${BASE}/profiles/employee-options${qs({ q, limit })}`);
export const createProfile = (body: ProfileInput & { employee_id: string }) =>
  apiClient.post<Profile>(`${BASE}/profiles`, body);
export const updateProfile = (id: string, body: ProfileInput) =>
  apiClient.put<Profile>(`${BASE}/profiles/${id}`, body);
export const deleteProfile = (id: string) => apiClient.delete<void>(`${BASE}/profiles/${id}`);
export const bulkDeleteProfiles = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/profiles/bulk-delete`, { ids });

/** The payment details a method needs and the form lacks — all of them. */
export function paymentProblems(form: {
  payment_method: PaymentMethod;
  bank_name: string;
  bank_account_number: string;
  mobile_money_number: string;
}): FieldErrors {
  const out: FieldErrors = {};
  if (form.payment_method === "bank") {
    if (!form.bank_name.trim()) out.bank_name = "Bank is required for payment by bank.";
    if (!form.bank_account_number.trim()) out.bank_account_number = "Account number is required for payment by bank.";
  } else if (form.payment_method === "mobile_money") {
    if (!form.mobile_money_number.trim()) {
      out.mobile_money_number = "Mobile money number is required for payment by mobile money.";
    }
  }
  return out;
}

/** Every problem with the component rows, keyed as the API keys them
 *  (`components.0.amount`). */
export function componentProblems(rows: ComponentInput[]): FieldErrors {
  const out: FieldErrors = {};
  rows.forEach((row, i) => {
    const n = i + 1;
    if (!row.name.trim()) out[`components.${i}.name`] = `Line ${n}: name is required.`;
    const amount = moneyProblem(`Line ${n} amount`, row.amount);
    if (amount) out[`components.${i}.amount`] = amount;
    else if (row.amount_type === "percent" && Number(row.amount) > 100) {
      out[`components.${i}.amount`] = "A percentage of basic salary must be 100 or less.";
    }
    if (row.start_month && row.end_month && row.end_month < row.start_month) {
      out[`components.${i}.end_month`] = "End month must be on or after Start month.";
    }
  });
  return out;
}

/** "10% of basic" / "300.00", for lists. */
export function componentAmountText(c: { amount_type: AmountType; amount: number }): string {
  return c.amount_type === "percent" ? `${formatRate(c.amount)} of basic` : formatMoney(c.amount);
}

// ── Pay runs ──────────────────────────────────────────────────────────────────

export interface RunTotals {
  employees: number;
  basic: number;
  allowances: number;
  gross: number;
  employee_ssnit: number;
  before_tax_deductions: number;
  taxable_income: number;
  paye: number;
  after_tax_deductions: number;
  net: number;
  employer_ssnit: number;
  tier1: number;
  tier2: number;
}

export interface RunListItem {
  id: string;
  title: string;
  period: string;
  pay_date: string;
  state: RunState;
  employees: number;
  gross: number;
  net: number;
  posted_at: string | null;
  paid_on: string | null;
  /** The company currency code, e.g. "GHS". */
  currency: string;
}

export interface PayslipRow {
  id: string;
  employee: Ref;
  employee_number: string | null;
  department: string | null;
  payment_method: PaymentMethod;
  basic_salary: number;
  total_allowances: number;
  gross_pay: number;
  employee_ssnit: number;
  paye: number;
  other_deductions: number;
  net_pay: number;
  employer_ssnit: number;
  emailed_at: string | null;
  has_email: boolean;
}

export interface MoveRef {
  id: string;
  name: string;
  date: string;
}

export interface RunRates {
  ssnit_enabled?: boolean;
  paye_enabled?: boolean;
  employee_rate?: string;
  employer_rate?: string;
  tier1_rate?: string;
  tier2_rate?: string;
  cap?: string | null;
}

export interface Run {
  id: string;
  title: string;
  period: string;
  pay_date: string;
  state: RunState;
  notes: string | null;
  computed_at: string | null;
  computed_by: Ref | null;
  posted_at: string | null;
  posted_by: Ref | null;
  paid_on: string | null;
  paid_by: Ref | null;
  payment_journal: Ref | null;
  move: MoveRef | null;
  payment_move: MoveRef | null;
  tax_band_set: Ref | null;
  rates: RunRates | null;
  totals: RunTotals;
  payslips: PayslipRow[];
  post_problems: string[];
  emails_enabled: boolean;
  /** The company currency code, e.g. "GHS". */
  currency: string;
}

export interface RunListParams {
  q?: string;
  state?: RunState;
  year?: number;
  sort?: string;
  page?: number;
  size?: number;
}

export interface EmailResult {
  queued: number;
  no_address: number;
}

export interface PayslipLine {
  kind: ComponentKind;
  name: string;
  amount_type: AmountType;
  rate: number | null;
  amount: number;
  taxable: boolean;
  before_tax: boolean;
}

export interface PayslipBand {
  rate: number;
  amount: number;
  tax: number;
}

export interface Payslip {
  id: string;
  run: Ref;
  run_state: RunState;
  period: string;
  pay_date: string;
  employee: Ref;
  employee_number: string | null;
  department: string | null;
  job_title: string | null;
  tax_id: string | null;
  ssnit_number: string | null;
  payment_method: PaymentMethod;
  bank_name: string | null;
  bank_branch: string | null;
  bank_account_number: string | null;
  mobile_money_number: string | null;
  ssnit_exempt: boolean;
  paye_exempt: boolean;
  basic_salary: number;
  total_allowances: number;
  taxable_allowances: number;
  gross_pay: number;
  ssnit_base: number;
  employee_ssnit: number;
  before_tax_deductions: number;
  taxable_income: number;
  paye: number;
  after_tax_deductions: number;
  total_deductions: number;
  net_pay: number;
  employer_ssnit: number;
  tier1: number;
  tier2: number;
  lines: PayslipLine[];
  paye_bands: PayslipBand[];
  emailed_at: string | null;
  rates: RunRates | null;
  currency: string;
}

export const listRuns = (p: RunListParams) => apiClient.get<Page<RunListItem>>(`${BASE}/runs${qs(p)}`);
export const getRun = (id: string) => apiClient.get<Run>(`${BASE}/runs/${id}`);
export const createRun = (body: { period: string; pay_date: string; notes: string | null }) =>
  apiClient.post<Run>(`${BASE}/runs`, body);
export const updateRun = (id: string, body: { pay_date?: string; notes?: string | null }) =>
  apiClient.patch<Run>(`${BASE}/runs/${id}`, body);
export const deleteRun = (id: string) => apiClient.delete<void>(`${BASE}/runs/${id}`);
export const bulkDeleteRuns = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/runs/bulk-delete`, { ids });
export const computeRun = (id: string) => apiClient.post<Run>(`${BASE}/runs/${id}/compute`, {});
export const postRun = (id: string) => apiClient.post<Run>(`${BASE}/runs/${id}/post`, {});
export const markRunPaid = (id: string, body: { paid_on: string; journal_id: string }) =>
  apiClient.post<Run>(`${BASE}/runs/${id}/mark-paid`, body);
export const reopenRun = (id: string, reason: string) =>
  apiClient.post<Run>(`${BASE}/runs/${id}/reopen`, { reason });
export const cancelRun = (id: string, reason: string) =>
  apiClient.post<Run>(`${BASE}/runs/${id}/cancel`, { reason });
export const emailPayslips = (id: string) => apiClient.post<EmailResult>(`${BASE}/runs/${id}/email`, {});
export const getPayslip = (runId: string, payslipId: string) =>
  apiClient.get<Payslip>(`${BASE}/runs/${runId}/payslips/${payslipId}`);

// Documents. No ".pdf" on the paths (download managers take those over).
export const runPayslipsPdf = (id: string) => apiClient.getBlob(`${BASE}/runs/${id}/pdf`);
export const payslipPdf = (runId: string, payslipId: string) =>
  apiClient.getBlob(`${BASE}/runs/${runId}/payslips/${payslipId}/pdf`);
export type RunReport = "paye" | "ssnit" | "bank";
export const runReport = (id: string, report: RunReport, format: "pdf" | "xlsx") =>
  apiClient.getBlob(`${BASE}/runs/${id}/reports/${report}/${format}`);

/** "paye-schedule-february-2026.xlsx" — the file name the server also uses. */
export function reportFilename(report: RunReport, period: string, format: "pdf" | "xlsx"): string {
  const title = { paye: "PAYE schedule", ssnit: "SSNIT contributions", bank: "Bank payment list" }[report];
  const slug = `${title} ${monthLabel(period)}`
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return `${slug}.${format}`;
}

/** Where a payslip's pay goes, in one line. */
export function paidTo(p: {
  payment_method: PaymentMethod;
  bank_name: string | null;
  bank_branch: string | null;
  bank_account_number: string | null;
  mobile_money_number: string | null;
}): string {
  if (p.payment_method === "bank") {
    return [p.bank_name, p.bank_branch, p.bank_account_number].filter(Boolean).join(", ") || "—";
  }
  if (p.payment_method === "mobile_money") return p.mobile_money_number || "—";
  return "Cash";
}

/** The run actions a state allows, before permissions. */
export function runActions(state: RunState): {
  compute: boolean;
  post: boolean;
  markPaid: boolean;
  reopen: boolean;
  email: boolean;
  cancel: boolean;
  remove: boolean;
  edit: boolean;
} {
  return {
    compute: state === "draft",
    post: state === "draft",
    markPaid: state === "posted",
    reopen: state === "posted" || state === "paid",
    email: state === "posted" || state === "paid",
    cancel: state === "draft",
    remove: state === "draft" || state === "cancelled",
    edit: state === "draft",
  };
}
