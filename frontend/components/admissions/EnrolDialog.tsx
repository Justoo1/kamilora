"use client";

/**
 * Enrol an offered application: it becomes a School student.
 *
 * `EnrolDialog` asks for the class, admission date and student number (all
 * optional) and `EnrolResultDialog` says what was done. Mount each only while
 * it is open, so it starts clean each time (CB-20).
 */

import { useId, useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";

import { ErpInput, Field } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { Button } from "@/components/ui/button";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  ADM_LIMITS,
  enrolApplication,
  fetchClassOptions,
  type Application,
  type ClassOption,
  type EnrolResult,
} from "@/lib/admissions";

const FIELDS = ["class_id", "admission_date", "student_number"];

const isFull = (c: ClassOption) => c.places_left !== null && c.places_left <= 0;

/** "Primary 1A (2026/27), 3 places left" */
function classLabel(c: ClassOption): string {
  const base = `${c.name} (${c.academic_year})`;
  if (c.places_left === null) return base;
  if (isFull(c)) return `${base}, full`;
  return `${base}, ${c.places_left} ${c.places_left === 1 ? "place" : "places"} left`;
}

function FieldError({ message }: { message?: string }) {
  return message ? (
    <p role="alert" className="text-xs text-destructive">
      {message}
    </p>
  ) : null;
}

export function EnrolDialog({
  application,
  onDone,
  onClose,
}: {
  application: Application;
  onDone: (result: EnrolResult) => void;
  onClose: () => void;
}) {
  const classFieldId = useId();
  const yearId = application.academic_year?.id ?? null;
  const [classId, setClassId] = useState("");
  const [admissionDate, setAdmissionDate] = useState("");
  const [studentNumber, setStudentNumber] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const classesQuery = useQuery({
    queryKey: queryKeys.admissions.classes(yearId),
    queryFn: () => fetchClassOptions(yearId),
  });
  const classes = useMemo(
    () => (classesQuery.data ?? []).filter((c) => c.grade_level_id === application.grade_level.id),
    [classesQuery.data, application.grade_level.id],
  );
  const classOptions = useMemo(
    () => [{ value: "", label: "No class yet" }, ...classes.map((c) => ({ value: c.id, label: classLabel(c) }))],
    [classes],
  );
  const fullMessage = (id: string): string | null => {
    const chosen = classes.find((c) => c.id === id);
    return chosen && isFull(chosen) ? `${chosen.name} is full.` : null;
  };

  const mutation = useMutation({
    mutationFn: () =>
      enrolApplication(application.id, {
        class_id: classId || null,
        admission_date: admissionDate || null,
        student_number: studentNumber.trim() || null,
      }),
    onSuccess: onDone,
    onError: (err) => {
      const fromServer = fieldErrorsFrom(err);
      const stray = Object.entries(fromServer)
        .filter(([key]) => !FIELDS.includes(key))
        .map(([, message]) => message);
      setErrors(Object.fromEntries(Object.entries(fromServer).filter(([key]) => FIELDS.includes(key))));
      setFormError(stray.join(" ") || formErrorFrom(err, "The application couldn't be enrolled. Please try again."));
    },
  });

  const submit = () => {
    if (mutation.isPending) return;
    const next: FieldErrors = {};
    const full = fullMessage(classId);
    if (full) next.class_id = full;
    if (admissionDate && admissionDate <= application.date_of_birth) {
      next.admission_date = "Admission date must be after Date of birth.";
    }
    const number = studentNumber.trim();
    if (number && !/^[A-Za-z0-9_-]+$/.test(number)) {
      next.student_number = "Student number can only contain letters, digits, underscores and hyphens.";
    }
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length > 0) return;
    mutation.mutate();
  };

  const close = () => {
    if (!mutation.isPending) onClose();
  };

  const level = application.grade_level.name;

  return (
    <Modal open onClose={close} title={`Enrol ${application.child_name}`} maxWidth="max-w-lg">
      <form
        noValidate
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <p className="text-sm text-muted-foreground">
          A student record is created in School with the next student number. The guardians become contacts and the
          documents move to the student. After that the application can no longer be changed here.
        </p>

        <Field
          label="Class"
          htmlFor={classFieldId}
          help={
            classesQuery.isLoading
              ? "Loading classes…"
              : classesQuery.isError
                ? "The classes couldn't be loaded. A class can be chosen later in School."
                : classes.length === 0
                  ? `There is no ${level} class yet. A class can be chosen later in School.`
                  : `Only ${level} classes are listed. A class can also be chosen later in School.`
          }
        >
          <SearchableSelect
            id={classFieldId}
            value={classId}
            onChange={(v) => {
              setClassId(v);
              const full = fullMessage(v);
              setErrors((prev) => (full ? { ...prev, class_id: full } : clearField(prev, "class_id")));
            }}
            options={classOptions}
            placeholder="No class yet"
            searchPlaceholder="Search classes…"
            disabled={classes.length === 0}
          />
          <FieldError message={errors.class_id} />
        </Field>

        <Field label="Admission date" help="Left empty, today is used.">
          <ErpInput
            type="date"
            value={admissionDate}
            aria-invalid={errors.admission_date ? true : undefined}
            onChange={(e) => {
              setAdmissionDate(e.target.value);
              setErrors((prev) => clearField(prev, "admission_date"));
            }}
          />
          <FieldError message={errors.admission_date} />
        </Field>

        <Field label="Student number" help="Left empty, the next number is used.">
          <ErpInput
            value={studentNumber}
            maxLength={ADM_LIMITS.studentNumber}
            className="font-mono"
            aria-invalid={errors.student_number ? true : undefined}
            onChange={(e) => {
              setStudentNumber(e.target.value);
              setErrors((prev) => clearField(prev, "student_number"));
            }}
          />
          <FieldError message={errors.student_number} />
        </Field>

        {formError && (
          <div
            role="alert"
            className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive"
          >
            {formError}
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={close} disabled={mutation.isPending}>
            Cancel
          </Button>
          <Button type="submit" disabled={mutation.isPending}>
            {mutation.isPending ? "Enrolling…" : "Enrol"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/** What enrolling did: the student, the class, each guardian and the documents. */
export function EnrolResultDialog({ result, onClose }: { result: EnrolResult; onClose: () => void }) {
  const moved = result.documents_moved;
  return (
    <Modal open onClose={onClose} title="Enrolled" maxWidth="max-w-lg">
      <div className="space-y-4 text-sm">
        <p className="text-foreground">
          <span className="font-mono">{result.student_number}</span> {result.student.name} is now a student.
        </p>
        <dl className="space-y-3">
          <div>
            <dt className="text-[13px] text-muted-foreground">Class</dt>
            <dd className="text-foreground">{result.class_name ?? "No class yet. Choose one in School."}</dd>
          </div>
          <div>
            <dt className="text-[13px] text-muted-foreground">Guardians</dt>
            <dd>
              {result.guardians.length === 0 ? (
                <span className="text-foreground">No guardians were added.</span>
              ) : (
                <ul className="space-y-1">
                  {result.guardians.map((line, i) =>
                    line.includes("could not be added") ? (
                      <li
                        key={i}
                        role="alert"
                        className="rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-amber-900"
                      >
                        {line}
                      </li>
                    ) : (
                      <li key={i} className="text-foreground">
                        {line}
                      </li>
                    ),
                  )}
                </ul>
              )}
            </dd>
          </div>
          <div>
            <dt className="text-[13px] text-muted-foreground">Documents</dt>
            <dd className="text-foreground">
              {moved} {moved === 1 ? "document" : "documents"} moved
            </dd>
          </div>
        </dl>
        <div className="flex flex-wrap justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose}>
            Done
          </Button>
          <Button asChild>
            <Link href={`/school/students/${result.student.id}`}>Open the student</Link>
          </Button>
        </div>
      </div>
    </Modal>
  );
}
