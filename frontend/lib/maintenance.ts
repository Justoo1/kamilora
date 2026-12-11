/**
 * Maintenance & Equipment Register data layer.
 *
 * Mirrors `backend/app/api/v1/maintenance/schemas.py`. Asset numbers
 * (`AS-{category}-NNN`) and `next_action_date` are server-computed — this
 * layer never guesses either.
 */

import { apiClient } from "@/lib/api-client";

const BASE = "/maintenance";

/** Build a query string, dropping empty values so the URL stays readable. */
function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export type MaintenanceType = "corrective" | "preventive";
export type KanbanState = "normal" | "blocked" | "done";
export type EquipmentStatus = "in_service" | "out_of_service" | "all";

// ── Stages ───────────────────────────────────────────────────────────────

export interface Stage {
  id: string;
  name: string;
  sequence: number;
  fold: boolean;
  done: boolean;
}

export interface StageInput {
  name: string;
  sequence?: number;
  fold?: boolean;
  done?: boolean;
}

export function fetchStages() {
  return apiClient.get<Stage[]>(`${BASE}/stages`);
}
export function createStage(data: StageInput) {
  return apiClient.post<Stage>(`${BASE}/stages`, data);
}
export function updateStage(id: string, data: Partial<StageInput>) {
  return apiClient.patch<Stage>(`${BASE}/stages/${id}`, data);
}
export function deleteStage(id: string) {
  return apiClient.delete<void>(`${BASE}/stages/${id}`);
}

// ── Equipment categories ─────────────────────────────────────────────────

export interface EquipmentCategory {
  id: string;
  name: string;
  code_variable: string;
  usage_key: string | null;
  technician_user_id: string | null;
  note: string | null;
  color: number;
  equipment_count: number;
  maintenance_count: number;
}

export interface EquipmentCategoryInput {
  name: string;
  code_variable: string;
  usage_key?: string | null;
  technician_user_id?: string | null;
  note?: string | null;
  color?: number;
}

export function fetchCategories() {
  return apiClient.get<EquipmentCategory[]>(`${BASE}/categories`);
}
export function createCategory(data: EquipmentCategoryInput) {
  return apiClient.post<EquipmentCategory>(`${BASE}/categories`, data);
}
export function updateCategory(id: string, data: Partial<EquipmentCategoryInput>) {
  return apiClient.patch<EquipmentCategory>(`${BASE}/categories/${id}`, data);
}
export function deleteCategory(id: string) {
  return apiClient.delete<void>(`${BASE}/categories/${id}`);
}

// ── Teams ────────────────────────────────────────────────────────────────

export interface Team {
  id: string;
  name: string;
  active: boolean;
  color: number;
  member_ids: string[];
}

export interface TeamInput {
  name: string;
  active?: boolean;
  color?: number;
  member_ids?: string[];
}

export interface TeamDashboardCard {
  team: Team;
  todo_request_count: number;
  scheduled_count: number;
  high_priority_count: number;
  blocked_count: number;
  unscheduled_count: number;
}

export function fetchTeams(includeInactive?: boolean) {
  return apiClient.get<Team[]>(`${BASE}/teams${qs({ include_inactive: includeInactive })}`);
}
export function createTeam(data: TeamInput) {
  return apiClient.post<Team>(`${BASE}/teams`, data);
}
export function updateTeam(id: string, data: Partial<TeamInput>) {
  return apiClient.patch<Team>(`${BASE}/teams/${id}`, data);
}
export function deleteTeam(id: string) {
  return apiClient.delete<void>(`${BASE}/teams/${id}`);
}

export function fetchDashboard() {
  return apiClient.get<TeamDashboardCard[]>(`${BASE}/dashboard`);
}

// ── Equipment ────────────────────────────────────────────────────────────

export interface Equipment {
  id: string;
  name: string;
  asset_number: string | null;
  category_id: string;
  owner_user_id: string | null;
  technician_user_id: string | null;
  maintenance_team_id: string | null;
  partner_id: string | null;
  partner_ref: string | null;
  location: string | null;
  model: string | null;
  serial_no: string | null;
  effective_date: string;
  assign_date: string | null;
  scrap_date: string | null;
  warranty_date: string | null;
  cost: string | null;
  period: number;
  maintenance_duration: string | null;
  date_of_calibration: string | null;
  use_in_pharmacy: boolean;
  note: string | null;
  active: boolean;
  color: number;
  next_action_date: string | null;
  maintenance_count: number;
  maintenance_open_count: number;
}

export interface EquipmentInput {
  name: string;
  category_id: string;
  owner_user_id?: string | null;
  technician_user_id?: string | null;
  maintenance_team_id?: string | null;
  partner_id?: string | null;
  partner_ref?: string | null;
  location?: string | null;
  model?: string | null;
  serial_no?: string | null;
  effective_date: string;
  assign_date?: string | null;
  scrap_date?: string | null;
  warranty_date?: string | null;
  cost?: string | null;
  period?: number;
  maintenance_duration?: string | null;
  date_of_calibration?: string | null;
  use_in_pharmacy?: boolean;
  note?: string | null;
  color?: number;
}

export interface EquipmentOption {
  id: string;
  asset_number: string | null;
  name: string;
  serial_no: string | null;
  category: string | null;
}

export interface EquipmentListParams {
  search?: string;
  category_id?: string;
  owner_user_id?: string;
  technician_user_id?: string;
  team_id?: string;
  use_in_pharmacy?: boolean;
  status?: EquipmentStatus;
  calibration_due_before?: string;
  /** A column key (see `EQUIPMENT_SORT_FIELDS`), optionally "-"-prefixed for
   *  descending — the same convention `chem_inventory`'s own `sort` uses. */
  sort?: string;
  page?: number;
  size?: number;
}

/** Backend `EQUIPMENT_SORT_COLUMNS` keys, label-ordered for the "Sort by"
 *  dropdown — kept in sync by hand since the set rarely changes. */
export const EQUIPMENT_SORT_FIELDS: { value: string; label: string }[] = [
  { value: "asset_number", label: "Asset Number" },
  { value: "name", label: "Name" },
  { value: "model", label: "Model" },
  { value: "serial_no", label: "Serial Number" },
  { value: "location", label: "Location" },
  { value: "effective_date", label: "Effective Date" },
  { value: "warranty_date", label: "Warranty Date" },
  { value: "date_of_calibration", label: "Date of Calibration" },
  { value: "next_action_date", label: "Next Maintenance" },
  { value: "active", label: "In Service Status" },
];

export interface BulkDeleteFailure {
  id: string;
  reason: string;
}
export interface BulkDeleteResult {
  deleted_ids: string[];
  failed: BulkDeleteFailure[];
}

export function fetchEquipmentList(params: EquipmentListParams = {}) {
  return apiClient.get<Page<Equipment>>(`${BASE}/equipment${qs(params)}`);
}
export function fetchEquipmentOptions(
  params: { usage?: string; use_in_pharmacy?: boolean; q?: string; limit?: number } = {},
) {
  return apiClient.get<EquipmentOption[]>(`${BASE}/equipment/options${qs(params)}`);
}
export function fetchEquipment(id: string) {
  return apiClient.get<Equipment>(`${BASE}/equipment/${id}`);
}
export function createEquipment(data: EquipmentInput) {
  return apiClient.post<Equipment>(`${BASE}/equipment`, data);
}
export function updateEquipment(id: string, data: Partial<EquipmentInput>) {
  return apiClient.patch<Equipment>(`${BASE}/equipment/${id}`, data);
}
export function markEquipmentOutOfService(id: string) {
  return apiClient.post<Equipment>(`${BASE}/equipment/${id}/out-of-service`, {});
}
export function markEquipmentInService(id: string) {
  return apiClient.post<Equipment>(`${BASE}/equipment/${id}/in-service`, {});
}
export function reassignAssetNumber(id: string) {
  return apiClient.post<Equipment>(`${BASE}/equipment/${id}/reassign-asset-number`, {});
}
export function deleteEquipment(id: string) {
  return apiClient.delete<void>(`${BASE}/equipment/${id}`);
}
export function bulkDeleteEquipment(ids: string[]) {
  return apiClient.post<BulkDeleteResult>(`${BASE}/equipment/bulk-delete`, { ids });
}
export function fetchEquipmentListReportBlob(
  params: {
    format?: "pdf" | "xlsx" | "csv";
    category_id?: string;
    location?: string;
    owner_user_id?: string;
    status?: "in_service" | "out_of_service";
  } = {},
) {
  return apiClient.getBlob(`${BASE}/equipment/report/equipment-list${qs(params)}`);
}

// ── Requests ─────────────────────────────────────────────────────────────

export interface MaintenanceRequest {
  id: string;
  name: string;
  equipment_id: string;
  category_id: string | null;
  maintenance_type: MaintenanceType;
  stage_id: string;
  kanban_state: KanbanState;
  priority: number;
  request_date: string;
  schedule_date: string | null;
  close_date: string | null;
  duration: string | null;
  user_id: string | null;
  owner_user_id: string | null;
  maintenance_team_id: string;
  description: string | null;
  archive: boolean;
  email_cc: string | null;
}

export interface RequestInput {
  name: string;
  equipment_id: string;
  maintenance_type?: MaintenanceType;
  priority?: number;
  request_date?: string | null;
  schedule_date?: string | null;
  duration?: string | null;
  user_id?: string | null;
  owner_user_id?: string | null;
  maintenance_team_id?: string | null;
  description?: string | null;
  email_cc?: string | null;
}

export interface RequestListParams {
  mine?: boolean;
  to_do?: boolean;
  blocked?: boolean;
  ready?: boolean;
  high_priority?: boolean;
  unscheduled?: boolean;
  cancelled?: boolean;
  equipment_id?: string;
  category_id?: string;
  team_id?: string;
  technician_user_id?: string;
  stage_id?: string;
  maintenance_type?: MaintenanceType;
  /** A column key (see `REQUEST_SORT_FIELDS`), optionally "-"-prefixed for
   *  descending — the same convention `chem_inventory`'s own `sort` uses. */
  sort?: string;
  page?: number;
  size?: number;
}

/** Backend `REQUEST_SORT_COLUMNS` keys, label-ordered for the "Sort by"
 *  dropdown — kept in sync by hand since the set rarely changes. */
export const REQUEST_SORT_FIELDS: { value: string; label: string }[] = [
  { value: "request_date", label: "Request Date" },
  { value: "name", label: "Subject" },
  { value: "maintenance_type", label: "Type" },
  { value: "priority", label: "Priority" },
  { value: "schedule_date", label: "Scheduled Date" },
  { value: "close_date", label: "Close Date" },
  { value: "kanban_state", label: "Kanban State" },
];

export function fetchRequestList(params: RequestListParams = {}) {
  return apiClient.get<Page<MaintenanceRequest>>(`${BASE}/requests${qs(params)}`);
}
export function fetchRequest(id: string) {
  return apiClient.get<MaintenanceRequest>(`${BASE}/requests/${id}`);
}
export function createRequest(data: RequestInput) {
  return apiClient.post<MaintenanceRequest>(`${BASE}/requests`, data);
}
export function updateRequest(id: string, data: Partial<RequestInput> & { kanban_state?: KanbanState }) {
  return apiClient.patch<MaintenanceRequest>(`${BASE}/requests/${id}`, data);
}
export function changeRequestStage(id: string, stageId: string) {
  return apiClient.post<MaintenanceRequest>(`${BASE}/requests/${id}/stage`, {
    stage_id: stageId,
  });
}
export function cancelRequest(id: string) {
  return apiClient.post<MaintenanceRequest>(`${BASE}/requests/${id}/cancel`, {});
}
export function reopenRequest(id: string) {
  return apiClient.post<MaintenanceRequest>(`${BASE}/requests/${id}/reopen`, {});
}
export function deleteRequest(id: string) {
  return apiClient.delete<void>(`${BASE}/requests/${id}`);
}
export function bulkDeleteRequests(ids: string[]) {
  return apiClient.post<BulkDeleteResult>(`${BASE}/requests/bulk-delete`, { ids });
}
export function fetchRequestsCalendar(from: string, to: string) {
  return apiClient.get<MaintenanceRequest[]>(`${BASE}/requests/calendar${qs({ from, to })}`);
}

// ── Settings ─────────────────────────────────────────────────────────────

export interface MaintenanceSettings {
  notification_thresholds: number[];
}

export function fetchMaintenanceSettings() {
  return apiClient.get<MaintenanceSettings>(`${BASE}/settings`);
}
export function updateMaintenanceSettings(thresholds: number[]) {
  return apiClient.patch<MaintenanceSettings>(`${BASE}/settings`, {
    notification_thresholds: thresholds,
  });
}

// ── Display helpers ──────────────────────────────────────────────────────

export const PRIORITY_LABELS: Record<number, string> = {
  0: "Very Low",
  1: "Low",
  2: "Normal",
  3: "High",
};

export const MAINTENANCE_TYPE_LABELS: Record<MaintenanceType, string> = {
  corrective: "Corrective",
  preventive: "Preventive",
};
