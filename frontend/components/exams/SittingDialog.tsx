"use client";

/**
 * Add or change one sitting of an exam timetable: one paper at one date and
 * time, written by one or more classes, each in a room of the register and
 * marked under one of its assessments, with the teachers who invigilate.
 *
 * - The classes offered are those taught the subject this year (with how many
 *   students write it: an elective's takers only).
 * - A class's room starts as its own room when that is in the register; its
 *   assessment starts as the one the API would link on save.
 * - The API refuses clashes (a class, room or invigilator busy at that time,
 *   a student taking two electives at once) under the line that clashes, and
 *   the page lists warnings (rooms over their seats, lessons at that time)
 *   after saving: a warning does not stop the save.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";

import { ErpInput, ErpTextarea, Field, GhostButton, PrimaryButton } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  TIMETABLE_MAX_LEN,
  addSitting,
  fetchSittingClassOptions,
  updateSitting,
  type ExamTimetable,
  type Sitting,
  type SittingClassOption,
} from "@/lib/exams";
import { queryKeys } from "@/lib/query-keys";
import { fetchRooms, fetchSubjectOptions, fetchTeacherOptions } from "@/lib/school";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

interface ClassLine {
  class_id: string;
  room_id: string;
  assessment_id: string;
}

interface InvigilatorLine {
  teacher_id: string;
  room_id: string;
}

interface Draft {
  subject_id: string;
  paper: string;
  date: string;
  start_time: string;
  end_time: string;
  notes: string;
  classes: ClassLine[];
  invigilators: InvigilatorLine[];
}

const EMPTY_CLASS: ClassLine = { class_id: "", room_id: "", assessment_id: "" };
const EMPTY_INVIGILATOR: InvigilatorLine = { teacher_id: "", room_id: "" };

function draftOf(sitting: Sitting | null, timetable: ExamTimetable): Draft {
  if (!sitting) {
    return {
      subject_id: "",
      paper: "",
      date: timetable.start_date,
      start_time: "09:00",
      end_time: "11:00",
      notes: "",
      classes: [],
      invigilators: [],
    };
  }
  return {
    subject_id: sitting.subject.id,
    paper: sitting.paper ?? "",
    date: sitting.date,
    start_time: sitting.start_time,
    end_time: sitting.end_time,
    notes: sitting.notes ?? "",
    classes: sitting.classes.map((c) => ({
      class_id: c.school_class.id,
      room_id: c.room?.id ?? "",
      assessment_id: c.assessment?.id ?? "",
    })),
    invigilators: sitting.invigilators.map((i) => ({
      teacher_id: i.teacher.id,
      room_id: i.room?.id ?? "",
    })),
  };
}

/** A class line as the option says it should start. */
export function lineFor(option: SittingClassOption, roomIds: Set<string>): ClassLine {
  return {
    class_id: option.class_id,
    room_id: option.home_room_id && roomIds.has(option.home_room_id) ? option.home_room_id : "",
    assessment_id: option.default_assessment_id ?? "",
  };
}

/** "Hall seats 60 but 64 students write here." for each room the lines
 *  overfill, worked out from the options' student counts. */
export function seatWarnings(
  lines: ClassLine[],
  options: SittingClassOption[],
  rooms: { id: string; name: string; seats: number | null }[],
): string[] {
  const students = new Map(options.map((o) => [o.class_id, o.students]));
  const load = new Map<string, number>();
  for (const line of lines) {
    if (!line.room_id || !line.class_id) continue;
    load.set(line.room_id, (load.get(line.room_id) ?? 0) + (students.get(line.class_id) ?? 0));
  }
  const out: string[] = [];
  for (const room of rooms) {
    const n = load.get(room.id);
    if (n !== undefined && room.seats !== null && n > room.seats) {
      out.push(`${room.name} seats ${room.seats} but ${n} students write here.`);
    }
  }
  return out;
}

const same = (a: Draft, b: Draft) => JSON.stringify(a) === JSON.stringify(b);

export function SittingDialog({
  timetable,
  sitting,
  onClose,
  onSaved,
}: {
  timetable: ExamTimetable;
  /** Null: a new sitting. */
  sitting: Sitting | null;
  onClose: () => void;
  onSaved: (sitting: Sitting) => void;
}) {
  const { formatDate } = useSettings();
  const initial = useMemo(() => draftOf(sitting, timetable), [sitting, timetable]);
  const [draft, setDraft] = useState<Draft>(initial);
  const [errors, setErrors] = useState<FieldErrors>({});

  const { data: subjects } = useQuery({
    queryKey: queryKeys.school.subjects.options(),
    queryFn: fetchSubjectOptions,
  });
  const { data: teachers } = useQuery({
    queryKey: queryKeys.school.teachers.options(),
    queryFn: fetchTeacherOptions,
  });
  const roomParams = { active: true, size: 100 };
  const { data: roomPage } = useQuery({
    queryKey: queryKeys.school.rooms.list(roomParams),
    queryFn: () => fetchRooms(roomParams),
  });
  const { data: options, isFetching: optionsLoading } = useQuery({
    queryKey: queryKeys.exams.timetables.classOptions(timetable.id, draft.subject_id),
    queryFn: () => fetchSittingClassOptions(timetable.id, draft.subject_id),
    enabled: draft.subject_id !== "",
  });

  // The register's active rooms, plus an inactive one this sitting already
  // uses (so it still shows by name; the API says to pick another).
  const rooms = useMemo(() => {
    const list = (roomPage?.items ?? []).map((r) => ({ id: r.id, name: r.name, seats: r.seats }));
    const known = new Set(list.map((r) => r.id));
    for (const c of sitting?.classes ?? []) {
      if (c.room && !known.has(c.room.id)) {
        list.push({ ...c.room, name: `${c.room.name} (inactive)` });
        known.add(c.room.id);
      }
    }
    return list;
  }, [roomPage, sitting]);
  const roomIds = useMemo(() => new Set((roomPage?.items ?? []).map((r) => r.id)), [roomPage]);
  const optionByClass = useMemo(
    () => new Map((options ?? []).map((o) => [o.class_id, o])),
    [options],
  );

  const dirty = !same(draft, initial);
  const mutation = useMutation({
    mutationFn: () => {
      const body = {
        subject_id: draft.subject_id,
        paper: draft.paper.trim() || null,
        date: draft.date,
        start_time: draft.start_time,
        end_time: draft.end_time,
        notes: draft.notes.trim() || null,
        classes: draft.classes.map((c) => ({
          class_id: c.class_id,
          room_id: c.room_id || null,
          assessment_id: c.assessment_id || null,
        })),
        invigilators: draft.invigilators.map((i) => ({
          teacher_id: i.teacher_id,
          room_id: i.room_id || null,
        })),
      };
      return sitting ? updateSitting(timetable.id, sitting.id, body) : addSitting(timetable.id, body);
    },
    onSuccess: onSaved,
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });
  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const set = (patch: Partial<Draft>, field: string) => {
    setDraft((d) => ({ ...d, ...patch }));
    setErrors((prev) => clearField(prev, field));
  };
  const setClass = (i: number, patch: Partial<ClassLine>, field: keyof ClassLine) => {
    setDraft((d) => ({ ...d, classes: d.classes.map((c, k) => (k === i ? { ...c, ...patch } : c)) }));
    setErrors((prev) => clearField(clearField(prev, `classes.${i}.${field}`), "classes"));
  };
  const setInvigilator = (i: number, patch: Partial<InvigilatorLine>, field: keyof InvigilatorLine) => {
    setDraft((d) => ({
      ...d,
      invigilators: d.invigilators.map((v, k) => (k === i ? { ...v, ...patch } : v)),
    }));
    setErrors((prev) => clearField(prev, `invigilators.${i}.${field}`));
  };
  // Line errors are keyed by position: removing a line shifts them, so they go.
  const dropLineErrors = (prefix: string) =>
    setErrors((prev) => Object.fromEntries(Object.entries(prev).filter(([k]) => !k.startsWith(prefix))));

  const pickedClasses = new Set(draft.classes.map((c) => c.class_id));
  const unpicked = (options ?? []).filter((o) => !pickedClasses.has(o.class_id));
  const usedRoomIds = new Set(draft.classes.map((c) => c.room_id).filter(Boolean));
  const usedRooms = rooms.filter((r) => usedRoomIds.has(r.id));
  const warnings = seatWarnings(draft.classes, options ?? [], rooms);

  const submit = () => {
    const next: FieldErrors = {};
    if (!draft.subject_id) next.subject_id = "Subject is required.";
    if (!draft.date) next.date = "Date is required.";
    else if (draft.date < timetable.start_date || draft.date > timetable.end_date)
      next.date = `Date must be within the timetable (${formatDate(timetable.start_date)} to ${formatDate(timetable.end_date)}).`;
    if (!draft.start_time) next.start_time = "Start time is required.";
    if (!draft.end_time) next.end_time = "End time is required.";
    else if (draft.start_time && draft.end_time <= draft.start_time)
      next.end_time = "End time must be after Start time.";
    if (draft.subject_id && draft.classes.length === 0) next.classes = "Add at least one class.";
    draft.classes.forEach((c, i) => {
      if (!c.class_id) next[`classes.${i}.class_id`] = "Class is required.";
    });
    const seen = new Set<string>();
    draft.invigilators.forEach((v, i) => {
      if (!v.teacher_id) next[`invigilators.${i}.teacher_id`] = "Teacher is required.";
      else if (seen.has(v.teacher_id)) next[`invigilators.${i}.teacher_id`] = "This teacher is listed twice.";
      seen.add(v.teacher_id);
      if (v.room_id && !usedRoomIds.has(v.room_id))
        next[`invigilators.${i}.room_id`] = "No class of this sitting writes in that room.";
    });
    setErrors(next);
    if (Object.keys(next).length) return;
    mutation.mutate();
  };

  const fieldKeys = mutation.error ? Object.keys(fieldErrorsFrom(mutation.error)) : [];
  const banner =
    mutation.error && fieldKeys.length === 0
      ? formErrorFrom(mutation.error, "Couldn't save the sitting.")
      : null;
  const close = () => guard(onClose);
  const err = (key: string) =>
    errors[key] ? <p className="text-xs text-destructive">{errors[key]}</p> : null;

  const subjectOptions = (subjects ?? []).map((s) => ({ value: s.id, label: s.name }));
  if (sitting && !subjectOptions.some((o) => o.value === sitting.subject.id)) {
    subjectOptions.unshift({ value: sitting.subject.id, label: sitting.subject.name });
  }
  const roomChoices = [{ value: "", label: "—" }, ...rooms.map((r) => ({ value: r.id, label: r.seats ? `${r.name} (${r.seats} seats)` : r.name }))];

  return (
    <Modal open onClose={close} title={sitting ? `Edit ${sitting.label}` : "Add a sitting"} maxWidth="max-w-3xl">
      <div className="space-y-4">
        {banner && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Subject" required htmlFor="sitting-subject">
            <SearchableSelect
              id="sitting-subject"
              value={draft.subject_id}
              onChange={(id) => {
                if (id === draft.subject_id) return;
                // Another subject is taught to other classes: start the lines again.
                set({ subject_id: id, classes: [] }, "subject_id");
                dropLineErrors("classes");
              }}
              options={subjectOptions}
              placeholder="Pick a subject"
              searchPlaceholder="Search subjects…"
            />
            {err("subject_id")}
          </Field>
          <Field label="Paper" help="Paper 1, Practical… Blank when the subject has one paper.">
            <ErpInput
              value={draft.paper}
              maxLength={TIMETABLE_MAX_LEN.paper}
              onChange={(e) => set({ paper: e.target.value }, "paper")}
            />
            {err("paper")}
          </Field>
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Date" required>
            <ErpInput
              type="date"
              value={draft.date}
              min={timetable.start_date}
              max={timetable.end_date}
              onChange={(e) => set({ date: e.target.value }, "date")}
            />
            {err("date")}
          </Field>
          <Field label="Starts" required>
            <ErpInput
              type="time"
              value={draft.start_time}
              onChange={(e) => set({ start_time: e.target.value }, "start_time")}
            />
            {err("start_time")}
          </Field>
          <Field label="Ends" required>
            <ErpInput
              type="time"
              value={draft.end_time}
              min={draft.start_time || undefined}
              onChange={(e) => set({ end_time: e.target.value }, "end_time")}
            />
            {err("end_time")}
          </Field>
        </div>

        <section aria-labelledby="sitting-classes" className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="sitting-classes" className="text-sm font-medium">
              Classes <span className="text-destructive">*</span>
            </h3>
            {draft.subject_id && unpicked.length > 0 && (
              <div className="flex gap-2">
                <GhostButton
                  onClick={() => {
                    set(
                      { classes: [...draft.classes, ...unpicked.map((o) => lineFor(o, roomIds))] },
                      "classes",
                    );
                  }}
                >
                  Add every class ({unpicked.length})
                </GhostButton>
                <GhostButton onClick={() => set({ classes: [...draft.classes, EMPTY_CLASS] }, "classes")}>
                  <Plus className="size-3.5" aria-hidden="true" />
                  Add a class
                </GhostButton>
              </div>
            )}
          </div>
          {!draft.subject_id && (
            <p className="text-sm text-muted-foreground">Pick the subject first: the classes taught it are offered.</p>
          )}
          {draft.subject_id && !optionsLoading && (options ?? []).length === 0 && (
            <p className="text-sm text-muted-foreground">
              No class is taught this subject in {timetable.academic_year.name}. Add it to a class in School first.
            </p>
          )}
          {err("classes")}
          {draft.classes.length > 0 && (
            <div className="space-y-2">
              <div className="hidden grid-cols-[1.3fr_1fr_1.2fr_auto] gap-2 text-xs text-muted-foreground sm:grid">
                <span>Class</span>
                <span>Room</span>
                <span>Marked under</span>
                <span className="w-7" />
              </div>
              {draft.classes.map((line, i) => {
                const option = optionByClass.get(line.class_id);
                const classChoices = (options ?? [])
                  .filter((o) => o.class_id === line.class_id || !pickedClasses.has(o.class_id))
                  .map((o) => ({
                    value: o.class_id,
                    label: `${o.class_name}${o.is_elective ? " (elective)" : ""}`,
                  }));
                const existing = sitting?.classes.find((c) => c.school_class.id === line.class_id);
                if (line.class_id && !classChoices.some((c) => c.value === line.class_id) && existing) {
                  classChoices.unshift({ value: existing.school_class.id, label: existing.school_class.name });
                }
                const assessmentChoices = [
                  {
                    value: "",
                    label: option?.default_assessment_id ? "— (linked on save)" : "—",
                  },
                  ...(option?.assessments ?? []).map((a) => ({ value: a.id, label: `${a.name} · ${a.type.name}` })),
                ];
                return (
                  <div
                    key={i}
                    data-testid={`class-line-${i}`}
                    className="grid gap-2 rounded-md border border-border p-2 sm:grid-cols-[1.3fr_1fr_1.2fr_auto] sm:border-0 sm:p-0"
                  >
                    <div>
                      <label htmlFor={`sitting-class-${i}`} className="sr-only">
                        Class {i + 1}
                      </label>
                      <SearchableSelect
                        id={`sitting-class-${i}`}
                        floating
                        value={line.class_id}
                        onChange={(id) => {
                          const o = optionByClass.get(id);
                          setClass(i, o ? lineFor(o, roomIds) : { class_id: id }, "class_id");
                        }}
                        options={classChoices}
                        placeholder="Pick a class"
                        searchPlaceholder="Search classes…"
                      />
                      {option && (
                        <p className="mt-0.5 text-xs text-muted-foreground">
                          {option.students} student{option.students === 1 ? "" : "s"}
                          {option.is_elective ? " take it" : ""}
                        </p>
                      )}
                      {err(`classes.${i}.class_id`)}
                    </div>
                    <div>
                      <label htmlFor={`sitting-class-room-${i}`} className="sr-only">
                        Room for class {i + 1}
                      </label>
                      <SearchableSelect
                        id={`sitting-class-room-${i}`}
                        floating
                        value={line.room_id}
                        onChange={(id) => setClass(i, { room_id: id }, "room_id")}
                        options={roomChoices}
                        placeholder="—"
                        searchPlaceholder="Search rooms…"
                      />
                      {err(`classes.${i}.room_id`)}
                    </div>
                    <div>
                      <label htmlFor={`sitting-class-assessment-${i}`} className="sr-only">
                        Assessment for class {i + 1}
                      </label>
                      <SearchableSelect
                        id={`sitting-class-assessment-${i}`}
                        floating
                        value={line.assessment_id}
                        onChange={(id) => setClass(i, { assessment_id: id }, "assessment_id")}
                        options={assessmentChoices}
                        placeholder="—"
                        disabled={!line.class_id}
                      />
                      {err(`classes.${i}.assessment_id`)}
                    </div>
                    <button
                      type="button"
                      aria-label={`Remove ${option?.class_name ?? existing?.school_class.name ?? "this class"}`}
                      title="Remove the class"
                      onClick={() => {
                        set({ classes: draft.classes.filter((_, k) => k !== i) }, "classes");
                        dropLineErrors("classes.");
                      }}
                      className="h-8 self-start rounded p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <Trash2 className="size-4" aria-hidden="true" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
          {rooms.length === 0 && roomPage && (
            <p className="text-xs text-muted-foreground">
              The room register is empty: add rooms under School → Configuration → Rooms.
            </p>
          )}
          {warnings.length > 0 && (
            <ul role="status" className="space-y-0.5 text-xs text-amber-700 dark:text-amber-300">
              {warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}
        </section>

        <section aria-labelledby="sitting-invigilators" className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="sitting-invigilators" className="text-sm font-medium">
              Invigilators
            </h3>
            <GhostButton
              onClick={() => set({ invigilators: [...draft.invigilators, EMPTY_INVIGILATOR] }, "invigilators")}
            >
              <Plus className="size-3.5" aria-hidden="true" />
              Add an invigilator
            </GhostButton>
          </div>
          {draft.invigilators.length === 0 && (
            <p className="text-sm text-muted-foreground">
              Nobody yet. Invigilators get the sitting on their calendar when the timetable is published.
            </p>
          )}
          {draft.invigilators.map((line, i) => {
            const taken = new Set(draft.invigilators.filter((_, k) => k !== i).map((v) => v.teacher_id));
            const teacherChoices = (teachers ?? [])
              .filter((t) => !taken.has(t.id))
              .map((t) => ({ value: t.id, label: t.name }));
            const existing = sitting?.invigilators.find((v) => v.teacher.id === line.teacher_id);
            if (line.teacher_id && !teacherChoices.some((t) => t.value === line.teacher_id) && existing) {
              teacherChoices.unshift({ value: existing.teacher.id, label: existing.teacher.name });
            }
            const name = teacherChoices.find((t) => t.value === line.teacher_id)?.label;
            return (
              <div
                key={i}
                data-testid={`invigilator-line-${i}`}
                className="grid gap-2 sm:grid-cols-[1.5fr_1fr_auto]"
              >
                <div>
                  <label htmlFor={`sitting-invigilator-${i}`} className="sr-only">
                    Invigilator {i + 1}
                  </label>
                  <SearchableSelect
                    id={`sitting-invigilator-${i}`}
                    floating
                    value={line.teacher_id}
                    onChange={(id) => setInvigilator(i, { teacher_id: id }, "teacher_id")}
                    options={teacherChoices}
                    placeholder="Pick a teacher"
                    searchPlaceholder="Search teachers…"
                  />
                  {err(`invigilators.${i}.teacher_id`)}
                </div>
                <div>
                  <label htmlFor={`sitting-invigilator-room-${i}`} className="sr-only">
                    Room for invigilator {i + 1}
                  </label>
                  <SearchableSelect
                    id={`sitting-invigilator-room-${i}`}
                    floating
                    value={line.room_id}
                    onChange={(id) => setInvigilator(i, { room_id: id }, "room_id")}
                    options={[
                      { value: "", label: "Every room" },
                      ...usedRooms.map((r) => ({ value: r.id, label: r.name })),
                    ]}
                    placeholder="Every room"
                  />
                  {err(`invigilators.${i}.room_id`)}
                </div>
                <button
                  type="button"
                  aria-label={`Remove ${name ?? "this invigilator"}`}
                  title="Remove the invigilator"
                  onClick={() => {
                    set({ invigilators: draft.invigilators.filter((_, k) => k !== i) }, "invigilators");
                    dropLineErrors("invigilators.");
                  }}
                  className="h-8 self-start rounded p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                >
                  <Trash2 className="size-4" aria-hidden="true" />
                </button>
              </div>
            );
          })}
        </section>

        <Field label="Notes" help="Printed under the paper on the timetable (calculators allowed, bring a ruler…).">
          <ErpTextarea
            rows={2}
            maxLength={TIMETABLE_MAX_LEN.sittingNotes}
            value={draft.notes}
            onChange={(e) => set({ notes: e.target.value }, "notes")}
          />
          {err("notes")}
        </Field>

        {timetable.status === "published" && (
          <p className="text-xs text-muted-foreground">
            The timetable is published: a change takes this sitting off the invigilators&apos; calendars
            until it is published again. Families see the change on the portal at once.
          </p>
        )}

        <div className="flex justify-end gap-2">
          <GhostButton onClick={close} disabled={mutation.isPending}>
            Cancel
          </GhostButton>
          <PrimaryButton
            onClick={submit}
            disabled={mutation.isPending || (sitting !== null && !dirty)}
            title={sitting !== null && !dirty ? "Nothing has changed yet" : undefined}
          >
            {mutation.isPending ? "Saving…" : sitting ? "Save" : "Add sitting"}
          </PrimaryButton>
        </div>
      </div>
      {dialog}
    </Modal>
  );
}
