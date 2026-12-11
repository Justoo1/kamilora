"use client";

/**
 * Write one student's report: conduct, attitude, interest, the class
 * teacher's comment and the head teacher's comment.
 *
 * Who may write what comes from the report set (`can_edit_comments`,
 * `can_edit_head_comment`), the server's own rule; a published set is
 * read-only until reopened. Each field's error sits under it; the dialog
 * asks before throwing away unsaved text.
 */

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { ErpInput, ErpTextarea, Field, GhostButton, PrimaryButton } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  EXM_LIMITS,
  formatMark,
  ordinal,
  updateStudentReport,
  type ReportSet,
  type StudentReportPatch,
  type StudentReportRow,
} from "@/lib/exams";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

type Values = Required<{ [K in keyof StudentReportPatch]: string }>;

const FIELDS: (keyof Values)[] = [
  "conduct",
  "attitude",
  "interest",
  "class_teacher_comment",
  "head_comment",
];

function valuesFrom(r: StudentReportRow): Values {
  return {
    conduct: r.conduct ?? "",
    attitude: r.attitude ?? "",
    interest: r.interest ?? "",
    class_teacher_comment: r.class_teacher_comment ?? "",
    head_comment: r.head_comment ?? "",
  };
}

export function StudentReportDialog({
  reportSet,
  report,
  onClose,
  onSaved,
}: {
  reportSet: ReportSet;
  report: StudentReportRow;
  onClose: () => void;
  onSaved: (row: StudentReportRow) => void;
}) {
  const published = reportSet.status === "published";
  const canComments = reportSet.can_edit_comments && !published;
  const canHead = reportSet.can_edit_head_comment && !published;
  const original = valuesFrom(report);
  const [values, setValues] = useState<Values>(original);
  const [errors, setErrors] = useState<FieldErrors>({});

  // Only the fields this person may write are sent.
  const editable = (f: keyof Values) => (f === "head_comment" ? canHead : canComments);
  const changed = FIELDS.filter((f) => editable(f) && values[f].trim() !== original[f].trim());
  const dirty = changed.length > 0;
  const { guard, dialog } = useUnsavedChanges(dirty);

  const mutation = useMutation({
    mutationFn: () => {
      const body: StudentReportPatch = {};
      for (const f of changed) body[f] = values[f].trim() || null;
      return updateStudentReport(reportSet.id, report.id, body);
    },
    onSuccess: (row) => {
      setErrors({});
      toast("Saved");
      onSaved(row);
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const set = (f: keyof Values, v: string) => {
    setValues((prev) => ({ ...prev, [f]: v }));
    setErrors((prev) => clearField(prev, f));
  };

  const close = () => guard(onClose);
  const banner = mutation.error ? formErrorFrom(mutation.error, "Couldn't save the report.") : null;
  const readOnlyReason = published
    ? "These term reports are published. Reopen them to change a report."
    : !canComments && !canHead
      ? "You can read this report but not write on it."
      : null;

  return (
    <>
      <Modal open onClose={close} title={`Report · ${report.student.name}`} maxWidth="max-w-2xl">
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">
            {report.student_number} · Average {formatMark(report.average)} · Position {ordinal(report.position)} of{" "}
            {reportSet.reports.filter((r) => r.in_class).length}
            {report.aggregate !== null ? ` · Aggregate ${report.aggregate}` : ""}
          </p>
          {readOnlyReason && (
            <div role="status" className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
              {readOnlyReason}
            </div>
          )}
          {banner && (
            <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              {banner}
            </div>
          )}
          <div className="grid gap-4 sm:grid-cols-3">
            {(["conduct", "attitude", "interest"] as const).map((f) => (
              <Field key={f} label={f[0].toUpperCase() + f.slice(1)}>
                <ErpInput
                  value={values[f]}
                  maxLength={EXM_LIMITS.rating}
                  disabled={!canComments}
                  onChange={(e) => set(f, e.target.value)}
                />
                {errors[f] && <p className="text-xs text-destructive">{errors[f]}</p>}
              </Field>
            ))}
          </div>
          <Field label="Class teacher's comment">
            <ErpTextarea
              rows={3}
              maxLength={EXM_LIMITS.comment}
              value={values.class_teacher_comment}
              disabled={!canComments}
              onChange={(e) => set("class_teacher_comment", e.target.value)}
            />
            {errors.class_teacher_comment && (
              <p className="text-xs text-destructive">{errors.class_teacher_comment}</p>
            )}
          </Field>
          <Field
            label="Head teacher's comment"
            help={!canHead && !published ? "Written by whoever publishes the term reports." : undefined}
          >
            <ErpTextarea
              rows={3}
              maxLength={EXM_LIMITS.comment}
              value={values.head_comment}
              disabled={!canHead}
              onChange={(e) => set("head_comment", e.target.value)}
            />
            {errors.head_comment && <p className="text-xs text-destructive">{errors.head_comment}</p>}
          </Field>
          <div className="flex justify-end gap-2">
            <GhostButton onClick={close} disabled={mutation.isPending}>
              {canComments || canHead ? "Cancel" : "Close"}
            </GhostButton>
            {(canComments || canHead) && (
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
      </Modal>
      {dialog}
    </>
  );
}
