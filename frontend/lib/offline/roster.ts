/**
 * The rules a register follows, worked out on the device from the School
 * bundle. They mirror the server (`attendance/services/common.py`): a student
 * is in a class on day D when their enrollment began on or before D and had
 * not ended by D; a register can be taken on a school day in a term of the
 * class's year, not in the future and not in a school closure. The server
 * checks all of it again when the register is sent.
 */

import type { AttendanceBundle, OfflineStudent, SchoolBundle } from "./types";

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
