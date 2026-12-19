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
  /** How the school takes attendance; in "lesson" mode the register is
   *  worked out from the day's lessons (`from_lessons`) and read-only. */
  mode?: AttendanceMode;
  from_lessons?: boolean;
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
  /** Worked out from the day's lesson registers. */
  from_lessons?: boolean;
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
  mode?: AttendanceMode;
  /** Lessons on the timetable that day, and how many have a register. */
  lessons_total?: number;
  lessons_taken?: number;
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
  /** Lesson registers are in use (the mode isn't daily, or there are some). */
  lessons_in_use?: boolean;
  lesson_subjects?: LessonSubjectCounts[];
  /** Lessons not marked present this year, newest first. */
  missed_lessons?: MissedLesson[];
}

export const fetchStudentSummary = (p: { student_id: string; academic_year_id?: string }) =>
  apiClient.get<StudentSummary>(`${BASE}/summary/student${qs(p)}`);

/** Where the take page for a class and day is. */
export const takeHref = (classId: string, date: string) =>
  `/attendance/take${qs({ class_id: classId, date })}`;

// ── Settings: how the school takes the register (Phase 13) ───────────────────

export type AttendanceMode = "daily" | "lesson" | "both";

export const ATTENDANCE_MODES: AttendanceMode[] = ["daily", "lesson", "both"];

/** The words the settings page and the audit trail use (the backend's
 *  `AttSettings.__chatter_labels__`). */
export const ATTENDANCE_MODE_LABELS: Record<AttendanceMode, string> = {
  daily: "Once a day",
  lesson: "By lesson",
  both: "Once a day and by lesson",
};

export const ATTENDANCE_MODE_HELP: Record<AttendanceMode, string> = {
  daily: "One register per class each school day, as before.",
  lesson:
    "A register for every lesson, taken by its teacher. Each student's mark for the day comes from their first lesson of the day, so today's board, summaries, the portal and absence emails carry on as before.",
  both: "The day's register is taken by hand as now, and every lesson has its own register beside it.",
};

/** The Chatter model of the settings row (its history). */
export const SETTINGS_RES_MODEL = "att_settings";

export interface AttendanceSettings {
  id: string;
  mode: AttendanceMode;
}

export const fetchAttendanceSettings = () =>
  apiClient.get<AttendanceSettings>(`${BASE}/settings`);
export const saveAttendanceSettings = (body: { mode: AttendanceMode }) =>
  apiClient.put<AttendanceSettings>(`${BASE}/settings`, body);

// ── Lessons ──────────────────────────────────────────────────────────────────

/** The Chatter model of a lesson register (its audit trail). */
export const LESSON_REGISTER_RES_MODEL = "att_lesson_registers";

export interface PeriodRef {
  id: string;
  name: string;
  sequence: number;
  /** "08:40:00" */
  start_time: string;
  end_time: string;
}

/** "08:40–09:20" */
export function periodTimes(p: Pick<PeriodRef, "start_time" | "end_time">): string {
  return `${p.start_time.slice(0, 5)}–${p.end_time.slice(0, 5)}`;
}

export interface LessonSheet {
  id: string | null;
  exists: boolean;
  class_id: string;
  class_name: string;
  academic_year: Ref;
  date: string;
  weekday: string;
  term: Ref | null;
  period: PeriodRef;
  class_subject_id: string;
  subject: string;
  /** An elective lists only the students who take it. */
  is_elective: boolean;
  teacher: Ref | null;
  room: string | null;
  /** The signed-in user may take or correct it (their lesson, or any lesson
   *  for a Manager); `why_not_mine` says why not. */
  may_take: boolean;
  why_not_mine: string | null;
  can_take: boolean;
  why_not: string | null;
  notes: string | null;
  taken_by: Ref | null;
  taken_at: string | null;
  updated_at: string | null;
  counts: StatusCounts;
  lines: SheetLine[];
  mode: AttendanceMode;
  /** "Skipped lessons to guardians" emails are switched on. */
  skip_notices_enabled: boolean;
  notices_sent?: number;
  notices_students?: number;
  dropped?: string[];
}

export interface LessonSaveInput extends SheetSaveInput {
  base_exists?: boolean;
  base_updated_at?: string | null;
  recorded_at?: string;
}

export const fetchLessonSheet = (classId: string, periodId: string, date: string) =>
  apiClient.get<LessonSheet>(
    `${BASE}/lesson-sheet${qs({ class_id: classId, period_id: periodId, date })}`,
  );
/** Take a lesson's register (`create`) or correct it (`update`). */
export const saveLessonSheet = (
  classId: string,
  periodId: string,
  date: string,
  body: LessonSaveInput,
) =>
  apiClient.put<LessonSheet>(
    `${BASE}/lesson-sheet${qs({ class_id: classId, period_id: periodId, date })}`,
    body,
  );

export interface DayLesson {
  class_id: string;
  class_name: string;
  grade_level: string | null;
  period: PeriodRef;
  class_subject_id: string;
  subject: string;
  teacher: Ref | null;
  room: string | null;
  /** The signed-in user teaches it. */
  mine: boolean;
  taken: boolean;
  register_id: string | null;
  counts: StatusCounts;
  taken_by: Ref | null;
  taken_at: string | null;
}

export interface LessonDay {
  date: string;
  weekday: string;
  mode: AttendanceMode;
  is_school_day: boolean;
  why_not: string | null;
  /** The signed-in user teaches some class ("Mine" is offered). */
  has_mine: boolean;
  /** Every lesson that day and how many are taken, before filters. */
  lessons_total: number;
  lessons_taken: number;
  items: DayLesson[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface LessonDayParams {
  date?: string;
  mine?: boolean;
  class_id?: string;
  /** true = taken, false = not taken yet. */
  taken?: boolean;
  q?: string;
  /** period (default), class, subject, teacher, taken; "-" = desc. */
  sort?: string;
  page?: number;
  size?: number;
}

export const fetchDayLessons = (p: LessonDayParams) =>
  apiClient.get<LessonDay>(`${BASE}/lessons${qs(p)}`);

export interface LessonRegisterListItem {
  id: string;
  class_id: string;
  class_name: string;
  academic_year: string;
  date: string;
  period: PeriodRef;
  subject: string;
  teacher: Ref | null;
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

export interface LessonRegisterListParams {
  q?: string;
  class_id?: string;
  term_id?: string;
  academic_year_id?: string;
  teacher_id?: string;
  date_from?: string;
  date_to?: string;
  /** date, period, class, subject, teacher, term, present, absent, late, excused, total, taken_by, taken_at. */
  sort?: string;
  page?: number;
  size?: number;
}

export const fetchLessonRegisters = (p: LessonRegisterListParams) =>
  apiClient.get<Page<LessonRegisterListItem>>(`${BASE}/lesson-registers${qs(p)}`);
export const deleteLessonRegister = (id: string) =>
  apiClient.delete<void>(`${BASE}/lesson-registers/${id}`);
export const bulkDeleteLessonRegisters = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/lesson-registers/bulk-delete`, { ids });

/** Where the take page for a lesson is. */
export const lessonHref = (classId: string, periodId: string, date: string) =>
  `/attendance/lessons/take${qs({ class_id: classId, period_id: periodId, date })}`;

// ── Lesson reports ───────────────────────────────────────────────────────────

export interface LessonsMissedSubject {
  class_subject_id: string;
  subject: string;
  is_elective: boolean;
  /** Lesson registers taken for the subject in the term. */
  registers: number;
}

export interface LessonsMissedStudent {
  student_id: string;
  student_number: string;
  full_name: string;
  /** One cell per subject, in `subjects` order. */
  subjects: StatusCounts[];
  counts: StatusCounts;
  rate: number | null;
  in_class: boolean;
}

export interface LessonsMissed {
  class_id: string;
  class_name: string;
  academic_year: Ref;
  term: TermRef;
  terms: TermRef[];
  registers_taken: number;
  subjects: LessonsMissedSubject[];
  students: LessonsMissedStudent[];
  counts: StatusCounts;
  rate: number | null;
}

export interface LessonsMissedParams {
  class_id: string;
  term_id?: string;
  /** name (default), rate, absent; "-" = desc. */
  sort?: string;
}

export const fetchLessonsMissed = (p: LessonsMissedParams) =>
  apiClient.get<LessonsMissed>(`${BASE}/reports/lessons-missed${qs(p)}`);
export const fetchLessonsMissedPdf = (p: LessonsMissedParams, inline = true) =>
  apiClient.getBlob(`${BASE}/reports/lessons-missed/pdf${qs({ ...p, inline })}`);

export interface UnmarkedLesson {
  date: string;
  weekday: string;
  class_id: string;
  class_name: string;
  period: PeriodRef;
  subject: string;
  teacher: Ref | null;
}

export interface UnmarkedLessons {
  date_from: string;
  date_to: string;
  /** Lessons that should have a register by now, and how many have none. */
  expected: number;
  unmarked_total: number;
  items: UnmarkedLesson[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface UnmarkedLessonsParams {
  date_from?: string;
  date_to?: string;
  teacher_id?: string;
  class_id?: string;
  q?: string;
  /** date (default), class, period, subject, teacher; "-" = desc. */
  sort?: string;
  page?: number;
  size?: number;
}

export const fetchUnmarkedLessons = (p: UnmarkedLessonsParams) =>
  apiClient.get<UnmarkedLessons>(`${BASE}/reports/unmarked-lessons${qs(p)}`);

/** The longest span the unmarked-lessons report takes at once (the API's). */
export const MAX_UNMARKED_DAYS = 120;

// ── A student's lessons ──────────────────────────────────────────────────────

export interface LessonSubjectCounts {
  class_subject_id: string | null;
  subject: string;
  counts: StatusCounts;
  rate: number | null;
}

export interface MissedLesson {
  register_id: string;
  class_id: string;
  period_id: string;
  date: string;
  period: string;
  start_time: string;
  subject: string;
  class_name: string;
  status: AttendanceStatus;
  minutes_late: number | null;
  reason: string | null;
}
