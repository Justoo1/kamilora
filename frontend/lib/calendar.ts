import { apiClient } from "@/lib/api-client";
import { listUserDirectory, type DirectoryUser } from "@/lib/user-directory";

export type UserOption = DirectoryUser;

/** All users in the tenant — used by the attendee picker.
 *
 *  Reads the directory rather than `/users/all`, which needed the `users` app
 *  right no calendar role holds — so the attendee picker was empty for anyone
 *  but a user-admin (NAP-202). Unfiltered on purpose: a deactivated colleague
 *  already on an event must keep resolving. */
export function listCompanyUsers(): Promise<UserOption[]> {
  return listUserDirectory();
}

// ── Enums (mirror backend/app/api/v1/calendar/models.py + schemas.py) ────────

export type CalendarPrivacy = "public" | "private" | "confidential";
export type CalendarShowAs = "busy" | "free";
export type AttendeeStatus = "needs_action" | "accepted" | "declined" | "tentative";
export type RecurrenceFreq = "daily" | "weekly" | "monthly" | "yearly";
export type AlarmType = "notification" | "email";
export type RecurrenceUpdateMode = "this_event" | "this_and_following" | "all_events";

export const PRIVACY_LABELS: Record<CalendarPrivacy, string> = {
  public: "Public",
  private: "Private",
  confidential: "Confidential",
};

export const SHOW_AS_LABELS: Record<CalendarShowAs, string> = {
  busy: "Busy",
  free: "Free",
};

export const RECURRENCE_FREQ_LABELS: Record<RecurrenceFreq, string> = {
  daily: "Daily",
  weekly: "Weekly",
  monthly: "Monthly",
  yearly: "Yearly",
};

export const ALARM_TYPE_LABELS: Record<AlarmType, string> = {
  notification: "Notification",
  email: "Email",
};

/** Input limits — the same as the columns / request schemas
 *  (backend/app/api/v1/calendar/models.py + schemas.py), so a too-long value
 *  is stopped in the input rather than refused on Save (CB-10). */
export const EVENT_TITLE_MAX = 255;
export const EVENT_LOCATION_MAX = 255;
export const EVENT_DESCRIPTION_MAX = 5000;
export const EVENT_SEARCH_MAX = 255;

// ── Shared sub-types ──────────────────────────────────────────────────────────

export interface RecurrenceRule {
  freq: RecurrenceFreq;
  interval?: number;
  weekdays?: string | null; // e.g. "MO,WE,FR"
  count?: number | null;
  until?: string | null; // ISO datetime
}

export interface AlarmCreate {
  alarm_type: AlarmType;
  minutes_before: number;
}

export interface AlarmResponse extends AlarmCreate {
  id: string;
  last_fired_at: string | null;
}

export interface AttendeeResponse {
  user_id: string;
  status: AttendeeStatus;
  is_organizer: boolean;
  email?: string | null;
  full_name?: string | null;
}

export interface ConflictInfo {
  user_id: string;
  user_email: string | null;
  user_name: string | null;
  event_id: string;
  event_title: string;
  start_at: string;
  end_at: string;
}

/** Shape of ApiError.details for a 409 "calendar_conflict" response. */
export interface CalendarConflictDetails {
  conflicts: ConflictInfo[];
}

// ── List & detail shapes ──────────────────────────────────────────────────────

export interface CalendarEventListItem {
  id: string;
  title: string;
  start_at: string;
  end_at: string;
  all_day: boolean;
  color: string | null;
  show_as: CalendarShowAs;
  privacy: CalendarPrivacy;
  is_recurring: boolean;
  res_model: string | null;
  res_id: string | null;
  my_status: AttendeeStatus | null;
  can_edit: boolean;
  can_delete: boolean;
}

export interface CalendarEventResponse {
  id: string;
  title: string;
  description: string | null;
  location: string | null;
  start_at: string;
  end_at: string;
  all_day: boolean;
  timezone: string;
  privacy: CalendarPrivacy;
  show_as: CalendarShowAs;
  color: string | null;
  allow_overtime: boolean;
  res_model: string | null;
  res_id: string | null;
  owner_id: string | null;
  is_cancelled: boolean;
  recurrence_id: string | null;
  is_recurrence_base: boolean;
  is_exception: boolean;
  created_at: string;
  updated_at: string;
  attendees: AttendeeResponse[];
  alarms: AlarmResponse[];
  can_edit: boolean;
  can_delete: boolean;
}

// ── Create / Update ───────────────────────────────────────────────────────────

export interface CalendarEventCreate {
  title: string;
  description?: string | null;
  location?: string | null;
  start_at: string;
  end_at: string;
  all_day?: boolean;
  timezone?: string;
  privacy?: CalendarPrivacy;
  show_as?: CalendarShowAs;
  color?: string | null;
  allow_overtime?: boolean;
  res_model?: string | null;
  res_id?: string | null;
  attendee_user_ids?: string[];
  alarms?: AlarmCreate[];
  recurrence?: RecurrenceRule | null;
}

export interface CalendarEventUpdate {
  title?: string;
  description?: string | null;
  location?: string | null;
  start_at?: string;
  end_at?: string;
  all_day?: boolean;
  timezone?: string;
  privacy?: CalendarPrivacy;
  show_as?: CalendarShowAs;
  color?: string | null;
  allow_overtime?: boolean;
  attendee_user_ids?: string[];
  alarms?: AlarmCreate[];
  /** Which occurrences this update applies to (recurring events only). Defaults to "this_event". */
  recurrence_update?: RecurrenceUpdateMode;
}

// ── Query params ──────────────────────────────────────────────────────────────

/** Which events to return, relative to the current user. Mirrors the
 * backend's CalendarEventFilter (organizer_only / include_all). */
export type CalendarScope = "organizing" | "mine" | "all";

export interface ListEventsParams {
  start: string; // ISO datetime — inclusive lower bound of the visible range
  end: string; // ISO datetime — exclusive upper bound of the visible range
  res_model?: string;
  res_id?: string;
  /** Defaults to "mine" (events the user is an attendee of) if omitted. */
  scope?: CalendarScope;
  /** Free-text search over title, location and description. */
  q?: string;
  /** Show only these people's calendars (in place of ``scope``). */
  userIds?: string[];
}

/** How many people the calendar's "People" filter takes (the API's cap). */
export const MAX_CALENDAR_PEOPLE = 20;

// ── API functions ─────────────────────────────────────────────────────────────

export function listEvents(params: ListEventsParams): Promise<CalendarEventListItem[]> {
  const qs = new URLSearchParams();
  qs.set("start", params.start);
  qs.set("end", params.end);
  if (params.res_model) qs.set("res_model", params.res_model);
  if (params.res_id) qs.set("res_id", params.res_id);
  if (params.scope === "organizing") qs.set("organizer_only", "true");
  if (params.scope === "all") qs.set("include_all", "true");
  if (params.q?.trim()) qs.set("q", params.q.trim());
  for (const id of params.userIds ?? []) qs.append("user_ids", id);
  return apiClient.get<CalendarEventListItem[]>(`/calendar/?${qs.toString()}`);
}

export function listMyInvitations(): Promise<CalendarEventListItem[]> {
  return apiClient.get<CalendarEventListItem[]>("/calendar/my-invitations");
}

export function getEvent(id: string): Promise<CalendarEventResponse> {
  return apiClient.get<CalendarEventResponse>(`/calendar/${id}`);
}

export function createEvent(data: CalendarEventCreate): Promise<CalendarEventResponse> {
  return apiClient.post<CalendarEventResponse>("/calendar/", data);
}

export function updateEvent(
  id: string,
  data: CalendarEventUpdate,
): Promise<CalendarEventResponse> {
  return apiClient.put<CalendarEventResponse>(`/calendar/${id}`, data);
}

export function deleteEvent(
  id: string,
  recurrenceUpdate: RecurrenceUpdateMode = "this_event",
): Promise<void> {
  return apiClient.delete<void>(
    `/calendar/${id}?recurrence_update=${recurrenceUpdate}`,
  );
}

export function respondToInvite(
  eventId: string,
  status: AttendeeStatus,
): Promise<CalendarEventResponse> {
  return apiClient.post<CalendarEventResponse>(
    `/calendar/${eventId}/respond?status=${status}`,
    undefined,
  );
}

// ── PDF report ──────────────────────────────────────────────────────────────
// Backend-rendered via core/report_engine (WeasyPrint), opened via
// `window.open` on a blob URL — the same idiom as Facility's PDF reports.
// Generic on purpose: no room/personnel/reservation columns. Facility keeps
// its own richer "Facility Schedule" report for that (lib/facility.ts's
// fetchCalendarPrintPdf).

export interface CalendarEventsReportParams {
  /** yyyy-MM-dd, inclusive. */
  date_from: string;
  date_to: string;
  /** Narrow to one user's events (organizing or attending). Omit for everyone's. */
  user_id?: string;
}

export function fetchCalendarEventsPdf(
  params: CalendarEventsReportParams,
  inline = true,
): Promise<Blob> {
  const qs = new URLSearchParams({
    date_from: params.date_from,
    date_to: params.date_to,
    inline: String(inline),
  });
  if (params.user_id) qs.set("user_id", params.user_id);
  return apiClient.getBlob(`/calendar/reports/events?${qs.toString()}`);
}
