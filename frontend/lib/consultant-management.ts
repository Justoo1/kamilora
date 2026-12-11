import { API_BASE, apiClient } from "@/lib/api-client";
import type { OrgChartVariant, Page } from "@/lib/hr";
import type {
  OrgChartLayoutMode,
  OrgChartSettings,
} from "@/components/shared/org-chart/layoutRules";
import type { PartnerSummary } from "@/lib/partners";
import type { FetchRecordPage } from "@/lib/record-pager";

export type ConsultantStatus =
  | "onboarding"
  | "active"
  | "on_leave"
  | "contract_ended"
  | "terminated";

// The Job Function view is HR-only — consultants have no job function.
export type ConsultantOrgChartVariant = Exclude<OrgChartVariant, "job_function">;

/** One label per status — lists, badges and forms all read this (CB-17).
 *  Mirrors STATUS_LABELS in backend consultant_management/services.py. */
export const CONSULTANT_STATUS_LABELS: Record<ConsultantStatus, string> = {
  onboarding: "Onboarding",
  active: "Active",
  on_leave: "On Leave",
  contract_ended: "Contract Ended",
  terminated: "Terminated",
};

export const CONSULTANT_STATUSES = Object.keys(CONSULTANT_STATUS_LABELS) as ConsultantStatus[];

/** Column limits, matching the backend columns/schemas (CB-10). */
export const CONSULTANT_LIMITS = {
  name: 255,
  jobTitle: 255,
  workEmail: 255,
  workPhone: 64,
  tagName: 64,
  cvText: 255,
  cvDate: 64,
  /** Rates: platform money cap (Numeric(12,2)), 2 decimals. */
  maxRate: 9_999_999_999.99,
} as const;

/** Labels the backend uses in its contract-date message — keep in step. */
export const CONTRACT_DATE_MESSAGE = "Contract end date must be on or after Contract start date.";

// ── Shared sub-types ──────────────────────────────────────────────────────────

export interface ManagerSummary {
  id: string;
  name: string;
  job_title: string | null;
}

export interface TagSummary {
  id: string;
  name: string;
  color: string | null;
}

export interface TagResponse extends TagSummary {
  consultant_count: number;
}

// ── CV sections ────────────────────────────────────────────────────────────────

export interface CvExperience {
  id: string;
  company_name: string | null;
  location: string | null;
  job_position: string | null;
  date_from: string | null;
  date_to: string | null;
  description: string | null;
  sequence: number;
}

export interface CvExperienceInput {
  company_name?: string | null;
  location?: string | null;
  job_position?: string | null;
  date_from?: string | null;
  date_to?: string | null;
  description?: string | null;
  sequence?: number;
}

export interface CvEducation {
  id: string;
  certificate: string | null;
  institution: string | null;
  year: string | null;
  sequence: number;
}

export interface CvEducationInput {
  certificate?: string | null;
  institution?: string | null;
  year?: string | null;
  sequence?: number;
}

/** Professional orgs, publications, and courses share this (name, sequence) shape. */
export interface CvSimpleItem {
  id: string;
  name: string | null;
  sequence: number;
}

export interface CvSimpleItemInput {
  name?: string | null;
  sequence?: number;
}

export type CvSimpleSection = "professional-orgs" | "publications" | "courses";

// ── List & detail shapes ──────────────────────────────────────────────────────

export interface ConsultantListItem {
  id: string;
  name: string;
  job_title: string | null;
  work_email: string | null;
  work_phone: string | null;
  status: ConsultantStatus;
  manager: ManagerSummary | null;
  consultant_manager: ManagerSummary | null;
  partner: PartnerSummary | null;
  tags: string[];
  /** Linked user's / employee's photo, else the uploaded one. */
  photo: string | null;
}

export interface BulkDeleteFailure {
  id: string;
  reason: string;
}

export interface BulkDeleteResult {
  deleted_ids: string[];
  failed: BulkDeleteFailure[];
}

export interface LinkedUserSummary {
  id: string;
  name: string;
  email: string;
}

export interface LinkedEmployeeSummary {
  id: string;
  name: string;
  job_title: string | null;
}

/** Where a consultant's photo comes from. */
export type ConsultantPhotoSource = "user" | "employee" | "upload";

export interface ConsultantResponse {
  id: string;
  name: string;
  work_email: string | null;
  work_phone: string | null;
  job_title: string | null;
  manager_id: string | null;
  consultant_manager_id: string | null;
  partner_id: string | null;
  hourly_rate: number | null;
  daily_rate: number | null;
  currency: string;
  start_date: string | null;
  end_date: string | null;
  status: ConsultantStatus;
  notes: string | null;
  created_at: string;
  updated_at: string;
  manager: ManagerSummary | null;
  consultant_manager: ManagerSummary | null;
  partner: PartnerSummary | null;
  user_id: string | null;
  employee_id: string | null;
  linked_user: LinkedUserSummary | null;
  linked_employee: LinkedEmployeeSummary | null;
  photo: string | null;
  photo_source: ConsultantPhotoSource | null;
  tags: TagSummary[];
  experience: CvExperience[];
  education: CvEducation[];
  professional_orgs: CvSimpleItem[];
  publications: CvSimpleItem[];
  courses: CvSimpleItem[];
}

// ── Create / Update ───────────────────────────────────────────────────────────

export interface ConsultantCreate {
  name: string;
  work_email?: string | null;
  work_phone?: string | null;
  job_title?: string | null;
  manager_id?: string | null;
  consultant_manager_id?: string | null;
  partner_id?: string | null;
  user_id?: string | null;
  employee_id?: string | null;
  hourly_rate?: number | null;
  daily_rate?: number | null;
  currency?: string;
  start_date?: string | null;
  end_date?: string | null;
  status?: ConsultantStatus;
  notes?: string | null;
}

export interface ConsultantUpdate {
  name?: string;
  work_email?: string | null;
  work_phone?: string | null;
  job_title?: string | null;
  manager_id?: string | null;
  consultant_manager_id?: string | null;
  user_id?: string | null;
  employee_id?: string | null;
  hourly_rate?: number | null;
  daily_rate?: number | null;
  currency?: string;
  start_date?: string | null;
  end_date?: string | null;
  status?: ConsultantStatus;
  notes?: string | null;
}

export interface TagCreate {
  name: string;
  color?: string | null;
}

// ── Query params ──────────────────────────────────────────────────────────────

export interface GetConsultantsParams {
  q?: string;
  status?: ConsultantStatus;
  manager_id?: string;
  partner_id?: string;
  tag_id?: string;
  /** Column key, "-"-prefixed for descending (see `sortParam`). */
  sort?: string;
  page?: number;
  size?: number;
}

// ── Org Chart ──────────────────────────────────────────────────────────────────

export interface ConsultantOrgChartNode {
  id: string;
  name: string;
  job_title: string | null;
  avatar: string | null;
  manager_id: string | null;
}

export interface ConsultantOrgChartDataResponse {
  variant: ConsultantOrgChartVariant;
  records: unknown[] | null;
  /** "rules": laid out from the layout rules — nothing to drag or rebuild. */
  layout_mode: OrgChartLayoutMode;
}

export interface ConsultantOrgChartSignatureResponse {
  signed: boolean;
  signed_by_name: string | null;
  signed_by_title: string | null;
  signed_at: string | null;
  signature: string | null;
}

// ── Consultant CRUD ────────────────────────────────────────────────────────────

export function getConsultants(params: GetConsultantsParams = {}) {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.status) qs.set("status", params.status);
  if (params.manager_id) qs.set("manager_id", params.manager_id);
  if (params.partner_id) qs.set("partner_id", params.partner_id);
  if (params.tag_id) qs.set("tag_id", params.tag_id);
  if (params.sort) qs.set("sort", params.sort);
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.size !== undefined) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<ConsultantListItem>>(
    `/consultant_management/${query ? `?${query}` : ""}`,
  );
}

/** Record-pager scope for the consultant list → consultant page (components/shared/RecordPager). */
export const CONSULTANT_PAGER_SCOPE = "consultant_management.consultants";

/** One page of the consultant list's ids, in its order — lets the record pager step past the loaded page. */
export const fetchConsultantPagerPage: FetchRecordPage = (query, page, size) =>
  getConsultants({ ...(query as GetConsultantsParams), page, size }).then((r) => ({
    ids: r.items.map((c) => c.id),
    total: r.total,
  }));

export function getConsultant(id: string) {
  return apiClient.get<ConsultantResponse>(`/consultant_management/${id}`);
}

export function createConsultant(data: ConsultantCreate) {
  return apiClient.post<ConsultantResponse>("/consultant_management/", data);
}

export function updateConsultant(id: string, data: ConsultantUpdate) {
  return apiClient.put<ConsultantResponse>(`/consultant_management/${id}`, data);
}

export function deleteConsultant(id: string) {
  return apiClient.delete<void>(`/consultant_management/${id}`);
}

export function bulkDeleteConsultants(ids: string[]): Promise<BulkDeleteResult> {
  return apiClient.post<BulkDeleteResult>(`/consultant_management/bulk-delete`, {
    consultant_ids: ids,
  });
}

// ── Photo & links ───────────────────────────────────────────────────────────────

/** Upload a photo (JPEG/PNG, ≤ 5 MB). Refused (409) while a linked user or
 *  employee supplies one. */
export function uploadConsultantPhoto(id: string, file: File) {
  const form = new FormData();
  form.append("picture", file);
  return apiClient.postForm<ConsultantResponse>(`/consultant_management/${id}/photo`, form);
}

export function removeConsultantPhoto(id: string) {
  return apiClient.delete<ConsultantResponse>(`/consultant_management/${id}/photo`);
}

/** Accounts the "Linked user" picker can offer. */
export function getConsultantLinkableUsers() {
  return apiClient.get<LinkedUserSummary[]>(`/consultant_management/linkable-users`);
}

/** A stored photo path as an <img> src (local uploads are served by the API). */
export function consultantPhotoSrc(photo: string): string {
  return photo.startsWith("http") ? photo : `${API_BASE}${photo}`;
}

export function linkConsultantPartner(id: string, partnerId: string) {
  return apiClient.post<ConsultantResponse>(`/consultant_management/${id}/link-partner`, {
    partner_id: partnerId,
  });
}

export function unlinkConsultantPartner(id: string) {
  return apiClient.delete<ConsultantResponse>(`/consultant_management/${id}/link-partner`);
}

export function setConsultantTags(id: string, tagIds: string[]) {
  return apiClient.post<ConsultantResponse>(`/consultant_management/${id}/tags`, {
    tag_ids: tagIds,
  });
}

// ── Tags ───────────────────────────────────────────────────────────────────────

export function getConsultantTags(params: { q?: string } = {}) {
  const qs = params.q ? `?${new URLSearchParams({ q: params.q })}` : "";
  return apiClient.get<TagResponse[]>(`/consultant_management/tags${qs}`);
}

export function createConsultantTag(data: TagCreate) {
  return apiClient.post<TagResponse>("/consultant_management/tags", data);
}

export function updateConsultantTag(id: string, data: TagCreate) {
  return apiClient.put<TagResponse>(`/consultant_management/tags/${id}`, data);
}

export function deleteConsultantTag(id: string) {
  return apiClient.delete<void>(`/consultant_management/tags/${id}`);
}

// ── CV sections ────────────────────────────────────────────────────────────────

export function addExperience(consultantId: string, data: CvExperienceInput) {
  return apiClient.post<CvExperience>(
    `/consultant_management/${consultantId}/cv/experience`,
    data,
  );
}

export function updateExperience(
  consultantId: string,
  itemId: string,
  data: CvExperienceInput,
) {
  return apiClient.put<CvExperience>(
    `/consultant_management/${consultantId}/cv/experience/${itemId}`,
    data,
  );
}

export function deleteExperience(consultantId: string, itemId: string) {
  return apiClient.delete<void>(
    `/consultant_management/${consultantId}/cv/experience/${itemId}`,
  );
}

export function addEducation(consultantId: string, data: CvEducationInput) {
  return apiClient.post<CvEducation>(
    `/consultant_management/${consultantId}/cv/education`,
    data,
  );
}

export function updateEducation(
  consultantId: string,
  itemId: string,
  data: CvEducationInput,
) {
  return apiClient.put<CvEducation>(
    `/consultant_management/${consultantId}/cv/education/${itemId}`,
    data,
  );
}

export function deleteEducation(consultantId: string, itemId: string) {
  return apiClient.delete<void>(
    `/consultant_management/${consultantId}/cv/education/${itemId}`,
  );
}

export function addSimpleCvItem(
  consultantId: string,
  section: CvSimpleSection,
  data: CvSimpleItemInput,
) {
  return apiClient.post<CvSimpleItem>(
    `/consultant_management/${consultantId}/cv/${section}`,
    data,
  );
}

export function updateSimpleCvItem(
  consultantId: string,
  section: CvSimpleSection,
  itemId: string,
  data: CvSimpleItemInput,
) {
  return apiClient.put<CvSimpleItem>(
    `/consultant_management/${consultantId}/cv/${section}/${itemId}`,
    data,
  );
}

export function deleteSimpleCvItem(
  consultantId: string,
  section: CvSimpleSection,
  itemId: string,
) {
  return apiClient.delete<void>(
    `/consultant_management/${consultantId}/cv/${section}/${itemId}`,
  );
}

// ── Org Chart ──────────────────────────────────────────────────────────────────

export function getConsultantOrgChartNodes() {
  return apiClient.get<ConsultantOrgChartNode[]>("/consultant_management/org-chart/nodes");
}

export function getConsultantOrgChartData(variant: ConsultantOrgChartVariant) {
  return apiClient.get<ConsultantOrgChartDataResponse>(
    `/consultant_management/org-chart?variant=${variant}`,
  );
}

export function saveConsultantOrgChartData(
  variant: ConsultantOrgChartVariant,
  records: unknown[],
) {
  return apiClient.put<void>(`/consultant_management/org-chart?variant=${variant}`, {
    records,
  });
}

/** One setting for all three views (layout mode + layout rules). */
export function getConsultantOrgChartSettings() {
  return apiClient.get<OrgChartSettings>("/consultant_management/org-chart/settings");
}

export function saveConsultantOrgChartSettings(settings: OrgChartSettings) {
  return apiClient.put<OrgChartSettings>("/consultant_management/org-chart/settings", settings);
}

export function getConsultantOrgChartSignature() {
  return apiClient.get<ConsultantOrgChartSignatureResponse>(
    "/consultant_management/org-chart/signature",
  );
}

export function signConsultantOrgChart(signature: string, pin: string) {
  return apiClient.post<ConsultantOrgChartSignatureResponse>(
    "/consultant_management/org-chart/signature",
    { signature, pin },
  );
}
