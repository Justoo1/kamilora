"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { AlertCircle, AlertTriangle, Loader2 } from "lucide-react";

import {
  OUTCOME_LABELS,
  VET_LIMITS,
  fetchVetOptions,
  transitionCase,
  type CaseOutcome,
  type VetCase,
} from "@/lib/veterinary";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";

import { cn } from "@/lib/utils";

import { messageFor } from "./ui";

const INPUT =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

/** A field's own error line, under its input (CB-18). */
export function FieldError({ message }: { message?: string | null }) {
  if (!message) return null;
  return <p className="mt-1 text-xs text-destructive">{message}</p>;
}

/** A weight the API thought looked wrong for the animal
 *  (`needsWeightConfirmation`): why, and a box to confirm it is right. The
 *  form sends `confirm_weight` once ticked; changing the weight clears it. */
export function WeightConfirm({
  doubt,
  confirmed,
  onConfirmedChange,
}: {
  doubt: string | null;
  confirmed: boolean;
  onConfirmedChange: (confirmed: boolean) => void;
}) {
  if (!doubt) return null;
  return (
    <div role="alert" className="rounded-lg border border-amber-400/50 bg-amber-400/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-200">
      <p className="flex items-start gap-1.5">
        <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
        {doubt}
      </p>
      <label className="mt-2 flex items-center gap-2 font-medium">
        <input type="checkbox" checked={confirmed} onChange={(e) => onConfirmedChange(e.target.checked)} className="size-4" />
        I have checked this weight and it is correct
      </label>
    </div>
  );
}

/** The dialog/form banner for what no field owns. Pass the raw error; when
 *  every message is already shown under a field, nothing is printed. */
export function FormError({ error }: { error: unknown }) {
  if (!error) return null;
  const text = typeof error === "string" ? error : formErrorFrom(error);
  if (!text) return null;
  return <DialogError error={text} />;
}

export function DialogError({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
      <AlertCircle className="size-4 shrink-0" />
      {typeof error === "string" ? error : messageFor(error)}
    </div>
  );
}

export function DialogButtons({
  onCancel,
  confirmLabel,
  pending,
  disabled,
  destructive,
}: {
  onCancel: () => void;
  confirmLabel: string;
  pending?: boolean;
  disabled?: boolean;
  destructive?: boolean;
}) {
  return (
    <div className="flex justify-end gap-2 pt-1">
      <button
        type="button"
        onClick={onCancel}
        className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50"
      >
        Cancel
      </button>
      <button
        type="submit"
        disabled={pending || disabled}
        className={cn(
          "flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-60",
          destructive
            ? "bg-destructive text-destructive-foreground hover:bg-destructive/90"
            : "bg-primary text-primary-foreground hover:bg-primary/90",
        )}
      >
        {pending && <Loader2 className="size-3.5 animate-spin" />}
        {confirmLabel}
      </button>
    </div>
  );
}

/** Completion collects what the addon never asked for: how it ended. A
 *  clinical care type needs an outcome and notes; grooming does not. */
export function CompleteCaseDialog({
  vetCase,
  open,
  onClose,
  onDone,
}: {
  vetCase: Pick<VetCase, "id" | "number" | "care_type" | "diagnosis" | "completion_notes"> & {
    active_treatments?: string[];
  };
  open: boolean;
  onClose: () => void;
  onDone: (updated: VetCase) => void;
}) {
  const clinical = vetCase.care_type.is_clinical;
  const [outcome, setOutcome] = useState<CaseOutcome | "">("");
  const [diagnosis, setDiagnosis] = useState(vetCase.diagnosis ?? "");
  const [notes, setNotes] = useState(vetCase.completion_notes ?? "");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [keepTreatments, setKeepTreatments] = useState(false);
  const active = vetCase.active_treatments ?? [];
  // The animal is gone: nothing can be given any more, whatever is ticked.
  const forcedStop = outcome === "died" || outcome === "euthanized" || outcome === "transferred";

  const complete = useMutation({
    mutationFn: () =>
      transitionCase(vetCase.id, {
        action: "complete",
        outcome: outcome || null,
        completion_notes: notes || null,
        diagnosis: diagnosis || null,
        stop_treatments: forcedStop || !keepTreatments,
      }),
    onSuccess: (updated) => {
      toast("Case completed");
      onDone(updated);
      onClose();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  return (
    <Modal open={open} onClose={onClose} title={`Complete ${vetCase.number}`} maxWidth="max-w-lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          // List every missing field at once (CB-18).
          const missing: FieldErrors = {};
          if (clinical && !outcome) missing.outcome = "Pick an outcome.";
          if (clinical && !notes.trim()) missing.completion_notes = "Completion notes are required for a clinical case.";
          setErrors(missing);
          if (Object.keys(missing).length) return;
          complete.mutate();
        }}
      >
        <div>
          <p className="mb-1.5 text-xs font-medium text-muted-foreground">
            Outcome{clinical && <span className="ml-0.5 text-destructive">*</span>}
          </p>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            {(Object.keys(OUTCOME_LABELS) as CaseOutcome[]).map((o) => (
              <button
                type="button"
                key={o}
                onClick={() => {
                  setOutcome(o);
                  setErrors((e) => clearField(e, "outcome"));
                  if (o === "ongoing") setKeepTreatments(true);
                }}
                className={cn(
                  "rounded-lg border px-3 py-2 text-left text-xs font-medium transition-colors",
                  outcome === o
                    ? "border-primary bg-primary/10 text-foreground"
                    : "border-border text-muted-foreground hover:bg-muted/40",
                )}
              >
                {OUTCOME_LABELS[o]}
              </button>
            ))}
          </div>
          <FieldError message={errors.outcome} />
        </div>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-muted-foreground">Diagnosis</span>
          <input
            value={diagnosis}
            maxLength={VET_LIMITS.longText}
            onChange={(e) => {
              setDiagnosis(e.target.value);
              setErrors((x) => clearField(x, "diagnosis"));
            }}
            className={INPUT}
            placeholder="e.g. Mild dehydration"
          />
          <FieldError message={errors.diagnosis} />
        </label>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-muted-foreground">
            Completion notes{clinical && <span className="ml-0.5 text-destructive">*</span>}
          </span>
          <textarea
            value={notes}
            maxLength={VET_LIMITS.longText}
            onChange={(e) => {
              setNotes(e.target.value);
              setErrors((x) => clearField(x, "completion_notes"));
            }}
            rows={4}
            className={INPUT}
            placeholder="What was done, how the animal responded, any follow-up."
          />
          <FieldError message={errors.completion_notes} />
        </label>
        {active.length > 0 && (
          <div className="rounded-lg border border-amber-500/40 bg-amber-500/5 px-3 py-2.5">
            <p className="text-xs font-medium text-foreground">
              {active.length} active treatment{active.length > 1 ? "s" : ""} on this case
            </p>
            <ul className="mt-1 list-disc pl-4 text-xs text-muted-foreground">
              {active.map((t) => <li key={t}>{t}</li>)}
            </ul>
            {forcedStop ? (
              <p className="mt-1.5 text-xs text-amber-700 dark:text-amber-300">These will be discontinued.</p>
            ) : (
              <label className="mt-2 flex items-center gap-2 text-xs text-foreground">
                <input type="checkbox" checked={keepTreatments} onChange={(e) => setKeepTreatments(e.target.checked)} className="size-3.5" />
                Keep them running after the case closes (e.g. a course still to finish)
              </label>
            )}
          </div>
        )}
        <p className="text-[11px] text-muted-foreground">The requester is notified when you complete the case.</p>
        <FormError error={complete.error} />
        <DialogButtons onCancel={onClose} confirmLabel="Complete case" pending={complete.isPending} />
      </form>
    </Modal>
  );
}

export function AssignDialog({
  open,
  title,
  onClose,
  onAssign,
  pending,
  error,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  onAssign: (userId: string) => void;
  pending?: boolean;
  error?: unknown;
}) {
  const [userId, setUserId] = useState("");
  const { data: vets = [] } = useQuery({
    queryKey: queryKeys.veterinary.vets(),
    queryFn: fetchVetOptions,
    staleTime: 5 * 60_000,
    enabled: open,
  });
  return (
    <Modal open={open} onClose={onClose} title={title}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (userId) onAssign(userId);
        }}
      >
        <SearchableSelect
          value={userId}
          onChange={setUserId}
          options={vets.map((v) => ({ value: v.id, label: v.name }))}
          placeholder="Choose a veterinarian…"
        />
        <DialogError error={error} />
        <DialogButtons onCancel={onClose} confirmLabel="Assign" pending={pending} disabled={!userId} />
      </form>
    </Modal>
  );
}

/**
 * Cancel / reopen a case: both change a clinical record's status, so both
 * ask for a reason, which the API requires and logs on the case timeline
 * (CB-27/28). Remount it (key) per open so a half-typed reason never leaks
 * into the next one.
 */
export function ReasonDialog({
  open,
  title,
  message,
  confirmLabel,
  placeholder,
  destructive,
  pending,
  error,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  message: string;
  confirmLabel: string;
  placeholder?: string;
  destructive?: boolean;
  pending?: boolean;
  error?: unknown;
  onConfirm: (reason: string) => void;
  onCancel: () => void;
}) {
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const serverErrors = fieldErrorsFrom(error);
  const missing = touched && !reason.trim() ? "Reason is required." : null;
  return (
    <Modal open={open} onClose={onCancel} title={title}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          setTouched(true);
          if (reason.trim()) onConfirm(reason.trim());
        }}
      >
        <p className="text-sm text-muted-foreground">{message}</p>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-muted-foreground">
            Reason<span className="ml-0.5 text-destructive">*</span>
          </span>
          <textarea
            value={reason}
            autoFocus
            rows={3}
            maxLength={VET_LIMITS.reason}
            onChange={(e) => setReason(e.target.value)}
            className={INPUT}
            placeholder={placeholder}
          />
          <FieldError message={missing ?? serverErrors.reason} />
        </label>
        <FormError error={error} />
        <DialogButtons onCancel={onCancel} confirmLabel={confirmLabel} pending={pending} destructive={destructive} />
      </form>
    </Modal>
  );
}
