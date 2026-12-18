"use client";

/**
 * The register's rows as the online register draws them: student number,
 * name, the status toggle, minutes late (Late only) and a reason; greyed
 * rows for students no longer in the class that day (shown, never sent).
 */

import { StatusToggle } from "@/components/attendance/StatusToggle";
import { StudentPhoto } from "@/components/school/StudentPhoto";
import { ATTENDANCE_STATUSES, ATTENDANCE_STATUS_LABELS, ATT_LIMITS, type AttendanceStatus } from "@/lib/attendance";
import { cn } from "@/lib/utils";

import { countMarks, type MarkRow, type RowErrors, type StaleMark } from "./marks";

const TH = "px-3 py-2.5 text-left text-[13px] font-normal text-muted-foreground";

export function MarkCounts({ rows }: { rows: MarkRow[] }) {
  const counts = countMarks(rows.map((r) => r.status));
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm" aria-live="polite">
      {ATTENDANCE_STATUSES.map((s) => (
        <span key={s}>
          <span className="text-muted-foreground">{ATTENDANCE_STATUS_LABELS[s]}</span>{" "}
          <span className="font-medium tabular-nums text-foreground" data-testid={`count-${s}`}>
            {counts[s]}
          </span>
        </span>
      ))}
      <span>
        <span className="text-muted-foreground">Students</span>{" "}
        <span className="font-medium tabular-nums text-foreground">{counts.total}</span>
      </span>
    </div>
  );
}

export function MarksTable({
  rows,
  errors,
  editable,
  onChange,
  note,
  stale = [],
  emptyText,
}: {
  rows: MarkRow[];
  errors: RowErrors;
  editable: boolean;
  onChange: (studentId: string, patch: Partial<MarkRow>) => void;
  /** A line under a student's name ("New in this class"). */
  note?: (row: MarkRow) => React.ReactNode;
  stale?: StaleMark[];
  emptyText: string;
}) {
  const setStatus = (id: string, status: AttendanceStatus) =>
    // Minutes late only mean something for Late; leaving Late clears them.
    onChange(id, status === "late" ? { status } : { status, minutes_late: "", minutes_bad: false });

  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[860px] text-sm">
        <thead className="border-b border-border bg-muted/40">
          <tr>
            <th className={cn(TH, "whitespace-nowrap")}>Student no.</th>
            <th className={TH}>Name</th>
            <th className={TH}>Status</th>
            <th className={cn(TH, "whitespace-nowrap")}>Minutes late</th>
            <th className={TH}>Reason</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {rows.map((r) => {
            const err = errors[r.student_id];
            return (
              <tr key={r.student_id} data-testid={`row-${r.student_id}`} className={cn(err && "bg-destructive/5")}>
                <td className="px-3 py-2 align-top font-mono text-xs text-muted-foreground">{r.student_number}</td>
                <td className="max-w-[16rem] px-3 py-2 align-top">
                  <span className="flex min-w-0 items-center gap-2">
                    <StudentPhoto
                      studentId={r.student_id}
                      name={r.full_name}
                      dataUri={r.photo ?? null}
                      size="sm"
                    />
                    <span className="block truncate font-medium" title={r.full_name}>
                      {r.full_name}
                    </span>
                  </span>
                  {note?.(r)}
                  {err?.status && <p className="mt-1 text-xs text-destructive">{err.status}</p>}
                </td>
                <td className="px-3 py-2 align-top">
                  <StatusToggle
                    value={r.status}
                    onChange={(s) => setStatus(r.student_id, s)}
                    label={`Status for ${r.full_name}`}
                    disabled={!editable}
                  />
                </td>
                <td className="px-3 py-2 align-top">
                  <input
                    type="number"
                    inputMode="numeric"
                    min={0}
                    max={ATT_LIMITS.minutesLate}
                    step={1}
                    value={r.status === "late" ? r.minutes_late : ""}
                    disabled={!editable || r.status !== "late"}
                    title={r.status !== "late" ? "Only for a student marked Late" : undefined}
                    aria-label={`Minutes late for ${r.full_name}`}
                    aria-invalid={err?.minutes_late ? true : undefined}
                    onChange={(e) =>
                      onChange(r.student_id, {
                        minutes_late: e.target.value,
                        minutes_bad: Boolean(e.target.validity?.badInput),
                      })
                    }
                    className="h-8 w-20 rounded-md border border-transparent bg-muted/70 px-2 text-sm tabular-nums focus:border-ring focus:outline-none disabled:opacity-50"
                  />
                  {err?.minutes_late && (
                    <p className="mt-1 max-w-[12rem] text-xs text-destructive">{err.minutes_late}</p>
                  )}
                </td>
                <td className="px-3 py-2 align-top">
                  <input
                    type="text"
                    maxLength={ATT_LIMITS.reason}
                    value={r.reason}
                    disabled={!editable}
                    placeholder={editable && r.status !== "present" ? "Reason (optional)" : undefined}
                    aria-label={`Reason for ${r.full_name}`}
                    onChange={(e) => onChange(r.student_id, { reason: e.target.value })}
                    className="h-8 w-full min-w-[12rem] rounded-md border border-transparent bg-muted/70 px-2 text-sm focus:border-ring focus:outline-none disabled:opacity-70"
                  />
                  {err?.reason && <p className="mt-1 text-xs text-destructive">{err.reason}</p>}
                </td>
              </tr>
            );
          })}
          {stale.map((l) => (
            <tr key={l.student_id} data-testid={`row-${l.student_id}`} className="bg-muted/30 text-muted-foreground">
              <td className="px-3 py-2 align-top font-mono text-xs">{l.student_number}</td>
              <td className="max-w-[16rem] px-3 py-2 align-top">
                <span className="block truncate" title={l.full_name}>
                  {l.full_name}
                </span>
                <span className="text-xs">
                  No longer in this class on this day; left off the register when it is saved.
                </span>
              </td>
              <td className="px-3 py-2 align-top">{ATTENDANCE_STATUS_LABELS[l.status]}</td>
              <td className="px-3 py-2 align-top tabular-nums">{l.minutes_late ?? "—"}</td>
              <td className="max-w-[16rem] truncate px-3 py-2 align-top" title={l.reason ?? undefined}>
                {l.reason ?? "—"}
              </td>
            </tr>
          ))}
          {rows.length === 0 && stale.length === 0 && (
            <tr>
              <td colSpan={5} className="px-3 py-6 text-center text-muted-foreground">
                {emptyText}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

export function NotesField({
  value,
  onChange,
  editable,
  error,
}: {
  value: string;
  onChange: (value: string) => void;
  editable: boolean;
  error?: string;
}) {
  return (
    <div>
      <label htmlFor="register-notes" className="text-[13px] text-foreground">
        Notes
      </label>
      <textarea
        id="register-notes"
        rows={3}
        maxLength={ATT_LIMITS.notes}
        value={value}
        disabled={!editable}
        aria-invalid={error ? true : undefined}
        onChange={(e) => onChange(e.target.value)}
        className="mt-1.5 w-full max-w-2xl rounded-md border border-transparent bg-muted/70 px-3 py-2 text-sm focus:border-ring focus:bg-card focus:outline-none disabled:text-muted-foreground"
      />
      {error && <p className="mt-1 text-xs text-destructive">{error}</p>}
    </div>
  );
}
