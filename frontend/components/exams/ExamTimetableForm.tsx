"use client";

/**
 * New exam timetable, or its name, dates, assessment type and notes. The
 * term is picked once: a timetable for another term is a new one. The
 * dates must lie inside the term (checked here and by the API); the API also
 * refuses dates that would leave sittings outside, naming them.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { ErpInput, ErpTextarea, Field, GhostButton, PrimaryButton } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  TIMETABLE_MAX_LEN,
  createExamTimetable,
  listAssessmentTypes,
  updateExamTimetable,
  type ExamTimetable,
} from "@/lib/exams";
import { queryKeys } from "@/lib/query-keys";
import { defaultTermId, fetchAcademicYears, termOptions } from "@/lib/school";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

interface Draft {
  term_id: string;
  name: string;
  start_date: string;
  end_date: string;
  assessment_type_id: string;
  notes: string;
}

export function ExamTimetableForm({
  timetable,
  onClose,
  onSaved,
}: {
  /** Null: a new timetable. */
  timetable: ExamTimetable | null;
  onClose: () => void;
  onSaved: (tt: ExamTimetable) => void;
}) {
  const { formatDate } = useSettings();
  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const { data: kinds } = useQuery({
    queryKey: queryKeys.exams.assessmentTypes(false),
    queryFn: () => listAssessmentTypes(false),
  });

  const initial: Draft = timetable
    ? {
        term_id: timetable.term.id,
        name: timetable.name,
        start_date: timetable.start_date,
        end_date: timetable.end_date,
        assessment_type_id: timetable.assessment_type?.id ?? "",
        notes: timetable.notes ?? "",
      }
    : {
        term_id: "",
        name: "End of term examinations",
        start_date: "",
        end_date: "",
        assessment_type_id: "",
        notes: "",
      };
  const [draft, setDraft] = useState<Draft>(initial);
  const [errors, setErrors] = useState<FieldErrors>({});

  // A new timetable opens on the current term and the exam type.
  const termId = draft.term_id || (timetable ? "" : defaultTermId(years ?? []));
  const typeId =
    draft.assessment_type_id ||
    (timetable ? "" : (kinds ?? []).find((k) => k.component === "exam")?.id ?? "");
  const term = useMemo(
    () => (years ?? []).flatMap((y) => y.terms).find((t) => t.id === termId) ?? null,
    [years, termId],
  );

  const dirty =
    draft.name !== initial.name ||
    draft.start_date !== initial.start_date ||
    draft.end_date !== initial.end_date ||
    draft.notes !== initial.notes ||
    (timetable !== null && draft.assessment_type_id !== initial.assessment_type_id) ||
    (timetable === null && draft.term_id !== "");

  const mutation = useMutation({
    mutationFn: () => {
      const body = {
        name: draft.name.trim(),
        start_date: draft.start_date,
        end_date: draft.end_date,
        assessment_type_id: typeId || null,
        notes: draft.notes.trim() || null,
      };
      return timetable
        ? updateExamTimetable(timetable.id, body)
        : createExamTimetable({ ...body, term_id: termId });
    },
    onSuccess: onSaved,
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });
  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const set = (patch: Partial<Draft>, field: string) => {
    setDraft((d) => ({ ...d, ...patch }));
    setErrors((prev) => clearField(prev, field));
  };

  const submit = () => {
    const next: FieldErrors = {};
    if (!termId) next.term_id = "Term is required.";
    if (!draft.name.trim()) next.name = "Name is required.";
    if (!draft.start_date) next.start_date = "Start date is required.";
    if (!draft.end_date) next.end_date = "End date is required.";
    else if (draft.start_date && draft.end_date < draft.start_date)
      next.end_date = "End date must be on or after Start date.";
    if (term) {
      const inside = (d: string) => d >= term.start_date && d <= term.end_date;
      const span = `${term.name} (${formatDate(term.start_date)} to ${formatDate(term.end_date)})`;
      if (draft.start_date && !inside(draft.start_date)) next.start_date = `Start date must be within ${span}.`;
      if (draft.end_date && !inside(draft.end_date) && !next.end_date)
        next.end_date = `End date must be within ${span}.`;
    }
    setErrors(next);
    if (Object.keys(next).length) return;
    mutation.mutate();
  };

  const banner =
    mutation.error && Object.keys(fieldErrorsFrom(mutation.error)).length === 0
      ? formErrorFrom(mutation.error, "Couldn't save the exam timetable.")
      : null;
  const close = () => guard(onClose);

  return (
    <Modal open onClose={close} title={timetable ? "Edit exam timetable" : "New exam timetable"} maxWidth="max-w-lg">
      <div className="space-y-4">
        {banner && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        <Field label="Term" required htmlFor={timetable ? undefined : "timetable-term"}>
          {timetable ? (
            <p className="text-sm">
              {timetable.term.name} · {timetable.academic_year.name}
            </p>
          ) : (
            <SearchableSelect
              id="timetable-term"
              value={termId}
              onChange={(id) => set({ term_id: id }, "term_id")}
              options={termOptions(years ?? [])}
              placeholder="Pick a term"
              searchPlaceholder="Search terms…"
            />
          )}
          {errors.term_id && <p className="text-xs text-destructive">{errors.term_id}</p>}
        </Field>
        <Field label="Name" required>
          <ErpInput
            value={draft.name}
            maxLength={TIMETABLE_MAX_LEN.name}
            onChange={(e) => set({ name: e.target.value }, "name")}
          />
          {errors.name && <p className="text-xs text-destructive">{errors.name}</p>}
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="First day" required>
            <ErpInput
              type="date"
              value={draft.start_date}
              min={term?.start_date}
              max={term?.end_date}
              onChange={(e) => set({ start_date: e.target.value }, "start_date")}
            />
            {errors.start_date && <p className="text-xs text-destructive">{errors.start_date}</p>}
          </Field>
          <Field label="Last day" required>
            <ErpInput
              type="date"
              value={draft.end_date}
              min={draft.start_date || term?.start_date}
              max={term?.end_date}
              onChange={(e) => set({ end_date: e.target.value }, "end_date")}
            />
            {errors.end_date && <p className="text-xs text-destructive">{errors.end_date}</p>}
          </Field>
        </div>
        <Field
          label="Marked under"
          help="The assessment type the papers count towards. Each class is linked to its assessment of this type, and missing ones can be created from the timetable."
          htmlFor="timetable-assessment-type"
        >
          <SearchableSelect
            id="timetable-assessment-type"
            value={typeId}
            onChange={(id) => set({ assessment_type_id: id }, "assessment_type_id")}
            options={[
              { value: "", label: "—" },
              ...(kinds ?? []).map((k) => ({ value: k.id, label: k.name })),
            ]}
            placeholder="—"
          />
          {errors.assessment_type_id && (
            <p className="text-xs text-destructive">{errors.assessment_type_id}</p>
          )}
        </Field>
        <Field label="Notes" help="Printed at the top of the timetable PDFs.">
          <ErpTextarea
            rows={2}
            maxLength={TIMETABLE_MAX_LEN.notes}
            value={draft.notes}
            onChange={(e) => set({ notes: e.target.value }, "notes")}
          />
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={close} disabled={mutation.isPending}>
            Cancel
          </GhostButton>
          <PrimaryButton
            onClick={submit}
            disabled={mutation.isPending || (timetable !== null && !dirty)}
            title={timetable !== null && !dirty ? "Nothing has changed yet" : undefined}
          >
            {mutation.isPending ? "Saving…" : timetable ? "Save" : "Create"}
          </PrimaryButton>
        </div>
      </div>
      {dialog}
    </Modal>
  );
}
