/**
 * Portal data layer (Kamilora Phase 9): the staff screens (family accounts,
 * announcements) and the family pages. Mirrors
 * `backend/app/api/v1/portal/schemas.py`.
 *
 * One label map per enum (CB-17): lists, badges and messages use these,
 * never the raw value.
 */

import { apiClient } from "@/lib/api-client";
import type { Page, Ref } from "@/lib/school";

export type { Page, Ref } from "@/lib/school";

const BASE = "/portal";

function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

/** Permission app; the staff screens sit in the School sidebar. */
export const PORTAL_APP = "portal";
/** Chatter model (audit trail) of an announcement. */
export const ANNOUNCEMENT_RES_MODEL = "portal_announcements";

export const PORTAL_LIMITS = {
  search: 200,
  title: 200,
  reason: 500,
  body: 100_000,
} as const;

// ── Enums and their labels ────────────────────────────────────────────────────

export type PortalKind = "guardian" | "student";
export const KIND_LABELS: Record<PortalKind, string> = {
  guardian: "Guardian",
  student: "Student",
};

export type AccountState = "none" | "invited" | "expired" | "active" | "off" | "staff";
export const STATE_LABELS: Record<AccountState, string> = {
  none: "No account",
  invited: "Invited",
  expired: "Invitation expired",
  active: "Active",
  off: "Switched off",
  staff: "Staff sign-in",
};
export type Tone = "neutral" | "good" | "warn" | "info";
export const STATE_TONES: Record<AccountState, Tone> = {
  none: "neutral",
  invited: "info",
  expired: "warn",
  active: "good",
  off: "warn",
  staff: "neutral",
};
/** The states the list can be filtered by (the server's `state`). */
export const STATE_FILTERS: AccountState[] = ["invited", "active", "off"];

export type Audience = "school" | "grade_levels" | "classes";
export const AUDIENCE_LABELS: Record<Audience, string> = {
  school: "Whole school",
  grade_levels: "Grade levels",
  classes: "Classes",
};

export type AnnouncementStatus = "draft" | "published" | "withdrawn";
export const ANNOUNCEMENT_STATUSES: AnnouncementStatus[] = ["draft", "published", "withdrawn"];
export const ANNOUNCEMENT_STATUS_LABELS: Record<AnnouncementStatus, string> = {
  draft: "Draft",
  published: "Published",
  withdrawn: "Withdrawn",
};
export const ANNOUNCEMENT_STATUS_TONES: Record<AnnouncementStatus, Tone> = {
  draft: "neutral",
  published: "good",
  withdrawn: "warn",
};

export type AttendanceStatus = "present" | "absent" | "late" | "excused" | "none";
export const ATTENDANCE_LABELS: Record<AttendanceStatus, string> = {
  present: "Present",
  absent: "Absent",
  late: "Late",
  excused: "Excused",
  none: "Not marked yet",
};

export const WEEKDAY_LABELS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

// ── Staff: accounts ───────────────────────────────────────────────────────────

export interface AccountListItem {
  id: string;
  name: string;
  email: string | null;
  kind: PortalKind;
  state: AccountState;
  invited_at: string | null;
  last_login: string | null;
  students: Ref[];
  partner_id: string | null;
  student_id: string | null;
}

export interface AccessEntry {
  kind: PortalKind;
  name: string;
  email: string | null;
  partner_id: string | null;
  student_id: string | null;
  relationship: string | null;
  is_primary: boolean;
  state: AccountState;
  user_id: string | null;
  invited_at: string | null;
  last_login: string | null;
  cannot_invite: string | null;
}

export interface StudentAccess {
  student: AccessEntry;
  guardians: AccessEntry[];
}

export interface InviteResult {
  state: AccountState;
  message: string;
  user_id: string | null;
}

export interface BulkInviteIn {
  audience: Audience;
  grade_level_ids: string[];
  class_ids: string[];
  primary_only: boolean;
  dry_run: boolean;
}

export interface BulkInviteResult {
  invited: number;
  already: number;
  no_email: number;
  problems: string[];
}

export interface BulkResult {
  done: number;
  skipped: string[];
}

export interface AccountsParams {
  page?: number;
  size?: number;
  q?: string;
  kind?: PortalKind | "";
  state?: AccountState | "";
  sort?: string;
}

export const fetchAccounts = (p: AccountsParams = {}) =>
  apiClient.get<Page<AccountListItem>>(`${BASE}/accounts${qs(p)}`);

export const inviteGuardian = (partnerId: string) =>
  apiClient.post<InviteResult>(`${BASE}/accounts/invite`, { partner_id: partnerId });

export const inviteStudent = (studentId: string) =>
  apiClient.post<InviteResult>(`${BASE}/accounts/invite`, { student_id: studentId });

export const bulkInvite = (body: BulkInviteIn) =>
  apiClient.post<BulkInviteResult>(`${BASE}/accounts/bulk-invite`, body);

export const bulkDeleteAccounts = (ids: string[]) =>
  apiClient.post<BulkResult>(`${BASE}/accounts/bulk-delete`, { ids });

export const resendInvitation = (userId: string) =>
  apiClient.post<InviteResult>(`${BASE}/accounts/${userId}/resend`, {});

export const switchOff = (userId: string) =>
  apiClient.post<InviteResult>(`${BASE}/accounts/${userId}/switch-off`, {});

export const switchOn = (userId: string) =>
  apiClient.post<InviteResult>(`${BASE}/accounts/${userId}/switch-on`, {});

export const fetchStudentAccess = (studentId: string) =>
  apiClient.get<StudentAccess>(`${BASE}/students/${studentId}/access`);

export const fetchGuardianAccess = (partnerId: string) =>
  apiClient.get<AccessEntry>(`${BASE}/guardians/${partnerId}/access`);

// ── Staff: announcements ──────────────────────────────────────────────────────

export interface AnnouncementListItem {
  id: string;
  title: string;
  status: AnnouncementStatus;
  audience: Audience;
  audience_text: string;
  for_guardians: boolean;
  for_students: boolean;
  pinned: boolean;
  author: Ref | null;
  published_at: string | null;
  emailed_at: string | null;
  emailed_count: number | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface Announcement extends AnnouncementListItem {
  body: string;
  grade_levels: Ref[];
  classes: Ref[];
  published_by: Ref | null;
  withdrawn_at: string | null;
  withdrawn_reason: string | null;
  reach_students: number;
  reach_emails: number;
  email_on: boolean;
}

export interface AnnouncementIn {
  title: string;
  body: string;
  audience: Audience;
  grade_level_ids: string[];
  class_ids: string[];
  for_guardians: boolean;
  for_students: boolean;
  pinned: boolean;
}

export interface AnnouncementsParams {
  page?: number;
  size?: number;
  q?: string;
  status?: AnnouncementStatus | "";
  sort?: string;
}

export const fetchAnnouncements = (p: AnnouncementsParams = {}) =>
  apiClient.get<Page<AnnouncementListItem>>(`${BASE}/announcements${qs(p)}`);

export const fetchAnnouncement = (id: string) =>
  apiClient.get<Announcement>(`${BASE}/announcements/${id}`);

export const createAnnouncement = (body: AnnouncementIn) =>
  apiClient.post<Announcement>(`${BASE}/announcements`, body);

export const updateAnnouncement = (id: string, body: Partial<AnnouncementIn>) =>
  apiClient.patch<Announcement>(`${BASE}/announcements/${id}`, body);

export const publishAnnouncement = (id: string) =>
  apiClient.post<Announcement>(`${BASE}/announcements/${id}/publish`, {});

export const withdrawAnnouncement = (id: string, reason: string) =>
  apiClient.post<Announcement>(`${BASE}/announcements/${id}/withdraw`, { reason });

export const announcementToDraft = (id: string) =>
  apiClient.post<Announcement>(`${BASE}/announcements/${id}/to-draft`, {});

export const bulkDeleteAnnouncements = (ids: string[]) =>
  apiClient.post<BulkResult>(`${BASE}/announcements/bulk-delete`, { ids });

// ── Public: accepting an invitation ───────────────────────────────────────────

export interface WelcomeInfo {
  name: string;
  email: string;
  school: string;
  kind: PortalKind;
}

export const checkWelcome = (token: string) =>
  apiClient.post<WelcomeInfo>(`${BASE}/public/welcome/check`, { token }, { skipAuth: true });

export const acceptWelcome = (token: string, password: string, passwordConfirm: string) =>
  apiClient.post<{ access_token: string }>(
    `${BASE}/public/welcome`,
    { token, password, password_confirm: passwordConfirm },
    { skipAuth: true },
  );

// ── Families ──────────────────────────────────────────────────────────────────

export interface Sections {
  attendance: boolean;
  reports: boolean;
  fees: boolean;
  timetable: boolean;
  /** Exams is on: published exam timetables are shown. */
  exams: boolean;
}

export interface Child {
  id: string;
  name: string;
  first_name: string;
  student_number: string;
  class_name: string | null;
  academic_year: string | null;
  is_primary: boolean;
  is_self: boolean;
  sees_fees: boolean;
  /** The School photo's version; null = no photo. */
  photo_version?: string | null;
}

export interface PortalMe {
  kind: PortalKind | "staff";
  name: string | null;
  school: string;
  children: Child[];
  sections: Sections;
}

export interface DateSpan {
  name: string;
  start_date: string;
  end_date: string;
}

export interface ReportBrief {
  id: string;
  term: string;
  academic_year: string;
  class_name: string;
  published_at: string | null;
  position: string | null;
  average: string | null;
}

export interface AnnouncementBrief {
  id: string;
  title: string;
  excerpt: string;
  pinned: boolean;
  published_at: string | null;
}

export interface ChildOverview {
  child: Child;
  today: { date: string; status: AttendanceStatus; minutes_late: number | null; closure: string | null } | null;
  fees: { currency: string; balance: number; overdue: number; pay_online: boolean } | null;
  latest_report: ReportBrief | null;
  next_closure: DateSpan | null;
  current_term: DateSpan | null;
  announcements: AnnouncementBrief[];
}

export interface AttendanceCounts {
  present: number;
  absent: number;
  late: number;
  excused: number;
}

export interface ChildAttendance {
  academic_year: string | null;
  terms: { id: string; name: string; counts: AttendanceCounts; rate: number | null }[];
  counts: AttendanceCounts;
  rate: number | null;
  days: {
    date: string;
    status: AttendanceStatus;
    minutes_late: number | null;
    reason: string | null;
    term_id: string | null;
  }[];
  /** Lesson registers are in use; then this term's lessons per subject and
   *  the lessons not marked present (newest first). Absent from an older
   *  server, so optional. */
  lessons_in_use?: boolean;
  lessons_term?: string | null;
  lesson_subjects?: LessonSubjectBrief[];
  missed_lessons?: MissedLessonBrief[];
}

/** One subject's lessons this term: `missed` = marked Absent, of `marked`. */
export interface LessonSubjectBrief {
  subject: string;
  missed: number;
  late: number;
  excused: number;
  marked: number;
}

export interface MissedLessonBrief {
  date: string;
  period: string;
  /** "08:40:00" */
  start_time: string;
  subject: string;
  status: AttendanceStatus;
  minutes_late: number | null;
  reason: string | null;
}

export interface FeeBill {
  id: string;
  number: string;
  description: string;
  date: string | null;
  due_date: string | null;
  total: number;
  paid: number;
  balance: number;
  status: string;
  overdue: boolean;
}

export interface FeeReceipt {
  id: string;
  number: string;
  date: string;
  amount: number;
  method: string | null;
  voided: boolean;
}

export interface ChildFees {
  currency: string;
  billed: number;
  paid: number;
  balance: number;
  overdue: number;
  bills: FeeBill[];
  receipts: FeeReceipt[];
  /** Paid online but not on a bill yet (Phase 10). */
  credit_held: number;
  /** The school takes payments online. */
  pay_online: boolean;
}

export interface ChildTimetable {
  term: string | null;
  class_name: string | null;
  weekdays: number[];
  periods: { id: string; name: string; start_time: string; end_time: string; is_break: boolean }[];
  cells: { weekday: number; period_id: string; subject: string; teacher: string | null; room: string | null }[];
  note: string | null;
}

/** One paper the child writes. */
export interface FamilyExamSitting {
  date: string;
  /** "HH:MM" */
  start_time: string;
  end_time: string;
  subject: string;
  paper: string | null;
  room: string | null;
}

/** A published exam timetable, with the child's own papers only. */
export interface FamilyExamTimetable {
  id: string;
  name: string;
  /** "Term 2, 2026/2027" */
  term: string;
  start_date: string;
  end_date: string;
  sittings: FamilyExamSitting[];
}

export interface TermDates {
  academic_year: string | null;
  terms: DateSpan[];
  closures: DateSpan[];
}

export interface FamilyAnnouncement {
  id: string;
  title: string;
  body: string;
  pinned: boolean;
  published_at: string | null;
  audience_text: string;
}

const MY = `${BASE}/my`;

export const fetchPortalMe = () => apiClient.get<PortalMe>(`${BASE}/me`);
export const fetchOverview = (id: string) =>
  apiClient.get<ChildOverview>(`${MY}/students/${id}/overview`);
export const fetchChildAttendance = (id: string) =>
  apiClient.get<ChildAttendance>(`${MY}/students/${id}/attendance`);
export const fetchChildReports = (id: string) =>
  apiClient.get<ReportBrief[]>(`${MY}/students/${id}/reports`);
export const fetchChildFees = (id: string) => apiClient.get<ChildFees>(`${MY}/students/${id}/fees`);
export const fetchChildTimetable = (id: string) =>
  apiClient.get<ChildTimetable>(`${MY}/students/${id}/timetable`);
export const fetchChildExams = (id: string) =>
  apiClient.get<FamilyExamTimetable[]>(`${MY}/students/${id}/exams`);
export const fetchTermDates = () => apiClient.get<TermDates>(`${MY}/term-dates`);
export const fetchMyAnnouncements = (p: { page?: number; size?: number } = {}) =>
  apiClient.get<Page<FamilyAnnouncement>>(`${MY}/announcements${qs(p)}`);
export const fetchMyAnnouncement = (id: string) =>
  apiClient.get<FamilyAnnouncement>(`${MY}/announcements/${id}`);

export const reportCardPdfPath = (studentId: string, reportId: string) =>
  `${MY}/students/${studentId}/reports/${reportId}/pdf`;
export const billPdfPath = (studentId: string, billId: string) =>
  `${MY}/students/${studentId}/fees/bills/${billId}/pdf`;
export const receiptPdfPath = (studentId: string, receiptId: string) =>
  `${MY}/students/${studentId}/fees/receipts/${receiptId}/pdf`;
export const statementPdfPath = (studentId: string) =>
  `${MY}/students/${studentId}/fees/statement/pdf`;

/** "Kofi", "Kofi and Ama", "Kofi, Ama and Yaw". */
export function joinNames(names: string[]): string {
  if (names.length <= 1) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}
