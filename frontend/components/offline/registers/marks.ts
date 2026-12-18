/**
 * One student's mark as the register's inputs hold it, and the rules a
 * register follows before it is kept on the device. They are the online
 * register's rules (`TakeRegisterContent.tsx`, the server's
 * `attendance/schemas.py`): minutes late only for Late, a whole number from
 * 0 to 600; every student on the roster marked. The server checks them
 * again when the register is sent.
 */

import {
  ATT_LIMITS,
  type AttendanceStatus,
  type SheetLine,
  type StatusCounts,
  countStatuses,
} from "@/lib/attendance";
import type { OfflineLine } from "@/lib/offline/types";

export interface MarkRow {
  student_id: string;
  student_number: string;
  full_name: string;
  /** The student's thumbnail from the school bundle, when they have one. */
  photo?: string;
  /** null: not marked yet (a student the class gained). */
  status: AttendanceStatus | null;
  /** The input's text; "" = none. */
  minutes_late: string;
  /** The browser couldn't read the minutes as a number (letters typed). */
  minutes_bad?: boolean;
  reason: string;
}

export type MarkField = "status" | "minutes_late" | "reason";
export type RowErrors = Record<string, Partial<Record<MarkField, string>>>;

/** A greyed line: a mark kept for a student no longer in the class that day. */
export interface StaleMark {
  student_id: string;
  student_number: string;
  full_name: string;
  status: AttendanceStatus;
  minutes_late: number | null;
  reason: string | null;
}

type MarkSource = Pick<OfflineLine, "status" | "minutes_late" | "reason">;

export function markRow(
  student: { id: string; student_number: string; full_name: string; photo?: string | null },
  line: MarkSource | null | undefined,
  fallback: AttendanceStatus | null = "present",
): MarkRow {
  return {
    student_id: student.id,
    student_number: student.student_number,
    full_name: student.full_name,
    ...(student.photo ? { photo: student.photo } : {}),
    status: line ? line.status : fallback,
    minutes_late:
      line && line.status === "late" && line.minutes_late !== null && line.minutes_late !== undefined
        ? String(line.minutes_late)
        : "",
    reason: line?.reason ?? "",
  };
}

/** A row for a line of the server's register sheet. */
export function sheetRow(line: SheetLine, mark?: MarkSource | null, fallback?: AttendanceStatus | null) {
  return markRow(
    { id: line.student_id, student_number: line.student_number, full_name: line.full_name },
    mark === undefined ? line : mark,
    fallback,
  );
}

export const sameRow = (a: MarkRow, b: MarkRow) =>
  a.status === b.status &&
  (a.status === "late" ? a.minutes_late.trim() : "") ===
    (b.status === "late" ? b.minutes_late.trim() : "") &&
  a.reason.trim() === b.reason.trim();

/** Two marks say the same thing (minutes count only for Late). */
export function sameMark(a: MarkSource, b: MarkSource): boolean {
  return (
    a.status === b.status &&
    (a.status === "late" ? (a.minutes_late ?? null) === (b.minutes_late ?? null) : true) &&
    (a.reason?.trim() || null) === (b.reason?.trim() || null)
  );
}

/** What is kept and sent for one row: minutes only for Late, trimmed reason. */
export function lineOf(row: MarkRow): OfflineLine {
  const minutes = row.minutes_late.trim();
  return {
    student_id: row.student_id,
    status: row.status ?? "present",
    minutes_late: row.status === "late" && minutes !== "" ? Number(minutes) : null,
    reason: row.reason.trim() || null,
  };
}

/** Every problem at once (CB-18), keyed by student. */
export function validateRows(rows: MarkRow[]): RowErrors {
  const errors: RowErrors = {};
  const add = (id: string, field: MarkField, message: string) => {
    errors[id] = { ...errors[id], [field]: message };
  };
  for (const r of rows) {
    if (r.status === null) {
      add(r.student_id, "status", `Mark ${r.full_name} as present, absent, late or excused.`);
    }
    if (r.status === "late") {
      const text = r.minutes_late.trim();
      if (r.minutes_bad) {
        add(r.student_id, "minutes_late", "Minutes late must be a whole number.");
      } else if (text !== "") {
        const n = Number(text);
        if (!Number.isInteger(n)) add(r.student_id, "minutes_late", "Minutes late must be a whole number.");
        else if (n < 0) add(r.student_id, "minutes_late", "Minutes late can't be negative.");
        else if (n > ATT_LIMITS.minutesLate) {
          add(r.student_id, "minutes_late", `Minutes late must be ${ATT_LIMITS.minutesLate} or fewer.`);
        }
      }
    }
    if (r.reason.trim().length > ATT_LIMITS.reason) {
      add(r.student_id, "reason", `Reason must be ${ATT_LIMITS.reason} characters or fewer.`);
    }
  }
  return errors;
}

export function notesError(notes: string): string | undefined {
  return notes.trim().length > ATT_LIMITS.notes
    ? `Notes must be ${ATT_LIMITS.notes} characters or fewer.`
    : undefined;
}

export function countMarks(statuses: (AttendanceStatus | null)[]): StatusCounts {
  const counts = countStatuses(statuses.filter((s): s is AttendanceStatus => s !== null));
  return { ...counts, total: statuses.length };
}
