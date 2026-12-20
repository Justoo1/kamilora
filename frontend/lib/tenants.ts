/**
 * Many schools on one server (backend `api/v1/tenants`, Phase 15): the
 * operator console's schools, plans and settings, and a school's own
 * subscription (Settings → Subscription).
 */

import { apiClient } from "@/lib/api-client";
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

// ── Settings ──────────────────────────────────────────────────────────────────

export type OperatorSettingsInput = {
  billing_company_id: string | null;
  signup_enabled: boolean;
  default_plan_id: string | null;
  grace_days: number;
  read_only_days: number;
  delete_after_days: number;
  invoice_days_before: number;
};

export type OperatorSettings = OperatorSettingsInput & {
  companies: { id: string; name: string }[];
  plans: PlanRef[];
};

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
};

export const getMySubscription = () => apiClient.get<MySubscription>(`${BASE}/my`);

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
