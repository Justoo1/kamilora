"use client";

/**
 * The electives a student takes in their current class: one checkbox per
 * elective subject of the class, saved together. Core subjects are taken by
 * everyone and are not listed. The server notes the change on the student's
 * audit trail.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { GhostButton, PrimaryButton } from "@/components/erp";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  STUDENT_RES_MODEL,
  getStudentElectives,
  refreshChatter,
  setStudentElectives,
  type StudentElective,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

const takenIds = (rows: StudentElective[]) =>
  new Set(rows.filter((r) => r.taken).map((r) => r.class_subject_id));

export function StudentElectivesPanel({ studentId }: { studentId: string }) {
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.school.electives.student(studentId),
    queryFn: () => getStudentElectives(studentId),
  });

  return (
    <section className="mt-6">
      <h3 className="text-sm font-semibold text-foreground">Electives</h3>
      {error ? (
        <div className="mt-2 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the electives.")}
        </div>
      ) : isLoading || !data ? (
        <p className="mt-1 text-sm text-muted-foreground">Loading…</p>
      ) : data.electives.length === 0 ? (
        <p className="mt-1 text-sm text-muted-foreground">
          {data.school_class === null
            ? "The student is not in a class, so there are no electives to choose."
            : `${data.school_class.name} has no elective subjects.`}
        </p>
      ) : (
        <ElectivesEditor
          key={JSON.stringify(data.electives)}
          studentId={studentId}
          rows={data.electives}
        />
      )}
    </section>
  );
}

function ElectivesEditor({ studentId, rows }: { studentId: string; rows: StudentElective[] }) {
  const perms = useAppPermissions("school");
  const queryClient = useQueryClient();
  const original = useMemo(() => takenIds(rows), [rows]);
  const [picked, setPicked] = useState<Set<string>>(original);
  const dirty = picked.size !== original.size || [...picked].some((id) => !original.has(id));
  const { dialog } = useUnsavedChanges(dirty);

  const mutation = useMutation({
    mutationFn: () => setStudentElectives(studentId, [...picked]),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKeys.school.electives.student(studentId), saved);
      queryClient.invalidateQueries({ queryKey: queryKeys.school.electives.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
      refreshChatter(STUDENT_RES_MODEL, studentId);
      toast("Saved");
    },
  });

  const toggle = (id: string) => {
    mutation.reset();
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const fieldError = mutation.error ? Object.values(fieldErrorsFrom(mutation.error))[0] : undefined;
  const banner = mutation.error ? (fieldError ?? formErrorFrom(mutation.error, "Couldn't save the electives.")) : null;

  return (
    <div className="mt-2 space-y-3">
      {banner && (
        <div role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {banner}
        </div>
      )}
      <ul className="flex flex-wrap gap-x-5 gap-y-2">
        {rows.map((r) => (
          <li key={r.class_subject_id}>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="size-3.5"
                checked={picked.has(r.class_subject_id)}
                disabled={!perms.canUpdate || mutation.isPending}
                onChange={() => toggle(r.class_subject_id)}
              />
              {r.subject.name}
            </label>
          </li>
        ))}
      </ul>
      {perms.canUpdate && (
        <div className="flex items-center gap-2">
          {dirty && (
            <GhostButton
              onClick={() => {
                mutation.reset();
                setPicked(original);
              }}
              disabled={mutation.isPending}
            >
              Discard
            </GhostButton>
          )}
          <PrimaryButton
            onClick={() => mutation.mutate()}
            disabled={!dirty || mutation.isPending}
            title={!dirty ? "Nothing has changed yet" : undefined}
          >
            {mutation.isPending ? "Saving…" : "Save electives"}
          </PrimaryButton>
        </div>
      )}
      {dialog}
    </div>
  );
}
