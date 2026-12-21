/**
 * Many schools on one server (backend `api/v1/tenants`, Phase 15): the
 * operator console's schools, plans and settings, and a school's own
 * subscription (Settings → Subscription).
 */

import { apiClient } from "@/lib/api-client";
import type { PayerStatus, StartResult } from "@/lib/online-payments";
import type { BulkDeleteResult, Page } from "@/lib/school";

export type { BulkDeleteFailure, BulkDeleteResult, Page } from "@/lib/school";

const BASE = "/tenants";

function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

// ── States ────────────────────────────────────────────────────────────────────

export type AccountState = "trial" | "active" | "read_only" | "off" | "closed";

export const STATE_LABELS: Record<AccountState, string> = {
  trial: "Trial",
  active: "Active",
  read_only: "Read-only",
  off: "Switched off",
  closed: "Closed",
};

export const STATE_TONES: Record<AccountState, "neutral" | "good" | "warn" | "info"> = {
  trial: "info",
  active: "good",
  read_only: "warn",
  off: "warn",
  closed: "neutral",
};

/** The states an operator may set by hand (closing has its own action). */
export const SETTABLE_STATES: AccountState[] = ["trial", "active", "read_only", "off"];

export const SIGNUP_LABELS: Record<string, string> = {
  self_serve: "Signed up online",
  operator: "Created by an operator",
  existing: "Here before plans",
};

/** The server's refusals for a school's state (backend tenants/guard.py). */
export const SCHOOL_OFF_CODE = "school_off";
export const SCHOOL_READ_ONLY_CODE = "school_read_only";
export const SUPPORT_ENDED_CODE = "support_ended";
export const SUPPORT_READ_ONLY_CODE = "support_read_only";
export const PLAN_LIMIT_CODE = "plan_limit";

/** Fired by the API client on a state refusal: `/users/me` is re-read so the
 *  page shows the school's current state. */
export const SCHOOL_STATE_EVENT = "auth:school-state";

/** On `/users/me` (`school`). */
export type SchoolStatus = {
  state: AccountState;
  state_label: string;
  trial_days_left: number | null;
  covered_until: string | null;
  support_session: boolean;
  support_until: string | null;
  /** False until a school that opened itself (or an operator opened) finishes
   *  or skips the set-up wizard: the launcher then offers "Finish setting up". */
  setup_done: boolean;
};

/** Pages a switched-off school can still open. */
export function isRouteOpenWhenOff(pathname: string): boolean {
  return pathname === "/apps" || pathname.startsWith("/settings/subscription");
}

// ── Plans ─────────────────────────────────────────────────────────────────────

export const PERIODS = [1, 3, 4, 6, 12] as const;

export const PERIOD_LABELS: Record<number, string> = {
  1: "Monthly",
  3: "Every 3 months",
  4: "Every 4 months (a term)",
  6: "Every 6 months",
  12: "Yearly",
};

export const PLAN_LIMITS = { code: 32, name: 100, description: 2000, search: 200, reason: 500 };

export type PlanRef = { id: string; code: string; name: string };

export type Plan = {
  id: string;
  code: string;
  name: string;
  description: string | null;
  active: boolean;
  public: boolean;
  sort: number;
  period_months: number;
  trial_days: number;
  base_price: string;
  per_student_price: string;
  max_students: number | null;
  max_staff: number | null;
  max_storage_mb: number | null;
  apps: string[] | null;
  schools: number;
  is_free: boolean;
  /** The billing company's currency, which the prices are in. */
  currency: string;
  created_at: string | null;
};

export type PlanInput = {
  code: string;
  name: string;
  description: string | null;
  active: boolean;
  public: boolean;
  sort: number;
  period_months: number;
  trial_days: number;
  base_price: string;
  per_student_price: string;
  max_students: number | null;
  max_staff: number | null;
  max_storage_mb: number | null;
  apps: string[] | null;
};

export type PlanListParams = {
  q?: string;
  active?: boolean;
  sort?: string;
  page?: number;
  size?: number;
};

export const listPlans = (params: PlanListParams) =>
  apiClient.get<Page<Plan>>(`${BASE}/operator/plans${qs(params)}`);
export const getPlan = (id: string) => apiClient.get<Plan>(`${BASE}/operator/plans/${id}`);
export const createPlan = (body: PlanInput) => apiClient.post<Plan>(`${BASE}/operator/plans`, body);
export const updatePlan = (id: string, body: PlanInput) =>
  apiClient.put<Plan>(`${BASE}/operator/plans/${id}`, body);
export const deletePlan = (id: string) => apiClient.delete<void>(`${BASE}/operator/plans/${id}`);
export const bulkDeletePlans = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/operator/plans/bulk-delete`, { ids });

// ── Schools ───────────────────────────────────────────────────────────────────

export type Usage = {
  students: number;
  staff: number;
  storage_mb: string;
  max_students: number | null;
  max_staff: number | null;
  max_storage_mb: number | null;
};

export type SchoolListItem = {
  id: string;
  school_id: string | null;
  school_name: string;
  plan: PlanRef | null;
  state: AccountState;
  state_label: string;
  held: boolean;
  covered_until: string | null;
  students: number;
  staff: number;
  storage_mb: string;
  last_active_at: string | null;
  created_at: string | null;
};

export type SchoolEvent = {
  id: string;
  kind: string;
  body: string;
  actor_name: string | null;
  visible_to_school: boolean;
  created_at: string | null;
};

export type SchoolDetail = SchoolListItem & {
  next_plan: PlanRef | null;
  state_since: string | null;
  state_reason: string | null;
  closed_at: string | null;
  delete_after: string | null;
  deleted_at: string | null;
  support_until: string | null;
  signed_up_via: string;
  setup_done_at: string | null;
  usage: Usage;
  admins: string[];
  events: SchoolEvent[];
  invoices: SchoolInvoice[];
  /** What stops invoices being issued; empty when billing is ready. */
  billing_problems: string[];
  exports: SchoolExport[];
  /** The billing company itself: never closed or deleted. */
  is_billing_company: boolean;
  /** Closed, and the day its data may be deleted has come. */
  can_delete: boolean;
};

export type SchoolListParams = {
  q?: string;
  state?: AccountState;
  plan_id?: string;
  sort?: string;
  page?: number;
  size?: number;
};

export const listSchools = (params: SchoolListParams) =>
  apiClient.get<Page<SchoolListItem>>(`${BASE}/operator/schools${qs(params)}`);
export const getSchool = (id: string) =>
  apiClient.get<SchoolDetail>(`${BASE}/operator/schools/${id}`);
export const changeSchoolPlan = (
  id: string,
  body: { plan_id: string | null; at_next_period: boolean; reason: string },
) => apiClient.post<SchoolDetail>(`${BASE}/operator/schools/${id}/plan`, body);
export const changeSchoolState = (
  id: string,
  body: { state: AccountState; reason: string; hold: boolean },
) => apiClient.post<SchoolDetail>(`${BASE}/operator/schools/${id}/state`, body);
export const changeSchoolHold = (id: string, body: { held: boolean; reason: string }) =>
  apiClient.post<SchoolDetail>(`${BASE}/operator/schools/${id}/hold`, body);
export const extendSchoolCover = (id: string, body: { until: string; reason: string }) =>
  apiClient.post<SchoolDetail>(`${BASE}/operator/schools/${id}/cover`, body);
export const runSchoolNow = (id: string) =>
  apiClient.post<SchoolDetail>(`${BASE}/operator/schools/${id}/run`, {});
export const openSupportSession = (id: string) =>
  apiClient.post<{ ticket: string; until: string }>(`${BASE}/operator/schools/${id}/support-session`, {});
export const requestSchoolExport = (id: string) =>
  apiClient.post<SchoolDetail>(`${BASE}/operator/schools/${id}/exports`, {});
export const schoolExportFile = (schoolId: string, exportId: string) =>
  apiClient.getBlob(`${BASE}/operator/schools/${schoolId}/exports/${exportId}/download`);
export const closeSchool = (id: string, reason: string) =>
  apiClient.post<SchoolDetail>(`${BASE}/operator/schools/${id}/close`, { reason });
export const reopenSchool = (id: string, reason: string) =>
  apiClient.post<SchoolDetail>(`${BASE}/operator/schools/${id}/reopen`, { reason });
export const deleteSchool = (id: string, name: string) =>
  apiClient.post<SchoolDetail>(`${BASE}/operator/schools/${id}/delete`, { name });
export const issueInvoiceNow = (id: string) =>
  apiClient.post<SchoolDetail>(`${BASE}/operator/schools/${id}/invoice`, {});
export const schoolInvoicePdf = (schoolId: string, invoiceId: string) =>
  apiClient.getBlob(`${BASE}/operator/schools/${schoolId}/invoices/${invoiceId}/pdf`);

// ── Exports (Phase 15e) ───────────────────────────────────────────────────────

export type ExportStatus = "queued" | "running" | "ready" | "failed" | "expired";

export const EXPORT_STATUS_LABELS: Record<ExportStatus, string> = {
  queued: "Waiting",
  running: "Being made",
  ready: "Ready",
  failed: "Failed",
  expired: "Expired",
};

export const EXPORT_STATUS_TONES: Record<ExportStatus, "neutral" | "good" | "warn" | "info"> = {
  queued: "info",
  running: "info",
  ready: "good",
  failed: "warn",
  expired: "neutral",
};

/** A school's full export: a zip of a CSV file per table and its files. */
export type SchoolExport = {
  id: string;
  state: ExportStatus;
  requested_by_name: string | null;
  created_at: string | null;
  finished_at: string | null;
  expires_at: string | null;
  size: number | null;
  can_download: boolean;
};

/** "4.2 MB" */
export function fileSizeText(bytes: number | null): string {
  if (bytes === null) return "";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Whether an export is still being made (the page asks again until done). */
export function exportPending(exports: SchoolExport[]): boolean {
  return exports.some((e) => e.state === "queued" || e.state === "running");
}

// ── Invoices (Phase 15d) ──────────────────────────────────────────────────────

export type InvoiceStatus = "open" | "paid" | "cancelled";

export const INVOICE_STATUS_LABELS: Record<InvoiceStatus, string> = {
  open: "Open",
  paid: "Paid",
  cancelled: "Cancelled",
};

export const INVOICE_STATUS_TONES: Record<InvoiceStatus, "neutral" | "good" | "warn" | "info"> = {
  open: "warn",
  paid: "good",
  cancelled: "neutral",
};

/** A subscription invoice: the billing company's Accounting invoice. */
export type SchoolInvoice = {
  id: string;
  number: string;
  date: string;
  due_date: string | null;
  period_start: string;
  period_end: string;
  plan_name: string | null;
  students: number;
  amount: string;
  /** What is still owed; 0 unless open. */
  residual: string;
  currency: string;
  status: InvoiceStatus;
  can_pay: boolean;
};

// ── Settings ──────────────────────────────────────────────────────────────────

export type OperatorSettingsInput = {
  billing_company_id: string | null;
  /** In the billing company: the subscription income account and sales journal. */
  income_account_id: string | null;
  journal_id: string | null;
  signup_enabled: boolean;
  default_plan_id: string | null;
  grace_days: number;
  read_only_days: number;
  delete_after_days: number;
  invoice_days_before: number;
};

export type AccountingOption = { id: string; code: string | null; name: string };

export type OperatorSettings = OperatorSettingsInput & {
  companies: { id: string; name: string }[];
  plans: PlanRef[];
  income_accounts: AccountingOption[];
  sales_journals: AccountingOption[];
  billing_problems: string[];
  /** Whether the billing company takes payments online. */
  online_ready: boolean;
  /** Invoices have been issued from it, so it can't change. */
  billing_company_locked: boolean;
};

/** "4100 Subscriptions", or the name alone. */
export function accountingOptionLabel(option: AccountingOption): string {
  return option.code ? `${option.code} ${option.name}` : option.name;
}

export const getOperatorSettings = () =>
  apiClient.get<OperatorSettings>(`${BASE}/operator/settings`);
export const updateOperatorSettings = (body: OperatorSettingsInput) =>
  apiClient.put<OperatorSettings>(`${BASE}/operator/settings`, body);

// ── The school's own subscription ─────────────────────────────────────────────

export type MySubscription = {
  state: AccountState;
  state_label: string;
  state_reason: string | null;
  covered_until: string | null;
  days_left: number | null;
  plan: Plan | null;
  next_plan: PlanRef | null;
  usage: Usage;
  support_until: string | null;
  events: SchoolEvent[];
  invoices: SchoolInvoice[];
  /** Plans the school can choose, and its own. */
  plans: Plan[];
  can_pay_online: boolean;
  bank_details: BankDetails | null;
  exports: SchoolExport[];
  closed_at: string | null;
  delete_after: string | null;
};

export type BankDetails = {
  bank_name: string | null;
  bank_account_name: string | null;
  bank_account_number: string | null;
  bank_branch_code: string | null;
  bank_swift_code: string | null;
  payment_instructions: string | null;
};

export const getMySubscription = () => apiClient.get<MySubscription>(`${BASE}/my`);
export const changeMyPlan = (planId: string) =>
  apiClient.put<MySubscription>(`${BASE}/my/plan`, { plan_id: planId });
export const myInvoicePdf = (invoiceId: string) =>
  apiClient.getBlob(`${BASE}/my/invoices/${invoiceId}/pdf`);
export const payMyInvoice = (invoiceId: string) =>
  apiClient.post<StartResult>(`${BASE}/my/invoices/${invoiceId}/pay`, {});
export const turnSupportOn = () => apiClient.post<MySubscription>(`${BASE}/my/support`, {});
export const turnSupportOff = () => apiClient.delete<MySubscription>(`${BASE}/my/support`);
export const requestMyExport = () => apiClient.post<MySubscription>(`${BASE}/my/exports`, {});
export const myExportFile = (exportId: string) =>
  apiClient.getBlob(`${BASE}/my/exports/${exportId}/download`);
export const getMyPayment = (reference: string) =>
  apiClient.get<PayerStatus>(`${BASE}/my/payments/${encodeURIComponent(reference)}`);

/** The bank lines worth showing, labelled; empty when nothing is filled in. */
export function bankLines(details: BankDetails | null): { label: string; value: string }[] {
  if (!details) return [];
  const rows: [string, string | null][] = [
    ["Bank", details.bank_name],
    ["Account name", details.bank_account_name],
    ["Account number", details.bank_account_number],
    ["Branch code", details.bank_branch_code],
    ["SWIFT", details.bank_swift_code],
  ];
  return rows
    .filter((row): row is [string, string] => !!row[1] && row[1].trim() !== "")
    .map(([label, value]) => ({ label, value }));
}

/**
 * When a plan change takes effect: at once during a trial (nothing has been
 * paid for yet), otherwise from the next period.
 */
export function planChangeWhen(state: AccountState): "now" | "next_period" {
  return state === "trial" ? "now" : "next_period";
}

/** A price in the billing company's currency: "GHS 1,200.00". */
export function formatPrice(amount: string | number, currency: string): string {
  const value = typeof amount === "number" ? amount : Number(amount);
  return `${currency} ${value.toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** What a plan costs, in words: "GHS 500.00 + GHS 10.00 a student, yearly". */
export function priceText(plan: Pick<Plan, "base_price" | "per_student_price" | "period_months" | "currency" | "is_free">): string {
  if (plan.is_free) return "Free";
  const parts: string[] = [];
  if (Number(plan.base_price) > 0) parts.push(formatPrice(plan.base_price, plan.currency));
  if (Number(plan.per_student_price) > 0) {
    parts.push(`${formatPrice(plan.per_student_price, plan.currency)} a student`);
  }
  return `${parts.join(" + ")}, ${(PERIOD_LABELS[plan.period_months] ?? `every ${plan.period_months} months`).toLowerCase()}`;
}

/** "12 of 300", or just "12" with no limit. */
export function usageText(used: number | string, limit: number | null): string {
  return limit === null ? String(used) : `${used} of ${limit}`;
}

// ── Opening a school (Phase 15c) ──────────────────────────────────────────────

export type Option = { key: string; label: string };
export type CountryOption = Option & { currency: string; timezone: string; date_format: string };

/** The country key that asks for country, currency, time zone and date format. */
export const OTHER_COUNTRY = "other";

/** Column lengths of the sign-up and New school forms (backend schemas). */
export const OPENING_LIMITS = {
  school_name: 200,
  full_name: 200,
  email: 254,
  password: 128,
  country_name: 100,
  currency: 3,
  timezone: 64,
};

export type PublicPlan = {
  id: string;
  name: string;
  description: string | null;
  period_months: number;
  trial_days: number;
  base_price: string;
  per_student_price: string;
  max_students: number | null;
  is_free: boolean;
  currency: string;
};

export type SignupInfo = {
  open: boolean;
  plans: PublicPlan[];
  default_plan_id: string | null;
  countries: CountryOption[];
  levels: Option[];
  date_formats: string[];
  form_token: string | null;
  turnstile_site_key: string | null;
};

export type SignupInput = {
  school_name: string;
  country: string;
  country_name?: string | null;
  currency?: string | null;
  timezone?: string | null;
  date_format?: string | null;
  level: string;
  full_name: string;
  email: string;
  password: string;
  plan_id?: string | null;
  form_token: string;
  /** The field people never see. */
  website?: string;
  turnstile_token?: string | null;
};

export type SignupStarted = { signup_id: string; email: string; minutes: number };

export const getSignupInfo = () =>
  apiClient.get<SignupInfo>(`${BASE}/public/signup`, { skipAuth: true });
export const startSignup = (body: SignupInput) =>
  apiClient.post<SignupStarted>(`${BASE}/public/signup`, body, { skipAuth: true });
export const resendSignup = (signupId: string) =>
  apiClient.post<SignupStarted>(`${BASE}/public/signup/resend`, { signup_id: signupId }, { skipAuth: true });
export const verifySignup = (signupId: string, code: string) =>
  apiClient.post<{ access_token: string }>(
    `${BASE}/public/signup/verify`,
    { signup_id: signupId, code },
    { skipAuth: true },
  );

/** The trial or first period a plan starts with, in words. */
export function planStartText(plan: Pick<PublicPlan, "trial_days" | "is_free">): string {
  if (plan.trial_days > 0) return `${plan.trial_days}-day free trial`;
  return plan.is_free ? "Free" : "No trial";
}

/** What the place fields lack when the country is "Other", all at once. */
export function placeProblems(values: {
  country: string;
  country_name: string;
  currency: string;
  timezone: string;
  date_format: string;
}): Record<string, string> {
  const problems: Record<string, string> = {};
  if (!values.country) {
    problems.country = "Country is required.";
    return problems;
  }
  if (values.country !== OTHER_COUNTRY) return problems;
  if (!values.country_name.trim()) problems.country_name = "Country is required.";
  if (!/^[A-Za-z]{3}$/.test(values.currency.trim())) {
    problems.currency = "Currency must be a 3-letter code, such as USD.";
  }
  if (!values.timezone.trim()) problems.timezone = "Time zone is required, such as Africa/Accra.";
  if (!values.date_format) problems.date_format = "Choose a date format.";
  return problems;
}

export type OpeningOptions = {
  countries: CountryOption[];
  levels: Option[];
  date_formats: string[];
  plans: PlanRef[];
  default_plan_id: string | null;
};

export type SchoolCreateInput = {
  school_name: string;
  country: string;
  country_name?: string | null;
  currency?: string | null;
  timezone?: string | null;
  date_format?: string | null;
  level: string;
  plan_id?: string | null;
  admin_name: string;
  admin_email: string;
};

export const getOpeningOptions = () => apiClient.get<OpeningOptions>(`${BASE}/operator/opening-options`);
export const createSchool = (body: SchoolCreateInput) =>
  apiClient.post<SchoolDetail>(`${BASE}/operator/schools`, body);

// ── The set-up wizard ─────────────────────────────────────────────────────────

export type StaffRole = "teacher" | "bursar" | "administrator";

export const STAFF_ROLE_LABELS: Record<StaffRole, string> = {
  teacher: "Teacher",
  bursar: "Bursar",
  administrator: "Administrator",
};

export const STAFF_ROLE_HELP: Record<StaffRole, string> = {
  teacher: "Takes registers, enters scores and sees the school's records.",
  bursar: "Bills, receipts and fee reports.",
  administrator: "Everything, including settings and staff accounts.",
};

export type InviteInput = { email: string; full_name: string; role: StaffRole };
export type InviteResult = { email: string; ok: boolean; message: string | null };

export const inviteStaff = (people: InviteInput[]) =>
  apiClient.post<InviteResult[]>(`${BASE}/my/setup/invite`, { people });
export const finishSetup = (skipped: boolean) =>
  apiClient.post<void>(`${BASE}/my/setup/done`, { skipped });
