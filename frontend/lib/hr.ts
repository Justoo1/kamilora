import { apiClient } from "@/lib/api-client";
import type {
  OrgChartLayoutMode,
  OrgChartSettings,
} from "@/components/shared/org-chart/layoutRules";
import type { FetchRecordPage } from "@/lib/record-pager";

// ── Shared ────────────────────────────────────────────────────────────────────

export type EmployeeStatus = "active" | "inactive" | "on_leave";
export type EmploymentType = "full_time" | "part_time" | "contractor" | "intern";

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface DeptRef {
  id: string;
  name: string;
}

// ── Employees ─────────────────────────────────────────────────────────────────

export interface EmployeeListItem {
  id: string;
  first_name: string;
  last_name: string;
  preferred_name: string | null;
  employee_number: string | null;
  employment_type: EmploymentType;
  status: EmployeeStatus;
  job_title: string | null;
  avatar: string | null;
  work_email: string | null;
  work_phone: string | null;
  department: DeptRef | null;
  /** Linked user account (if any) — enables "message this employee". */
  user_id: string | null;
  /** Linked user's profile picture — takes priority over `avatar` for display. */
  user_picture: string | null;
  created_at: string;
  updated_at: string;
}

export interface BulkDeleteFailure {
  id: string;
  reason: string;
}

export interface BulkDeleteResult {
  deleted_ids: string[];
  failed: BulkDeleteFailure[];
}

export interface ManagerSummary {
  id: string;
  first_name: string;
  last_name: string;
  job_title: string | null;
  avatar: string | null;
}

export interface JobPositionSummary {
  id: string;
  name: string;
}

export interface LinkedUserSummary {
  id: string;
  email: string | null;
  full_name: string | null;
  picture: string | null;
}

export interface LinkableUser {
  id: string;
  email: string | null;
  full_name: string | null;
}

export interface EmployeeDetail {
  id: string;
  first_name: string;
  last_name: string;
  employee_number: string | null;
  employment_type: EmploymentType;
  status: EmployeeStatus;
  job_title: string | null;
  /** Their function in the organisation — drawn on the org chart's Job Function view. */
  job_function: string | null;
  work_email: string | null;
  work_phone: string | null;
  avatar: string | null;
  end_date: string | null;
  department_id: string | null;
  job_position_id: string | null;
  manager_id: string | null;
  /** Whom they report to in their job function (separate from `manager_id`). */
  job_function_manager_id: string | null;
  user_id: string | null;
  partner_id: string | null;
  department: DeptRef | null;
  job_position: JobPositionSummary | null;
  manager: ManagerSummary | null;
  job_function_manager: ManagerSummary | null;
  linked_user: LinkedUserSummary | null;
  direct_reports_count: number;
  // Scheduling limits Facility's over-scheduling check evaluates assignments
  // against — Decimal on the backend, so these arrive as strings.
  max_daily_hours: string;
  max_weekly_hours: string;
  // personal fields — only present when caller has seepersonaldata permission
  date_of_birth?: string | null;
  personal_email?: string | null;
  personal_phone?: string | null;
  gender?: string | null;
  nationality?: string | null;
  notes?: string | null;
  created_at: string;
  updated_at: string;
}

export interface EmployeeCreateInput {
  first_name: string;
  last_name: string;
  preferred_name?: string | null;
  job_title?: string | null;
  employment_type?: EmploymentType;
  department_id?: string | null;
  job_position_id?: string | null;
  manager_id?: string | null;
  job_function?: string | null;
  job_function_manager_id?: string | null;
  user_id?: string | null;
  work_email?: string | null;
  work_phone?: string | null;
}

export interface EmployeeUpdateInput {
  first_name?: string;
  last_name?: string;
  preferred_name?: string | null;
  job_title?: string | null;
  employment_type?: EmploymentType;
  status?: EmployeeStatus;
  department_id?: string | null;
  job_position_id?: string | null;
  manager_id?: string | null;
  job_function?: string | null;
  job_function_manager_id?: string | null;
  work_email?: string | null;
  work_phone?: string | null;
  end_date?: string | null;
  date_of_birth?: string | null;
  personal_email?: string | null;
  personal_phone?: string | null;
  gender?: string | null;
  nationality?: string | null;
  notes?: string | null;
  max_daily_hours?: string;
  max_weekly_hours?: string;
}

export interface GetEmployeesParams {
  q?: string;
  /** false hides archived (inactive) employees unless `status` is set. */
  include_inactive?: boolean;
  /** JSON custom-filter payload from the register's filter builder. */
  filter?: string;
  group_by?: string;
  /** Column key, "-"-prefixed for descending (backend apply_sort whitelist). */
  sort?: string;
  status?: EmployeeStatus;
  department_id?: string;
  employment_type?: EmploymentType;
  manager_id?: string;
  page?: number;
  size?: number;
}

export function getEmployees(params: GetEmployeesParams = {}) {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.status) qs.set("status", params.status);
  if (params.department_id) qs.set("department_id", params.department_id);
  if (params.employment_type) qs.set("employment_type", params.employment_type);
  if (params.manager_id) qs.set("manager_id", params.manager_id);
  if (params.include_inactive === false) qs.set("include_inactive", "false");
  if (params.filter) qs.set("filter", params.filter);
  if (params.group_by) qs.set("group_by", params.group_by);
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.size !== undefined) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<EmployeeListItem>>(`/hr/employees${query ? `?${query}` : ""}`);
}

/** Record-pager scope for the employee register → employee page (components/shared/RecordPager). */
export const EMPLOYEE_PAGER_SCOPE = "hr.employees";

/** One page of the register's ids, in its order — lets the record pager step past the loaded page. */
export const fetchEmployeePagerPage: FetchRecordPage = (query, page, size) =>
  getEmployees({ ...(query as GetEmployeesParams), page, size }).then((r) => ({
    ids: r.items.map((e) => e.id),
    total: r.total,
  }));

/** Record-pager scope for the department list → department page (loaded whole, so no fetchPage). */
export const DEPARTMENT_PAGER_SCOPE = "hr.departments";

export interface EmployeeListSummary {
  total: number;
  active: number;
  new_this_month: number;
  department_count: number;
  /** department id → matching employees (ignoring the department filter) */
  by_department: Record<string, number>;
}

/** Register header figures over every matching row, not just one page. */
export function getEmployeeSummary(params: Omit<GetEmployeesParams, "page" | "size" | "sort" | "group_by"> = {}) {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.status) qs.set("status", params.status);
  if (params.department_id) qs.set("department_id", params.department_id);
  if (params.employment_type) qs.set("employment_type", params.employment_type);
  if (params.manager_id) qs.set("manager_id", params.manager_id);
  if (params.include_inactive === false) qs.set("include_inactive", "false");
  if (params.filter) qs.set("filter", params.filter);
  const query = qs.toString();
  return apiClient.get<EmployeeListSummary>(`/hr/employees/summary${query ? `?${query}` : ""}`);
}

export function getEmployee(id: string) {
  return apiClient.get<EmployeeDetail>(`/hr/employees/${id}`);
}

export interface TrainerOption {
  user_id: string;
  first_name: string;
  last_name: string;
  preferred_name: string | null;
}

/** Every employee with a linked user account — any employee can be recorded
 *  as the trainer on someone else's hands-on/curriculum record. */
export function getTrainerOptions() {
  return apiClient.get<TrainerOption[]>(`/hr/employees/trainers`);
}

export function getMyEmployee() {
  return apiClient.get<EmployeeDetail>("/hr/employees/me");
}

/** Whether the caller may print any employee's kanban-card reports — staff
 *  linked to an employee record, or an External User. The report endpoints
 *  enforce the same rule. */
export function getEmployeeReportAccess() {
  return apiClient.get<{ can_print: boolean }>("/hr/employees/report-access");
}

export function getLinkableUsers() {
  return apiClient.get<LinkableUser[]>("/hr/employees/linkable-users");
}

export function createEmployee(data: EmployeeCreateInput) {
  return apiClient.post<EmployeeDetail>("/hr/employees", data);
}

export function updateEmployee(id: string, data: EmployeeUpdateInput) {
  return apiClient.put<EmployeeDetail>(`/hr/employees/${id}`, data);
}

export function deactivateEmployee(id: string) {
  return apiClient.delete<EmployeeDetail>(`/hr/employees/${id}`);
}

export function bulkDeleteEmployees(ids: string[]): Promise<BulkDeleteResult> {
  return apiClient.post<BulkDeleteResult>(`/hr/employees/bulk-delete`, {
    employee_ids: ids,
  });
}

export function activateEmployee(id: string) {
  return apiClient.post<EmployeeDetail>(`/hr/employees/${id}/activate`, {});
}

export function linkUser(employeeId: string, userId: string) {
  return apiClient.post<EmployeeDetail>(`/hr/employees/${employeeId}/link-user`, { user_id: userId });
}

export function unlinkUser(employeeId: string) {
  return apiClient.delete<EmployeeDetail>(`/hr/employees/${employeeId}/link-user`);
}

export function linkPartner(employeeId: string, partnerId: string) {
  return apiClient.post<EmployeeDetail>(`/hr/employees/${employeeId}/link-partner`, { partner_id: partnerId });
}

export function unlinkPartner(employeeId: string) {
  return apiClient.delete<EmployeeDetail>(`/hr/employees/${employeeId}/link-partner`);
}

// ── Directory ─────────────────────────────────────────────────────────────────

export interface DirectoryEntry {
  id: string;
  first_name: string;
  last_name: string;
  preferred_name: string | null;
  employee_number: string | null;
  job_title: string | null;
  avatar: string | null;
  work_email: string | null;
  work_phone: string | null;
  department: DeptRef | null;
}

export interface GetDirectoryParams {
  q?: string;
  /** Column key, "-"-prefixed for descending (backend apply_sort whitelist). */
  sort?: string;
  department_id?: string;
  page?: number;
  size?: number;
}

export function getDirectory(params: GetDirectoryParams = {}) {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.department_id) qs.set("department_id", params.department_id);
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.size !== undefined) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<DirectoryEntry>>(`/hr/directory${query ? `?${query}` : ""}`);
}

// ── Departments ───────────────────────────────────────────────────────────────

export interface DepartmentListItem {
  id: string;
  name: string;
  description: string | null;
  parent_id: string | null;
  manager_id: string | null;
  headcount: number;
  created_at: string;
  updated_at: string;
}

export interface ManagerRef {
  id: string;
  name: string;
  job_title: string | null;
}

export interface EmployeeSummary {
  id: string;
  name: string;
  status: EmployeeStatus;
}

export interface DepartmentSummary {
  id: string;
  name: string;
}

export interface DepartmentDetail extends DepartmentListItem {
  manager: ManagerRef | null;
  parent: DepartmentSummary | null;
  employees?: EmployeeSummary[];
}

export interface DepartmentCreateInput {
  name: string;
  description?: string | null;
  parent_id?: string | null;
  manager_id?: string | null;
}

export interface DepartmentUpdateInput {
  name?: string;
  description?: string | null;
  parent_id?: string | null;
  manager_id?: string | null;
}

export interface GetDepartmentsParams {
  q?: string;
  /** Column key, "-"-prefixed for descending (backend apply_sort whitelist). */
  sort?: string;
  page?: number;
  size?: number;
}

export function getDepartments(params: GetDepartmentsParams = {}) {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.size !== undefined) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<DepartmentListItem>>(`/hr/departments${query ? `?${query}` : ""}`);
}

export function getDepartmentDetail(id: string) {
  return apiClient.get<DepartmentDetail>(`/hr/departments/${id}`);
}

export function createDepartment(data: DepartmentCreateInput) {
  return apiClient.post<DepartmentDetail>("/hr/departments", data);
}

export function updateDepartment(id: string, data: DepartmentUpdateInput) {
  return apiClient.put<DepartmentDetail>(`/hr/departments/${id}`, data);
}

export function deleteDepartment(id: string) {
  return apiClient.delete<void>(`/hr/departments/${id}`);
}

// ── Job Positions ─────────────────────────────────────────────────────────────

export interface JobPosition {
  id: string;
  name: string;
  description: string | null;
  department_id: string | null;
  department: DeptRef | null;
  employee_count: number;
  created_at: string;
  updated_at: string;
}

export interface JobPositionCreateInput {
  name: string;
  description?: string | null;
  department_id?: string | null;
}

export interface JobPositionUpdateInput {
  name?: string;
  description?: string | null;
  department_id?: string | null;
}

export interface GetJobPositionsParams {
  q?: string;
  /** Column key, "-"-prefixed for descending (backend apply_sort whitelist). */
  sort?: string;
  department_id?: string;
  page?: number;
  size?: number;
}

export function getJobPositions(params: GetJobPositionsParams = {}) {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.department_id) qs.set("department_id", params.department_id);
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.size !== undefined) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<JobPosition>>(`/hr/job-positions${query ? `?${query}` : ""}`);
}

export function createJobPosition(data: JobPositionCreateInput) {
  return apiClient.post<JobPosition>("/hr/job-positions", data);
}

export function updateJobPosition(id: string, data: JobPositionUpdateInput) {
  return apiClient.put<JobPosition>(`/hr/job-positions/${id}`, data);
}

export function deleteJobPosition(id: string) {
  return apiClient.delete<void>(`/hr/job-positions/${id}`);
}

// ── Job Titles ────────────────────────────────────────────────────────────────

/** The sections of a job title's standard job description. Every employee
 *  holding the title shows and prints this text. */
export interface JobDescriptionSections {
  job_summary: string | null;
  supervisor_responsibilities: string | null;
  essential_functions: string | null;
  required_skills: string | null;
  education_experience: string | null;
  physical_demands: string | null;
  work_environment: string | null;
  equal_opportunity_statement: string | null;
}

export type JobDescriptionSectionKey = keyof JobDescriptionSections;

/** Display order and headings — match the printed report (hr/reports.py). */
export const JOB_DESCRIPTION_SECTIONS: { key: JobDescriptionSectionKey; label: string }[] = [
  { key: "job_summary", label: "Job Summary" },
  { key: "supervisor_responsibilities", label: "Supervisor Responsibilities" },
  { key: "essential_functions", label: "Essential Functions & Responsibilities" },
  { key: "required_skills", label: "Required Skills/Abilities" },
  { key: "education_experience", label: "Education and Experience Preferred" },
  { key: "physical_demands", label: "Physical Demands" },
  { key: "work_environment", label: "Work Environment" },
  { key: "equal_opportunity_statement", label: "Equal Opportunity Statement" },
];

/** Matches JOB_DESCRIPTION_SECTION_MAX in hr/schemas.py. */
export const JOB_DESCRIPTION_SECTION_MAX = 10000;

export interface JobTitle extends JobDescriptionSections {
  id: string;
  name: string;
  description: string | null;
  created_at: string;
  updated_at: string;
}

export interface JobTitleCreateInput extends Partial<JobDescriptionSections> {
  name: string;
  description?: string | null;
}

export interface JobTitleUpdateInput extends Partial<JobDescriptionSections> {
  name?: string;
  description?: string | null;
}

export interface GetJobTitlesParams {
  q?: string;
  /** Column key, "-"-prefixed for descending (backend apply_sort whitelist). */
  sort?: string;
  page?: number;
  size?: number;
}

export function getJobTitles(params: GetJobTitlesParams = {}) {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.size !== undefined) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<JobTitle>>(`/hr/job-titles${query ? `?${query}` : ""}`);
}

export function createJobTitle(data: JobTitleCreateInput) {
  return apiClient.post<JobTitle>("/hr/job-titles", data);
}

export function updateJobTitle(id: string, data: JobTitleUpdateInput) {
  return apiClient.put<JobTitle>(`/hr/job-titles/${id}`, data);
}

export function deleteJobTitle(id: string) {
  return apiClient.delete<void>(`/hr/job-titles/${id}`);
}

// ── HR Settings ───────────────────────────────────────────────────────────────

export interface HrSettings {
  /** Printed on every job description unless the job title has its own. */
  equal_opportunity_statement: string | null;
}

export function getHrSettings() {
  return apiClient.get<HrSettings>("/hr/settings");
}

export function updateHrSettings(data: Partial<HrSettings>) {
  return apiClient.put<HrSettings>("/hr/settings", data);
}

// ── Work Locations ────────────────────────────────────────────────────────────

export type WorkLocationType = "office" | "remote" | "hybrid";

export interface WorkLocation {
  id: string;
  name: string;
  location_type: WorkLocationType;
  address: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkLocationCreateInput {
  name: string;
  location_type?: WorkLocationType;
  address?: string | null;
}

export interface WorkLocationUpdateInput {
  name?: string;
  location_type?: WorkLocationType;
  address?: string | null;
}

export interface GetWorkLocationsParams {
  q?: string;
  /** Column key, "-"-prefixed for descending (backend apply_sort whitelist). */
  sort?: string;
  page?: number;
  size?: number;
}

export function getWorkLocations(params: GetWorkLocationsParams = {}) {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.size !== undefined) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<WorkLocation>>(`/hr/work-locations${query ? `?${query}` : ""}`);
}

export function createWorkLocation(data: WorkLocationCreateInput) {
  return apiClient.post<WorkLocation>("/hr/work-locations", data);
}

export function updateWorkLocation(id: string, data: WorkLocationUpdateInput) {
  return apiClient.put<WorkLocation>(`/hr/work-locations/${id}`, data);
}

export function deleteWorkLocation(id: string) {
  return apiClient.delete<void>(`/hr/work-locations/${id}`);
}

// ── Activity Types ────────────────────────────────────────────────────────────

export interface ActivityType {
  id: string;
  name: string;
  icon: string | null;
  default_note: string | null;
  created_at: string;
  updated_at: string;
}

export interface ActivityTypeCreateInput {
  name: string;
  icon?: string | null;
  default_note?: string | null;
}

export interface ActivityTypeUpdateInput {
  name?: string;
  icon?: string | null;
  default_note?: string | null;
}

export interface GetActivityTypesParams {
  q?: string;
  /** Column key, "-"-prefixed for descending (backend apply_sort whitelist). */
  sort?: string;
  page?: number;
  size?: number;
}

export function getActivityTypes(params: GetActivityTypesParams = {}) {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.size !== undefined) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<ActivityType>>(`/hr/activity-types${query ? `?${query}` : ""}`);
}

export function createActivityType(data: ActivityTypeCreateInput) {
  return apiClient.post<ActivityType>("/hr/activity-types", data);
}

export function updateActivityType(id: string, data: ActivityTypeUpdateInput) {
  return apiClient.put<ActivityType>(`/hr/activity-types/${id}`, data);
}

export function deleteActivityType(id: string) {
  return apiClient.delete<void>(`/hr/activity-types/${id}`);
}

// ── Org Chart ─────────────────────────────────────────────────────────────────

export type OrgChartVariant = "standard" | "with_images" | "redacted" | "job_function";

export interface OrgChartEmployee {
  id: string;
  name: string;
  job_title: string | null;
  avatar: string | null;
  manager_id: string | null;
  department_name: string | null;
  job_function: string | null;
  job_function_manager_id: string | null;
}

export interface OrgChartDataResponse {
  variant: OrgChartVariant;
  records: unknown[] | null;
  /** "rules": laid out from the layout rules — nothing to drag or rebuild. */
  layout_mode: OrgChartLayoutMode;
}

export function getOrgChartEmployees(): Promise<OrgChartEmployee[]> {
  return apiClient.get<OrgChartEmployee[]>("/hr/org-chart/employees");
}

export function getOrgChartData(variant: OrgChartVariant): Promise<OrgChartDataResponse> {
  return apiClient.get<OrgChartDataResponse>(`/hr/org-chart?variant=${variant}`);
}

export function saveOrgChartData(variant: OrgChartVariant, records: unknown[]): Promise<void> {
  return apiClient.put<void>(`/hr/org-chart?variant=${variant}`, { records });
}

/** One setting for all four views (layout mode + layout rules). */
export function getOrgChartSettings(): Promise<OrgChartSettings> {
  return apiClient.get<OrgChartSettings>("/hr/org-chart/settings");
}

export function saveOrgChartSettings(settings: OrgChartSettings): Promise<OrgChartSettings> {
  return apiClient.put<OrgChartSettings>("/hr/org-chart/settings", settings);
}

export interface OrgChartSignatureResponse {
  signed: boolean;
  signed_by_name: string | null;
  signed_by_title: string | null;
  signed_at: string | null;
  signature: string | null;
}

export function getOrgChartSignature(): Promise<OrgChartSignatureResponse> {
  return apiClient.get<OrgChartSignatureResponse>("/hr/org-chart/signature");
}

export function signOrgChart(signature: string, pin: string): Promise<OrgChartSignatureResponse> {
  return apiClient.post<OrgChartSignatureResponse>("/hr/org-chart/signature", {
    signature,
    pin,
  });
}

// ── Org Tree ──────────────────────────────────────────────────────────────────

export interface OrgTreeNode {
  id: string;
  name: string;
  job_title: string | null;
  department: DeptRef | null;
  avatar: string | null;
}

export interface OrgTreeDirectReport extends OrgTreeNode {
  direct_reports_count: number;
}

export interface OrgTreeResponse {
  employee: OrgTreeNode;
  manager_chain: OrgTreeNode[];
  direct_reports: OrgTreeDirectReport[];
}

export function getOrgTree(employeeId: string) {
  return apiClient.get<OrgTreeResponse>(`/hr/employees/${employeeId}/org-tree`);
}

// ── Pagination helper ─────────────────────────────────────────────────────────

// Backend caps size at 100 (fastapi-pagination default Params).
// This helper fetches every page and flattens them into a single array.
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

/** Shown on disabled actions for an archived (inactive) employee — the API
 *  refuses edits and new records for them with a 409 (QA CB-27). */
export const ARCHIVED_EMPLOYEE_REASON =
  "This employee is inactive (archived) and read-only. Reactivate them to make changes.";

// ── Bulk delete (config lists) ─────────────────────────────────────────────────
// The config endpoints have no bulk route, so a bulk delete calls the per-row
// delete for each id and collects every refusal (e.g. "This job position is
// used by 3 employees…") instead of stopping at the first one.

export interface BulkDeleteOutcome {
  deleted: string[];
  failed: { id: string; reason: string }[];
}

export async function bulkDeleteEach(
  ids: string[],
  remove: (id: string) => Promise<unknown>,
): Promise<BulkDeleteOutcome> {
  const results = await Promise.allSettled(ids.map((id) => remove(id)));
  const outcome: BulkDeleteOutcome = { deleted: [], failed: [] };
  results.forEach((r, i) => {
    if (r.status === "fulfilled") outcome.deleted.push(ids[i]);
    else {
      const err = r.reason;
      outcome.failed.push({
        id: ids[i],
        reason: err instanceof Error && err.message ? err.message : "Couldn't delete.",
      });
    }
  });
  return outcome;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

export function displayName(
  firstName: string,
  lastName: string,
  preferredName: string | null | undefined,
): string {
  return preferredName?.trim() || `${firstName} ${lastName}`;
}

export function isNewThisMonth(createdAt: string): boolean {
  const created = new Date(createdAt);
  const now = new Date();
  return (
    created.getFullYear() === now.getFullYear() &&
    created.getMonth() === now.getMonth()
  );
}

// ── Onboarding Types ──────────────────────────────────────────────────────────

export type OnboardingPhase = "pre_arrival" | "day_one" | "first_week" | "first_month";
export type OnboardingStatus = "in_progress" | "completed" | "cancelled";

export interface OnboardingTemplateTask {
  id: string;
  title: string;
  description: string | null;
  phase: OnboardingPhase;
  sort_order: number;
  assigned_to: "hr" | "employee" | "any";
  created_at: string;
  updated_at: string;
}

export interface OnboardingTemplate {
  id: string;
  name: string;
  description: string | null;
  is_default: boolean;
  tasks: OnboardingTemplateTask[];
  created_at: string;
  updated_at: string;
}

export interface OnboardingTemplateSummary {
  id: string;
  name: string;
  is_default: boolean;
  task_count: number;
}

export interface OnboardingChecklistTask {
  id: string;
  checklist_id: string;
  title: string;
  description: string | null;
  phase: OnboardingPhase;
  sort_order: number;
  assigned_to: "hr" | "employee" | "any";
  is_completed: boolean;
  completed_at: string | null;
  completed_by_user_id: string | null;
  completed_by_name: string | null;
  created_at: string;
  updated_at: string;
}

export interface OnboardingChecklist {
  id: string;
  employee_id: string | null;
  template_id: string | null;
  status: OnboardingStatus;
  completed_at: string | null;
  tasks: OnboardingChecklistTask[];
  total_tasks: number;
  completed_tasks: number;
  created_at: string;
  updated_at: string;
}

export interface OnboardingDashboardItem {
  checklist_id: string;
  employee_id: string;
  employee_name: string;
  employee_avatar: string | null;
  employee_job_title: string | null;
  department_name: string | null;
  status: OnboardingStatus;
  total_tasks: number;
  completed_tasks: number;
  started_at: string;
  completed_at: string | null;
}

// ── Onboarding API ────────────────────────────────────────────────────────────

export function getOnboardingDashboard(params?: { status?: OnboardingStatus }): Promise<OnboardingDashboardItem[]> {
  const q = params?.status ? `?status=${params.status}` : "";
  return apiClient.get<OnboardingDashboardItem[]>(`/hr/onboarding${q}`);
}

export function getEmployeeOnboarding(employeeId: string): Promise<OnboardingChecklist> {
  return apiClient.get<OnboardingChecklist>(`/hr/employees/${employeeId}/onboarding`);
}

export function startOnboarding(employeeId: string, templateId?: string): Promise<OnboardingChecklist> {
  return apiClient.post<OnboardingChecklist>(`/hr/employees/${employeeId}/onboarding`, {
    template_id: templateId ?? null,
  });
}

export function toggleOnboardingTask(
  employeeId: string,
  taskId: string,
  isCompleted: boolean,
): Promise<OnboardingChecklistTask> {
  return apiClient.patch<OnboardingChecklistTask>(
    `/hr/employees/${employeeId}/onboarding/tasks/${taskId}`,
    { is_completed: isCompleted },
  );
}

export function completeOnboarding(employeeId: string): Promise<OnboardingChecklist> {
  return apiClient.post<OnboardingChecklist>(`/hr/employees/${employeeId}/onboarding/complete`, {});
}

export function cancelOnboarding(employeeId: string): Promise<OnboardingChecklist> {
  return apiClient.post<OnboardingChecklist>(`/hr/employees/${employeeId}/onboarding/cancel`, {});
}

export function getOnboardingTemplates(): Promise<OnboardingTemplateSummary[]> {
  return apiClient.get<OnboardingTemplateSummary[]>("/hr/onboarding/templates");
}

export function getOnboardingTemplate(templateId: string): Promise<OnboardingTemplate> {
  return apiClient.get<OnboardingTemplate>(`/hr/onboarding/templates/${templateId}`);
}

export function createOnboardingTemplate(data: {
  name: string;
  description?: string | null;
  is_default?: boolean;
}): Promise<OnboardingTemplate> {
  return apiClient.post<OnboardingTemplate>("/hr/onboarding/templates", data);
}

export function updateOnboardingTemplate(
  templateId: string,
  data: { name?: string; description?: string | null; is_default?: boolean },
): Promise<OnboardingTemplate> {
  return apiClient.put<OnboardingTemplate>(`/hr/onboarding/templates/${templateId}`, data);
}

export function deleteOnboardingTemplate(templateId: string): Promise<void> {
  return apiClient.delete<void>(`/hr/onboarding/templates/${templateId}`);
}

export function addTemplateTask(
  templateId: string,
  data: {
    title: string;
    description?: string | null;
    phase: OnboardingPhase;
    sort_order?: number;
    assigned_to?: "hr" | "employee" | "any";
  },
): Promise<OnboardingTemplateTask> {
  return apiClient.post<OnboardingTemplateTask>(`/hr/onboarding/templates/${templateId}/tasks`, data);
}

export function updateTemplateTask(
  templateId: string,
  taskId: string,
  data: {
    title?: string;
    description?: string | null;
    phase?: OnboardingPhase;
    sort_order?: number;
    assigned_to?: "hr" | "employee" | "any";
  },
): Promise<OnboardingTemplateTask> {
  return apiClient.put<OnboardingTemplateTask>(
    `/hr/onboarding/templates/${templateId}/tasks/${taskId}`,
    data,
  );
}

export function deleteTemplateTask(templateId: string, taskId: string): Promise<void> {
  return apiClient.delete<void>(`/hr/onboarding/templates/${templateId}/tasks/${taskId}`);
}

// ── Onboarding Helpers ────────────────────────────────────────────────────────

export const PHASE_LABELS: Record<OnboardingPhase, string> = {
  pre_arrival: "Pre-Arrival",
  day_one: "Day One",
  first_week: "First Week",
  first_month: "First Month",
};

export const PHASE_ORDER: OnboardingPhase[] = ["pre_arrival", "day_one", "first_week", "first_month"];

// ── Training: Hands-On + Document Sign-Off ──────────────────────────────────────

export type ApprovalState = "submitted" | "approved" | "rejected";
export type DocumentType =
  | "handson"
  | "cv"
  | "session"
  | "job_description"
  | "sop"
  | "curriculum";

export interface TrainingCatalogRef {
  id: string;
  name: string;
}

export interface TrainingUserSummary {
  id: string;
  email: string | null;
  /** Profile name, else the linked employee's name; null when neither is set. */
  name: string | null;
}

/** How to show a user: their name, falling back to their email. */
export function userLabel(user: TrainingUserSummary | null | undefined): string | null {
  return user?.name || user?.email || null;
}

export interface HandsOnPractice {
  id: string;
  practiced_on: string | null;
  comment: string | null;
  created_at: string;
  updated_at: string;
}

export interface HandsOnRecord {
  id: string;
  employee_id: string;
  skill: TrainingCatalogRef | null;
  species: TrainingCatalogRef | null;
  trainer: TrainingUserSummary | null;
  description: string | null;
  state_perform: ApprovalState;
  date_signed_perform: string | null;
  approver_perform: TrainingUserSummary | null;
  state_train: ApprovalState;
  date_signed_train: string | null;
  approver_train: TrainingUserSummary | null;
  sent: boolean;
  sent_at: string | null;
  practices: HandsOnPractice[];
  created_at: string;
  updated_at: string;
}

export interface Session {
  id: string;
  employee_id: string;
  training: TrainingCatalogRef | null;
  date_attended: string | null;
  trainer_name: string | null;
  state: ApprovalState;
  reviewer: TrainingUserSummary | null;
  created_at: string;
  updated_at: string;
}

export type SessionReviewAction = "reviewed" | "rejected" | "cancel";

// ── Curriculum ──────────────────────────────────────────────────────────────────
export interface CurriculumSession {
  id: string;
  session_date: string | null;
  comment: string | null;
  created_at: string;
  updated_at: string;
}

export interface CurriculumRecord {
  id: string;
  employee_id: string;
  skill: TrainingCatalogRef | null;
  trainer: TrainingUserSummary | null;
  description: string | null;
  state_perform: ApprovalState;
  date_signed_perform: string | null;
  approver_perform: TrainingUserSummary | null;
  state_train: ApprovalState;
  date_signed_train: string | null;
  approver_train: TrainingUserSummary | null;
  sent: boolean;
  sent_at: string | null;
  sessions: CurriculumSession[];
  created_at: string;
  updated_at: string;
}

// ── Curriculum Vitae ───────────────────────────────────────────────────────────
export interface CvExperienceRole {
  name: string | null;
}
export interface CvExperience {
  company_name: string | null;
  location: string | null;
  job_position: string | null;
  date_from: string | null;
  date_to: string | null;
  roles: CvExperienceRole[];
}
export interface CvEducation {
  certificate: string | null;
  institution: string | null;
  year: string | null;
}
export interface CvNamedEntry {
  name: string | null;
}
export interface CvDocument {
  experience: CvExperience[];
  education: CvEducation[];
  professional_orgs: CvNamedEntry[];
  publications: CvNamedEntry[];
  courses: CvNamedEntry[];
}

// ── Job Description ─────────────────────────────────────────────────────────────
export interface JobDescription {
  employee_id: string;
  job_position: TrainingCatalogRef | null;
  job_title: string | null;
  job_description: string | null;
  /** Set when the employee's job title carries a standard job description —
   *  it is then what shows and prints, and job_description is not editable. */
  from_job_title: (JobDescriptionSections & { job_title_id: string; name: string }) | null;
  /** The statement this job description prints: the job title's own, else
   *  the company-wide one (HR Configuration › Job Titles). */
  equal_opportunity_statement: string | null;
  equal_opportunity_statement_source: "job_title" | "company" | null;
}

// ── SOP Reading ─────────────────────────────────────────────────────────────────
// Read-only: derived from sop_tracker's Reading-Group system (group membership +
// document assignment), not entered manually.
export type SopReadStatus = "unread" | "updated" | "read";

export interface SopReading {
  id: string;
  employee_id: string;
  document_id: string;
  sop_reference: string;
  sop_title: string | null;
  date_read: string | null;
  read_status: SopReadStatus;
  is_printed: boolean;
  /** False once the SOP was archived or the employee left its reading group. */
  active: boolean;
}

/** Which SOP readings to list: current assignments, archived ones, or both. */
export type SopReadingState = "active" | "archived" | "all";

export interface SignableDocument {
  id: string;
  employee_id: string;
  document_type: DocumentType;
  source_record_id: string;
  employee_signed_by: TrainingUserSummary | null;
  employee_signed_date: string | null;
  employee_signature: string | null;
  approver: TrainingUserSummary | null;
  approver_signed_date: string | null;
  approver_signature: string | null;
  // Train-track approver signature — populated only for handson/curriculum.
  approver_train: TrainingUserSummary | null;
  approver_train_signed_date: string | null;
  approver_train_signature: string | null;
  is_updated: boolean;
  approval_required: boolean;
  /** Only the employee's direct manager approves (holding the approver role). */
  approval_route: ApprovalRoute | null;
  created_at: string;
  updated_at: string;
}

export interface ApprovalTrackRoute {
  /** "perform" | "train" on handson/curriculum, else null. */
  track: ApprovalTrack | null;
  /** The direct manager's user id, when they can apply this signature. */
  approver_id: string | null;
  /** Why nobody can apply it yet, and what an administrator should change. */
  blocker: string | null;
  fix: string | null;
}

export interface ApprovalRoute {
  manager_user_id: string | null;
  manager_name: string | null;
  tracks: ApprovalTrackRoute[];
}

export interface DocumentHistoryItem {
  id: string;
  employee_id: string | null;
  document_type: DocumentType;
  source_record_id: string;
  version_number: number;
  signed_by_id: string | null;
  signed_date: string | null;
  approved_by_id: string | null;
  approval_date: string | null;
  track: ApprovalTrack | null;
  pdf_filename: string | null;
  pdf_checksum: string | null;
  has_pdf: boolean;
  created_at: string;
}

export interface TrainingCatalogItem {
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
}

export type ApprovalTrack = "perform" | "train";
export type ApprovalAction = "approve" | "reject" | "cancel";

export interface CompetencySearchResult {
  employee_id: string;
  employee_name: string;
  skill: TrainingCatalogRef | null;
  species: TrainingCatalogRef | null;
  track: ApprovalTrack;
  date_signed: string | null;
  approver: TrainingUserSummary | null;
}

// "Who is approved-competent on skill X (× species)?" — read-gated.
export function searchCompetency(params: {
  skill_id: string;
  species_id?: string;
  track?: ApprovalTrack;
}) {
  const qs = new URLSearchParams({ skill_id: params.skill_id });
  if (params.species_id) qs.set("species_id", params.species_id);
  if (params.track) qs.set("track", params.track);
  return apiClient.get<CompetencySearchResult[]>(
    `/hr/competency-search?${qs.toString()}`,
  );
}

// The search's own skill/species pickers — open to everyone who may search,
// unlike the catalogs below (hr_training_config). Just {id, name}.
export type CompetencySearchOption = Pick<TrainingCatalogItem, "id" | "name">;

export function getCompetencySearchSkills() {
  return fetchAllPages<CompetencySearchOption>((page) =>
    apiClient.get<Page<CompetencySearchOption>>(
      `/hr/competency-search/skills?page=${page}&size=100`,
    ),
  );
}

export function getCompetencySearchSpecies() {
  return fetchAllPages<CompetencySearchOption>((page) =>
    apiClient.get<Page<CompetencySearchOption>>(
      `/hr/competency-search/species?page=${page}&size=100`,
    ),
  );
}

// Catalogs (for create-form dropdowns)
export function getTrainingSkills() {
  return fetchAllPages<TrainingCatalogItem>((page) =>
    apiClient.get<Page<TrainingCatalogItem>>(`/hr/training-skills?page=${page}&size=100`),
  );
}

// Curriculum has its own skill catalog, separate from hands-on's TrainingSkill.
export function getCurriculumSkills() {
  return fetchAllPages<TrainingCatalogItem>((page) =>
    apiClient.get<Page<TrainingCatalogItem>>(`/hr/curriculum-skills?page=${page}&size=100`),
  );
}

export function getSpeciesList() {
  return fetchAllPages<TrainingCatalogItem>((page) =>
    apiClient.get<Page<TrainingCatalogItem>>(`/hr/species?page=${page}&size=100`),
  );
}

// Hands-on records
/** Query string for an employee's training sub-lists (`q`/`sort`/`page`/`size`). */
export interface EmployeeSubListParams {
  q?: string;
  sort?: string;
  /** SOP readings only. */
  state?: SopReadingState;
  page?: number;
  size?: number;
}

function subListQuery(params: EmployeeSubListParams): string {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.sort) qs.set("sort", params.sort);
  if (params.state) qs.set("state", params.state);
  if (params.page != null) qs.set("page", String(params.page));
  if (params.size != null) qs.set("size", String(params.size));
  const query = qs.toString();
  return query ? `?${query}` : "";
}

export function getEmployeeHandson(employeeId: string, params: EmployeeSubListParams = {}) {
  return apiClient.get<Page<HandsOnRecord>>(
    `/hr/employees/${employeeId}/handson${subListQuery(params)}`,
  );
}

export function createHandson(
  employeeId: string,
  body: { skill_id: string; species_id: string; trainer_id: string; description?: string | null },
) {
  return apiClient.post<HandsOnRecord>(`/hr/employees/${employeeId}/handson`, body);
}

export function updateHandson(
  recordId: string,
  body: Partial<{ skill_id: string; species_id: string; trainer_id: string; description: string | null }>,
) {
  return apiClient.put<HandsOnRecord>(`/hr/handson/${recordId}`, body);
}

export function deleteHandson(recordId: string) {
  return apiClient.delete<void>(`/hr/handson/${recordId}`);
}

// Practice sessions
export function addPractice(
  recordId: string,
  body: { practiced_on?: string | null; comment?: string | null },
) {
  return apiClient.post<HandsOnRecord>(`/hr/handson/${recordId}/practices`, body);
}

export function updatePractice(
  recordId: string,
  practiceId: string,
  body: { practiced_on?: string | null; comment?: string | null },
) {
  return apiClient.put<HandsOnRecord>(`/hr/handson/${recordId}/practices/${practiceId}`, body);
}

export function deletePractice(recordId: string, practiceId: string) {
  return apiClient.delete<HandsOnRecord>(`/hr/handson/${recordId}/practices/${practiceId}`);
}

// Approval tracks
export function applyHandsonApproval(
  recordId: string,
  track: ApprovalTrack,
  action: ApprovalAction,
) {
  return apiClient.post<HandsOnRecord>(`/hr/handson/${recordId}/${track}/${action}`, {});
}

export function notifyTrainer(recordId: string) {
  return apiClient.post<HandsOnRecord>(`/hr/handson/${recordId}/notify-trainer`, {});
}

// Curriculum records (skill × Perform/Train tracks + training sessions)
export function getEmployeeCurriculum(employeeId: string) {
  return apiClient.get<CurriculumRecord[]>(`/hr/employees/${employeeId}/curriculum`);
}

export function createCurriculum(
  employeeId: string,
  body: { skill_id: string; trainer_id: string; description?: string | null },
) {
  return apiClient.post<CurriculumRecord>(
    `/hr/employees/${employeeId}/curriculum`,
    body,
  );
}

export function updateCurriculum(
  recordId: string,
  body: Partial<{ skill_id: string; trainer_id: string; description: string | null }>,
) {
  return apiClient.put<CurriculumRecord>(`/hr/curriculum/${recordId}`, body);
}

export function deleteCurriculum(recordId: string) {
  return apiClient.delete<void>(`/hr/curriculum/${recordId}`);
}

export function addCurriculumSession(
  recordId: string,
  body: { session_date?: string | null; comment?: string | null },
) {
  return apiClient.post<CurriculumRecord>(
    `/hr/curriculum/${recordId}/sessions`,
    body,
  );
}

export function updateCurriculumSession(
  recordId: string,
  sessionId: string,
  body: { session_date?: string | null; comment?: string | null },
) {
  return apiClient.put<CurriculumRecord>(
    `/hr/curriculum/${recordId}/sessions/${sessionId}`,
    body,
  );
}

export function deleteCurriculumSession(recordId: string, sessionId: string) {
  return apiClient.delete<CurriculumRecord>(
    `/hr/curriculum/${recordId}/sessions/${sessionId}`,
  );
}

export function applyCurriculumApproval(
  recordId: string,
  track: ApprovalTrack,
  action: ApprovalAction,
) {
  return apiClient.post<CurriculumRecord>(
    `/hr/curriculum/${recordId}/${track}/${action}`,
    {},
  );
}

export function notifyCurriculumTrainer(recordId: string) {
  return apiClient.post<CurriculumRecord>(
    `/hr/curriculum/${recordId}/notify-trainer`,
    {},
  );
}

// Training sessions attended
export function getEmployeeSessions(employeeId: string, params: EmployeeSubListParams = {}) {
  return apiClient.get<Page<Session>>(
    `/hr/employees/${employeeId}/sessions${subListQuery(params)}`,
  );
}

export function createSession(
  employeeId: string,
  body: { training_id: string; date_attended?: string | null; trainer_name?: string | null },
) {
  return apiClient.post<Session>(`/hr/employees/${employeeId}/sessions`, body);
}

export function updateSession(
  recordId: string,
  body: Partial<{ training_id: string; date_attended: string | null; trainer_name: string | null }>,
) {
  return apiClient.put<Session>(`/hr/sessions/${recordId}`, body);
}

export function deleteSession(recordId: string) {
  return apiClient.delete<void>(`/hr/sessions/${recordId}`);
}

// Proctor review (reviewed / rejected / cancel)
export function reviewSession(recordId: string, action: SessionReviewAction) {
  return apiClient.post<Session>(`/hr/sessions/${recordId}/${action}`, {});
}

// Curriculum Vitae — fetched and saved (replace-all) as one document.
export function getEmployeeCv(employeeId: string) {
  return apiClient.get<CvDocument>(`/hr/employees/${employeeId}/cv`);
}

export function saveEmployeeCv(employeeId: string, body: CvDocument) {
  return apiClient.put<CvDocument>(`/hr/employees/${employeeId}/cv`, body);
}

// Job Description — a per-employee text signed as one document.
export function getJobDescription(employeeId: string) {
  return apiClient.get<JobDescription>(`/hr/employees/${employeeId}/job-description`);
}

export function saveJobDescription(
  employeeId: string,
  body: { job_description: string | null },
) {
  return apiClient.put<JobDescription>(
    `/hr/employees/${employeeId}/job-description`,
    body,
  );
}

// SOP Reading — a per-employee list of SOPs assigned via reading groups.
export function getEmployeeSopReadings(
  employeeId: string,
  params: EmployeeSubListParams = {},
) {
  return apiClient.get<Page<SopReading>>(
    `/hr/employees/${employeeId}/sop-readings${subListQuery(params)}`,
  );
}

// Document sign-off
export function getSignableDocument(documentType: DocumentType, sourceRecordId: string) {
  const qs = new URLSearchParams({ document_type: documentType, source_record_id: sourceRecordId });
  return apiClient.get<SignableDocument>(`/hr/signable-documents?${qs.toString()}`);
}

export function employeeSign(body: {
  document_type: DocumentType;
  source_record_id: string;
  signature: string;
  /** The signer's signature PIN (Profile → Signature PIN). */
  pin: string;
}) {
  return apiClient.post<SignableDocument>(`/hr/signable-documents/employee-sign`, body);
}

export function approverSign(body: {
  document_type: DocumentType;
  source_record_id: string;
  signature: string;
  /** The approver's signature PIN (Profile → Signature PIN). */
  pin: string;
  // Required for handson/curriculum (independent Perform/Train signatures);
  // omit for every other document type.
  track?: ApprovalTrack;
}) {
  return apiClient.post<SignableDocument>(`/hr/signable-documents/approver-sign`, body);
}

// Notify the approvers that the employee has signed and the document awaits their signature.
export function notifyApprover(body: {
  document_type: DocumentType;
  source_record_id: string;
  track?: ApprovalTrack;
}) {
  return apiClient.post<SignableDocument>(`/hr/signable-documents/notify-approver`, body);
}

// Version history
export function getDocumentHistory(params: {
  document_type?: DocumentType;
  source_record_id?: string;
  employee_id?: string;
}) {
  const qs = new URLSearchParams();
  if (params.document_type) qs.set("document_type", params.document_type);
  if (params.source_record_id) qs.set("source_record_id", params.source_record_id);
  if (params.employee_id) qs.set("employee_id", params.employee_id);
  return apiClient.get<DocumentHistoryItem[]>(`/hr/document-history?${qs.toString()}`);
}

export const APPROVAL_STATE_LABELS: Record<ApprovalState, string> = {
  submitted: "Submitted",
  approved: "Approved",
  rejected: "Rejected",
};

// Training catalogs — full CRUD (config management under hr_training_config)
export function getTrainingsList() {
  return fetchAllPages<TrainingCatalogItem>((page) =>
    apiClient.get<Page<TrainingCatalogItem>>(`/hr/trainings?page=${page}&size=100`),
  );
}

export function createTrainingSkill(body: { name: string }) {
  return apiClient.post<TrainingCatalogItem>(`/hr/training-skills`, body);
}
export function updateTrainingSkill(id: string, body: { name: string }) {
  return apiClient.put<TrainingCatalogItem>(`/hr/training-skills/${id}`, body);
}
export function deleteTrainingSkill(id: string) {
  return apiClient.delete<void>(`/hr/training-skills/${id}`);
}

export function createCurriculumSkill(body: { name: string }) {
  return apiClient.post<TrainingCatalogItem>(`/hr/curriculum-skills`, body);
}
export function updateCurriculumSkill(id: string, body: { name: string }) {
  return apiClient.put<TrainingCatalogItem>(`/hr/curriculum-skills/${id}`, body);
}
export function deleteCurriculumSkill(id: string) {
  return apiClient.delete<void>(`/hr/curriculum-skills/${id}`);
}

export function createSpecies(body: { name: string }) {
  return apiClient.post<TrainingCatalogItem>(`/hr/species`, body);
}
export function updateSpecies(id: string, body: { name: string }) {
  return apiClient.put<TrainingCatalogItem>(`/hr/species/${id}`, body);
}
export function deleteSpecies(id: string) {
  return apiClient.delete<void>(`/hr/species/${id}`);
}

export function createTraining(body: { name: string }) {
  return apiClient.post<TrainingCatalogItem>(`/hr/trainings`, body);
}
export function updateTraining(id: string, body: { name: string }) {
  return apiClient.put<TrainingCatalogItem>(`/hr/trainings/${id}`, body);
}
export function deleteTraining(id: string) {
  return apiClient.delete<void>(`/hr/trainings/${id}`);
}

// Fetch a signed version's PDF (authenticated) as a Blob, for inline view or download.
export function fetchDocumentVersionPdf(versionId: string) {
  return apiClient.getBlob(`/hr/document-history/${versionId}/download`);
}

// On-demand preview of the hands-on report rendered from current (live) data.
export function fetchHandsonReportPreview(employeeId: string) {
  return apiClient.getBlob(`/hr/employees/${employeeId}/handson/report`);
}

// On-demand preview of the training-sessions report rendered from current (live) data.
export function fetchSessionReportPreview(employeeId: string) {
  return apiClient.getBlob(`/hr/employees/${employeeId}/sessions/report`);
}

// On-demand preview of the CV report rendered from current (live) data.
export function fetchCvReportPreview(employeeId: string) {
  return apiClient.getBlob(`/hr/employees/${employeeId}/cv/report`);
}

// On-demand preview of the job-description report rendered from current (live) data.
export function fetchJobDescriptionReportPreview(employeeId: string) {
  return apiClient.getBlob(`/hr/employees/${employeeId}/job-description/report`);
}

// On-demand preview of the curriculum report rendered from current (live) data.
export function fetchCurriculumReportPreview(employeeId: string) {
  return apiClient.getBlob(`/hr/employees/${employeeId}/curriculum/report`);
}
