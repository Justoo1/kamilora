"use client";

/**
 * A register the server sent back because the class changed: it gained
 * students this device didn't list (they must be marked before it can be
 * sent), and perhaps lost some (left out). The roster is the server's
 * (`change.server.lines`, students in the class that day), with the marks
 * this device kept filled in.
 */

import { useEffect, useState } from "react";

import { PrimaryButton } from "@/components/erp";
import { resolveRegister } from "@/lib/offline/outbox";
import type { AttendanceBundle, LessonChange, RegisterChange, SchoolBundle } from "@/lib/offline/types";
import { toast } from "@/lib/toast";

import { MarkCounts, MarksTable, NotesField } from "./MarksTable";
import {
  lineOf,
  markRow,
  notesError,
  sameRow,
  sheetRow,
  validateRows,
  type MarkRow,
  type RowErrors,
} from "./marks";

function startRows(change: RegisterChange | LessonChange, school: SchoolBundle): MarkRow[] {
  const mine = new Map(change.lines.map((l) => [l.student_id, l]));
  if (change.server) {
    return change.server.lines
      .filter((l) => l.in_class)
      .map((l) => sheetRow(l, mine.get(l.student_id) ?? null, null));
  }
  // No copy of the server's register came back: the device's own marks,
  // and the students it was told are missing.
  const students = new Map(school.students.map((s) => [s.id, s]));
  const known = change.lines.map((l) => {
    const s = students.get(l.student_id);
    return markRow(
      { id: l.student_id, student_number: s?.student_number ?? "", full_name: s?.full_name ?? "" },
      l,
    );
  });
  const missing = (change.missing ?? [])
    .filter((m) => !mine.has(m.student_id))
    .map((m) => markRow({ id: m.student_id, student_number: "", full_name: m.full_name }, null, null));
  return [...known, ...missing];
}

export function RosterResolver({
  entryId,
  change,
  school,
  attendance,
  onDirtyChange,
  onDone,
  notAllowed = null,
}: {
  entryId: string;
  change: RegisterChange | LessonChange;
  school: SchoolBundle;
  attendance: AttendanceBundle;
  onDirtyChange: (dirty: boolean) => void;
  onDone: () => void;
  /** Why this person may not take it (a lesson they don't teach). */
  notAllowed?: string | null;
}) {
  const exists = change.server ? change.server.exists : change.baseExists;
  const mayWrite = (exists ? attendance.can_update : attendance.can_create) && !notAllowed;
  const missing = new Set((change.missing ?? []).map((m) => m.student_id));
  const mine = new Set(change.lines.map((l) => l.student_id));

  const [start] = useState(() => startRows(change, school));
  const [rows, setRows] = useState(start);
  const [notes, setNotes] = useState(change.notes ?? "");
  const [errors, setErrors] = useState<RowErrors>({});
  const [notesErr, setNotesErr] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const dirty =
    notes.trim() !== (change.notes ?? "").trim() || rows.some((r, i) => !sameRow(r, start[i]));
  useEffect(() => {
    onDirtyChange(dirty);
  }, [dirty, onDirtyChange]);

  const unmarked = rows.filter((r) => r.status === null).length;

  const setRow = (studentId: string, patch: Partial<MarkRow>) => {
    setRows((prev) => prev.map((r) => (r.student_id === studentId ? { ...r, ...patch } : r)));
    setErrors((prev) => {
      if (!prev[studentId]) return prev;
      const next = { ...prev };
      delete next[studentId];
      return next;
    });
    setError(null);
  };

  const send = async () => {
    const rowErrors = validateRows(rows);
    const nErr = notesError(notes);
    setErrors(rowErrors);
    setNotesErr(nErr);
    setError(null);
    if (Object.keys(rowErrors).length > 0 || nErr) return;
    setBusy(true);
    try {
      await resolveRegister(entryId, rows.map(lineOf), notes.trim() || null);
      onDirtyChange(false);
      toast("Saved on this device");
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't save the register on this device.");
    } finally {
      setBusy(false);
    }
  };

  const whyNot = notAllowed
    ? notAllowed
    : !mayWrite
    ? exists
      ? "You can view this register but not change it."
      : "You can view registers but not take them."
    : busy
      ? "Saving…"
      : undefined;

  return (
    <div className="space-y-4 px-6 py-4">
      <div
        role="alert"
        className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
      >
        <p className="font-medium">The class has changed</p>
        {change.problem && <p className="mt-1">{change.problem}</p>}
        {(change.missing ?? []).length > 0 && (
          <p className="mt-1">
            Mark {(change.missing ?? []).length === 1 ? "the new student" : "the new students"} before
            sending: {(change.missing ?? []).map((m) => m.full_name).join(", ")}.
          </p>
        )}
        {(change.dropped ?? []).length > 0 && (
          <p className="mt-1">
            No longer in the class that day, so left out: {(change.dropped ?? []).join(", ")}.
          </p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <MarkCounts rows={rows} />
        {unmarked > 0 && (
          <span className="text-sm text-amber-700 dark:text-amber-400">{unmarked} not marked yet</span>
        )}
        <div className="ml-auto">
          <PrimaryButton onClick={send} disabled={whyNot !== undefined} title={whyNot}>
            {busy ? "Saving…" : "Send with these marks"}
          </PrimaryButton>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
        >
          {error}
        </div>
      )}

      <MarksTable
        rows={rows}
        errors={errors}
        editable={mayWrite && !busy}
        onChange={setRow}
        note={(r) =>
          missing.has(r.student_id) || !mine.has(r.student_id) ? (
            <span className="text-xs font-medium text-amber-700 dark:text-amber-400">
              New in this class: mark before sending
            </span>
          ) : null
        }
        emptyText="There are no students in this class on this day."
      />

      <NotesField
        value={notes}
        editable={mayWrite && !busy}
        error={notesErr}
        onChange={(v) => {
          setNotes(v);
          setNotesErr(undefined);
        }}
      />
    </div>
  );
}
