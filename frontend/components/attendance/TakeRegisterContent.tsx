"use client";

/**
 * Take (or correct) one class's register for one day.
 *
 * The class and the date are in the URL (`?class_id=&date=`), so the Today
 * board, the register list and a shared link all land on the same sheet.
 *
 * The sheet comes from the server already filled in: a new register lists
 * the class's students that day, all present and not yet recorded, so Save
 * is enabled for a new register without touching anything (an all-present
 * class is a register too). An existing one keeps Save disabled until a
 * mark changes.
 *
 * A saved line with `in_class=false` belongs to a student who is no longer
 * in the class that day. It is shown greyed and never sent: sending it is a
 * row error, and the next save drops it (the server logs the removal).
 *
 * Errors come back all at once as `lines.{i}.<field>`, where `i` indexes the
 * lines that were sent. The indices are mapped back to the students they
 * were sent for, so each message lands under its own row; `lines` (someone
 * missing) and `date` (not a school day) go in the banner.
 */

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  EmptyState,
  GhostButton,
  PageHeader,
  PrimaryButton,
  StatusPill,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  ATTENDANCE_STATUSES,
  ATTENDANCE_STATUS_LABELS,
  ATT_LIMITS,
  REGISTER_RES_MODEL,
  countStatuses,
  fetchSheet,
  saveSheet,
  type AttendanceStatus,
  type Sheet,
  type SheetLineInput,
  type SheetSaveInput,
} from "@/lib/attendance";
import { todayIsoInZone } from "@/lib/format";
import { OUTBOX_STATE_LABELS, registerEntryId } from "@/lib/offline/outbox";
import { useOfflineState } from "@/lib/offline/use-offline";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, fetchClassOptions, refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { StatusToggle } from "./StatusToggle";
import { StudentPhoto } from "@/components/school/StudentPhoto";

const FILTER_DEFAULTS = { class_id: "", date: "" };

/** One student's mark as the inputs hold it. */
interface Row {
  student_id: string;
  status: AttendanceStatus;
  /** The input's text; "" = none. */
  minutes_late: string;
  reason: string;
}

type RowErrors = Record<string, Partial<Record<"student_id" | "status" | "minutes_late" | "reason", string>>>;

const rowFrom = (l: Sheet["lines"][number]): Row => ({
  student_id: l.student_id,
  status: l.status,
  minutes_late: l.minutes_late === null || l.minutes_late === undefined ? "" : String(l.minutes_late),
  reason: l.reason ?? "",
});

const sameRow = (a: Row, b: Row) =>
  a.status === b.status &&
  (a.status === "late" ? a.minutes_late.trim() : "") ===
    (b.status === "late" ? b.minutes_late.trim() : "") &&
  a.reason.trim() === b.reason.trim();

/** What the API takes for one row: minutes only for Late, trimmed reason. */
function lineFrom(row: Row): SheetLineInput {
  const minutes = row.minutes_late.trim();
  return {
    student_id: row.student_id,
    status: row.status,
    minutes_late: row.status === "late" && minutes !== "" ? Number(minutes) : null,
    reason: row.reason.trim() || null,
  };
}

const ROW_FIELDS = new Set(["student_id", "status", "minutes_late", "reason"]);

/**
 * Split a save error into per-row messages (by student), the notes field's,
 * and the banner's (everything no row or field owns).
 */
export function splitSheetErrors(
  err: unknown,
  sentIds: string[],
): { rows: RowErrors; notes?: string; banner: string[] } {
  const fields = fieldErrorsFrom(err);
  const rows: RowErrors = {};
  const banner: string[] = [];
  let notes: string | undefined;
  for (const [key, message] of Object.entries(fields)) {
    const m = /^lines\.(\d+)\.(\w+)$/.exec(key);
    const studentId = m ? sentIds[Number(m[1])] : undefined;
    if (m && studentId && ROW_FIELDS.has(m[2])) {
      rows[studentId] = { ...rows[studentId], [m[2]]: message };
    } else if (key === "notes") {
      notes = message;
    } else if (!banner.includes(message)) {
      // `lines`, `date`, and anything that names no row we sent.
      banner.push(message);
    }
  }
  if (Object.keys(fields).length === 0) {
    const text = formErrorFrom(err, "Could not save the register.");
    if (text) banner.push(text);
  }
  return { rows, notes, banner };
}

/** "Saved", plus how many students' guardians this save emailed. A lesson
 *  register's save may send skipped-lesson notices and (by lesson) the day's
 *  absence notices, so it says "Guardians emailed". */
export function savedMessage(
  saved: Pick<Sheet, "notices_students">,
  kind: "day" | "lesson" = "day",
): string {
  const students = saved.notices_students ?? 0;
  if (students === 0) return "Saved";
  const who = `${students} ${students === 1 ? "student" : "students"}`;
  return kind === "lesson"
    ? `Saved. Guardians of ${who} emailed.`
    : `Saved. Absence notice emailed to the guardians of ${who}.`;
}

// ── The page ──────────────────────────────────────────────────────────────────

function TakeRegisterInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { settings } = useSettings();
  const queryClient = useQueryClient();
  const today = todayIsoInZone(settings.timezone);
  const [version, setVersion] = useState(0);
  const [dirty, setDirty] = useState(false);
  const { guard, dialog } = useUnsavedChanges(dirty);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const currentYear = years?.find((y) => y.is_current) ?? null;
  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({ academic_year_id: currentYear?.id ?? "" }),
    queryFn: () => fetchClassOptions({ academic_year_id: currentYear?.id, limit: 200 }),
    enabled: Boolean(currentYear),
  });

  const offline = useOfflineState();

  const dateKey = filters.date || "today";
  const {
    data: sheet,
    error,
    isLoading,
  } = useQuery({
    queryKey: queryKeys.attendance.sheet(filters.class_id, dateKey),
    queryFn: () => fetchSheet(filters.class_id, filters.date || undefined),
    enabled: Boolean(filters.class_id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const classOptions = useMemo(() => {
    const opts = (classes ?? []).map((c) => ({ value: c.id, label: c.name }));
    // A register of an earlier year opened from the list: keep its class
    // visible in the picker rather than showing it blank.
    if (sheet && !opts.some((o) => o.value === sheet.class_id)) {
      opts.unshift({
        value: sheet.class_id,
        label: `${sheet.class_name} · ${sheet.academic_year.name}`,
      });
    }
    return opts;
  }, [classes, sheet]);

  // Marks for this register kept on this device (taken offline) and not sent.
  const queuedHere = sheet
    ? offline.outbox.find((e) => e.id === registerEntryId(sheet.class_id, sheet.date))
    : undefined;

  const change = (patch: Partial<typeof FILTER_DEFAULTS>) =>
    guard(() => {
      setDirty(false);
      setFilters(patch);
    });

  const onSaved = (saved: Sheet) => {
    queryClient.setQueryData(queryKeys.attendance.sheet(saved.class_id, dateKey), saved);
    queryClient.invalidateQueries({
      queryKey: queryKeys.attendance.all(),
      predicate: (q) => q.queryKey[1] !== "sheet",
    });
    if (saved.id) refreshChatter(REGISTER_RES_MODEL, saved.id);
    setDirty(false);
    setVersion((v) => v + 1);
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[{ label: "Attendance", href: "/attendance" }]}
        title={sheet ? `Register · ${sheet.class_name}` : "Take register"}
        status={
          sheet ? (
            sheet.exists ? (
              <StatusPill tone="good">Taken</StatusPill>
            ) : (
              <StatusPill tone="neutral">Not taken</StatusPill>
            )
          ) : undefined
        }
      />
      <div className="flex shrink-0 flex-wrap items-end gap-3 border-b border-border bg-card px-6 py-3">
        <div className="flex w-full flex-col gap-1 sm:w-64">
          <label htmlFor="take-class" className="text-[13px] text-foreground">
            Class
          </label>
          <SearchableSelect
            id="take-class"
            value={filters.class_id}
            onChange={(id) => change({ class_id: id })}
            options={classOptions}
            placeholder={currentYear || years === undefined ? "Pick a class" : "No current academic year"}
            searchPlaceholder="Search classes…"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="take-date" className="text-[13px] text-foreground">
            Date
          </label>
          <input
            id="take-date"
            type="date"
            max={today}
            value={filters.date || today}
            onChange={(e) =>
              change({ date: e.target.value && e.target.value !== today ? e.target.value : "" })
            }
            className="h-9 rounded-md border border-transparent bg-muted/70 px-3 text-sm focus:border-ring focus:outline-none"
          />
        </div>
      </div>

      {queuedHere && sheet && (
        <div
          role="status"
          data-testid="offline-queued"
          className="mx-6 mt-4 shrink-0 rounded-lg border border-blue-500/30 bg-blue-500/5 px-4 py-3 text-sm text-foreground"
        >
          Changes to this register are saved on this device and not sent yet (
          {OUTBOX_STATE_LABELS[queuedHere.state]}).{" "}
          <Link
            href={`/offline/registers/take?class=${encodeURIComponent(sheet.class_id)}&date=${sheet.date}`}
            className="font-medium text-primary underline-offset-2 hover:underline"
          >
            Open them on this device
          </Link>
        </div>
      )}
      {sheet?.mode === "lesson" && (
        <div
          role="status"
          data-testid="by-lesson"
          className="mx-6 mt-4 shrink-0 rounded-lg border border-blue-500/30 bg-blue-500/5 px-4 py-3 text-sm text-foreground"
        >
          {/* Why it is read-only is said below (the sheet's why_not); this
              says where the marks are taken instead. */}
          Marks are taken and corrected on each lesson&apos;s register.{" "}
          <Link
            href={`/attendance/lessons${sheet.date === today ? "" : `?date=${sheet.date}`}`}
            className="font-medium text-primary underline-offset-2 hover:underline"
          >
            Go to the day&apos;s lessons
          </Link>
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {!filters.class_id ? (
          <EmptyState
            title="Pick a class to take its register."
            hint={
              years !== undefined && !currentYear
                ? "There is no current academic year, so there are no classes to take a register for."
                : undefined
            }
          />
        ) : isNotFound(error) ? (
          <RecordNotFound listHref="/attendance" listLabel="Today" what="class" />
        ) : error && !sheet ? (
          <div className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the register.")}
          </div>
        ) : isLoading || !sheet ? (
          <div className="p-6">
            <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
          </div>
        ) : (
          <SheetEditor
            key={`${sheet.class_id}-${sheet.date}-${version}`}
            sheet={sheet}
            onDirtyChange={setDirty}
            onSaved={onSaved}
          />
        )}
      </div>
      {dialog}
    </div>
  );
}

// ── The register itself ───────────────────────────────────────────────────────

/** What the editor needs of a register: a day's or a lesson's. */
export type EditableSheet = Pick<
  Sheet,
  | "id"
  | "exists"
  | "class_name"
  | "academic_year"
  | "date"
  | "weekday"
  | "term"
  | "can_take"
  | "why_not"
  | "notes"
  | "taken_by"
  | "taken_at"
  | "updated_at"
  | "lines"
  | "notices_students"
>;

export function SheetEditor<S extends EditableSheet>({
  sheet,
  onDirtyChange,
  onSaved,
  save: saveFn,
  resModel = REGISTER_RES_MODEL,
  writeBlock,
  noticeHint,
  kind = "day",
}: {
  sheet: S;
  onDirtyChange: (dirty: boolean) => void;
  onSaved: (saved: S) => void;
  /** Send the register (default: the day register's `saveSheet`). */
  save?: (body: SheetSaveInput) => Promise<S>;
  /** Its audit trail's Chatter model. */
  resModel?: string;
  /** Why the signed-in user may not change this register beyond their
   *  rights (a lesson they don't teach); undefined = no such reason. */
  writeBlock?: string;
  /** The line under the header about guardian emails, when it applies. */
  noticeHint?: string | null;
  kind?: "day" | "lesson";
}) {
  const { formatDate, formatDateTime, settings } = useSettings();
  const perms = useAppPermissions("attendance");
  const mayWrite = (sheet.exists ? perms.canUpdate : perms.canCreate) && !writeBlock;
  const editable = mayWrite && sheet.can_take;
  // Guardians are emailed only for today's register (company time zone).
  const daySheet = sheet as unknown as Sheet;
  const hint =
    noticeHint !== undefined
      ? noticeHint
      : Boolean(daySheet.absence_notices_enabled) &&
          sheet.date === todayIsoInZone(settings.timezone)
        ? "Guardians of students marked absent are emailed when you save."
        : null;

  const original = useMemo(() => sheet.lines.filter((l) => l.in_class).map(rowFrom), [sheet]);
  const stale = useMemo(() => sheet.lines.filter((l) => !l.in_class), [sheet]);
  const [rows, setRows] = useState<Row[]>(original);
  const [notes, setNotes] = useState(sheet.notes ?? "");
  const [rowErrors, setRowErrors] = useState<RowErrors>({});
  const [notesError, setNotesError] = useState<string | undefined>();
  const [banner, setBanner] = useState<string[]>([]);

  const changed =
    notes.trim() !== (sheet.notes ?? "").trim() || rows.some((r, i) => !sameRow(r, original[i]));
  // Marks the server has shown but not saved: a new register's defaults, a
  // student who joined after it was taken, a student who left (to drop).
  const pending =
    !sheet.exists || sheet.lines.some((l) => l.in_class && !l.recorded) || stale.length > 0;

  useEffect(() => {
    onDirtyChange(changed);
  }, [changed, onDirtyChange]);

  const counts = countStatuses(rows.map((r) => r.status));

  const setRow = (studentId: string, patch: Partial<Row>) => {
    setRows((prev) => prev.map((r) => (r.student_id === studentId ? { ...r, ...patch } : r)));
    setRowErrors((prev) => {
      if (!prev[studentId]) return prev;
      const next = { ...prev };
      delete next[studentId];
      return next;
    });
  };

  const setStatus = (studentId: string, status: AttendanceStatus) =>
    // Minutes late only mean something for Late; leaving Late clears them.
    setRow(studentId, status === "late" ? { status } : { status, minutes_late: "" });

  const markAllPresent = () => {
    setRows((prev) => prev.map((r) => ({ ...r, status: "present", minutes_late: "", reason: "" })));
    setRowErrors({});
  };

  const mutation = useMutation({
    mutationFn: (lines: SheetLineInput[]) => {
      const body = { notes: notes.trim() || null, lines };
      return saveFn
        ? saveFn(body)
        : (saveSheet(daySheet.class_id, sheet.date, body) as unknown as Promise<S>);
    },
    onSuccess: (saved) => {
      setRowErrors({});
      setNotesError(undefined);
      setBanner([]);
      toast(savedMessage(saved, kind));
      onSaved(saved);
    },
    onError: (err, lines) => {
      const split = splitSheetErrors(
        err,
        lines.map((l) => l.student_id),
      );
      setRowErrors(split.rows);
      setNotesError(split.notes);
      setBanner(split.banner);
    },
  });

  const validate = (): boolean => {
    // Every problem at once (CB-18), mirroring the server's rules.
    const next: RowErrors = {};
    for (const r of rows) {
      if (r.status !== "late" || r.minutes_late.trim() === "") continue;
      const n = Number(r.minutes_late);
      if (!Number.isInteger(n)) next[r.student_id] = { minutes_late: "Minutes late must be a whole number." };
      else if (n < 0) next[r.student_id] = { minutes_late: "Minutes late can't be negative." };
      else if (n > ATT_LIMITS.minutesLate)
        next[r.student_id] = { minutes_late: `Minutes late must be ${ATT_LIMITS.minutesLate} or fewer.` };
    }
    setRowErrors(next);
    setNotesError(undefined);
    setBanner([]);
    return Object.keys(next).length === 0;
  };

  const save = () => {
    if (!validate()) return;
    // Only the students in the class that day; a greyed line is never sent.
    mutation.mutate(rows.map(lineFrom));
  };

  const discard = () => {
    setRows(original);
    setNotes(sheet.notes ?? "");
    setRowErrors({});
    setNotesError(undefined);
    setBanner([]);
  };

  const whyDisabled = !sheet.can_take
    ? (sheet.why_not ?? "A register can't be taken for this class on this day.")
    : writeBlock
      ? writeBlock
      : !mayWrite
      ? sheet.exists
        ? "You can view this register but not change it."
        : "You can view registers but not take them."
      : mutation.isPending
        ? "Saving…"
        : !changed && !pending
          ? "Nothing has changed yet"
          : undefined;

  const byId = new Map(sheet.lines.map((l) => [l.student_id, l]));

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border px-6 py-3 text-sm">
        <span className="font-medium text-foreground">
          {sheet.weekday}, {formatDate(sheet.date)}
        </span>
        <span className="text-muted-foreground">
          {sheet.term ? `${sheet.term.name}, ${sheet.academic_year.name}` : sheet.academic_year.name}
        </span>
        {sheet.exists && sheet.taken_at && (
          <span className="text-muted-foreground">
            Taken by {sheet.taken_by?.name ?? "someone"} on {formatDateTime(sheet.taken_at)}
          </span>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {editable && (
            <>
              <GhostButton
                onClick={markAllPresent}
                disabled={rows.length === 0 || rows.every((r) => r.status === "present" && !r.reason)}
                title={
                  rows.length === 0
                    ? "There are no students on this register"
                    : rows.every((r) => r.status === "present" && !r.reason)
                      ? "Everyone is already marked present"
                      : undefined
                }
              >
                Mark all present
              </GhostButton>
              <GhostButton
                onClick={discard}
                disabled={!changed}
                title={!changed ? "Nothing has changed yet" : undefined}
              >
                Discard
              </GhostButton>
            </>
          )}
          <PrimaryButton
            onClick={save}
            disabled={whyDisabled !== undefined}
            title={whyDisabled}
          >
            {mutation.isPending ? "Saving…" : sheet.exists ? "Save changes" : "Save register"}
          </PrimaryButton>
        </div>
      </div>

      {!sheet.can_take && (
        <div
          role="status"
          className="mx-6 mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
        >
          {sheet.why_not ?? "A register can't be taken for this class on this day."}
        </div>
      )}
      {sheet.can_take && !mayWrite && (
        <p className="mx-6 mt-4 text-sm text-muted-foreground">
          {writeBlock
            ? writeBlock
            : sheet.exists
              ? "You can view this register but not change it."
              : "This register hasn't been taken yet, and you can view registers but not take them."}
        </p>
      )}
      {editable && hint && (
        <p className="mx-6 mt-4 text-sm text-muted-foreground" data-testid="absence-notice-hint">
          {hint}
        </p>
      )}
      {banner.length > 0 && (
        <div
          role="alert"
          className="mx-6 mt-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
        >
          {banner.length === 1 ? (
            banner[0]
          ) : (
            <ul className="list-disc space-y-0.5 pl-5">
              {banner.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="flex flex-wrap gap-x-5 gap-y-1 px-6 pt-4 text-sm" aria-live="polite">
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

      <div className="overflow-x-auto px-6 py-4">
        <table className="w-full min-w-[860px] text-sm">
          <thead className="border-b border-border bg-muted/40">
            <tr>
              <th className="whitespace-nowrap px-3 py-2.5 text-left text-[13px] font-normal text-muted-foreground">
                Student no.
              </th>
              <th className="px-3 py-2.5 text-left text-[13px] font-normal text-muted-foreground">Name</th>
              <th className="px-3 py-2.5 text-left text-[13px] font-normal text-muted-foreground">Status</th>
              <th className="whitespace-nowrap px-3 py-2.5 text-left text-[13px] font-normal text-muted-foreground">
                Minutes late
              </th>
              <th className="px-3 py-2.5 text-left text-[13px] font-normal text-muted-foreground">Reason</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map((r) => {
              const line = byId.get(r.student_id)!;
              const err = rowErrors[r.student_id];
              return (
                <tr
                  key={r.student_id}
                  data-testid={`row-${r.student_id}`}
                  className={cn(err && "bg-destructive/5")}
                >
                  <td className="px-3 py-2 align-top font-mono text-xs text-muted-foreground">
                    {line.student_number}
                  </td>
                  <td className="max-w-[16rem] px-3 py-2 align-top">
                    <span className="flex min-w-0 items-center gap-2">
                      <StudentPhoto
                        studentId={line.student_id}
                        name={line.full_name}
                        version={line.photo_version}
                        size="sm"
                      />
                      <span className="block truncate font-medium" title={line.full_name}>
                        {line.full_name}
                      </span>
                    </span>
                    {sheet.exists && !line.recorded && (
                      <span className="text-xs text-muted-foreground">Not on the saved register yet</span>
                    )}
                    {line.guardian_notified_at && (
                      <span className="block text-xs text-muted-foreground">
                        Guardian emailed {formatDateTime(line.guardian_notified_at)}
                      </span>
                    )}
                    {err?.student_id && <p className="mt-1 text-xs text-destructive">{err.student_id}</p>}
                    {err?.status && <p className="mt-1 text-xs text-destructive">{err.status}</p>}
                  </td>
                  <td className="px-3 py-2 align-top">
                    <StatusToggle
                      value={r.status}
                      onChange={(s) => setStatus(r.student_id, s)}
                      label={`Status for ${line.full_name}`}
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
                      aria-label={`Minutes late for ${line.full_name}`}
                      onChange={(e) => setRow(r.student_id, { minutes_late: e.target.value })}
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
                      aria-label={`Reason for ${line.full_name}`}
                      onChange={(e) => setRow(r.student_id, { reason: e.target.value })}
                      className="h-8 w-full min-w-[12rem] rounded-md border border-transparent bg-muted/70 px-2 text-sm focus:border-ring focus:outline-none disabled:opacity-70"
                    />
                    {err?.reason && <p className="mt-1 text-xs text-destructive">{err.reason}</p>}
                  </td>
                </tr>
              );
            })}
            {stale.map((l) => (
              <tr
                key={l.student_id}
                data-testid={`row-${l.student_id}`}
                className="bg-muted/30 text-muted-foreground"
              >
                <td className="px-3 py-2 align-top font-mono text-xs">{l.student_number}</td>
                <td className="max-w-[16rem] px-3 py-2 align-top">
                  <span className="block truncate" title={l.full_name}>
                    {l.full_name}
                  </span>
                  <span className="text-xs">
                    No longer in this class on this day; removed from the register at the next save.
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
                  There are no students in {sheet.class_name} on this day.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="px-6 pb-6">
        <label htmlFor="register-notes" className="block text-[13px] text-foreground">
          Notes
        </label>
        <textarea
          id="register-notes"
          rows={3}
          maxLength={ATT_LIMITS.notes}
          value={notes}
          disabled={!editable}
          onChange={(e) => {
            setNotes(e.target.value);
            setNotesError(undefined);
          }}
          className="mt-1.5 block w-full max-w-2xl rounded-md border border-transparent bg-muted/70 px-3 py-2 text-sm focus:border-ring focus:bg-card focus:outline-none disabled:text-muted-foreground"
        />
        {notesError && <p className="mt-1 text-xs text-destructive">{notesError}</p>}
      </div>

      {sheet.id && (
        <div className="border-t border-border px-6 py-5">
          <Chatter resModel={resModel} resId={sheet.id} />
        </div>
      )}
    </div>
  );
}

export function TakeRegisterContent() {
  return (
    <PermissionGate appId="attendance" action="read" fallback={<AccessDenied />}>
      <TakeRegisterInner />
    </PermissionGate>
  );
}
