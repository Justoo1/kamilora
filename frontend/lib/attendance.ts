/**
 * Attendance data layer: a class's register for a day (the "sheet"), the
 * register list, the day's board and the class and student summaries.
 * Mirrors `backend/app/api/v1/attendance/schemas.py`.
 *
 * Rate everywhere = (present + late) / marked × 100, 1 dp, null when nothing
 * has been marked; `formatRate` is the one way to show it.
 */

import { apiClient } from "@/lib/api-client";
import type { BulkDeleteResult, Page, Ref } from "@/lib/school";

export type { BulkDeleteFailure, BulkDeleteResult, Page, Ref } from "@/lib/school";

const BASE = "/attendance";

/** Query string from an object, dropping empty values. */
function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

/** The Chatter model of a register (its audit trail). */
export const REGISTER_RES_MODEL = "att_registers";

/** Column lengths and bounds, for `maxLength`/`max` on inputs (CB-07, CB-10). */
export const ATT_LIMITS = {
  reason: 255,
  notes: 500,
  minutesLate: 600,
  search: 200,
} as const;

// ── Vocabulary ────────────────────────────────────────────────────────────────

export type AttendanceStatus = "present" | "absent" | "late" | "excused";

/** In the order the register shows them. */
export const ATTENDANCE_STATUSES: AttendanceStatus[] = ["present", "absent", "late", "excused"];

export const ATTENDANCE_STATUS_LABELS: Record<AttendanceStatus, string> = {
  present: "Present",
  absent: "Absent",
  late: "Late",
  excused: "Excused",
};

export const ATTENDANCE_STATUS_TONE: Record<AttendanceStatus, "good" | "warn" | "info" | "neutral"> =
  {
    present: "good",
    absent: "warn",
    late: "info",
    excused: "neutral",
  };

/** "92.5%", or "—" when nobody has been marked yet. */
export function formatRate(rate: number | null | undefined): string {
  if (rate === null || rate === undefined || Number.isNaN(rate)) return "—";
  return `${rate.toFixed(1)}%`;
}

export interface StatusCounts {
  present: number;
  absent: number;
  late: number;
  excused: number;
  /** Students marked: the sum of the four. */
  total: number;
}

export const ZERO_COUNTS: StatusCounts = { present: 0, absent: 0, late: 0, excused: 0, total: 0 };

/** Counts of a set of marks, as the register shows them while being taken. */
export function countStatuses(statuses: AttendanceStatus[]): StatusCounts {
  const counts = { ...ZERO_COUNTS };
  for (const s of statuses) counts[s] += 1;
  counts.total = statuses.length;
  return counts;
}

// ── The sheet: one class, one day ─────────────────────────────────────────────

export interface SheetLine {
  student_id: string;
  student_number: string;
  full_name: string;
  /** The School photo's version; null or absent = no photo. */
  photo_version?: string | null;
  status: AttendanceStatus;
  minutes_late: number | null;
  reason: string | null;
  /** False for a new sheet's default mark: not saved yet. */
  recorded: boolean;
  /** False for a saved mark of a student no longer in the class that day:
   *  shown greyed, never sent (the next save drops it). */
  in_class: boolean;
  /** When this absence was emailed to the student's guardians (once). */
  guardian_notified_at?: string | null;
}

export interface Sheet {
  id: string | null;
  exists: boolean;
  class_id: string;
  class_name: string;
  academic_year: Ref;
  date: string;
  weekday: string;
  term: Ref | null;
  can_take: boolean;
  why_not: string | null;
  notes: string | null;
  taken_by: Ref | null;
  taken_at: string | null;
  updated_at: string | null;
  counts: StatusCounts;
  lines: SheetLine[];
  /** "Absence notices to guardians" emails are switched on. */
  absence_notices_enabled?: boolean;
  /** On a save's response only: emails queued by that save, and for how
   *  many students. */
  notices_sent?: number;
  notices_students?: number;
}

export interface SheetLineInput {
  student_id: string;
  status: AttendanceStatus;
  minutes_late?: number | null;
  reason?: string | null;
}

export interface SheetSaveInput {
  notes?: string | null;
  lines: SheetLineInput[];
}

export const fetchSheet = (classId: string, date?: string) =>
  apiClient.get<Sheet>(`${BASE}/sheet${qs({ class_id: classId, date })}`);
/** Take the register (needs `create`) or correct it (needs `update`). */
export const saveSheet = (classId: string, date: string, body: SheetSaveInput) =>
  apiClient.put<Sheet>(`${BASE}/sheet${qs({ class_id: classId, date })}`, body);

// ── Registers ─────────────────────────────────────────────────────────────────

export interface RegisterListItem {
  id: string;
  class_id: string;
  class_name: string;
  academic_year: string;
  date: string;
  term_id: string;
  term_name: string;
  present: number;
  absent: number;
  late: number;
  excused: number;
  total: number;
  taken_by: Ref | null;
  taken_at: string;
}

export interface RegisterListParams {
  q?: string;
  class_id?: string;
  term_id?: string;
  academic_year_id?: string;
  date_from?: string;
  date_to?: string;
  /** date, class, term, present, absent, late, excused, total, taken_by, taken_at; "-" = desc. */
  sort?: string;
  page?: number;
  size?: number;
}

export const fetchRegisters = (p: RegisterListParams) =>
  apiClient.get<Page<RegisterListItem>>(`${BASE}/registers${qs(p)}`);
export const deleteRegister = (id: string) => apiClient.delete<void>(`${BASE}/registers/${id}`);
export const bulkDeleteRegisters = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/registers/bulk-delete`, { ids });

// ── The day's board ───────────────────────────────────────────────────────────

export interface DayClass {
  class_id: string;
  class_name: string;
  grade_level: string;
  student_count: number;
  taken: boolean;
  register_id: string | null;
  counts: StatusCounts;
  taken_by: Ref | null;
  taken_at: string | null;
}

export interface DayAbsence {
  register_id: string;
  student_id: string;
  student_number: string;
  full_name: string;
  class_id: string;
  class_name: string;
  status: AttendanceStatus;
  minutes_late: number | null;
  reason: string | null;
}

export interface DayBoard {
  date: string;
  weekday: string;
  academic_year: Ref | null;
  term: Ref | null;
  is_school_day: boolean;
  why_not: string | null;
  classes_total: number;
  classes_taken: number;
  counts: StatusCounts;
  classes: DayClass[];
  absences: DayAbsence[];
  /** The school is closed that day (a school closure): no registers. */
  closure: { id: string; name: string; start_date: string; end_date: string } | null;
}

export const fetchDayBoard = (date?: string) =>
  apiClient.get<DayBoard>(`${BASE}/day${qs({ date })}`);

// ── Summaries ─────────────────────────────────────────────────────────────────

export interface TermRef {
  id: string;
  name: string;
  start_date: string;
  end_date: string;
}

export interface ClassSummaryStudent {
  student_id: string;
  student_number: string;
  full_name: string;
  present: number;
  absent: number;
  late: number;
  excused: number;
  marked: number;
  rate: number | null;
  /** Still in the class at the end of the term (or today, mid-term). */
  in_class: boolean;
}

export interface ClassSummary {
  class_id: string;
  class_name: string;
  academic_year: Ref;
  term: TermRef;
  terms: TermRef[];
  registers_taken: number;
  counts: StatusCounts;
  rate: number | null;
  students: ClassSummaryStudent[];
}

export interface ClassSummaryParams {
  class_id: string;
  /** Defaults to the running term, else the last one started. */
  term_id?: string;
  /** name (default), rate, absent; "-" = desc. */
  sort?: string;
}

export const fetchClassSummary = (p: ClassSummaryParams) =>
  apiClient.get<ClassSummary>(`${BASE}/summary/class${qs(p)}`);

/** The class summary as a PDF, for opening in a new tab. */
export const fetchClassSummaryPdf = (p: ClassSummaryParams, inline = true) =>
  apiClient.getBlob(`${BASE}/reports/class-summary/pdf${qs({ ...p, inline })}`);

export interface StudentTermSummary {
  term: TermRef;
  counts: StatusCounts;
  rate: number | null;
}

export interface StudentDay {
  register_id: string;
  date: string;
  class_id: string;
  class_name: string;
  status: AttendanceStatus;
  minutes_late: number | null;
  reason: string | null;
}

export interface StudentSummary {
  student_id: string;
  student_number: string;
  full_name: string;
  academic_year: Ref;
  terms: StudentTermSummary[];
  counts: StatusCounts;
  rate: number | null;
  /** Days not marked present, newest first. */
  days: StudentDay[];
}

export const fetchStudentSummary = (p: { student_id: string; academic_year_id?: string }) =>
  apiClient.get<StudentSummary>(`${BASE}/summary/student${qs(p)}`);

/** Where the take page for a class and day is. */
export const takeHref = (classId: string, date: string) =>
  `/attendance/take${qs({ class_id: classId, date })}`;
