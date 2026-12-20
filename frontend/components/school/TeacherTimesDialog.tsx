"use client";

/**
 * The times a teacher can't teach: a week of school days by teaching periods,
 * each cell ticked off or not. Generating a term's timetable never places
 * their lessons then; a lesson placed there by hand is allowed and marked.
 * Saved whole (the PUT replaces the list); the change goes on the teacher's
 * HR employee record's history.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Modal } from "@/components/shared/Modal";
import { GhostButton, PrimaryButton } from "@/components/erp";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  WEEKDAY_LABELS,
  fetchPeriods,
  fetchSchoolProfile,
  fetchTeacherTimes,
  hm,
  saveTeacherTimes,
  type Teacher,
  type TeacherTime,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";

const key = (weekday: number, periodId: string) => `${weekday}:${periodId}`;

export function timesToKeys(times: TeacherTime[]): string[] {
  return times.map((t) => key(t.weekday, t.period_id)).sort();
}

export function keysToTimes(keys: Iterable<string>): TeacherTime[] {
  return [...keys].sort().map((k) => {
    const [day, period] = k.split(":");
    return { weekday: Number(day), period_id: period };
  });
}

export function TeacherTimesDialog({
  teacher,
  canEdit,
  onClose,
}: {
  teacher: Pick<Teacher, "id" | "name">;
  canEdit: boolean;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const { data: times, error: loadError } = useQuery({
    queryKey: queryKeys.school.teachers.times(teacher.id),
    queryFn: () => fetchTeacherTimes(teacher.id),
  });
  const { data: periods = [] } = useQuery({
    queryKey: queryKeys.school.periods(),
    queryFn: fetchPeriods,
  });
  const { data: profile } = useQuery({
    queryKey: queryKeys.school.profile(),
    queryFn: fetchSchoolProfile,
  });

  const [picked, setPicked] = useState<Set<string> | null>(null);
  const savedKeys = useMemo(() => timesToKeys(times?.unavailable ?? []), [times]);
  const current = picked ?? new Set(savedKeys);
  const dirty = picked !== null && JSON.stringify([...picked].sort()) !== JSON.stringify(savedKeys);

  const teaching = periods
    .filter((p) => p.is_active && !p.is_break)
    .sort((a, b) => a.sequence - b.sequence);
  const days = profile?.school_days ?? [];

  const mutation = useMutation({
    mutationFn: () => saveTeacherTimes(teacher.id, keysToTimes(current)),
    onSuccess: (res) => {
      queryClient.setQueryData(queryKeys.school.teachers.times(teacher.id), res);
      queryClient.invalidateQueries({ queryKey: queryKeys.school.timetable.all() });
      setPicked(null);
      toast("Teaching times saved");
      onClose();
    },
  });
  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const toggle = (k: string) => {
    if (!canEdit) return;
    const next = new Set(current);
    if (next.has(k)) next.delete(k);
    else next.add(k);
    setPicked(next);
    mutation.reset();
  };
  const toggleDay = (day: number) => {
    if (!canEdit) return;
    const keys = teaching.map((p) => key(day, p.id));
    const allOff = keys.every((k) => current.has(k));
    const next = new Set(current);
    for (const k of keys) {
      if (allOff) next.delete(k);
      else next.add(k);
    }
    setPicked(next);
    mutation.reset();
  };

  const error = mutation.error
    ? Object.values(fieldErrorsFrom(mutation.error)).join(" ") ||
      formErrorFrom(mutation.error, "Couldn't save the teaching times.")
    : loadError
      ? formErrorFrom(loadError, "Couldn't load the teaching times.")
      : null;
  const offCount = current.size;

  return (
    <Modal open onClose={() => guard(onClose)} title={`Teaching times · ${teacher.name}`} maxWidth="max-w-3xl">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          {canEdit
            ? "Tick the periods this teacher can't teach. Generating a timetable never puts their lessons there; a lesson placed there by hand is marked."
            : "The periods this teacher can't teach."}
        </p>
        {error && (
          <div role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            {error}
          </div>
        )}
        {!times || !profile ? (
          <div className="h-40 animate-pulse rounded-lg bg-muted/40" />
        ) : teaching.length === 0 || days.length === 0 ? (
          <p className="rounded-lg border border-dashed border-border px-4 py-8 text-center text-sm text-muted-foreground">
            The school has no teaching periods or school days yet.
          </p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full border-collapse text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th scope="col" className="px-3 py-2 font-medium">Period</th>
                  {days.map((d) => (
                    <th key={d} scope="col" className="px-2 py-2 text-center font-medium">
                      {canEdit ? (
                        <button
                          type="button"
                          onClick={() => toggleDay(d)}
                          className="underline-offset-2 hover:underline"
                          title={`Tick or clear every period on ${WEEKDAY_LABELS[d]}`}
                        >
                          {WEEKDAY_LABELS[d]}
                        </button>
                      ) : (
                        WEEKDAY_LABELS[d]
                      )}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {teaching.map((p) => (
                  <tr key={p.id} className="border-t border-border">
                    <th scope="row" className="px-3 py-1.5 text-left font-normal">
                      <span className="block max-w-[8rem] truncate font-medium" title={p.name}>
                        {p.name}
                      </span>
                      <span className="block text-xs tabular-nums text-muted-foreground">
                        {hm(p.start_time)}–{hm(p.end_time)}
                      </span>
                    </th>
                    {days.map((d) => {
                      const k = key(d, p.id);
                      const off = current.has(k);
                      return (
                        <td key={d} className="border-l border-border px-2 py-1.5 text-center">
                          <label
                            className={cn(
                              "inline-flex cursor-pointer items-center gap-1 rounded px-1.5 py-0.5 text-xs",
                              off
                                ? "bg-amber-500/15 font-medium text-amber-800 dark:text-amber-300"
                                : "text-muted-foreground",
                              !canEdit && "cursor-default",
                            )}
                          >
                            <input
                              type="checkbox"
                              checked={off}
                              disabled={!canEdit}
                              onChange={() => toggle(k)}
                              aria-label={`Can't teach ${WEEKDAY_LABELS[d]} ${p.name}`}
                              className="size-3.5"
                            />
                            {off ? "Can't" : "Free"}
                          </label>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {times && times.lessons_then.length > 0 && (
          <div className="rounded-md border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm text-amber-800 dark:text-amber-300">
            <p className="font-medium">Lessons this term already at those times:</p>
            <ul className="mt-1 list-disc pl-5">
              {times.lessons_then.map((l) => (
                <li key={l}>{l}</li>
              ))}
            </ul>
          </div>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs tabular-nums text-muted-foreground">
            {offCount === 0 ? "Free every period." : `${offCount} period${offCount === 1 ? "" : "s"} ticked off.`}
          </span>
          <div className="flex gap-2">
            <GhostButton onClick={() => guard(onClose)}>{canEdit ? "Cancel" : "Close"}</GhostButton>
            {canEdit && (
              <PrimaryButton
                onClick={() => mutation.mutate()}
                disabled={!dirty || mutation.isPending}
                title={!dirty ? "Nothing has changed yet" : undefined}
              >
                {mutation.isPending ? "Saving…" : "Save"}
              </PrimaryButton>
            )}
          </div>
        </div>
      </div>
      {dialog}
    </Modal>
  );
}
