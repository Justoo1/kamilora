import { apiClient } from "@/lib/api-client";
import type { Page } from "@/lib/hr";

export type PartnerType = "company" | "individual";

// ── Shared sub-types ──────────────────────────────────────────────────────────

export interface PartnerSummary {
  id: string;
  name: string;
  partner_type: PartnerType;
}

export interface TagSummary {
  id: string;
  name: string;
  color: string | null;
}

export interface UserSummary {
  id: string;
  email: string;
}

// ── List & detail shapes ──────────────────────────────────────────────────────

export interface PartnerListItem {
  id: string;
  partner_type: PartnerType;
  name: string;
  ref: string | null;
  is_customer: boolean;
  is_vendor: boolean;
  email: string | null;
  phone: string | null;
  country: string | null;
  is_active: boolean;
  parent: PartnerSummary | null;
  tags: string[]; // tag names only
}

export interface PartnerResponse {
  id: string;
  partner_type: PartnerType;
  name: string;
  ref: string | null;
  is_customer: boolean;
  is_vendor: boolean;
  parent_id: string | null;
  job_position: string | null;
  email: string | null;
  phone: string | null;
  mobile: string | null;
  website: string | null;
  address_line1: string | null;
  address_line2: string | null;
  city: string | null;
  state: string | null;
  postal_code: string | null;
  country: string | null;
  currency: string;
  tax_id: string | null;
  payment_terms: number | null;
  user_id: string | null;
  notes: string | null;
  pricelist_id: string | null;
  resolved_pricelist_id: string | null;
  resolved_pricelist_name: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  parent: PartnerSummary | null;
  children: PartnerSummary[];
  tags: TagSummary[];
  user: UserSummary | null;
}

// ── Create / Update ───────────────────────────────────────────────────────────

export interface TagCreate {
  name: string;
  color?: string | null;
}

export interface PartnerCreate {
  partner_type?: PartnerType;
  name: string;
  ref?: string | null;
  is_customer?: boolean;
  is_vendor?: boolean;
  parent_id?: string | null;
  job_position?: string | null;
  email?: string | null;
  phone?: string | null;
  mobile?: string | null;
  website?: string | null;
  address_line1?: string | null;
  address_line2?: string | null;
  city?: string | null;
  state?: string | null;
  postal_code?: string | null;
  country?: string | null;
  currency?: string;
  tax_id?: string | null;
  payment_terms?: number | null;
  user_id?: string | null;
  notes?: string | null;
  tag_ids?: string[];
}

export interface PartnerUpdate {
  partner_type?: PartnerType;
  name?: string;
  ref?: string | null;
  is_customer?: boolean;
  is_vendor?: boolean;
  parent_id?: string | null;
  job_position?: string | null;
  email?: string | null;
  phone?: string | null;
  mobile?: string | null;
  website?: string | null;
  address_line1?: string | null;
  address_line2?: string | null;
  city?: string | null;
  state?: string | null;
  postal_code?: string | null;
  country?: string | null;
  currency?: string;
  tax_id?: string | null;
  payment_terms?: number | null;
  user_id?: string | null;
  notes?: string | null;
  pricelist_id?: string | null;
  tag_ids?: string[];
}

// ── Query params ──────────────────────────────────────────────────────────────

export interface GetPartnersParams {
  q?: string;
  is_customer?: boolean;
  is_vendor?: boolean;
  include_inactive?: boolean;
  page?: number;
  size?: number;
}

// ── API functions ─────────────────────────────────────────────────────────────

export function getPartners(params: GetPartnersParams = {}) {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.is_customer !== undefined) qs.set("is_customer", String(params.is_customer));
  if (params.is_vendor !== undefined) qs.set("is_vendor", String(params.is_vendor));
  if (params.include_inactive) qs.set("include_inactive", "true");
  if (params.page !== undefined) qs.set("page", String(params.page));
  if (params.size !== undefined) qs.set("size", String(params.size));
  const query = qs.toString();
  return apiClient.get<Page<PartnerListItem>>(`/partners/?${query}`);
}


/** Every partner matching `params`, a page at a time. Partners serves at most
 *  100 rows a page and refuses a bigger page outright (422), which is how Study
 *  Radar's Client and Sponsor boxes came to read "—" (2026-10-11). */
export async function getAllPartners(params: Omit<GetPartnersParams, "page" | "size"> = {}) {
  const first = await getPartners({ ...params, page: 1, size: 100 });
  const items = [...first.items];
  for (let page = 2; page <= first.pages; page++) {
    const next = await getPartners({ ...params, page, size: 100 });
    items.push(...next.items);
  }
  return { ...first, items, size: items.length, pages: 1 };
}

export function getPartner(id: string) {
  return apiClient.get<PartnerResponse>(`/partners/${id}`);
}

export function createPartner(data: PartnerCreate) {
  return apiClient.post<PartnerResponse>("/partners/", data);
}

export function updatePartner(id: string, data: PartnerUpdate) {
  return apiClient.put<PartnerResponse>(`/partners/${id}`, data);
}

export function deactivatePartner(id: string) {
  return apiClient.delete<PartnerResponse>(`/partners/${id}`);
}

/** The inverse of `deactivatePartner`. Gated on the same `partners: delete`
 *  right server-side, so archiving is one capability rather than a one-way
 *  door (NAP-199). */
export function activatePartner(id: string) {
  return apiClient.post<PartnerResponse>(`/partners/${id}/activate`, {});
}

/** Link a user to a partner via the dedicated, delete-gated endpoint. */
export function linkPartnerUser(id: string, userId: string) {
  return apiClient.post<PartnerResponse>(`/partners/${id}/link-user`, {
    user_id: userId,
  });
}

/** Unlink the user from a partner via the dedicated, delete-gated endpoint. */
export function unlinkPartnerUser(id: string) {
  return apiClient.delete<PartnerResponse>(`/partners/${id}/link-user`);
}

/** Replace a partner's full tag set (set semantics). Returns the partner with tags. */
export function setPartnerTags(id: string, tagIds: string[]) {
  return apiClient.post<PartnerResponse>(`/partners/${id}/tags`, {
    tag_ids: tagIds,
  });
}

export function getTags() {
  return apiClient.get<TagSummary[]>("/partners/tags");
}

export function createTag(data: TagCreate) {
  return apiClient.post<TagSummary>("/partners/tags", data);
}

export function updateTag(id: string, data: TagCreate) {
  return apiClient.put<TagSummary>(`/partners/tags/${id}`, data);
}

export function deleteTag(id: string) {
  return apiClient.delete<void>(`/partners/tags/${id}`);
}
