"use client";

/**
 * The billing parts of Settings → Subscription (Phase 15d): choosing a plan,
 * the school's invoices with their PDFs and "Pay online", the bank details
 * for paying by transfer, and the note shown on coming back from the
 * payment page (`?payment=<reference>`).
 */

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Clock, CreditCard, FileText, Loader2, XCircle } from "lucide-react";

import { GhostButton, PrimaryButton, StatusPill } from "@/components/erp";
import { openPdf } from "@/components/exams/files";
import { Modal } from "@/components/shared/Modal";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom, isNotFound } from "@/lib/api-errors";
import { formatMoney } from "@/lib/fees";
import { PAYER_STATE_LABELS } from "@/lib/online-payments";
import { queryKeys } from "@/lib/query-keys";
import {
  INVOICE_STATUS_LABELS,
  INVOICE_STATUS_TONES,
  bankLines,
  changeMyPlan,
  getMyPayment,
  myInvoicePdf,
  payMyInvoice,
  planChangeWhen,
  priceText,
  type BankDetails,
  type MySubscription,
  type SchoolInvoice,
} from "@/lib/tenants";
import { toast } from "@/lib/toast";

/** Stop asking after this long; the hourly run and the webhook carry on. */
const POLL_FOR_MS = 3 * 60 * 1000;

// ── Choosing a plan ───────────────────────────────────────────────────────────

/**
 * The plans the school may choose. Remount it (key) each time it opens so a
 * choice left from last time never shows.
 */
export function PlanChangeDialog({
  sub,
  open,
  onClose,
}: {
  sub: MySubscription;
  open: boolean;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const { refreshUser } = useAuth();
  const chosenNow = sub.next_plan?.id ?? sub.plan?.id ?? "";
  const [planId, setPlanId] = useState(chosenNow);
  const when = planChangeWhen(sub.state);

  const save = useMutation({
    mutationFn: () => changeMyPlan(planId),
    onSuccess: (data) => {
      queryClient.setQueryData(queryKeys.tenants.my(), data);
      // A trial's change applies at once: the plan's apps and limits with it.
      if (when === "now") void refreshUser();
      toast(when === "now" ? "Plan changed" : "Plan change saved");
      onClose();
    },
  });

  const fieldError = save.error ? fieldErrorsFrom(save.error).plan_id : undefined;
  const formError = save.error && !fieldError ? formErrorFrom(save.error, "Couldn't change the plan.") : null;

  return (
    <Modal open={open} onClose={onClose} title="Change plan" maxWidth="max-w-lg">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          {when === "now"
            ? "You are on a free trial, so the new plan starts at once. The trial's end date stays the same."
            : "The new plan starts with your next period. Until then you keep your current plan and its limits."}
        </p>
        <div role="radiogroup" aria-label="Plans" className="space-y-2">
          {sub.plans.map((plan) => {
            const selected = plan.id === planId;
            const current = plan.id === sub.plan?.id;
            return (
              <label
                key={plan.id}
                className={`flex cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 ${
                  selected ? "border-primary bg-primary/5" : "border-border hover:bg-muted/40"
                }`}
              >
                <input
                  type="radio"
                  name="plan"
                  value={plan.id}
                  checked={selected}
                  onChange={() => {
                    setPlanId(plan.id);
                    save.reset();
                  }}
                  className="mt-1"
                />
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium text-foreground">{plan.name}</span>
                    {current && <StatusPill>Current</StatusPill>}
                  </span>
                  <span className="block text-xs text-muted-foreground">{priceText(plan)}</span>
                  {plan.description && (
                    <span className="mt-0.5 block whitespace-pre-line text-xs text-muted-foreground">
                      {plan.description}
                    </span>
                  )}
                </span>
              </label>
            );
          })}
        </div>
        {fieldError && <p className="text-xs text-destructive">{fieldError}</p>}
        {formError && (
          <p role="alert" className="text-sm text-destructive">
            {formError}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose}>Cancel</GhostButton>
          <PrimaryButton
            onClick={() => save.mutate()}
            disabled={save.isPending || planId === chosenNow}
            title={planId === chosenNow ? "Choose a different plan first." : undefined}
          >
            {save.isPending && <Loader2 className="size-4 animate-spin" aria-hidden="true" />}
            {when === "now" ? "Change plan" : "Change from next period"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

// ── Invoices ──────────────────────────────────────────────────────────────────

/**
 * A school's invoices with their PDFs. `canPayOnline` set (the school's own
 * page) adds "Pay online" to open ones; the operator's page leaves it out.
 */
export function InvoiceList({
  invoices,
  fetchPdf = (invoice) => myInvoicePdf(invoice.id),
  canPayOnline,
}: {
  invoices: SchoolInvoice[];
  fetchPdf?: (invoice: SchoolInvoice) => Promise<Blob>;
  canPayOnline?: boolean;
}) {
  const payable = canPayOnline !== undefined;
  const { formatDate } = useSettings();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function openInvoice(invoice: SchoolInvoice) {
    setError(null);
    setBusy(`pdf:${invoice.id}`);
    try {
      await openPdf(() => fetchPdf(invoice));
    } catch (err) {
      setError(formErrorFrom(err, `Couldn't open invoice ${invoice.number}.`));
    } finally {
      setBusy(null);
    }
  }

  async function pay(invoice: SchoolInvoice) {
    setError(null);
    setBusy(`pay:${invoice.id}`);
    try {
      const started = await payMyInvoice(invoice.id);
      window.location.assign(started.redirect_url);
    } catch (err) {
      setError(formErrorFrom(err, "Couldn't start the payment."));
      setBusy(null);
    }
  }

  if (invoices.length === 0) {
    return <p className="py-3 text-sm text-muted-foreground">No invoices yet.</p>;
  }

  return (
    <div className="py-3">
      {error && (
        <p role="alert" className="mb-2 text-sm text-destructive">
          {error}
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-muted-foreground">
              <th className="py-1.5 pr-3 font-medium">Invoice</th>
              <th className="py-1.5 pr-3 font-medium">Period</th>
              <th className="py-1.5 pr-3 text-right font-medium">Amount</th>
              <th className="py-1.5 pr-3 font-medium">Due</th>
              <th className="py-1.5 pr-3 font-medium">Status</th>
              <th className="py-1.5 font-medium">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {invoices.map((inv) => {
              const owed = Number(inv.residual);
              return (
                <tr key={inv.id}>
                  <td className="py-2 pr-3">
                    <p className="font-medium text-foreground">{inv.number}</p>
                    <p className="text-xs text-muted-foreground">
                      {inv.plan_name ?? "Plan"} · {inv.students} student{inv.students === 1 ? "" : "s"}
                    </p>
                  </td>
                  <td className="py-2 pr-3 whitespace-nowrap text-muted-foreground">
                    {formatDate(inv.period_start)} – {formatDate(inv.period_end)}
                  </td>
                  <td className="py-2 pr-3 text-right tabular-nums whitespace-nowrap">
                    {formatMoney(Number(inv.amount), inv.currency)}
                    {inv.status === "open" && owed > 0 && owed < Number(inv.amount) && (
                      <span className="block text-xs text-muted-foreground">
                        {formatMoney(owed, inv.currency)} to pay
                      </span>
                    )}
                  </td>
                  <td className="py-2 pr-3 whitespace-nowrap text-muted-foreground">
                    {inv.due_date ? formatDate(inv.due_date) : "—"}
                  </td>
                  <td className="py-2 pr-3">
                    <StatusPill tone={INVOICE_STATUS_TONES[inv.status]}>{INVOICE_STATUS_LABELS[inv.status]}</StatusPill>
                  </td>
                  <td className="py-2">
                    <div className="flex flex-wrap justify-end gap-1.5">
                      <GhostButton
                        onClick={() => openInvoice(inv)}
                        disabled={busy !== null}
                        title={`Open invoice ${inv.number} as a PDF`}
                      >
                        {busy === `pdf:${inv.id}` ? (
                          <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                        ) : (
                          <FileText className="size-4" aria-hidden="true" />
                        )}
                        PDF
                      </GhostButton>
                      {payable && inv.status === "open" && (
                        <PrimaryButton
                          onClick={() => pay(inv)}
                          disabled={busy !== null || !inv.can_pay}
                          title={
                            inv.can_pay
                              ? `Pay ${formatMoney(owed, inv.currency)} online`
                              : canPayOnline
                                ? "This invoice can't be paid online."
                                : "Paying online isn't available: pay by bank transfer using the details below."
                          }
                        >
                          {busy === `pay:${inv.id}` ? (
                            <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                          ) : (
                            <CreditCard className="size-4" aria-hidden="true" />
                          )}
                          Pay online
                        </PrimaryButton>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ── Paying by transfer ────────────────────────────────────────────────────────

export function BankDetailsBlock({ details }: { details: BankDetails | null }) {
  const lines = bankLines(details);
  const instructions = details?.payment_instructions?.trim();
  if (lines.length === 0 && !instructions) {
    return (
      <p className="py-3 text-sm text-muted-foreground">
        No bank details have been given yet. The invoice PDF says how to pay.
      </p>
    );
  }
  return (
    <div className="space-y-2 py-3">
      {lines.length > 0 && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          {lines.map((line) => (
            <div key={line.label} className="contents">
              <dt className="text-muted-foreground">{line.label}</dt>
              <dd className="break-all text-foreground">{line.value}</dd>
            </div>
          ))}
        </dl>
      )}
      {instructions && <p className="whitespace-pre-line text-xs text-muted-foreground">{instructions}</p>}
      <p className="text-xs text-muted-foreground">
        Put the invoice number in the transfer&apos;s reference. A transfer is matched by hand, so it can take a day
        or two to show here.
      </p>
    </div>
  );
}

// ── Back from the payment page ────────────────────────────────────────────────

/** The payment the administrator has just made, checked again every few
 * seconds while the gateway hasn't confirmed it. */
export function PaymentNotice({ reference }: { reference: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { refreshUser } = useAuth();
  const [timedOut, setTimedOut] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setTimedOut(true), POLL_FOR_MS);
    return () => window.clearTimeout(timer);
  }, []);

  const { data, error } = useQuery({
    queryKey: [...queryKeys.tenants.my(), "payment", reference],
    queryFn: () => getMyPayment(reference),
    retry: (count, err) => !isNotFound(err) && count < 2,
    refetchInterval: (query) => (query.state.data?.status === "pending" && !timedOut ? 4000 : false),
  });

  // Settled: the invoices and the account's state have changed.
  const settled = !!data && data.status !== "pending";
  useEffect(() => {
    if (settled) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.tenants.my() });
      // Paying can turn a read-only or switched-off school back on.
      void refreshUser();
    }
  }, [settled, queryClient, refreshUser]);

  const dismiss = () => router.replace("/settings/subscription");

  if (error) {
    return (
      <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3">
        <p className="text-sm text-destructive">
          {isNotFound(error) ? "That payment wasn't found." : formErrorFrom(error, "Couldn't check the payment.")}
        </p>
        <GhostButton onClick={dismiss}>Dismiss</GhostButton>
      </div>
    );
  }
  if (!data) {
    return (
      <p className="flex items-center gap-2 rounded-xl border border-border bg-card px-4 py-3 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" aria-hidden="true" />
        Checking your payment…
      </p>
    );
  }

  const gaveUp = data.status === "pending" && timedOut;
  const Icon = data.status === "paid" ? CheckCircle2 : data.status === "pending" || data.status === "problem" ? Clock : XCircle;
  const tone =
    data.status === "paid"
      ? "text-emerald-600"
      : data.status === "pending" || data.status === "problem"
        ? "text-amber-600"
        : "text-muted-foreground";
  const amount = formatMoney(data.total, data.currency);
  let message: string;
  switch (data.status) {
    case "paid":
      message = data.result_label
        ? `Thank you: ${amount} received, and invoice ${data.result_label} is paid.`
        : `Thank you: ${amount} received.`;
      if (data.credit_amount > 0) {
        message += ` ${formatMoney(data.credit_amount, data.currency)} of it was more than was owed and is held as credit.`;
      }
      break;
    case "pending":
      message = gaveUp
        ? "The payment hasn't been confirmed yet. If money left your account it will show here once the payment service confirms it; you don't need to pay again."
        : "Waiting for the payment service to confirm the payment. If you're paying with Mobile Money, approve it on your phone.";
      break;
    case "problem":
      message = "The money was received and is being checked. The invoice will show as paid shortly.";
      break;
    case "failed":
      message = "The payment didn't go through. Nothing was taken; you can try again.";
      break;
    case "abandoned":
      message = "The payment wasn't finished. Nothing was taken.";
      break;
  }

  return (
    <div role="status" className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-border bg-card px-4 py-3">
      <div className="flex min-w-0 items-start gap-3">
        <Icon className={`mt-0.5 size-5 shrink-0 ${tone}`} aria-hidden="true" />
        <div className="min-w-0">
          <p className="text-sm font-medium text-foreground">{PAYER_STATE_LABELS[data.status]}</p>
          <p className="text-sm text-muted-foreground">{message}</p>
          {data.test_mode && (
            <p className="mt-1 text-xs text-blue-700 dark:text-blue-300">Test mode: no real money moved.</p>
          )}
          <p className="mt-1 font-mono text-xs text-muted-foreground">Reference {data.reference}</p>
        </div>
      </div>
      <GhostButton onClick={dismiss}>Dismiss</GhostButton>
    </div>
  );
}
