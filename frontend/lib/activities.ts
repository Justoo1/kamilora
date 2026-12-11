/**
 * Scheduled activities — Chatter's "next step" on a record: a call, an email,
 * a meeting or a to-do with a due day and an assignee (CRM rebuild, stage B).
 *
 * Mirrors `backend/app/api/v1/chatter/activities.py`. The state of an open
 * activity (`overdue` / `today` / `planned`) is read off its due day by the
 * server; `done` and `cancelled` are stored. A page shows the panel only
 * when it passes `activities` to the shared <Chatter> (opt-in per page:
 * quotations, contacts, opportunities).
 */

import { apiClient } from "@/lib/api-client";

export type ActivityState = "overdue" | "today" | "planned" | "done" | "cancelled";

export interface ActivityType {
  id: string;
  name: string;
  icon?: string | null;
  sequence?: number;
  is_active?: boolean;
}

export interface ActivityPerson {
  id: string;
  full_name: string | null;
  email: string | null;
  picture?: string | null;
}

export interface Activity {
  id: string;
  res_model: string;
  res_id: string;
  /** The record's own title (an opportunity's name, a quotation's number). */
  res_title: string | null;
  activity_type: ActivityType;
  summary: string | null;
  note: string | null;
  /** ISO date, the day it is due. */
  due_on: string;
  state: ActivityState;
  status: "planned" | "done" | "cancelled";
  assignee: ActivityPerson | null;
  created_by?: ActivityPerson | null;
  done_at?: string | null;
  feedback?: string | null;
  created_at?: string | null;
}

export interface ActivityCreatePayload {
  activity_type_id: string;
  summary?: string | null;
  note?: string | null;
  /** Left out, today. */
  due_on?: string | null;
  /** Left out, whoever schedules it. */
  assignee_id?: string | null;
}

export type ActivityUpdatePayload = Partial<ActivityCreatePayload>;

export interface FetchMyActivitiesParams {
  state?: ActivityState[];
  res_model?: string;
}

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

export function fetchActivityTypes(): Promise<ActivityType[]> {
  return apiClient.get<ActivityType[]>("/chatter/activity-types");
}

export function fetchMyActivities(params: FetchMyActivitiesParams = {}): Promise<Activity[]> {
  return apiClient.get<Activity[]>(`/chatter/activities${qs({ mine: true, ...params })}`);
}

export function fetchRecordActivities(
  resModel: string,
  resId: string,
  params: { include_closed?: boolean } = {},
): Promise<Activity[]> {
  return apiClient.get<Activity[]>(`/chatter/${resModel}/${resId}/activities${qs(params)}`);
}

export function createActivity(resModel: string, resId: string, data: ActivityCreatePayload): Promise<Activity> {
  return apiClient.post<Activity>(`/chatter/${resModel}/${resId}/activities`, data);
}

export function updateActivity(id: string, data: ActivityUpdatePayload): Promise<Activity> {
  return apiClient.patch<Activity>(`/chatter/activities/${id}`, data);
}

export function markActivityDone(id: string, feedback?: string | null): Promise<Activity> {
  return apiClient.post<Activity>(`/chatter/activities/${id}/done`, { feedback: feedback ?? null });
}

export function cancelActivity(id: string): Promise<Activity> {
  return apiClient.post<Activity>(`/chatter/activities/${id}/cancel`, {});
}

/** True while a stack has not shipped activities (404/405 from the platform),
 *  as opposed to a real failure. Kept for stacks behind this one. */
export function isActivitiesUnavailable(err: unknown): boolean {
  const status = (err as { status?: number } | null)?.status;
  return status === 404 || status === 405 || status === 501;
}

export const ACTIVITY_STATE_LABELS: Record<ActivityState, string> = {
  overdue: "Overdue",
  today: "Today",
  planned: "Planned",
  done: "Done",
  cancelled: "Cancelled",
};

/** Tailwind classes for the state chip and the due-date text. */
export const ACTIVITY_STATE_TONES: Record<ActivityState, string> = {
  overdue: "text-destructive",
  today: "text-amber-600 dark:text-amber-400",
  planned: "text-muted-foreground",
  done: "text-emerald-600 dark:text-emerald-400",
  cancelled: "text-muted-foreground line-through",
};

export function activityLabel(a: Activity): string {
  return a.summary ? `${a.activity_type.name} — ${a.summary}` : a.activity_type.name;
}

/** The earliest open activity per record, for a "next step" chip on cards. */
export function nextActivityByRecord(list: Activity[]): Map<string, Activity> {
  const out = new Map<string, Activity>();
  for (const a of list) {
    if (a.status !== "planned") continue;
    const current = out.get(a.res_id);
    if (!current || a.due_on < current.due_on) out.set(a.res_id, a);
  }
  return out;
}
