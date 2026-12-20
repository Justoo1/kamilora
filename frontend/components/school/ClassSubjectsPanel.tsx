"use client";

/**
 * The subjects a class takes, who teaches each, how many periods a week, how
 * many of them are double periods and the room its lessons use (blank: the
 * class's room). Edited as one table and saved together (PUT replaces the
 * whole list), so a half-made change never reaches the server.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";

import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ErpInput, GhostButton, PrimaryButton, StatusPill } from "@/components/erp";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  CLASS_RES_MODEL,
  MAX_DOUBLE_PERIODS,
  MAX_LEN,
  fetchRoomOptions,
  fetchSubjectOptions,
  fetchTeacherOptions,
  refreshChatter,
  setClassSubjects,
  type ClassSubjectInput,
  type SchoolClass,
} from "@/lib/school";

import { ClassFieldError } from "./ClassFailureList";

const NO_TEACHER = "";
const MAX_PERIODS = 60;

interface Row {
  key: number;
  subject_id: string;
  teacher_id: string;
  periods: string;
  doubles: string;
  room: string;
}

const ROOMS_LIST_ID = "class-subject-rooms";

/** Row keys only need to be unique while the page is open. */
let rowSeq = 0;
const nextKey = () => ++rowSeq;

function rowsFrom(c: SchoolClass): Row[] {
  return c.subjects.map((s) => ({
    key: nextKey(),
    subject_id: s.subject.id,
    teacher_id: s.teacher?.id ?? NO_TEACHER,
    periods: s.periods_per_week == null ? "" : String(s.periods_per_week),
    doubles: s.double_periods ? String(s.double_periods) : "",
    room: s.room ?? "",
  }));
}

/** What the rows send; also what "dirty" compares, so row keys don't count. */
function toInput(rows: Row[]): ClassSubjectInput[] {
  return rows.map((r) => ({
    subject_id: r.subject_id,
    teacher_id: r.teacher_id || null,
    periods_per_week: r.periods.trim() === "" ? null : Number(r.periods),
    double_periods: r.doubles.trim() === "" ? 0 : Number(r.doubles),
    room: r.room.trim().replace(/\s+/g, " ") || null,
  }));
}

export function ClassSubjectsPanel({ schoolClass }: { schoolClass: SchoolClass }) {
  const perms = useAppPermissions("school");
  const canEdit = perms.canUpdate;
  const queryClient = useQueryClient();

  const [saved, setSaved] = useState<SchoolClass>(schoolClass);
  const [rows, setRows] = useState<Row[]>(() => rowsFrom(schoolClass));
  const [errors, setErrors] = useState<FieldErrors>({});

  const { data: subjects = [] } = useQuery({
    queryKey: queryKeys.school.subjects.options(),
    queryFn: fetchSubjectOptions,
  });
  const { data: teachers = [] } = useQuery({
    queryKey: queryKeys.school.teachers.options(),
    queryFn: fetchTeacherOptions,
  });
  const roomParams = { limit: 500 };
  const { data: knownRooms = [] } = useQuery({
    queryKey: queryKeys.school.rooms.options(roomParams),
    queryFn: () => fetchRoomOptions(roomParams),
    enabled: canEdit,
  });

  // Inactive subjects and teachers already on the class stay pickable for the
  // row that holds them, so opening the table never blanks a saved value.
  const subjectOptions = useMemo(() => {
    const opts = subjects.map((s) => ({ value: s.id, label: `${s.name} (${s.code})` }));
    for (const s of saved.subjects) {
      if (!opts.some((o) => o.value === s.subject.id))
        opts.push({ value: s.subject.id, label: `${s.subject.name} (${s.subject_code}) · inactive` });
    }
    return opts;
  }, [subjects, saved]);
  const teacherOptions = useMemo(() => {
    const opts = [
      { value: NO_TEACHER, label: "—" },
      ...teachers.map((t) => ({ value: t.id, label: t.name })),
    ];
    for (const s of saved.subjects) {
      if (s.teacher && !opts.some((o) => o.value === s.teacher!.id))
        opts.push({ value: s.teacher.id, label: `${s.teacher.name} · inactive` });
    }
    return opts;
  }, [teachers, saved]);
  const coreIds = useMemo(
    () => new Set(subjects.filter((s) => s.is_core).map((s) => s.id)),
    [subjects],
  );

  const baseline = useMemo(
    () =>
      JSON.stringify(
        saved.subjects.map((s) => ({
          subject_id: s.subject.id,
          teacher_id: s.teacher?.id ?? null,
          periods_per_week: s.periods_per_week,
          double_periods: s.double_periods,
          room: s.room,
        })),
      ),
    [saved],
  );
  const dirty = JSON.stringify(toInput(rows)) !== baseline;

  const mutation = useMutation({
    mutationFn: (input: ClassSubjectInput[]) => setClassSubjects(schoolClass.id, input),
    onSuccess: (updated) => {
      queryClient.setQueryData(queryKeys.school.classes.detail(updated.id), updated);
      queryClient.invalidateQueries({ queryKey: queryKeys.school.classes.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.school.teachers.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.school.subjects.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.school.timetable.all() });
      refreshChatter(CLASS_RES_MODEL, updated.id);
      setSaved(updated);
      setRows(rowsFrom(updated));
      setErrors({});
      toast("Subjects saved");
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const update = (index: number, patch: Partial<Row>, field: string) => {
    setRows((prev) => prev.map((r, i) => (i === index ? { ...r, ...patch } : r)));
    setErrors((p) => clearField(p, `${index}.${field}`));
  };

  // Errors are keyed by row position, which shifts when a row goes; clear
  // them rather than point at the wrong row.
  const remove = (index: number) => {
    setRows((prev) => prev.filter((_, i) => i !== index));
    setErrors({});
  };

  const add = () =>
    setRows((prev) => [
      ...prev,
      { key: nextKey(), subject_id: "", teacher_id: NO_TEACHER, periods: "", doubles: "", room: "" },
    ]);

  const discard = () =>
    guard(() => {
      setRows(rowsFrom(saved));
      setErrors({});
    });

  const save = () => {
    const next: FieldErrors = {};
    const seen = new Set<string>();
    rows.forEach((r, i) => {
      if (!r.subject_id) next[`${i}.subject_id`] = "Choose a subject, or remove the row.";
      else if (seen.has(r.subject_id)) next[`${i}.subject_id`] = "This subject is listed twice.";
      seen.add(r.subject_id);
      const periods = r.periods.trim() === "" ? null : Number(r.periods);
      if (periods !== null && (!Number.isInteger(periods) || periods < 0 || periods > MAX_PERIODS))
        next[`${i}.periods_per_week`] = `A whole number from 0 to ${MAX_PERIODS}.`;
      if (r.doubles.trim() !== "") {
        const d = Number(r.doubles);
        if (!Number.isInteger(d) || d < 0 || d > MAX_DOUBLE_PERIODS)
          next[`${i}.double_periods`] = `A whole number from 0 to ${MAX_DOUBLE_PERIODS}.`;
        else if (d > 0 && periods === null)
          next[`${i}.double_periods`] = "Set the periods per week first.";
        else if (periods !== null && Number.isInteger(periods) && d > Math.floor(periods / 2)) {
          const most = Math.floor(periods / 2);
          next[`${i}.double_periods`] =
            `${periods} periods a week make at most ${most} double period${most === 1 ? "" : "s"}.`;
        }
      }
    });
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate(toInput(rows));
  };

  // Row messages ("0.subject_id") sit under their row; anything else the
  // server names (`subjects`: "English is on the timetable…") belongs to no
  // row, so it goes in the banner rather than nowhere.
  const rowErrorKeys = /^\d+\./;
  const strayErrors = Object.entries(errors)
    .filter(([k]) => !rowErrorKeys.test(k))
    .map(([, v]) => v);
  const bannerError =
    strayErrors.length > 0
      ? strayErrors.join(" ")
      : mutation.error && Object.keys(errors).length === 0
        ? formErrorFrom(mutation.error, "Couldn't save the subjects.")
        : null;

  return (
    <section className="border-t border-border px-6 py-6">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold">Subjects</h2>
          <p className="text-xs text-muted-foreground">
            {rows.length === 0
              ? "No subjects yet."
              : `${rows.length} subject${rows.length === 1 ? "" : "s"}`}
          </p>
        </div>
        {canEdit && (
          <div className="flex items-center gap-2">
            {dirty && (
              <GhostButton onClick={discard} disabled={mutation.isPending}>
                Discard
              </GhostButton>
            )}
            <PrimaryButton onClick={save} disabled={!dirty || mutation.isPending}>
              {mutation.isPending ? "Saving…" : "Save subjects"}
            </PrimaryButton>
          </div>
        )}
      </div>

      {bannerError && (
        <div className="mb-3 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {bannerError}
        </div>
      )}

      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full min-w-[860px] text-sm">
          <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
            <tr>
              <th className="px-3 py-2 font-medium">Subject</th>
              <th className="px-3 py-2 font-medium">Teacher</th>
              <th className="w-32 px-3 py-2 font-medium">Periods / week</th>
              <th className="w-28 px-3 py-2 font-medium" title="Pairs of back-to-back periods the timetable generator tries to give">
                Doubles
              </th>
              <th className="w-44 px-3 py-2 font-medium" title="Blank: the class's room">
                Room
              </th>
              {canEdit && <th className="w-12 px-3 py-2" aria-label="Remove" />}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && (
              <tr>
                <td colSpan={canEdit ? 6 : 5} className="px-3 py-6 text-center text-muted-foreground">
                  {canEdit ? "Add the subjects this class takes." : "No subjects."}
                </td>
              </tr>
            )}
            {rows.map((row, i) => (
              <tr key={row.key} className="border-t border-border align-top">
                <td className="px-3 py-2">
                  <div className="flex items-center gap-2">
                    <SearchableSelect
                      value={row.subject_id}
                      onChange={(v) => update(i, { subject_id: v }, "subject_id")}
                      options={subjectOptions}
                      placeholder="Choose a subject"
                      searchPlaceholder="Search subjects…"
                      disabled={!canEdit}
                      className="min-w-0 flex-1"
                      floating
                    />
                    {coreIds.has(row.subject_id) && <StatusPill tone="info">Core</StatusPill>}
                  </div>
                  <ClassFieldError message={errors[`${i}.subject_id`]} />
                </td>
                <td className="px-3 py-2">
                  <SearchableSelect
                    value={row.teacher_id}
                    onChange={(v) => update(i, { teacher_id: v }, "teacher_id")}
                    options={teacherOptions}
                    placeholder="—"
                    searchPlaceholder="Search teachers…"
                    disabled={!canEdit}
                    floating
                  />
                  <ClassFieldError message={errors[`${i}.teacher_id`]} />
                </td>
                <td className="px-3 py-2">
                  <ErpInput
                    type="number"
                    inputMode="numeric"
                    min={0}
                    max={MAX_PERIODS}
                    step={1}
                    value={row.periods}
                    onChange={(e) => update(i, { periods: e.target.value }, "periods_per_week")}
                    disabled={!canEdit}
                    aria-label="Periods per week"
                  />
                  <ClassFieldError message={errors[`${i}.periods_per_week`]} />
                </td>
                <td className="px-3 py-2">
                  <ErpInput
                    type="number"
                    inputMode="numeric"
                    min={0}
                    max={MAX_DOUBLE_PERIODS}
                    step={1}
                    value={row.doubles}
                    placeholder="0"
                    onChange={(e) => update(i, { doubles: e.target.value }, "double_periods")}
                    disabled={!canEdit}
                    aria-label="Double periods"
                  />
                  <ClassFieldError message={errors[`${i}.double_periods`]} />
                </td>
                <td className="px-3 py-2">
                  <ErpInput
                    value={row.room}
                    maxLength={MAX_LEN.room}
                    list={ROOMS_LIST_ID}
                    placeholder={saved.room ? `${saved.room} (class)` : "Class's room"}
                    onChange={(e) => update(i, { room: e.target.value }, "room")}
                    disabled={!canEdit}
                    aria-label="Room"
                  />
                  <ClassFieldError message={errors[`${i}.room`]} />
                </td>
                {canEdit && (
                  <td className="px-3 py-2 text-right">
                    <button
                      type="button"
                      onClick={() => remove(i)}
                      className="rounded p-1.5 text-muted-foreground hover:bg-muted hover:text-destructive"
                      title="Remove subject"
                      aria-label="Remove subject"
                    >
                      <Trash2 className="size-4" />
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <datalist id={ROOMS_LIST_ID}>
        {knownRooms.map((r) => (
          <option key={r} value={r} />
        ))}
      </datalist>
      {canEdit && (
        <div className="mt-3">
          <GhostButton onClick={add}>Add subject</GhostButton>
        </div>
      )}
      {dialog}
    </section>
  );
}
