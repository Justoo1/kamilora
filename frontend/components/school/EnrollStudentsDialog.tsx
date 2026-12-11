"use client";

/**
 * "Add students" on a class: search the active students who have no class in
 * this academic year, tick any number, enrol them in one request. The server
 * may still refuse some (full class, admitted after the date); those are
 * listed with the reason and the rest are enrolled.
 */

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { Modal } from "@/components/shared/Modal";
import { ErpInput, Field, FilterInput, GhostButton, PrimaryButton } from "@/components/erp";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import {
  MAX_LEN,
  enrollStudents,
  fetchStudentOptions,
  type AcademicYear,
  type EnrollmentResult,
  type SchoolClass,
  type StudentOption,
} from "@/lib/school";

import { ClassFailureList, ClassFieldError } from "./ClassFailureList";

export function EnrollStudentsDialog({
  schoolClass,
  year,
  onClose,
  onDone,
}: {
  schoolClass: SchoolClass;
  year?: AcademicYear;
  onClose: () => void;
  onDone: () => void;
}) {
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<Map<string, StudentOption>>(new Map());
  const [enrolledOn, setEnrolledOn] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [result, setResult] = useState<EnrollmentResult | null>(null);

  const yearId = schoolClass.academic_year.id;
  const optionParams = { q: q.trim() || undefined, not_in_year_id: yearId, limit: 50 };
  const { data: options = [], isFetching } = useQuery({
    queryKey: queryKeys.school.students.options(optionParams),
    queryFn: () => fetchStudentOptions(optionParams),
    enabled: result === null,
  });

  const free =
    schoolClass.capacity != null
      ? Math.max(schoolClass.capacity - schoolClass.student_count, 0)
      : null;

  const toggle = (s: StudentOption) =>
    setPicked((prev) => {
      const next = new Map(prev);
      if (next.has(s.id)) next.delete(s.id);
      else next.set(s.id, s);
      setErrors((p) => clearField(p, "student_ids"));
      return next;
    });

  const mutation = useMutation({
    mutationFn: () =>
      enrollStudents(schoolClass.id, {
        student_ids: [...picked.keys()],
        enrolled_on: enrolledOn || null,
      }),
    onSuccess: (res) => {
      setResult(res);
      if (res.enrolled > 0) {
        toast(`${res.enrolled} student${res.enrolled === 1 ? "" : "s"} added`);
        onDone();
      }
      if (res.failed.length === 0) onClose();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const submit = () => {
    const next: FieldErrors = {};
    if (picked.size === 0) next.student_ids = "Tick at least one student.";
    else if (free !== null && picked.size > free)
      next.student_ids = `${schoolClass.name} has ${free} place${free === 1 ? "" : "s"} left; ${picked.size} ticked.`;
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  };

  const bannerError = mutation.error
    ? formErrorFrom(mutation.error, "Couldn't add the students.")
    : null;

  if (result) {
    return (
      <Modal open onClose={onClose} title={`Add students to ${schoolClass.name}`} maxWidth="max-w-lg">
        <div className="space-y-4">
          <p className="text-sm">
            {result.enrolled} student{result.enrolled === 1 ? " was" : "s were"} added.
          </p>
          <ClassFailureList
            heading={`${result.failed.length} could not be added`}
            failures={result.failed}
          />
          <div className="flex justify-end">
            <PrimaryButton onClick={onClose}>Close</PrimaryButton>
          </div>
        </div>
      </Modal>
    );
  }

  return (
    <Modal open onClose={onClose} title={`Add students to ${schoolClass.name}`} maxWidth="max-w-xl">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          Active students with no class in {schoolClass.academic_year.name}.
          {free !== null && ` ${free} place${free === 1 ? "" : "s"} left.`}
        </p>

        <FilterInput
          type="search"
          placeholder="Search name or student number…"
          aria-label="Search students"
          maxLength={MAX_LEN.search}
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />

        <div className="max-h-72 overflow-y-auto rounded-lg border border-border">
          {options.map((s) => (
            <label
              key={s.id}
              className="flex cursor-pointer items-center gap-3 border-b border-border px-3 py-2 text-sm last:border-b-0 hover:bg-muted/40"
            >
              <input
                type="checkbox"
                checked={picked.has(s.id)}
                onChange={() => toggle(s)}
                className="size-3.5"
              />
              <span className="font-mono text-xs text-muted-foreground">{s.student_number}</span>
              <span className="truncate" title={s.full_name}>
                {s.full_name}
              </span>
            </label>
          ))}
          {options.length === 0 && (
            <p className="px-3 py-6 text-center text-sm text-muted-foreground">
              {isFetching
                ? "Searching…"
                : q.trim()
                  ? "No student without a class matches."
                  : "Every active student already has a class this year."}
            </p>
          )}
        </div>

        {picked.size > 0 && (
          <p className="text-xs text-muted-foreground">
            {picked.size} ticked:{" "}
            {[...picked.values()]
              .map((s) => s.full_name)
              .slice(0, 6)
              .join(", ")}
            {picked.size > 6 && ` and ${picked.size - 6} more`}
          </p>
        )}
        <ClassFieldError message={errors.student_ids} />

        <Field
          label="Enrolled on"
          help="Leave empty for today (or the year's first day, if it hasn't started)."
        >
          <ErpInput
            type="date"
            min={year?.start_date}
            max={year?.end_date}
            value={enrolledOn}
            onChange={(e) => {
              setEnrolledOn(e.target.value);
              setErrors((p) => clearField(p, "enrolled_on"));
            }}
          />
          <ClassFieldError message={errors.enrolled_on} />
        </Field>

        {bannerError && (
          <div className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            {bannerError}
          </div>
        )}

        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose}>Cancel</GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending
              ? "Adding…"
              : picked.size > 0
                ? `Add ${picked.size} student${picked.size === 1 ? "" : "s"}`
                : "Add students"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}
