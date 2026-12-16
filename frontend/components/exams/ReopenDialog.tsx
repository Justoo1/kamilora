"use client";

/**
 * Reopen published term reports. A reason is required: it goes on the
 * report set's audit trail. Reopening unfreezes the figures and unlocks the
 * class's scores for the term.
 */

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { ErpTextarea, Field, GhostButton, PrimaryButton } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { EXM_LIMITS, reopenReportSet, type ReportSet } from "@/lib/exams";

export function ReopenDialog({
  reportSet,
  onClose,
  onReopened,
}: {
  reportSet: ReportSet;
  onClose: () => void;
  onReopened: (set: ReportSet) => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () => reopenReportSet(reportSet.id, reason.trim()),
    onSuccess: onReopened,
    onError: (err) => setError(fieldErrorsFrom(err).reason ?? null),
  });

  const submit = () => {
    if (!reason.trim()) {
      setError("Reason is required.");
      return;
    }
    mutation.mutate();
  };

  const banner = mutation.error ? formErrorFrom(mutation.error, "Couldn't reopen the term reports.") : null;

  return (
    <Modal open onClose={onClose} title="Reopen term reports" maxWidth="max-w-lg">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          {reportSet.school_class.name}&apos;s reports for {reportSet.term.name}{" "}go back to draft: the
          published figures are dropped, and the class&apos;s scores for the term can be changed again.
          Report cards already emailed to guardians are not recalled.
        </p>
        {banner && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        <Field label="Reason" required>
          <ErpTextarea
            rows={3}
            maxLength={EXM_LIMITS.reason}
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              setError(null);
            }}
          />
          {error && <p className="text-xs text-destructive">{error}</p>}
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Reopening…" : "Reopen"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}
