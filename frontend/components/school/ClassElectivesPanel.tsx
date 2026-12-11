"use client";

/**
 * Who takes each elective subject of a class. A core subject is taken by
 * everyone in the class; an elective only by the students chosen here, and
 * only they are on its score sheet and report. Each elective is saved on
 * its own (the server notes the change on the class's audit trail).
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { FilterInput, GhostButton, PrimaryButton } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  CLASS_RES_MODEL,
  fetchClassStudents,
  getClassElectives,
  refreshChatter,
  setClassElectiveStudents,
  type ClassElective,
  type SchoolClass,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

export function ClassElectivesPanel({ schoolClass }: { schoolClass: SchoolClass }) {
  const perms = useAppPermissions("school");
  const [choosing, setChoosing] = useState<ClassElective | null>(null);

  const { data: electives, error, isLoading } = useQuery({
    queryKey: queryKeys.school.electives.class(schoolClass.id),
    queryFn: () => getClassElectives(schoolClass.id),
  });

  return (
    <section className="border-t border-border px-6 py-6">
      <div className="mb-3">
        <h2 className="text-sm font-semibold">Electives</h2>
        <p className="text-xs text-muted-foreground">
          Core subjects are taken by everyone in the class. Choose who takes each elective: only they are on
          its score sheet and report.
        </p>
      </div>
      {error ? (
        <div className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the electives.")}
        </div>
      ) : isLoading || !electives ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : electives.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          This class has no elective subjects. A subject that isn&apos;t core is an elective.
        </p>
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {electives.map((e) => (
            <li key={e.class_subject_id} className="flex flex-wrap items-start justify-between gap-3 px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-foreground">
                  {e.subject.name}{" "}
                  <span className="font-normal text-muted-foreground">
                    · {e.students.length} student{e.students.length === 1 ? "" : "s"}
                  </span>
                </p>
                {e.students.length > 0 ? (
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {e.students.map((s) => (
                      <span
                        key={s.id}
                        className="max-w-[14rem] truncate rounded-md bg-muted px-1.5 py-0.5 text-xs text-foreground"
                        title={`${s.name} · ${s.student_number}`}
                      >
                        {s.name}
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="mt-1 text-xs text-muted-foreground">Nobody takes it yet.</p>
                )}
              </div>
              {perms.canUpdate && (
                <GhostButton onClick={() => setChoosing(e)}>Choose students</GhostButton>
              )}
            </li>
          ))}
        </ul>
      )}
      {choosing && (
        <ChooseStudentsDialog
          schoolClass={schoolClass}
          elective={choosing}
          onClose={() => setChoosing(null)}
        />
      )}
    </section>
  );
}

function ChooseStudentsDialog({
  schoolClass,
  elective,
  onClose,
}: {
  schoolClass: SchoolClass;
  elective: ClassElective;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const original = useMemo(() => new Set(elective.students.map((s) => s.id)), [elective]);
  const [picked, setPicked] = useState<Set<string>>(original);
  const [q, setQ] = useState("");

  const { data: students, isLoading } = useQuery({
    queryKey: queryKeys.school.classes.students(schoolClass.id, false),
    queryFn: () => fetchClassStudents(schoolClass.id, false),
  });
  // Only students in the class now can be chosen.
  const current = useMemo(() => (students ?? []).filter((s) => s.status === "active"), [students]);
  const needle = q.trim().toLowerCase();
  const shown = current.filter(
    (s) => !needle || s.full_name.toLowerCase().includes(needle) || s.student_number.toLowerCase().includes(needle),
  );

  const dirty = picked.size !== original.size || [...picked].some((id) => !original.has(id));
  const { guard, dialog } = useUnsavedChanges(dirty);

  const mutation = useMutation({
    mutationFn: () => setClassElectiveStudents(schoolClass.id, elective.class_subject_id, [...picked]),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.school.electives.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
      refreshChatter(CLASS_RES_MODEL, schoolClass.id);
      toast("Saved");
      onClose();
    },
  });

  const toggle = (id: string) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const fieldError = mutation.error ? Object.values(fieldErrorsFrom(mutation.error))[0] : undefined;
  const banner = mutation.error ? (fieldError ?? formErrorFrom(mutation.error, "Couldn't save the elective.")) : null;
  const allShownPicked = shown.length > 0 && shown.every((s) => picked.has(s.student_id));

  return (
    <>
      <Modal open onClose={() => guard(onClose)} title={`${elective.subject.name} · ${schoolClass.name}`} maxWidth="max-w-lg">
        <div className="space-y-3">
          {banner && (
            <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              {banner}
            </div>
          )}
          <FilterInput
            type="search"
            placeholder="Search students…"
            aria-label="Search students"
            maxLength={200}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>
              {picked.size} of {current.length} chosen
            </span>
            {shown.length > 0 && (
              <button
                type="button"
                className="font-medium text-primary underline-offset-2 hover:underline"
                onClick={() =>
                  setPicked((prev) => {
                    const next = new Set(prev);
                    shown.forEach((s) => (allShownPicked ? next.delete(s.student_id) : next.add(s.student_id)));
                    return next;
                  })
                }
              >
                {allShownPicked ? "Clear these" : "Choose all shown"}
              </button>
            )}
          </div>
          <ul className="max-h-72 divide-y divide-border overflow-y-auto rounded-md border border-border">
            {isLoading && <li className="px-3 py-3 text-sm text-muted-foreground">Loading…</li>}
            {!isLoading && shown.length === 0 && (
              <li className="px-3 py-3 text-sm text-muted-foreground">
                {current.length === 0 ? "There are no students in this class." : "No students match."}
              </li>
            )}
            {shown.map((s) => (
              <li key={s.student_id}>
                <label className="flex cursor-pointer items-center gap-2 px-3 py-2 text-sm hover:bg-muted/40">
                  <input
                    type="checkbox"
                    className="size-3.5"
                    checked={picked.has(s.student_id)}
                    onChange={() => toggle(s.student_id)}
                  />
                  <span className="min-w-0 flex-1 truncate" title={s.full_name}>
                    {s.full_name}
                  </span>
                  <span className="font-mono text-[11px] text-muted-foreground">{s.student_number}</span>
                </label>
              </li>
            ))}
          </ul>
          <div className="flex justify-end gap-2">
            <GhostButton onClick={() => guard(onClose)} disabled={mutation.isPending}>
              Cancel
            </GhostButton>
            <PrimaryButton
              onClick={() => mutation.mutate()}
              disabled={!dirty || mutation.isPending}
              title={!dirty ? "Nothing has changed yet" : undefined}
            >
              {mutation.isPending ? "Saving…" : "Save"}
            </PrimaryButton>
          </div>
        </div>
      </Modal>
      {dialog}
    </>
  );
}
