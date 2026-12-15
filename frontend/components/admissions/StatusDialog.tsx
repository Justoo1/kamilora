"use client";

/**
 * One step of an application's status (`next_steps` from the server).
 *
 * A step that needs a reason asks for it; a step to a status the family is
 * told about offers a message for them; any other step asks a short
 * confirmation. Mount it only while a step is being taken (`{step && <… />}`),
 * so it starts clean each time it opens (CB-20).
 */

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { ErpTextarea, Field } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import {
  ADM_LIMITS,
  STATUS_LABELS,
  TOLD_TO_FAMILY,
  changeStatus,
  type Application,
  type ApplicationStatus,
  type NextStep,
} from "@/lib/admissions";

/** What a step with nothing to fill in asks before it is taken. */
const QUESTIONS: Partial<Record<ApplicationStatus, string>> = {
  under_review: "Start review of this application?",
  withdrawn: "Record that the family has withdrawn this application?",
};

export function StatusDialog({
  application,
  step,
  onDone,
  onClose,
}: {
  application: Application;
  step: NextStep;
  /** Called with the application as the server returned it. */
  onDone: (application: Application) => void;
  onClose: () => void;
}) {
  const [note, setNote] = useState("");
  const [noteError, setNoteError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const told = TOLD_TO_FAMILY.includes(step.status);
  const asksNote = step.needs_note || told;

  const mutation = useMutation({
    mutationFn: () => changeStatus(application.id, step.status, note.trim() || null),
    onSuccess: onDone,
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      const stray = Object.entries(fields)
        .filter(([key]) => key !== "note")
        .map(([, message]) => message);
      setNoteError(asksNote ? (fields.note ?? null) : null);
      setFormError(
        [...(asksNote || !fields.note ? [] : [fields.note]), ...stray].join(" ") ||
          formErrorFrom(err, "The status couldn't be changed. Please try again."),
      );
    },
  });

  if (!asksNote) {
    return (
      <ConfirmDialog
        open
        title={step.label}
        message={QUESTIONS[step.status] ?? `Change the status of this application to ${STATUS_LABELS[step.status]}?`}
        confirmLabel={step.label}
        destructive={false}
        pending={mutation.isPending}
        error={formError}
        onConfirm={() => mutation.mutate()}
        onCancel={onClose}
      />
    );
  }

  const submit = () => {
    if (mutation.isPending) return;
    setFormError(null);
    if (step.needs_note && !note.trim()) {
      setNoteError("A reason is required.");
      return;
    }
    setNoteError(null);
    mutation.mutate();
  };

  const close = () => {
    if (!mutation.isPending) onClose();
  };

  return (
    <Modal open onClose={close} title={step.label} maxWidth="max-w-lg">
      <form
        noValidate
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <p className="text-sm text-muted-foreground">
          {application.child_name} ({application.reference}) will be marked {STATUS_LABELS[step.status]}.
        </p>
        <Field
          label={step.needs_note ? "Reason" : "Message to the family"}
          required={step.needs_note}
          help={
            told
              ? `The family is emailed this ${step.needs_note ? "reason" : "message"} if applicant emails are switched on.`
              : "The reason is kept in the application's history."
          }
        >
          <ErpTextarea
            rows={4}
            autoFocus
            maxLength={ADM_LIMITS.decisionNote}
            value={note}
            aria-invalid={noteError ? true : undefined}
            onChange={(e) => {
              setNote(e.target.value);
              setNoteError(null);
            }}
          />
          {noteError && (
            <p role="alert" className="text-xs text-destructive">
              {noteError}
            </p>
          )}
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
            {mutation.isPending ? "Working…" : step.label}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
