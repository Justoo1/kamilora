/**
 * The rules a register follows, worked out on the device from the School
 * bundle. They mirror the server (`attendance/services/common.py`): a student
 * is in a class on day D when their enrollment began on or before D and had
 * not ended by D; a register can be taken on a school day in a term of the
 * class's year, not in the future and not in a school closure. The server
 * checks all of it again when the register is sent.
 */

import type { AttendanceMode } from "@/lib/attendance";
import type {
  AttendanceBundle,
  OfflineLesson,
  OfflineLessonRegister,
  OfflinePeriod,
  OfflineStudent,
  SchoolBundle,
} from "./types";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const WEEKDAY_LABELS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

/** Today's date (YYYY-MM-DD) in the company's time zone. */
export function todayIn(timeZone: string, now: Date = new Date()): string {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(now);
  } catch {
    return now.toISOString().slice(0, 10);
  }
}

function parse(day: string): Date {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

export function addDays(day: string, n: number): string {
  const date = parse(day);
  date.setUTCDate(date.getUTCDate() + n);
  return date.toISOString().slice(0, 10);
}

/** 0 = Monday, as the school's settings count. */
export function weekdayOf(day: string): number {
  return (parse(day).getUTCDay() + 6) % 7;
}

/** "14 Jan 2026": the server's wording. Pages pass the company's own date
 *  format (`useSettings().formatDate`) to the message builders below; this is
 *  the fallback when none is given. */
export function fmtDay(day: string): string {
  const date = parse(day);
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()}`;
}

export function studentOrder(a: OfflineStudent, b: OfflineStudent): number {
  return (
    a.last_name.toLowerCase().localeCompare(b.last_name.toLowerCase()) ||
    a.first_name.toLowerCase().localeCompare(b.first_name.toLowerCase()) ||
    a.student_number.localeCompare(b.student_number)
  );
}

/** The students in the class on `day`, by surname. */
export function rosterOn(school: SchoolBundle, classId: string, day: string): OfflineStudent[] {
  const ids = new Set(
    school.enrollments
      .filter(
        (e) =>
          e.class_id === classId &&
          e.enrolled_on <= day &&
          (e.ended_on === null || day < e.ended_on),
      )
      .map((e) => e.student_id),
  );
  return school.students.filter((s) => ids.has(s.id)).sort(studentOrder);
}

export function termOn(school: SchoolBundle, day: string) {
  return school.terms.find((t) => t.start_date <= day && day <= t.end_date) ?? null;
}

export type DayFormat = (day: string) => string;

/** Why no register can be taken on `day`, or null. */
export function dayProblem(
  school: SchoolBundle,
  day: string,
  today: string,
  fmt: DayFormat = fmtDay,
): string | null {
  if (day > today) return `${fmt(day)} is in the future.`;
  if (!termOn(school, day)) {
    return school.year
      ? `${fmt(day)} is not in a term of ${school.year.name}.`
      : `${fmt(day)} is not in a term.`;
  }
  const weekday = weekdayOf(day);
  if (!school.school_days.includes(weekday)) return `${WEEKDAY_LABELS[weekday]} is not a school day.`;
  const closure = school.closures.find((c) => c.start_date <= day && day <= c.end_date);
  if (closure) return `${fmt(day)} is a school closure: ${closure.name}.`;
  return null;
}

export interface RegisterWindow {
  /** Earliest and latest day a register can be taken on this device. */
  from: string;
  to: string;
  /** The day registers were last downloaded, set when the device has to
   *  sync before taking today's register. */
  needsSyncSince: string | null;
}

/**
 * The days this device can take registers for: back to the oldest register
 * it downloaded (it knows whether those days already have one), forward
 * until `days_ahead` after the download.
 */
export function registerWindow(
  school: SchoolBundle,
  attendance: AttendanceBundle,
  deviceToday: string,
): RegisterWindow {
  const from = addDays(attendance.today, -attendance.days_back);
  const limit = addDays(attendance.today, attendance.days_ahead);
  if (deviceToday > limit) {
    return {
      from,
      to: limit,
      needsSyncSince: attendance.today,
    };
  }
  return { from, to: deviceToday < from ? from : deviceToday, needsSyncSince: null };
}

/** Why `day` is outside what this device can take, or null. */
export function windowProblem(
  window: RegisterWindow,
  day: string,
  fmt: DayFormat = fmtDay,
): string | null {
  if (day < window.from) {
    return `Registers before ${fmt(window.from)} aren't kept on this device.`;
  }
  if (day > window.to) {
    return window.needsSyncSince
      ? `This device last downloaded registers on ${fmt(window.needsSyncSince)}. Connect and sync before taking registers for later days.`
      : `${fmt(day)} is in the future.`;
  }
  return null;
}

// ── Lessons ───────────────────────────────────────────────────────────────────
//
// Mirrors `attendance/services/lessons.py` on the server: a class's lessons
// on day D are its timetable slots for the term holding D, on D's weekday, in
// active periods that aren't breaks (`slots_query`, `find_slot`,
// `lessons_of_day`); a register taken for a lesson since taken off the
// timetable still counts, with its own subject and teacher (`day_lessons`).
// The lesson's teacher is the slot's, else its class subject's, unless the
// register was taken for another subject (`Lesson.teacher`). Who is on a
// lesson's register is the class on D, and for an elective only the students
// who take it (`lesson_roster`). Change both together; the server checks it
// all again when a register is sent.

export const BY_LESSON =
  "This school takes attendance by lesson: the day's register comes from each student's first lesson of the day.";
export const ONLY_OWN_LESSONS = "You can only take the register of the lessons you teach.";
export const NO_TEACHER =
  "This lesson has no teacher on the timetable. An Attendance Manager can take its register.";
export const DAILY_MODE =
  "This school takes the register once a day. An Attendance Manager can switch on lesson registers in Attendance → Settings.";
export const NOT_ON_TIMETABLE = "This lesson is no longer on the timetable.";

/** How the school takes attendance; a download from before lesson
 *  registers knows only the daily register. */
export function attendanceMode(attendance: AttendanceBundle): AttendanceMode {
  return attendance.mode ?? "daily";
}

export interface DayLesson {
  classId: string;
  date: string;
  periodId: string;
  /** null: the period is no longer in use (a register kept for it). */
  period: OfflinePeriod | null;
  classSubjectId: string;
  subject: string;
  teacherId: string | null;
  /** The lesson's teacher's name, when the device knows it. */
  teacher: string | null;
  room: string | null;
  isElective: boolean;
  /** On the timetable that day; false for a register whose lesson was taken
   *  off it since. */
  onTimetable: boolean;
  register: OfflineLessonRegister | null;
}

function periodOrder(a: DayLesson, b: DayLesson): number {
  if (!a.period || !b.period) return a.period ? -1 : b.period ? 1 : a.periodId.localeCompare(b.periodId);
  return a.period.sequence - b.period.sequence || a.period.start_time.localeCompare(b.period.start_time);
}

/** The class's timetable slots on `day` (term, weekday, active non-break
 *  periods), by period. */
function slotsOn(school: SchoolBundle, classId: string, day: string): OfflineLesson[] {
  const term = termOn(school, day);
  if (!term) return [];
  const periods = new Map(school.periods.map((p) => [p.id, p]));
  const weekday = weekdayOf(day);
  return school.timetable.filter((s) => {
    const period = periods.get(s.period_id);
    return (
      s.class_id === classId &&
      s.term_id === term.id &&
      s.weekday === weekday &&
      period !== undefined &&
      !period.is_break
    );
  });
}

/** Whether a class subject is an elective, as far as the device knows. */
function electiveSubject(school: SchoolBundle, classSubjectId: string): boolean {
  const slot = school.timetable.find((s) => s.class_subject_id === classSubjectId);
  if (slot) return Boolean(slot.is_elective);
  return (school.electives ?? []).some((e) => e.class_subject_id === classSubjectId);
}

function lessonOf(
  school: SchoolBundle,
  classId: string,
  day: string,
  periodId: string,
  slot: OfflineLesson | null,
  register: OfflineLessonRegister | null,
): DayLesson | null {
  const period = school.periods.find((p) => p.id === periodId) ?? null;
  const cls = school.classes.find((c) => c.id === classId);
  if (register && (!slot || slot.class_subject_id !== register.class_subject_id)) {
    // Taken for a lesson no longer on the timetable, or for another subject:
    // the register keeps its own subject and teacher.
    return {
      classId,
      date: day,
      periodId,
      period,
      classSubjectId: register.class_subject_id,
      subject: register.subject,
      teacherId: register.teacher_id,
      teacher: register.teacher ?? null,
      room: slot ? slot.room || cls?.room || null : (cls?.room ?? null),
      isElective: register.is_elective ?? electiveSubject(school, register.class_subject_id),
      onTimetable: slot !== null,
      register,
    };
  }
  if (!slot || !slot.class_subject_id) return null;
  return {
    classId,
    date: day,
    periodId,
    period,
    classSubjectId: slot.class_subject_id,
    subject: slot.subject,
    teacherId: slot.teacher_id ?? null,
    teacher: slot.teacher_name ?? slot.teacher,
    room: slot.room || cls?.room || null,
    isElective: Boolean(slot.is_elective),
    onTimetable: true,
    register,
  };
}

function lessonRegistersOn(
  attendance: AttendanceBundle | null,
  classId: string,
  day: string,
): OfflineLessonRegister[] {
  return (attendance?.lesson_registers ?? []).filter((r) => r.class_id === classId && r.date === day);
}

/**
 * The class's lessons on `day`, by period: the timetable's (none when no
 * register can be taken that day, as on the server) and every lesson
 * register downloaded for that day.
 */
export function lessonsOn(
  school: SchoolBundle,
  attendance: AttendanceBundle | null,
  classId: string,
  day: string,
  today: string,
): DayLesson[] {
  const registers = new Map(lessonRegistersOn(attendance, classId, day).map((r) => [r.period_id, r]));
  const slots = dayProblem(school, day, today) === null ? slotsOn(school, classId, day) : [];
  const result: DayLesson[] = [];
  const seen = new Set<string>();
  for (const slot of slots) {
    if (seen.has(slot.period_id)) continue;
    seen.add(slot.period_id);
    const lesson = lessonOf(school, classId, day, slot.period_id, slot, registers.get(slot.period_id) ?? null);
    if (lesson) result.push(lesson);
  }
  for (const [periodId, register] of registers) {
    if (seen.has(periodId)) continue;
    const lesson = lessonOf(school, classId, day, periodId, null, register);
    if (lesson) result.push(lesson);
  }
  return result.sort(periodOrder);
}

/** One lesson of the class (the timetable's slot for that period, whatever
 *  the day, or its register), or null when there is neither. */
export function findLesson(
  school: SchoolBundle,
  attendance: AttendanceBundle | null,
  classId: string,
  day: string,
  periodId: string,
): DayLesson | null {
  const slot = slotsOn(school, classId, day).find((s) => s.period_id === periodId) ?? null;
  const register = lessonRegistersOn(attendance, classId, day).find((r) => r.period_id === periodId) ?? null;
  return lessonOf(school, classId, day, periodId, slot, register);
}

/** The students on a lesson's register: the class on `day`, and for an
 *  elective only those who take it. */
export function lessonRoster(
  school: SchoolBundle,
  classId: string,
  day: string,
  lesson: Pick<DayLesson, "classSubjectId" | "isElective">,
): OfflineStudent[] {
  const students = rosterOn(school, classId, day);
  if (!lesson.isElective) return students;
  const takes = new Set(
    (school.electives ?? [])
      .filter((e) => e.class_subject_id === lesson.classSubjectId)
      .map((e) => e.student_id),
  );
  return students.filter((s) => takes.has(s.id));
}

/** Whether the person may take (or correct) this lesson's register, apart
 *  from the create/update verbs: any lesson, or one they teach. The reason
 *  when not, as the server words it. */
export function lessonNotMine(attendance: AttendanceBundle, teacherId: string | null): string | null {
  if (attendance.any_lesson) return null;
  if (teacherId && (attendance.teacher_ids ?? []).includes(teacherId)) return null;
  return teacherId ? ONLY_OWN_LESSONS : NO_TEACHER;
}

/** Whether the lesson is one of the person's own (they are its teacher). */
export function isMyLesson(attendance: AttendanceBundle, teacherId: string | null): boolean {
  return Boolean(teacherId && (attendance.teacher_ids ?? []).includes(teacherId));
}

/** Why no register can be taken for this lesson on this device, beyond the
 *  day itself (`dayProblem`, `windowProblem`), or null. */
export function lessonProblem(
  attendance: AttendanceBundle,
  lesson: DayLesson,
  className: string,
  students: number,
  fmt: DayFormat = fmtDay,
): string | null {
  if (!lesson.onTimetable && !lesson.register) return NOT_ON_TIMETABLE;
  if (students === 0) {
    return lesson.isElective
      ? `Nobody in ${className} takes ${lesson.subject} on ${fmt(lesson.date)}.`
      : `${className} has no students on ${fmt(lesson.date)}.`;
  }
  if (attendanceMode(attendance) === "daily") return DAILY_MODE;
  return null;
}
