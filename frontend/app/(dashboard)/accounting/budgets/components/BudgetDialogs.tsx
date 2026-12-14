"use client";

/**
 * The two dialogs a budget's state change or copy needs:
 *
 * - `BudgetReasonDialog`: setting an approved or cancelled budget back to
 *   draft. A reason is required; it goes on the budget's audit trail.
 * - `BudgetDuplicateDialog`: a copy of the lines as a new draft for another
 *   period, under a name the user gives.
 *
 * Each is mounted only while open, so it starts empty every time (CB-20),
 * and shows its own errors inside itself (CB-18).
 */

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { ErpInput, ErpTextarea, Field, GhostButton, PrimaryButton } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  BUDGET_LIMITS,
  duplicateBudget,
  nextPeriod,
  resetBudgetToDraft,
  type Budget,
} from "@/lib/budgets";

function FieldError({ message }: { message?: string }) {
  return message ? <p className="text-xs text-destructive">{message}</p> : null;
}

function Banner({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div
      role="alert"
      className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
    >
      {message}
    </div>
  );
}

export function BudgetReasonDialog({
  budget,
  onClose,
  onDone,
}: {
  budget: Budget;
  onClose: () => void;
  onDone: (budget: Budget) => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () => resetBudgetToDraft(budget.id, reason.trim()),
    onSuccess: onDone,
    onError: (err) => setError(fieldErrorsFrom(err).reason ?? null),
  });

  const submit = () => {
    if (!reason.trim()) {
      setError("Reason is required.");
      return;
    }
    mutation.mutate();
  };

  const banner =
    mutation.error && !fieldErrorsFrom(mutation.error).reason
      ? formErrorFrom(mutation.error, "Couldn't set the budget back to draft.")
      : null;

  return (
    <Modal open onClose={onClose} title="Set back to draft" maxWidth="max-w-lg">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          <strong className="text-foreground">{budget.name}</strong> goes back to draft and its lines
          can be changed again. The reason is kept on the budget&apos;s activity log.
        </p>
        <Banner message={banner} />
        <Field label="Reason" required>
          <ErpTextarea
            rows={3}
            autoFocus
            maxLength={BUDGET_LIMITS.reason}
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              setError(null);
            }}
          />
          <FieldError message={error ?? undefined} />
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Saving…" : "Set back to draft"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

export function BudgetDuplicateDialog({
  budget,
  onClose,
  onDone,
}: {
  budget: Budget;
  onClose: () => void;
  onDone: (copy: Budget) => void;
}) {
  const suggested = nextPeriod(budget.date_from, budget.date_to);
  const [name, setName] = useState("");
  const [dateFrom, setDateFrom] = useState(suggested.from);
  const [dateTo, setDateTo] = useState(suggested.to);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () => duplicateBudget(budget.id, { name: name.trim(), date_from: dateFrom, date_to: dateTo }),
    onSuccess: onDone,
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setErrors(fields);
      setFormError(
        Object.keys(fields).length ? null : formErrorFrom(err, "Couldn't duplicate the budget."),
      );
    },
  });

  const submit = () => {
    const next: FieldErrors = {};
    if (!name.trim()) next.name = "Name is required.";
    if (!dateFrom) next.date_from = "Start date is required.";
    if (!dateTo) next.date_to = "End date is required.";
    else if (dateFrom && dateTo < dateFrom) next.date_to = "End date must be on or after Start date.";
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length === 0) mutation.mutate();
  };

  return (
    <Modal open onClose={onClose} title="Duplicate budget" maxWidth="max-w-lg">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          A new draft with the {budget.line_count} line{budget.line_count === 1 ? "" : "s"} of{" "}
          <strong className="text-foreground">{budget.name}</strong> (amounts and notes), for the
          period you choose.
        </p>
        <Banner message={formError} />
        <Field label="Name" required>
          <ErpInput
            autoFocus
            value={name}
            maxLength={BUDGET_LIMITS.name}
            onChange={(e) => {
              setName(e.target.value);
              setErrors((prev) => clearField(prev, "name"));
            }}
          />
          <FieldError message={errors.name} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Start date" required>
            <ErpInput
              type="date"
              value={dateFrom}
              max={dateTo || undefined}
              onChange={(e) => {
                setDateFrom(e.target.value);
                setErrors((prev) => clearField(clearField(prev, "date_from"), "date_to"));
              }}
            />
            <FieldError message={errors.date_from} />
          </Field>
          <Field label="End date" required>
            <ErpInput
              type="date"
              value={dateTo}
              min={dateFrom || undefined}
              onChange={(e) => {
                setDateTo(e.target.value);
                setErrors((prev) => clearField(prev, "date_to"));
              }}
            />
            <FieldError message={errors.date_to} />
          </Field>
        </div>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Duplicating…" : "Duplicate"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}
