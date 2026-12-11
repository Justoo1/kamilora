import { apiClient } from "@/lib/api-client";

export interface SequenceDrawResponse {
  number: number;
  formatted: string;
}

/** How often a sequence's counter restarts at 1 on its own. "false" is a
 *  plain running counter; the other three delegate to per-period child
 *  rows (see `backend/app/api/v1/sequences/models.py::SequenceRestartPeriod`). */
export type SequenceRestartNumber = "false" | "daily" | "monthly" | "yearly";

export interface SequenceResponse {
  id: string;
  created_at: string;
  updated_at: string;
  name: string;
  code: string | null;
  implementation: "standard" | "no_gap";
  active: boolean;
  prefix: string;
  suffix: string;
  number_next: number;
  number_increment: number;
  padding: number;
  company_id: string | null;
  restart_number: SequenceRestartNumber;
  db_sequence_name: string | null;
  next_number_preview?: number;
  next_number_formatted_preview?: string;
}

export interface SequenceCreateRequest {
  name: string;
  code?: string | null;
  implementation: "standard" | "no_gap";
  active?: boolean;
  prefix?: string;
  suffix?: string;
  number_next?: number;
  number_increment?: number;
  padding?: number;
  company_id?: string | null;
  restart_number?: SequenceRestartNumber;
}

export interface SequenceUpdateRequest {
  name?: string;
  code?: string | null;
  implementation?: "standard" | "no_gap";
  active?: boolean;
  prefix?: string;
  suffix?: string;
  number_next?: number;
  number_increment?: number;
  padding?: number;
  restart_number?: SequenceRestartNumber;
}

export async function listSequences(filters?: {
  code?: string;
}): Promise<SequenceResponse[]> {
  // Always scoped server-side to the caller's own company now — a
  // `company_id` query param is no longer accepted (it would have let one
  // tenant's admin screen read another's sequence counters).
  const params = new URLSearchParams();
  if (filters?.code) params.append("code", filters.code);
  const query = params.toString();
  return apiClient.get(`/sequences/${query ? `?${query}` : ""}`);
}

export async function getSequence(id: string): Promise<SequenceResponse> {
  return apiClient.get(`/sequences/${id}`);
}

export async function createSequence(
  data: SequenceCreateRequest
): Promise<SequenceResponse> {
  return apiClient.post("/sequences/", data);
}

export async function updateSequence(
  id: string,
  data: SequenceUpdateRequest
): Promise<SequenceResponse> {
  return apiClient.patch(`/sequences/${id}`, data);
}

export async function deleteSequence(id: string): Promise<void> {
  await apiClient.delete(`/sequences/${id}`);
}

export async function drawNextById(id: string): Promise<SequenceDrawResponse> {
  return apiClient.get(`/sequences/${id}/next`);
}

export async function drawNextByCode(code: string): Promise<SequenceDrawResponse> {
  return apiClient.get(`/sequences/next?code=${encodeURIComponent(code)}`);
}
