"use client";

/**
 * One class's week for one term, edited cell by cell and saved whole (the
 * PUT replaces the grid), so a half-made week never reaches the server.
 *
 * A cell is a subject of the class, its teacher and its room. The teacher
 * starts as the class subject's teacher and the room as the class subject's
 * room, else the class's; only a value the user moved away from that default
 * is sent, and "—" sends an explicit none. A pinned lesson stays where it is
 * when the term's timetable is generated. The server checks the whole grid at once (a teacher or a
 * room already busy elsewhere, a break, a day the school doesn't teach) and
 * keys each message by row, which is mapped back to the cell it came from.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { AlertTriangle, Pin, PinOff } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { GhostButton, PageHeader, PrimaryButton, StatusPill } from "@/components/erp";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  CLASS_RES_MODEL,
  MAX_LEN,
  WEEKDAY_LABELS,
  fetchAcademicYear,
  fetchClass,
  fetchPeriods,
  fetchRoomOptions,
  fetchTeacherOptions,
  fetchTimetable,
  refreshChatter,
  saveClassTimetable,
  type AcademicYear,
  type Period,
  type Ref,
  type SchoolClass,
  type Timetable,
  type TimetableSlot,
  type TimetableSlotInput,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { ClassFieldError } from "./ClassFailureList";
import { WeekGrid, cellKey, gridDays, gridPeriods } from "./WeekGrid";

// ── The grid as data (exported for the tests) ────────────────────────────────

export interface CellDraft {
  class_subject_id: string;
  /** Left out = the class subject's teacher; null = no teacher. */
  teacher_id?: string | null;
  /** Left out = the default room (the subject's, else the class's); null =
   *  no room; else as typed. */
  room?: string | null;
  /** Kept where it is when the timetable is generated. */
  pinned?: boolean;
}

/** Keyed by `cellKey(weekday, periodId)`. */
export type Cells = Record<string, CellDraft>;

/** Rooms compare the way the server compares them: trimmed, spaces collapsed, any case. */
const roomKey = (r: string | null | undefined) => (r ?? "").trim().replace(/\s+/g, " ").toLowerCase();

function defaultTeacherId(cls: SchoolClass, classSubjectId: string): string | null {
  return cls.subjects.find((s) => s.id === classSubjectId)?.teacher?.id ?? null;
}

/** A new lesson's room: its subject's room in the class, else the class's. */
export function defaultRoom(cls: SchoolClass, classSubjectId: string | undefined): string | null {
  const subjectRoom = cls.subjects.find((s) => s.id === classSubjectId)?.room;
  return subjectRoom || cls.room || null;
}

/** Saved lessons as cells; a value equal to its default is stored as "default". */
export function cellsFromSlots(slots: TimetableSlot[], cls: SchoolClass): Cells {
  const cells: Cells = {};
  for (const s of slots) {
    const cell: CellDraft = { class_subject_id: s.class_subject_id };
    if (s.teacher_id !== defaultTeacherId(cls, s.class_subject_id)) cell.teacher_id = s.teacher_id;
    if (roomKey(s.room) !== roomKey(defaultRoom(cls, s.class_subject_id))) cell.room = s.room;
    if (s.pinned) cell.pinned = true;
    cells[cellKey(s.weekday, s.period_id)] = cell;
  }
  return cells;
}

/**
 * The PUT body, in grid order (day by day, period by period), and the cell
 * each row came from, so an error on row `i` can be put back in its cell.
 */
export function buildPayload(
  cells: Cells,
  days: number[],
  periods: Period[],
): { rows: TimetableSlotInput[]; keys: string[] } {
  const rows: TimetableSlotInput[] = [];
  const keys: string[] = [];
  for (const weekday of days) {
    for (const period of periods) {
      const key = cellKey(weekday, period.id);
      const cell = cells[key];
      if (!cell?.class_subject_id) continue;
      const row: TimetableSlotInput = {
        weekday,
        period_id: period.id,
        class_subject_id: cell.class_subject_id,
        pinned: Boolean(cell.pinned),
      };
      if (cell.teacher_id !== undefined) row.teacher_id = cell.teacher_id;
      if (cell.room !== undefined) row.room = cell.room === null ? null : cell.room.trim() || null;
      rows.push(row);
      keys.push(key);
    }
  }
  return { rows, keys };
}

/** Fields a cell shows its own message for. */
const ROOMS_LIST_ID = "timetable-room-suggestions";

const CELL_FIELDS = ["weekday", "period_id", "class_subject_id", "teacher_id", "room"] as const;

/**
 * Split the server's `"{i}.field"` messages into the cell that owns each
 * (`"{cellKey}|field"`) and the rest, which go in the banner.
 */
export function placeErrors(
  fields: FieldErrors,
  keys: string[],
): { cells: FieldErrors; rest: string[] } {
  const cells: FieldErrors = {};
  const rest: string[] = [];
  for (const [name, message] of Object.entries(fields)) {
    const m = /^(\d+)\.(\w+)$/.exec(name);
    const key = m ? keys[Number(m[1])] : undefined;
    if (m && key && (CELL_FIELDS as readonly string[]).includes(m[2])) {
      cells[`${key}|${m[2]}`] = message;
    } else {
      rest.push(message);
    }
  }
  return { cells, rest };
}

// ── The editor ────────────────────────────────────────────────────────────────

const NONE = "";

export function TimetableGridEditor({
  schoolClass,
  year,
  termId,
  periods,
  teachers,
  timetable,
  onTermChange,
}: {
  schoolClass: SchoolClass;
  year: AcademicYear;
  termId: string;
  periods: Period[];
  teachers: Ref[];
  timetable: Timetable;
  onTermChange: (termId: string) => void;
}) {
  const queryClient = useQueryClient();
  const [saved, setSaved] = useState<Timetable>(timetable);
  const [cells, setCells] = useState<Cells>(() => cellsFromSlots(timetable.slots, schoolClass));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [banner, setBanner] = useState<string | null>(null);

  // Rooms already in use this term, offered as the room field's suggestions.
  const roomParams = { term_id: termId, limit: 500 };
  const { data: knownRooms = [] } = useQuery({
    queryKey: queryKeys.school.rooms.options(roomParams),
    queryFn: () => fetchRoomOptions(roomParams),
  });

  const days = gridDays(saved.school_days, saved.slots);
  const rows = gridPeriods(periods, saved.slots);

  const baseline = JSON.stringify(
    buildPayload(cellsFromSlots(saved.slots, schoolClass), days, rows).rows,
  );
  const payload = buildPayload(cells, days, rows);
  const dirty = JSON.stringify(payload.rows) !== baseline;

  const subjectOptions = useMemo(() => {
    const opts = [
      { value: NONE, label: "—" },
      ...schoolClass.subjects.map((s) => ({
        value: s.id,
        label: `${s.subject.name} (${s.subject_code})`,
      })),
    ];
    for (const s of saved.slots) {
      if (!opts.some((o) => o.value === s.class_subject_id))
        opts.push({ value: s.class_subject_id, label: `${s.subject_name} (${s.subject_code})` });
    }
    return opts;
  }, [schoolClass, saved]);

  const teacherOptions = useMemo(() => {
    const opts = [{ value: NONE, label: "—" }, ...teachers.map((t) => ({ value: t.id, label: t.name }))];
    const known = new Set(opts.map((o) => o.value));
    const add = (id: string | null | undefined, name: string | null | undefined) => {
      if (id && name && !known.has(id)) {
        opts.push({ value: id, label: `${name} · inactive` });
        known.add(id);
      }
    };
    for (const s of schoolClass.subjects) add(s.teacher?.id, s.teacher?.name);
    for (const s of saved.slots) add(s.teacher_id, s.teacher_name);
    return opts;
  }, [teachers, schoolClass, saved]);

  const mutation = useMutation({
    mutationFn: (p: { rows: TimetableSlotInput[]; keys: string[] }) =>
      saveClassTimetable(schoolClass.id, termId, p.rows),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.school.timetable.all() });
      queryClient.setQueryData(
        queryKeys.school.timetable.view({ term_id: termId, class_id: schoolClass.id }),
        res,
      );
      queryClient.invalidateQueries({ queryKey: queryKeys.school.periods() });
      refreshChatter(CLASS_RES_MODEL, schoolClass.id);
      setSaved(res);
      setCells(cellsFromSlots(res.slots, schoolClass));
      setErrors({});
      setBanner(null);
      toast("Saved");
    },
    onError: (err, p) => {
      const placed = placeErrors(fieldErrorsFrom(err), p.keys);
      setErrors(placed.cells);
      const inCells = Object.keys(placed.cells).length;
      if (placed.rest.length > 0) setBanner(placed.rest.join(" "));
      else if (inCells > 0)
        setBanner(
          `${inCells} problem${inCells === 1 ? "" : "s"} to fix in the marked cell${inCells === 1 ? "" : "s"}; nothing was saved.`,
        );
      else setBanner(formErrorFrom(err, "Couldn't save the timetable."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const clearCell = (key: string, fields: readonly string[] = CELL_FIELDS) =>
    setErrors((prev) => fields.reduce((acc, f) => clearField(acc, `${key}|${f}`), prev));

  const setSubject = (key: string, value: string) => {
    setCells((prev) => {
      const next = { ...prev };
      if (!value) delete next[key];
      // A new subject brings its own teacher; a room typed for the cell stays.
      else next[key] = { ...prev[key], class_subject_id: value, teacher_id: undefined };
      return next;
    });
    clearCell(key);
  };

  const setTeacher = (key: string, value: string) => {
    setCells((prev) => {
      const cell = prev[key];
      if (!cell) return prev;
      const chosen = value || null;
      const fallback = defaultTeacherId(schoolClass, cell.class_subject_id);
      return { ...prev, [key]: { ...cell, teacher_id: chosen === fallback ? undefined : chosen } };
    });
    clearCell(key, ["teacher_id"]);
  };

  const setRoom = (key: string, value: string) => {
    setCells((prev) => {
      const cell = prev[key];
      if (!cell) return prev;
      const fallback = defaultRoom(schoolClass, cell.class_subject_id) ?? "";
      const room = value === fallback ? undefined : value.trim() === "" ? null : value;
      return { ...prev, [key]: { ...cell, room } };
    });
    clearCell(key, ["room"]);
  };

  const togglePin = (key: string) =>
    setCells((prev) => {
      const cell = prev[key];
      if (!cell) return prev;
      return { ...prev, [key]: { ...cell, pinned: !cell.pinned } };
    });

  // Saved lessons whose teacher can't teach then, by cell.
  const unavailableAt = useMemo(() => {
    const out = new Map<string, string | null>();
    for (const s of saved.slots) {
      if (s.teacher_unavailable) out.set(cellKey(s.weekday, s.period_id), s.teacher_id);
    }
    return out;
  }, [saved]);

  const discard = () =>
    guard(() => {
      setCells(cellsFromSlots(saved.slots, schoolClass));
      setErrors({});
      setBanner(null);
    });

  const save = () => {
    setBanner(null);
    mutation.mutate(payload);
  };

  // Live count of each subject's lessons against its periods per week.
  const placed = useMemo(() => {
    const counts = new Map<string, number>();
    for (const c of Object.values(cells)) {
      if (c.class_subject_id) counts.set(c.class_subject_id, (counts.get(c.class_subject_id) ?? 0) + 1);
    }
    return counts;
  }, [cells]);
  const totalPlaced = payload.rows.length;
  const totalWanted = schoolClass.subjects.reduce((n, s) => n + (s.periods_per_week ?? 0), 0);

  const termOpts = year.terms.map((t) => ({
    value: t.id,
    label: t.is_current ? `${t.name} (current)` : t.name,
  }));
  const term = year.terms.find((t) => t.id === termId);

  const renderCell = (weekday: number, period: Period) => {
    const key = cellKey(weekday, period.id);
    const cell = cells[key];
    const where = `${WEEKDAY_LABELS[weekday]} ${period.name}`;
    const id = `tt-${weekday}-${period.id}`;
    const err = (f: string) => errors[`${key}|${f}`];
    const fallbackTeacher = cell ? defaultTeacherId(schoolClass, cell.class_subject_id) : null;
    const teacherValue = cell
      ? cell.teacher_id === undefined
        ? (fallbackTeacher ?? NONE)
        : (cell.teacher_id ?? NONE)
      : NONE;
    const roomValue = cell
      ? cell.room === undefined
        ? (defaultRoom(schoolClass, cell.class_subject_id) ?? "")
        : (cell.room ?? "")
      : "";
    const teacherOff =
      Boolean(cell) && unavailableAt.has(key) && unavailableAt.get(key) === (teacherValue || null);
    const hasError = CELL_FIELDS.some((f) => err(f));
    return (
      <div className={cn("space-y-1", hasError && "rounded-md ring-1 ring-destructive/60 ring-offset-2")}>
        <ClassFieldError message={err("weekday")} />
        <ClassFieldError message={err("period_id")} />
        <label htmlFor={`${id}-subject`} className="sr-only">
          {where}: subject
        </label>
        <SearchableSelect
          id={`${id}-subject`}
          value={cell?.class_subject_id ?? NONE}
          onChange={(v) => setSubject(key, v)}
          options={subjectOptions}
          placeholder="—"
          searchPlaceholder="Search subjects…"
          floating
        />
        <ClassFieldError message={err("class_subject_id")} />
        {cell && (
          <>
            <label htmlFor={`${id}-teacher`} className="sr-only">
              {where}: teacher
            </label>
            <SearchableSelect
              id={`${id}-teacher`}
              value={teacherValue}
              onChange={(v) => setTeacher(key, v)}
              options={teacherOptions}
              placeholder="No teacher"
              searchPlaceholder="Search teachers…"
              floating
            />
            <ClassFieldError message={err("teacher_id")} />
            <input
              id={`${id}-room`}
              aria-label={`${where}: room`}
              value={roomValue}
              maxLength={MAX_LEN.room}
              list={ROOMS_LIST_ID}
              placeholder="No room"
              onChange={(e) => setRoom(key, e.target.value)}
              className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
            />
            <ClassFieldError message={err("room")} />
            <button
              type="button"
              onClick={() => togglePin(key)}
              aria-pressed={Boolean(cell.pinned)}
              aria-label={`${cell.pinned ? "Unpin" : "Pin"} ${where}`}
              title={
                cell.pinned
                  ? "Pinned: generating the timetable keeps this lesson here. Click to unpin."
                  : "Pin: generating the timetable keeps this lesson here."
              }
              className={cn(
                "inline-flex items-center gap-1 rounded px-1 py-0.5 text-xs",
                cell.pinned
                  ? "bg-primary/10 font-medium text-primary"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {cell.pinned ? (
                <Pin className="h-3 w-3" aria-hidden />
              ) : (
                <PinOff className="h-3 w-3" aria-hidden />
              )}
              {cell.pinned ? "Pinned" : "Pin"}
            </button>
            {teacherOff && (
              <p className="flex items-center gap-1 text-xs text-amber-700 dark:text-amber-400">
                <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden />
                The teacher can&apos;t teach then.
              </p>
            )}
          </>
        )}
      </div>
    );
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "School", href: "/school" },
          { label: "Classes", href: "/school/classes" },
          { label: schoolClass.name, href: `/school/classes/${schoolClass.id}` },
        ]}
        title={`Timetable · ${term?.name ?? ""}`}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton
              onClick={discard}
              disabled={!dirty || mutation.isPending}
              title={!dirty ? "Nothing to discard" : undefined}
            >
              Discard
            </GhostButton>
            <PrimaryButton
              onClick={save}
              disabled={!dirty || mutation.isPending}
              title={!dirty ? "Nothing has changed yet" : undefined}
            >
              {mutation.isPending ? "Saving…" : "Save"}
            </PrimaryButton>
          </div>
        }
      />

      <div className="flex shrink-0 flex-wrap items-center gap-3 border-b border-border bg-card px-4 py-2.5 text-sm">
        <label htmlFor="tt-term" className="text-muted-foreground">Term</label>
        <SearchableSelect
          id="tt-term"
          value={termId}
          onChange={(v) => {
            if (v !== termId) guard(() => onTermChange(v));
          }}
          options={termOpts}
          searchPlaceholder="Search terms…"
          className="w-full sm:w-56"
        />
        <span className="text-muted-foreground">{year.name}</span>
        {saved.calendar_published ? (
          <StatusPill tone="good">On teachers&apos; Calendars</StatusPill>
        ) : (
          <StatusPill tone="neutral">Not published to Calendar</StatusPill>
        )}
        <Link
          href={`/school/timetable?term_id=${termId}&class_id=${schoolClass.id}`}
          className="ml-auto text-primary hover:underline"
        >
          View timetable
        </Link>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        {banner && (
          <div
            role="alert"
            className="mb-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
          >
            {banner}
          </div>
        )}
        {saved.calendar_needs_publish && (
          <div className="mb-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
            Calendar needs publishing again: {term?.name ?? "this term"}{" "}was on the teachers&apos;
            Calendars and these lessons changed. A school manager publishes it from the{" "}
            <Link href={`/school/timetable?term_id=${termId}`} className="underline">
              timetable page
            </Link>
            .
          </div>
        )}

        <datalist id={ROOMS_LIST_ID}>
          {knownRooms.map((r) => (
            <option key={r} value={r} />
          ))}
        </datalist>
        <div className="flex flex-col gap-6 xl:flex-row">
          <div className="min-w-0 flex-1">
            {rows.length === 0 ? (
              <div className="rounded-lg border border-dashed border-border px-6 py-12 text-center text-sm text-muted-foreground">
                No periods yet: the school day&apos;s periods are the rows of the timetable.{" "}
                <Link href="/school/config/periods" className="text-primary hover:underline">
                  Periods
                </Link>
              </div>
            ) : schoolClass.subjects.length === 0 ? (
              <div className="rounded-lg border border-dashed border-border px-6 py-12 text-center text-sm text-muted-foreground">
                {schoolClass.name} has no subjects yet. Add them on the{" "}
                <Link href={`/school/classes/${schoolClass.id}`} className="text-primary hover:underline">
                  class page
                </Link>{" "}
                first.
              </div>
            ) : (
              <WeekGrid
                periods={rows}
                days={days}
                schoolDays={saved.school_days}
                cellClassName="min-w-[11rem]"
                renderCell={renderCell}
              />
            )}
          </div>

          <aside className="w-full shrink-0 xl:w-72">
            <div className="rounded-lg border border-border">
              <div className="border-b border-border px-4 py-2.5">
                <h2 className="text-sm font-semibold">Periods placed</h2>
                <p className="text-xs tabular-nums text-muted-foreground">
                  {totalPlaced} placed{totalWanted > 0 ? ` of ${totalWanted} a week` : ""}
                </p>
              </div>
              <ul className="divide-y divide-border text-sm">
                {schoolClass.subjects.map((s) => {
                  const n = placed.get(s.id) ?? 0;
                  const want = s.periods_per_week;
                  const tone =
                    want == null ? "neutral" : n < want ? "under" : n > want ? "over" : "ok";
                  return (
                    <li key={s.id} className="flex items-center justify-between gap-3 px-4 py-2">
                      <span className="min-w-0">
                        <span className="block truncate" title={s.subject.name}>{s.subject.name}</span>
                        <span className="block truncate text-xs text-muted-foreground">
                          {s.teacher?.name ?? "No teacher"}
                          {s.double_periods > 0 &&
                            ` · ${s.double_periods} double${s.double_periods === 1 ? "" : "s"}`}
                        </span>
                      </span>
                      <span
                        className={cn(
                          "shrink-0 rounded-md px-1.5 py-0.5 text-xs font-medium tabular-nums",
                          tone === "ok" && "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
                          tone === "under" && "bg-amber-500/10 text-amber-700 dark:text-amber-400",
                          tone === "over" && "bg-destructive/10 text-destructive",
                          tone === "neutral" && "bg-muted text-muted-foreground",
                        )}
                        title={
                          tone === "under"
                            ? `${want! - n} more to place`
                            : tone === "over"
                              ? `${n - want!} more than the periods per week`
                              : want == null
                                ? "No periods per week set for this subject"
                                : "As planned"
                        }
                      >
                        {n} / {want ?? "–"}
                      </span>
                    </li>
                  );
                })}
                {schoolClass.subjects.length === 0 && (
                  <li className="px-4 py-4 text-center text-muted-foreground">No subjects.</li>
                )}
              </ul>
            </div>
            <p className="mt-2 text-xs text-muted-foreground">
              A teacher left as it is follows the subject&apos;s teacher on the class page; a room
              left as it is follows the subject&apos;s room, else the class&apos;s room (
              {schoolClass.room || "none"}). A pinned lesson stays where it is when the term&apos;s
              timetable is generated.
            </p>
          </aside>
        </div>
      </div>
      {dialog}
    </div>
  );
}

// ── Loading ───────────────────────────────────────────────────────────────────

const FILTER_DEFAULTS = { term_id: "" };

function EditorLoader() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);

  const { data: schoolClass, error: classError } = useQuery({
    queryKey: queryKeys.school.classes.detail(id),
    queryFn: () => fetchClass(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });
  const yearId = schoolClass?.academic_year.id ?? "";
  const { data: year, error: yearError } = useQuery({
    queryKey: queryKeys.school.year(yearId),
    queryFn: () => fetchAcademicYear(yearId),
    enabled: Boolean(yearId),
  });
  const { data: periods, error: periodsError } = useQuery({
    queryKey: queryKeys.school.periods(),
    queryFn: fetchPeriods,
  });
  const { data: teachers = [] } = useQuery({
    queryKey: queryKeys.school.teachers.options(),
    queryFn: fetchTeacherOptions,
  });

  // Only a term of the class's own year; otherwise the current one, or the first.
  const terms = year?.terms ?? [];
  const termId = terms.some((t) => t.id === filters.term_id)
    ? filters.term_id
    : (terms.find((t) => t.is_current)?.id ?? terms[0]?.id ?? "");

  const viewParams = { term_id: termId, class_id: id };
  const { data: timetable, error: ttError } = useQuery({
    queryKey: queryKeys.school.timetable.view(viewParams),
    queryFn: () => fetchTimetable(viewParams),
    enabled: Boolean(termId),
  });

  if (isNotFound(classError)) {
    return <RecordNotFound listHref="/school/classes" listLabel="Classes" what="class" />;
  }
  const error = classError ?? yearError ?? periodsError ?? ttError;
  if (error) {
    return (
      <div className="p-6 text-sm text-destructive">
        {Object.values(fieldErrorsFrom(error)).join(" ") ||
          formErrorFrom(error, "Couldn't load this timetable.")}
      </div>
    );
  }
  if (schoolClass && year && terms.length === 0) {
    return (
      <div className="p-6 text-sm text-muted-foreground">
        {year.name} has no terms yet, so {schoolClass.name} has no timetable to fill.
      </div>
    );
  }
  if (!schoolClass || !year || !periods || !timetable) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  return (
    <TimetableGridEditor
      key={`${schoolClass.id}:${termId}`}
      schoolClass={schoolClass}
      year={year}
      termId={termId}
      periods={periods}
      teachers={teachers}
      timetable={timetable}
      onTermChange={(t) => setFilters({ term_id: t })}
    />
  );
}

export function ClassTimetableEditor() {
  return (
    <PermissionGate appId="school" action="update" fallback={<AccessDenied />}>
      <EditorLoader />
    </PermissionGate>
  );
}
