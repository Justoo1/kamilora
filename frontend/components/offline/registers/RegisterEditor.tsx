"use client";

/**
 * Take or correct one class's register on the device, for the day or for one
 * lesson.
 *
 * The roster is the class on that day as the device knows it (`rosterOn`),
 * or a lesson's (`lessonRoster`: an elective lists only who takes it).
 * The marks start from the register already saved on this device and not
 * sent, else the downloaded register, else everyone Present. A student on
 * the roster with no mark yet starts Present ("Not on the saved register
 * yet"); a mark for a student no longer in the class that day is shown
 * greyed and left off what is kept, as the online register does.
 *
 * As online, a register nothing was saved for can be saved untouched (an
 * all-present class is a register too); otherwise Save waits for a change.
 */

import { useEffect, useState } from "react";

import { GhostButton, PrimaryButton } from "@/components/erp";
import { saveRegister, type RegisterInput } from "@/lib/offline/outbox";
import { rosterOn } from "@/lib/offline/roster";
import type {
  AttendanceBundle,
  OfflineClass,
  OfflineLine,
  OfflineStudent,
  RegisterChange,
  SchoolBundle,
} from "@/lib/offline/types";
import { toast } from "@/lib/toast";

import { MarkCounts, MarksTable, NotesField } from "./MarksTable";
import {
  lineOf,
  markRow,
  notesError,
  sameRow,
  validateRows,
  type MarkRow,
  type RowErrors,
  type StaleMark,
} from "./marks";

interface Start {
  rows: MarkRow[];
  notes: string;
  stale: StaleMark[];
  /** Roster students the saved or queued marks don't list yet. */
  unrecorded: Set<string>;
  /** Nothing saved or queued: a new register. */
  fresh: boolean;
}

function startFrom(
  school: SchoolBundle,
  roster: OfflineStudent[],
  source: { lines: OfflineLine[]; notes: string | null } | null,
): Start {
  const marks = new Map((source?.lines ?? []).map((l) => [l.student_id, l]));
  const onRoster = new Set(roster.map((s) => s.id));
  const students = new Map(school.students.map((s) => [s.id, s]));
  return {
    rows: roster.map((s) => markRow(s, marks.get(s.id))),
    notes: source?.notes ?? "",
    stale: (source?.lines ?? [])
      .filter((l) => !onRoster.has(l.student_id))
      .map((l) => {
        const s = students.get(l.student_id);
        return {
          student_id: l.student_id,
          student_number: s?.student_number ?? "",
          full_name: s?.full_name ?? "A student no longer on this device",
          status: l.status,
          minutes_late: l.minutes_late,
          reason: l.reason,
        };
      }),
    unrecorded: new Set(source ? roster.filter((s) => !marks.has(s.id)).map((s) => s.id) : []),
    fresh: source === null,
  };
}

export function RegisterEditor({
  school,
  attendance,
  cls,
  date,
  saved,
  queued,
  problem,
  onDirtyChange,
  students,
  keep = saveRegister,
  notAllowed = null,
  emptyText,
}: {
  school: SchoolBundle;
  attendance: AttendanceBundle;
  cls: OfflineClass;
  date: string;
  saved: { lines: OfflineLine[]; notes: string | null; updated_at: string | null } | null;
  queued: { state: string; change: Pick<RegisterChange, "lines" | "notes" | "baseExists"> } | null;
  /** Why no register can be taken that day on this device. */
  problem: string | null;
  onDirtyChange: (dirty: boolean) => void;
  /** Who is on the register; the class on that day when not given. */
  students?: OfflineStudent[];
  /** Keeps the register on the device (a day's when not given). */
  keep?: (input: RegisterInput) => Promise<unknown>;
  /** Why this person may not take this register even with the access to
   *  take registers (a lesson they don't teach). */
  notAllowed?: string | null;
  emptyText?: string;
}) {
  const exists = queued ? queued.change.baseExists : saved !== null;
  const mayWrite = (exists ? attendance.can_update : attendance.can_create) && !notAllowed;
  const editable = mayWrite && !problem;

  const [start] = useState(() =>
    startFrom(school, students ?? rosterOn(school, cls.id, date), queued ? queued.change : saved),
  );
  const [baseline, setBaseline] = useState({ rows: start.rows, notes: start.notes });
  const [rows, setRows] = useState(start.rows);
  const [notes, setNotes] = useState(start.notes);
  const [errors, setErrors] = useState<RowErrors>({});
  const [notesErr, setNotesErr] = useState<string | undefined>();
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [keptOnce, setKeptOnce] = useState(false);

  const changed =
    notes.trim() !== baseline.notes.trim() || rows.some((r, i) => !sameRow(r, baseline.rows[i]));
  // Marks shown but not kept yet: a new register's defaults, a student the
  // saved marks don't list, a student who left (to drop); or a register the
  // server refused, which is kept again to be sent again.
  const pending =
    !keptOnce &&
    (start.fresh ||
      start.unrecorded.size > 0 ||
      start.stale.length > 0 ||
      queued?.state === "refused");

  useEffect(() => {
    onDirtyChange(changed);
  }, [changed, onDirtyChange]);

  const setRow = (studentId: string, patch: Partial<MarkRow>) => {
    setRows((prev) => prev.map((r) => (r.student_id === studentId ? { ...r, ...patch } : r)));
    setErrors((prev) => {
      if (!prev[studentId]) return prev;
      const next = { ...prev };
      delete next[studentId];
      return next;
    });
    setSaveError(null);
  };

  const allPresent = rows.every((r) => r.status === "present" && !r.reason.trim());
  const markAllPresent = () => {
    setRows((prev) =>
      prev.map((r) => ({ ...r, status: "present", minutes_late: "", minutes_bad: false, reason: "" })),
    );
    setErrors({});
  };

  const discardChanges = () => {
    setRows(baseline.rows);
    setNotes(baseline.notes);
    setErrors({});
    setNotesErr(undefined);
    setSaveError(null);
  };

  const save = async () => {
    const rowErrors = validateRows(rows);
    const nErr = notesError(notes);
    setErrors(rowErrors);
    setNotesErr(nErr);
    setSaveError(null);
    if (Object.keys(rowErrors).length > 0 || nErr) return;
    setSaving(true);
    try {
      await keep({
        classId: cls.id,
        className: cls.name,
        date,
        lines: rows.map(lineOf),
        notes: notes.trim() || null,
        // What the device knows is saved on the server; an entry already
        // queued keeps the base it started from.
        baseExists: saved !== null,
        baseUpdatedAt: saved?.updated_at ?? null,
      });
      setBaseline({ rows, notes });
      setKeptOnce(true);
      toast("Saved on this device");
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Couldn't save the register on this device.");
    } finally {
      setSaving(false);
    }
  };

  const whyDisabled =
    problem ??
    notAllowed ??
    (!mayWrite
      ? exists
        ? "You can view this register but not change it."
        : "You can view registers but not take them."
      : saving
        ? "Saving…"
        : !changed && !pending
          ? "Nothing has changed yet"
          : undefined);

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-6 pt-4">
        <MarkCounts rows={rows} />
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {editable && (
            <>
              <GhostButton
                onClick={markAllPresent}
                disabled={rows.length === 0 || allPresent}
                title={
                  rows.length === 0
                    ? "There are no students on this register"
                    : allPresent
                      ? "Everyone is already marked present"
                      : undefined
                }
              >
                Mark all present
              </GhostButton>
              <GhostButton
                onClick={discardChanges}
                disabled={!changed}
                title={!changed ? "Nothing has changed yet" : undefined}
              >
                Discard changes
              </GhostButton>
            </>
          )}
          <PrimaryButton onClick={save} disabled={whyDisabled !== undefined} title={whyDisabled}>
            {saving ? "Saving…" : "Save on this device"}
          </PrimaryButton>
        </div>
      </div>

      {notAllowed && !problem && (
        <p className="mx-6 mt-4 text-sm text-muted-foreground" data-testid="not-allowed">
          {notAllowed}
        </p>
      )}
      {mayWrite === false && !notAllowed && !problem && (
        <p className="mx-6 mt-4 text-sm text-muted-foreground">
          {exists
            ? "You can view this register but not change it."
            : "This register hasn't been taken, and you can view registers but not take them."}
        </p>
      )}
      {saveError && (
        <div
          role="alert"
          className="mx-6 mt-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
        >
          {saveError}
        </div>
      )}

      <div className="px-6 py-4">
        <MarksTable
          rows={rows}
          errors={errors}
          editable={editable}
          onChange={setRow}
          stale={start.stale}
          note={(r) =>
            start.unrecorded.has(r.student_id) ? (
              <span className="text-xs text-muted-foreground">Not on the saved register yet</span>
            ) : null
          }
          emptyText={emptyText ?? `There are no students in ${cls.name} on this day.`}
        />
      </div>

      <div className="px-6 pb-6">
        <NotesField
          value={notes}
          editable={editable}
          error={notesErr}
          onChange={(v) => {
            setNotes(v);
            setNotesErr(undefined);
          }}
        />
      </div>
    </div>
  );
}
