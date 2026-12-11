/**
 * CRM — opportunities, pipeline stages and sales teams.
 *
 * Mirrors `backend/app/api/v1/crm/schemas.py` field for field. Decimals arrive
 * as strings (`"1000.00"`), the way the rest of the app receives money.
 */

import { apiClient } from "@/lib/api-client";
import type { Page, SaleOrder } from "@/lib/sales";

export type CrmStageKind = "open" | "won" | "lost";
export type CrmOpportunityState = "open" | "won" | "lost";

export interface CrmUserSummary {
  id: string;
  full_name: string | null;
  email: string | null;
}

export interface CrmPartnerSummary {
  id: string;
  name: string;
}

export interface CrmTagSummary {
  id: string;
  name: string;
  color: string | null;
}

export interface CrmStageSummary {
  id: string;
  name: string;
  kind: CrmStageKind;
  sequence: number;
  fold: boolean;
}

export interface CrmTeamSummary {
  id: string;
  name: string;
}

export interface CrmQuotationSummary {
  id: string;
  name: string | null;
  state: string;
  amount_total: string;
  currency: string;
  date_order: string;
  probability: string;
}

export interface CrmStudySummary {
  id: string;
  title: string;
  study_number: string | null;
  state: string;
}

export interface CrmStage {
  id: string;
  name: string;
  sequence: number;
  kind: CrmStageKind;
  probability: string;
  fold: boolean;
  requirements: string | null;
  on_quotation_sent: boolean;
  is_active: boolean;
  opportunity_count: number;
}

export interface CrmTeam {
  id: string;
  name: string;
  leader: CrmUserSummary | null;
  members: CrmUserSummary[];
  is_active: boolean;
  open_count: number;
  open_expected_revenue: string;
  won_this_month_count: number;
  won_this_month_revenue: string;
}

export interface CrmOpportunity {
  id: string;
  name: string;
  state: CrmOpportunityState;
  stage: CrmStageSummary;
  stage_entered_at: string | null;
  days_in_stage: number;
  partner: CrmPartnerSummary | null;
  contact_name: string | null;
  email: string | null;
  phone: string | null;
  job_title: string | null;
  expected_revenue: string;
  probability: string;
  weighted_revenue: string;
  priority: number;
  salesperson: CrmUserSummary | null;
  team: CrmTeamSummary | null;
  expected_close_on: string | null;
  won_at: string | null;
  lost_at: string | null;
  lost_reason_id: string | null;
  lost_reason_name: string | null;
  lost_from_stage: CrmStageSummary | null;
  description: string | null;
  referred_by: string | null;
  source: string | null;
  tags: CrmTagSummary[];
  quotations: CrmQuotationSummary[];
  study: CrmStudySummary | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface CrmPipelineColumn {
  stage: CrmStage;
  opportunities: CrmOpportunity[];
  count: number;
  expected_revenue: string;
}

export interface CrmPipeline {
  columns: CrmPipelineColumn[];
  open_count: number;
  open_expected_revenue: string;
  /** Whether the signed-in user sees the whole pipeline or only their own. */
  read_all: boolean;
}

export interface CrmOpportunityCreatePayload {
  name: string;
  stage_id?: string | null;
  partner_id?: string | null;
  contact_name?: string | null;
  email?: string | null;
  phone?: string | null;
  job_title?: string | null;
  expected_revenue?: string;
  probability?: string | null;
  priority?: number;
  salesperson_id?: string | null;
  team_id?: string | null;
  expected_close_on?: string | null;
  description?: string | null;
  referred_by?: string | null;
  source?: string | null;
  tag_ids?: string[];
}

export type CrmOpportunityUpdatePayload = Partial<CrmOpportunityCreatePayload>;

export interface CrmMarkLostPayload {
  lost_reason_id: string;
  note?: string | null;
}

export interface CrmDuplicate {
  id: string;
  name: string;
  partner_name: string | null;
  stage_name: string;
  salesperson_name: string | null;
  match: "partner_and_name" | "email";
}

export interface CrmStagePayload {
  name: string;
  sequence?: number;
  kind?: CrmStageKind;
  probability?: string;
  fold?: boolean;
  requirements?: string | null;
  on_quotation_sent?: boolean;
  is_active?: boolean;
}

export interface CrmTeamPayload {
  name: string;
  leader_id?: string | null;
  member_ids?: string[];
  is_active?: boolean;
}

export interface FetchPipelineParams {
  mine?: boolean;
  unassigned?: boolean;
  salesperson_id?: string;
  team_id?: string;
  search?: string;
  tag_id?: string;
  priority_min?: number;
}

export type CrmSort = "newest" | "oldest" | "revenue" | "closing" | "priority" | "name";

export interface FetchOpportunitiesParams extends FetchPipelineParams {
  state?: CrmOpportunityState | CrmOpportunityState[];
  stage_id?: string;
  partner_id?: string;
  sort?: CrmSort;
  page?: number;
  size?: number;
}

const BASE = "/crm";

function qs(params: object): string {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params as Record<string, unknown>)) {
    if (value === undefined || value === null || value === "" || value === false) continue;
    if (Array.isArray(value)) value.forEach((v) => q.append(key, String(v)));
    else q.set(key, String(value));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

// ── Pipeline and opportunities ────────────────────────────────────────────────

export function fetchPipeline(params: FetchPipelineParams = {}): Promise<CrmPipeline> {
  return apiClient.get<CrmPipeline>(`${BASE}/pipeline${qs(params)}`);
}

export function fetchOpportunities(params: FetchOpportunitiesParams = {}): Promise<Page<CrmOpportunity>> {
  return apiClient.get<Page<CrmOpportunity>>(`${BASE}/opportunities${qs(params)}`);
}

export function getOpportunity(id: string): Promise<CrmOpportunity> {
  return apiClient.get<CrmOpportunity>(`${BASE}/opportunities/${id}`);
}

export function createOpportunity(data: CrmOpportunityCreatePayload): Promise<CrmOpportunity> {
  return apiClient.post<CrmOpportunity>(`${BASE}/opportunities`, data);
}

export function updateOpportunity(id: string, data: CrmOpportunityUpdatePayload): Promise<CrmOpportunity> {
  return apiClient.patch<CrmOpportunity>(`${BASE}/opportunities/${id}`, data);
}

export function deleteOpportunity(id: string): Promise<void> {
  return apiClient.delete<void>(`${BASE}/opportunities/${id}`);
}

export function bulkDeleteOpportunities(ids: string[]): Promise<{ affected: number }> {
  return apiClient.post<{ affected: number }>(`${BASE}/opportunities/bulk-delete`, { ids });
}

export function moveOpportunity(id: string, stageId: string): Promise<CrmOpportunity> {
  return apiClient.post<CrmOpportunity>(`${BASE}/opportunities/${id}/move`, { stage_id: stageId });
}

export function markOpportunityWon(id: string): Promise<CrmOpportunity> {
  return apiClient.post<CrmOpportunity>(`${BASE}/opportunities/${id}/mark-won`, {});
}

export function markOpportunityLost(id: string, data: CrmMarkLostPayload): Promise<CrmOpportunity> {
  return apiClient.post<CrmOpportunity>(`${BASE}/opportunities/${id}/mark-lost`, data);
}

export function bulkMarkOpportunitiesLost(ids: string[], data: CrmMarkLostPayload): Promise<{ affected: number }> {
  return apiClient.post<{ affected: number }>(`${BASE}/opportunities/bulk-mark-lost`, { ids, ...data });
}

export function bulkAssignOpportunities(ids: string[], salespersonId: string | null): Promise<{ affected: number }> {
  return apiClient.post<{ affected: number }>(`${BASE}/opportunities/bulk-assign`, {
    ids,
    salesperson_id: salespersonId,
  });
}

export function restoreOpportunity(id: string): Promise<CrmOpportunity> {
  return apiClient.post<CrmOpportunity>(`${BASE}/opportunities/${id}/restore`, {});
}

export function createQuotationFromOpportunity(
  id: string,
  data: { date_order?: string | null; validity_date?: string | null; note?: string | null } = {},
): Promise<SaleOrder> {
  return apiClient.post<SaleOrder>(`${BASE}/opportunities/${id}/quotations`, data);
}

export function linkQuotation(id: string, saleOrderId: string): Promise<CrmOpportunity> {
  return apiClient.post<CrmOpportunity>(`${BASE}/opportunities/${id}/quotations/${saleOrderId}`, {});
}

export function unlinkQuotation(id: string, saleOrderId: string): Promise<CrmOpportunity> {
  return apiClient.delete<CrmOpportunity>(`${BASE}/opportunities/${id}/quotations/${saleOrderId}`);
}

export function handOverOpportunity(
  id: string,
  data: { title?: string | null; enquiry_number?: string | null } = {},
): Promise<CrmOpportunity> {
  return apiClient.post<CrmOpportunity>(`${BASE}/opportunities/${id}/hand-over`, data);
}

export function fetchDuplicates(params: {
  name?: string;
  partner_id?: string;
  email?: string;
  exclude_id?: string;
}): Promise<CrmDuplicate[]> {
  return apiClient.get<CrmDuplicate[]>(`${BASE}/opportunities/duplicates${qs(params)}`);
}

// ── Stages ────────────────────────────────────────────────────────────────────

export function fetchStages(params: { include_inactive?: boolean } = {}): Promise<CrmStage[]> {
  return apiClient.get<CrmStage[]>(`${BASE}/stages${qs(params)}`);
}

export function createStage(data: CrmStagePayload): Promise<CrmStage> {
  return apiClient.post<CrmStage>(`${BASE}/stages`, data);
}

export function updateStage(id: string, data: Partial<CrmStagePayload>): Promise<CrmStage> {
  return apiClient.patch<CrmStage>(`${BASE}/stages/${id}`, data);
}

export function deleteStage(id: string): Promise<void> {
  return apiClient.delete<void>(`${BASE}/stages/${id}`);
}

export function reorderStages(ids: string[]): Promise<CrmStage[]> {
  return apiClient.put<CrmStage[]>(`${BASE}/stages/order`, { ids });
}

// ── Teams ─────────────────────────────────────────────────────────────────────

export function fetchTeams(params: { include_inactive?: boolean } = {}): Promise<CrmTeam[]> {
  return apiClient.get<CrmTeam[]>(`${BASE}/teams${qs(params)}`);
}

export function createTeam(data: CrmTeamPayload): Promise<CrmTeam> {
  return apiClient.post<CrmTeam>(`${BASE}/teams`, data);
}

export function updateTeam(id: string, data: Partial<CrmTeamPayload>): Promise<CrmTeam> {
  return apiClient.patch<CrmTeam>(`${BASE}/teams/${id}`, data);
}

export function deleteTeam(id: string): Promise<void> {
  return apiClient.delete<void>(`${BASE}/teams/${id}`);
}

// ── Display helpers ───────────────────────────────────────────────────────────

export const CRM_STATE_LABELS: Record<CrmOpportunityState, string> = {
  open: "Open",
  won: "Won",
  lost: "Lost",
};

export const CRM_STATE_COLORS: Record<CrmOpportunityState, string> = {
  open: "bg-sky-50 text-sky-700 dark:bg-sky-950 dark:text-sky-300",
  won: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  lost: "bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300",
};

/** Odoo's four priorities, shown as 0–3 stars. */
export const PRIORITY_LABELS = ["Low", "Medium", "High", "Very High"] as const;

export const STAGE_KIND_LABELS: Record<CrmStageKind, string> = {
  open: "Open",
  won: "Won",
  lost: "Lost",
};

export function userLabel(user: CrmUserSummary | null | undefined): string {
  if (!user) return "Unassigned";
  return user.full_name || user.email || "Unknown";
}

export function initials(user: CrmUserSummary | null | undefined): string {
  const label = userLabel(user);
  const parts = label.replace(/@.*$/, "").split(/[\s._-]+/).filter(Boolean);
  return parts.slice(0, 2).map((p) => p[0]?.toUpperCase() ?? "").join("") || "?";
}

export function money(value: string | number | null | undefined, currency = "USD", decimals = 2): string {
  const n = typeof value === "number" ? value : Number(value ?? 0);
  if (!Number.isFinite(n)) return "—";
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency,
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    }).format(n);
  } catch {
    return `${currency} ${n.toFixed(decimals)}`;
  }
}

export function percent(value: string | number | null | undefined): string {
  const n = Number(value ?? 0);
  return Number.isFinite(n) ? `${Math.round(n)}%` : "—";
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value.length === 10 ? `${value}T00:00:00` : value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" });
}

// ── Dashboard ─────────────────────────────────────────────────────────────────

export interface CrmDashboardStage {
  stage_id: string;
  name: string;
  count: number;
  expected_revenue: string;
}

export interface CrmDashboardMonth {
  month: string;
  won_count: number;
  won_revenue: string;
  lost_count: number;
  lost_revenue: string;
}

export interface CrmDashboardReason {
  reason: string;
  count: number;
  revenue: string;
}

export interface CrmDashboardDeal {
  id: string;
  name: string;
  partner_name: string | null;
  stage_name: string;
  salesperson_name: string | null;
  expected_revenue: string;
  probability: string;
}

export interface CrmDashboardSalesperson {
  user: CrmUserSummary | null;
  open_count: number;
  open_expected_revenue: string;
  won_count: number;
  won_revenue: string;
  lost_count: number;
}

export interface CrmDashboard {
  date_from: string;
  date_to: string;
  mine: boolean;
  read_all: boolean;
  open_count: number;
  open_expected_revenue: string;
  open_weighted_revenue: string;
  unassigned_count: number;
  won_count: number;
  won_revenue: string;
  lost_count: number;
  lost_revenue: string;
  win_ratio: string | null;
  avg_days_to_close: string | null;
  target_amount: string | null;
  funnel: CrmDashboardStage[];
  won_lost_by_month: CrmDashboardMonth[];
  lost_by_reason: CrmDashboardReason[];
  top_deals: CrmDashboardDeal[];
  by_salesperson: CrmDashboardSalesperson[];
}

export interface FetchDashboardParams {
  date_from?: string;
  date_to?: string;
  mine?: boolean;
}

export function fetchDashboard(params: FetchDashboardParams = {}): Promise<CrmDashboard> {
  return apiClient.get<CrmDashboard>(`${BASE}/dashboard${qs(params)}`);
}

// ── Targets ───────────────────────────────────────────────────────────────────

export interface CrmTarget {
  id: string;
  user: CrmUserSummary;
  /** First day of the month. */
  month: string;
  amount: string;
  won_revenue: string;
}

export function fetchTargets(params: { month?: string } = {}): Promise<CrmTarget[]> {
  return apiClient.get<CrmTarget[]>(`${BASE}/targets${qs(params)}`);
}

export function createTarget(data: { user_id: string; month: string; amount: string }): Promise<CrmTarget> {
  return apiClient.post<CrmTarget>(`${BASE}/targets`, data);
}

export function updateTarget(id: string, data: { amount: string }): Promise<CrmTarget> {
  return apiClient.patch<CrmTarget>(`${BASE}/targets/${id}`, data);
}

export function deleteTarget(id: string): Promise<void> {
  return apiClient.delete<void>(`${BASE}/targets/${id}`);
}

// ── Reports ───────────────────────────────────────────────────────────────────

export interface CrmReportInfo {
  key: string;
  title: string;
  description: string;
  filters: { dates: boolean; salesperson: boolean; team: boolean };
  section: "pipeline" | "outcomes" | "data";
  allowed: boolean;
}

export type CrmReportCell = string | number | boolean | null;

export interface CrmReportSheet {
  name: string;
  headers: string[];
  preamble: string[];
  rows: CrmReportCell[][];
}

export interface CrmReportData {
  key: string;
  title: string;
  row_count: number;
  sheets: CrmReportSheet[];
}

export interface CrmReportFilters {
  date_from?: string;
  date_to?: string;
  salesperson_id?: string;
  team_id?: string;
}

export type CrmReportFileFormat = "csv" | "xlsx" | "pdf";

function reportQuery(filters: CrmReportFilters, extra: Record<string, string> = {}) {
  const query = new URLSearchParams();
  if (filters.date_from) query.set("date_from", filters.date_from);
  if (filters.date_to) query.set("date_to", filters.date_to);
  if (filters.salesperson_id) query.set("salesperson_id", filters.salesperson_id);
  if (filters.team_id) query.set("team_id", filters.team_id);
  for (const [k, v] of Object.entries(extra)) query.set(k, v);
  return query.toString();
}

export function getCrmReports(): Promise<CrmReportInfo[]> {
  return apiClient.get<CrmReportInfo[]>(`${BASE}/reports`);
}

export function getCrmReport(key: string, filters: CrmReportFilters): Promise<CrmReportData> {
  return apiClient.get<CrmReportData>(`${BASE}/reports/${key}?${reportQuery(filters)}`);
}

export function crmReportFilePath(
  key: string,
  filters: CrmReportFilters,
  format: CrmReportFileFormat,
  { inline = false }: { inline?: boolean } = {},
) {
  const extra: Record<string, string> = { format };
  if (inline) extra.inline = "true";
  return `${BASE}/reports/${key}?${reportQuery(filters, extra)}`;
}
