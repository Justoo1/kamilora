"use client";

/**
 * The application fee on an application's page (Phase 10): how much, and
 * whether it is unpaid, paid online (with the payment's reference) or
 * waived. Someone who may decide on applications can waive an unpaid fee,
 * with a reason that goes in the history.
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation } from "@tanstack/react-query";

import { ErpTextarea, Field, GhostButton, PrimaryButton } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { useSettings } from "@/context/settings-context";
import { FEE_STATE_LABELS, ADM_LIMITS, waiveApplicationFee, type Application } from "@/lib/admissions";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { formatMoney } from "@/lib/fees";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";

export function ApplicationFee({ application, onChanged }: { application: Application; onChanged: (next: Application) => void }) {
  const { formatDateTime, defaultCurrency } = useSettings();
  const perms = useAppPermissions("admissions");
  const feesPerms = useAppPermissions("fees");
  const [waiving, setWaiving] = useState(false);
  if (application.fee_state === "not_required" || application.fee_amount === null) return null;

  const amount = formatMoney(application.fee_amount, defaultCurrency);
  const tone =
    application.fee_state === "paid"
      ? "border-emerald-300/60 bg-emerald-50 text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-200"
      : application.fee_state === "unpaid"
        ? "border-amber-300/60 bg-amber-50 text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200"
        : "border-border bg-muted/40 text-foreground";

  return (
    <section aria-label="Application fee" className={`mx-6 mt-4 rounded-lg border px-4 py-3 text-sm ${tone}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p>
          <span className="font-medium">Application fee {amount}:</span> {FEE_STATE_LABELS[application.fee_state]}
          {application.fee_state === "paid" && application.fee_paid_at && <> on {formatDateTime(application.fee_paid_at)}</>}
          {application.fee_state === "paid" && application.fee_reference && (
            <>
              {" "}
              (online payment{" "}
              {feesPerms.canRead && application.fee_transaction_id ? (
                <Link href={`/fees/online-payments/${application.fee_transaction_id}`} className="font-mono text-xs underline">
                  {application.fee_reference}
                </Link>
              ) : (
                <span className="font-mono text-xs">{application.fee_reference}</span>
              )}
              )
            </>
          )}
          {application.fee_state === "waived" && application.fee_waived_reason && <>: {application.fee_waived_reason}</>}
          {application.fee_state === "unpaid" && <>. The family can pay it from their status page.</>}
        </p>
        {application.can_waive_fee && perms.has("decide") && (
          <GhostButton onClick={() => setWaiving(true)}>Waive fee</GhostButton>
        )}
      </div>
      {waiving && (
        <WaiveDialog
          application={application}
          amount={amount}
          onClose={() => setWaiving(false)}
          onDone={(next) => {
            setWaiving(false);
            toast("Fee waived");
            onChanged(next);
          }}
        />
      )}
    </section>
  );
}

function WaiveDialog({
  application,
  amount,
  onClose,
  onDone,
}: {
  application: Application;
  amount: string;
  onClose: () => void;
  onDone: (next: Application) => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: () => waiveApplicationFee(application.id, reason.trim()),
    onSuccess: onDone,
    onError: (err) => setError(fieldErrorsFrom(err).reason ?? null),
  });
  const banner = mutation.error ? formErrorFrom(mutation.error, "Couldn't waive the fee.") : null;
  const submit = () => {
    if (!reason.trim()) {
      setError("Reason is required.");
      return;
    }
    mutation.mutate();
  };
  return (
    <Modal open onClose={onClose} title="Waive the application fee" maxWidth="max-w-lg">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          {`${application.child_name}'s family won't be asked to pay the ${amount} fee. The reason is kept in the application's history.`}
        </p>
        {banner && (
          <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            {banner}
          </p>
        )}
        <Field label="Reason" required>
          <ErpTextarea
            rows={3}
            autoFocus
            maxLength={ADM_LIMITS.decisionNote}
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              setError(null);
            }}
          />
          {error && <p className="mt-1 text-xs text-destructive">{error}</p>}
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Back
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Waiving…" : "Waive fee"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}
