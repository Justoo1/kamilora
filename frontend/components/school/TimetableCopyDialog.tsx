"use client";

/**
 * "Copy from term…": fill this term's empty class grids from another term of
 * the same academic year. Every class by default, or the ones ticked. A class
 * that already has lessons this term, or whose copy would break a rule (a
 * teacher now inactive, say), is skipped and the reason is listed here.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { Field, GhostButton, PrimaryButton } from "@/components/erp";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  copyTimetable,
  fetchClassOptions,
  type AcademicYear,
  type TimetableCopyResult,
} from "@/lib/school";
import { toast } from "@/lib/toast";

import { ClassFieldError } from "./ClassFailureList";

const lessons = (n: number) => `${n} lesson${n === 1 ? "" : "s"}`;

export function TimetableCopyDialog({
  year,
  termId,
  onClose,
}: {
  year: AcademicYear;
  termId: string;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const term = year.terms.find((t) => t.id === termId);
  const sources = year.terms.filter((t) => t.id !== termId);

  const [sourceId, setSourceId] = useState(sources.length === 1 ? sources[0].id : "");
  const [allClasses, setAllClasses] = useState(true);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [errors, setErrors] = useState<FieldErrors>({});
  const [result, setResult] = useState<TimetableCopyResult | null>(null);

  const { data: classes = [], isLoading: classesLoading } = useQuery({
    queryKey: queryKeys.school.classes.options({ academic_year_id: year.id, limit: 200 }),
    queryFn: () => fetchClassOptions({ academic_year_id: year.id, limit: 200 }),
  });

  const sourceOptions = useMemo(
    () => sources.map((t) => ({ value: t.id, label: t.name })),
    [sources],
  );

  const mutation = useMutation({
    mutationFn: () =>
      copyTimetable(termId, {
        source_term_id: sourceId,
        class_ids: allClasses ? null : [...picked],
      }),
    onSuccess: (res) => {
      setResult(res);
      setErrors({});
      queryClient.invalidateQueries({ queryKey: queryKeys.school.timetable.all() });
      if (res.copied.length > 0) toast("Copied");
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const submit = () => {
    mutation.reset();
    const next: FieldErrors = {};
    if (!sourceId) next.source_term_id = "Choose the term to copy from.";
    if (!allClasses && picked.size === 0) next.class_ids = "Tick at least one class, or copy every class.";
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  };

  const toggle = (id: string) => {
    setPicked((prev) => {
      const nextSet = new Set(prev);
      if (nextSet.has(id)) nextSet.delete(id);
      else nextSet.add(id);
      return nextSet;
    });
    setErrors((p) => clearField(p, "class_ids"));
  };

  const ownedKeys = new Set(["source_term_id", "class_ids"]);
  const stray = Object.entries(errors).filter(([k]) => !ownedKeys.has(k)).map(([, v]) => v);
  const bannerError =
    stray.length > 0
      ? stray.join(" ")
      : formErrorFrom(mutation.error, "Couldn't copy the timetable.");

  return (
    <Modal open onClose={onClose} title={`Copy into ${term?.name ?? "this term"}`} maxWidth="max-w-lg">
      {result ? (
        <div className="space-y-4 text-sm">
          <div>
            <p className="font-medium">
              {result.copied.length === 0
                ? "No class was copied."
                : `Copied ${result.copied.length} class${result.copied.length === 1 ? "" : "es"}.`}
            </p>
            {result.copied.length > 0 && (
              <ul className="mt-2 space-y-1 text-muted-foreground">
                {result.copied.map((c) => (
                  <li key={c.class_id}>
                    <span className="font-medium text-foreground">{c.class_name}</span>:{" "}
                    {lessons(c.lessons)}
                  </li>
                ))}
              </ul>
            )}
          </div>
          {result.skipped.length > 0 && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3">
              <p className="font-medium text-amber-700 dark:text-amber-400">
                Skipped {result.skipped.length} class{result.skipped.length === 1 ? "" : "es"}
              </p>
              <ul className="mt-2 space-y-1 text-muted-foreground">
                {result.skipped.map((c) => (
                  <li key={c.class_id}>
                    <span className="font-medium text-foreground">{c.class_name}</span>: {c.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="flex justify-end">
            <PrimaryButton onClick={onClose}>Done</PrimaryButton>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">
            Copies each class&apos;s lessons from another term of {year.name}. Only classes with no
            lessons in {term?.name ?? "this term"} yet are filled; the others are skipped.
          </p>

          {sources.length === 0 ? (
            <p className="rounded-md border border-border bg-muted/30 px-3 py-2 text-sm text-muted-foreground">
              {year.name} has no other term to copy from.
            </p>
          ) : (
            <Field label="Copy from" required>
              <SearchableSelect
                value={sourceId}
                onChange={(v) => {
                  setSourceId(v);
                  setErrors((p) => clearField(p, "source_term_id"));
                }}
                options={sourceOptions}
                placeholder="Choose a term"
                searchPlaceholder="Search terms…"
              />
              <ClassFieldError message={errors.source_term_id} />
            </Field>
          )}

          <fieldset className="space-y-2">
            <legend className="mb-1 text-[13px] text-foreground">Classes</legend>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="radio"
                name="copy-scope"
                checked={allClasses}
                onChange={() => {
                  setAllClasses(true);
                  setErrors((p) => clearField(p, "class_ids"));
                }}
                className="size-3.5"
              />
              Every class of {year.name}
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="radio"
                name="copy-scope"
                checked={!allClasses}
                onChange={() => setAllClasses(false)}
                className="size-3.5"
              />
              Only the classes ticked below
            </label>
            {!allClasses && (
              <div className="max-h-56 overflow-y-auto rounded-lg border border-border">
                {classes.map((c) => (
                  <label
                    key={c.id}
                    className="flex cursor-pointer items-center gap-3 border-b border-border px-3 py-2 text-sm last:border-b-0 hover:bg-muted/40"
                  >
                    <input
                      type="checkbox"
                      checked={picked.has(c.id)}
                      onChange={() => toggle(c.id)}
                      className="size-3.5"
                    />
                    <span className="truncate" title={c.name}>{c.name}</span>
                    <span className="ml-auto shrink-0 text-xs text-muted-foreground">{c.grade_level}</span>
                  </label>
                ))}
                {classes.length === 0 && (
                  <p className="px-3 py-6 text-center text-sm text-muted-foreground">
                    {classesLoading ? "Loading classes…" : `${year.name} has no classes.`}
                  </p>
                )}
              </div>
            )}
            <ClassFieldError message={errors.class_ids} />
          </fieldset>

          {bannerError && (
            <div className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              {bannerError}
            </div>
          )}

          <div className="flex justify-end gap-2">
            <GhostButton onClick={onClose}>Cancel</GhostButton>
            <PrimaryButton
              onClick={submit}
              disabled={mutation.isPending || sources.length === 0}
              title={sources.length === 0 ? `${year.name} has no other term to copy from` : undefined}
            >
              {mutation.isPending ? "Copying…" : "Copy"}
            </PrimaryButton>
          </div>
        </div>
      )}
    </Modal>
  );
}
