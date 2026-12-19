"use client";

/**
 * A register the server sent back because somebody else saved it after this
 * device took its copy. Student by student, the device's mark ("Yours") and
 * the saved one ("Saved by someone else"); the person keeps one of the two
 * for each student, and for the notes, and the result is sent against the
 * server's copy. "Use theirs" drops the device's register instead.
 */

import { useEffect, useState } from "react";

import { GhostButton, PrimaryButton } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { useSettings } from "@/context/settings-context";
import { ATTENDANCE_STATUS_LABELS, type LessonSheet, type Sheet, type SheetLine } from "@/lib/attendance";
import { discardEntry, resolveRegister } from "@/lib/offline/outbox";
import type {
  AttendanceBundle,
  LessonChange,
  OfflineLine,
  RegisterChange,
  SchoolBundle,
} from "@/lib/offline/types";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

import { sameMark } from "./marks";

type Side = "mine" | "theirs";

function markText(l: Pick<OfflineLine, "status" | "minutes_late" | "reason">): string {
  const status =
    l.status === "late" && l.minutes_late !== null
      ? `${ATTENDANCE_STATUS_LABELS.late} (${l.minutes_late} min)`
      : ATTENDANCE_STATUS_LABELS[l.status];
  return l.reason ? `${status} · ${l.reason}` : status;
}

const lineOfSheet = (l: SheetLine): OfflineLine => ({
  student_id: l.student_id,
  status: l.status,
  minutes_late: l.status === "late" ? l.minutes_late : null,
  reason: l.reason,
});

function Choice({
  name,
  label,
  value,
  onChange,
  disabled,
}: {
  name: string;
  label: string;
  value: Side;
  onChange: (pick: Side) => void;
  disabled?: boolean;
}) {
  return (
    <div role="radiogroup" aria-label={`Keep for ${label}`} className="flex flex-wrap gap-3 text-sm">
      {(["mine", "theirs"] as const).map((p) => (
        <label key={p} className="flex items-center gap-1.5">
          <input
            type="radio"
            name={name}
            checked={value === p}
            disabled={disabled}
            onChange={() => onChange(p)}
            aria-label={`${p === "mine" ? "Yours" : "Theirs"} for ${label}`}
            className="size-3.5 accent-[hsl(var(--primary))]"
          />
          {p === "mine" ? "Yours" : "Theirs"}
        </label>
      ))}
    </div>
  );
}

export function ConflictResolver<S extends Sheet | LessonSheet>({
  entryId,
  change,
  server,
  school,
  attendance,
  onDirtyChange,
  onDone,
  keepTheirs: keepServerCopy,
  notAllowed = null,
}: {
  entryId: string;
  change: RegisterChange | LessonChange;
  server: S;
  school: SchoolBundle;
  attendance: AttendanceBundle;
  onDirtyChange: (dirty: boolean) => void;
  onDone: () => void;
  /** Keep the server's copy in the device's download ("Use theirs"). */
  keepTheirs: (server: S) => Promise<void>;
  /** Why this person may not correct it (a lesson they don't teach). */
  notAllowed?: string | null;
}) {
  const { formatDateTime } = useSettings();
  const mayWrite = (server.exists ? attendance.can_update : attendance.can_create) && !notAllowed;

  const theirs = server.lines.filter((l) => l.in_class);
  const mine = new Map(change.lines.map((l) => [l.student_id, l]));
  const rows = theirs.map((t) => {
    const m = mine.get(t.student_id) ?? null;
    return { t, m, differs: !m || !sameMark(m, t) };
  });
  const inServer = new Set(theirs.map((t) => t.student_id));
  const names = new Map(school.students.map((s) => [s.id, s.full_name]));
  const leftOut = change.lines
    .filter((l) => !inServer.has(l.student_id))
    .map((l) => names.get(l.student_id) ?? "A student no longer on this device");
  const myNotes = change.notes ?? "";
  const theirNotes = server.notes ?? "";
  const notesDiffer = myNotes.trim() !== theirNotes.trim();
  const differing = rows.filter((r) => r.differs).length;

  const [picks, setPicks] = useState<Record<string, Side>>({});
  const [notesPick, setNotesPick] = useState<Side>("mine");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmTheirs, setConfirmTheirs] = useState(false);
  const [theirsError, setTheirsError] = useState<string | null>(null);

  const pickOf = (id: string, m: OfflineLine | null): Side => (m ? (picks[id] ?? "mine") : "theirs");
  const dirty = Object.values(picks).some((p) => p !== "mine") || notesPick !== "mine";
  useEffect(() => {
    onDirtyChange(dirty);
  }, [dirty, onDirtyChange]);

  const send = async () => {
    setBusy(true);
    setError(null);
    try {
      const lines = rows.map(({ t, m }) =>
        pickOf(t.student_id, m) === "mine" && m ? m : lineOfSheet(t),
      );
      await resolveRegister(entryId, lines, notesPick === "mine" ? change.notes : server.notes);
      onDirtyChange(false);
      toast("Saved on this device");
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't save the register on this device.");
    } finally {
      setBusy(false);
    }
  };

  const keepTheirs = async () => {
    setBusy(true);
    setTheirsError(null);
    try {
      await discardEntry(entryId);
      await keepServerCopy(server);
      onDirtyChange(false);
      setConfirmTheirs(false);
      toast("Discarded from this device");
      onDone();
    } catch (err) {
      setTheirsError(err instanceof Error ? err.message : "Couldn't discard the register.");
    } finally {
      setBusy(false);
    }
  };

  const whyNotSend = !mayWrite
    ? notAllowed
      ? `${notAllowed} Only theirs can be kept.`
      : "You can't correct a saved register, so only theirs can be kept."
    : busy
      ? "Saving…"
      : undefined;

  return (
    <div className="space-y-4 px-6 py-4">
      <div
        role="alert"
        className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
      >
        <p className="font-medium">Changed by someone else</p>
        <p className="mt-1">
          {server.taken_by?.name ?? "Someone else"} saved this register
          {server.updated_at ? ` on ${formatDateTime(server.updated_at)}` : ""} after this device took
          its copy. Pick which mark to keep for each student; {differing} of {rows.length}{" "}
          {rows.length === 1 ? "student differs" : "students differ"}.
        </p>
        {change.problem && <p className="mt-1">{change.problem}</p>}
        {leftOut.length > 0 && (
          <p className="mt-1">No longer in the class that day, so left out: {leftOut.join(", ")}.</p>
        )}
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] text-sm">
          <thead className="border-b border-border bg-muted/40">
            <tr>
              <th className="px-3 py-2.5 text-left text-[13px] font-normal text-muted-foreground">Student</th>
              <th className="px-3 py-2.5 text-left text-[13px] font-normal text-muted-foreground">Yours</th>
              <th className="px-3 py-2.5 text-left text-[13px] font-normal text-muted-foreground">
                Saved by someone else
              </th>
              <th className="px-3 py-2.5 text-left text-[13px] font-normal text-muted-foreground">Keep</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map(({ t, m, differs }) => (
              <tr
                key={t.student_id}
                data-testid={`conflict-${t.student_id}`}
                className={cn(differs && "bg-amber-500/5")}
              >
                <td className="max-w-[16rem] px-3 py-2 align-top">
                  <span className="block truncate font-medium" title={t.full_name}>
                    {t.full_name}
                  </span>
                  <span className="font-mono text-xs text-muted-foreground">{t.student_number}</span>
                </td>
                <td className="max-w-[16rem] truncate px-3 py-2 align-top" title={m ? markText(m) : undefined}>
                  {m ? markText(m) : <span className="text-muted-foreground">Not on your register</span>}
                </td>
                <td className="max-w-[16rem] truncate px-3 py-2 align-top" title={markText(t)}>
                  {markText(t)}
                </td>
                <td className="px-3 py-2 align-top">
                  {differs && m ? (
                    <Choice
                      name={`pick-${t.student_id}`}
                      label={t.full_name}
                      value={pickOf(t.student_id, m)}
                      onChange={(p) => setPicks((prev) => ({ ...prev, [t.student_id]: p }))}
                      disabled={busy || !mayWrite}
                    />
                  ) : (
                    <span className="text-muted-foreground">{m ? "Same" : "Theirs"}</span>
                  )}
                </td>
              </tr>
            ))}
            {notesDiffer && (
              <tr data-testid="conflict-notes" className="bg-amber-500/5">
                <td className="px-3 py-2 align-top font-medium">Notes</td>
                <td className="max-w-[16rem] whitespace-pre-wrap break-words px-3 py-2 align-top">
                  {myNotes || <span className="text-muted-foreground">None</span>}
                </td>
                <td className="max-w-[16rem] whitespace-pre-wrap break-words px-3 py-2 align-top">
                  {theirNotes || <span className="text-muted-foreground">None</span>}
                </td>
                <td className="px-3 py-2 align-top">
                  <Choice
                    name="pick-notes"
                    label="the notes"
                    value={notesPick}
                    onChange={setNotesPick}
                    disabled={busy || !mayWrite}
                  />
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
        >
          {error}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-end gap-2">
        <GhostButton
          onClick={() => {
            setTheirsError(null);
            setConfirmTheirs(true);
          }}
          disabled={busy}
        >
          Use theirs
        </GhostButton>
        <PrimaryButton onClick={send} disabled={whyNotSend !== undefined} title={whyNotSend}>
          {busy ? "Saving…" : "Send with these marks"}
        </PrimaryButton>
      </div>
      {!mayWrite && <p className="text-right text-sm text-muted-foreground">{whyNotSend}</p>}

      <ConfirmDialog
        open={confirmTheirs}
        title="Use their register?"
        message="Your marks for this register are removed from this device and never sent. The register stays as it was saved by someone else."
        confirmLabel="Use theirs"
        destructive
        pending={busy}
        error={theirsError}
        onConfirm={keepTheirs}
        onCancel={() => setConfirmTheirs(false)}
      />
    </div>
  );
}
