"use client";

/**
 * "Pay online" on a child's Fees tab: pick the bills (all open ones to
 * start with), the amount (up to what they owe), and go to the school's
 * payment page (Mobile Money or card, on the gateway's own site). The
 * gateway sends the payer back to `/portal/payments/<reference>`.
 *
 * A payment started in the last half hour is shown first, so a parent who
 * comes back does not pay twice by mistake.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";

import { Modal } from "@/components/shared/Modal";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { formatMoney, toCents } from "@/lib/fees";
import { amountProblem, chargeFor, getPortalPayOptions, padAmount, startPortalPayment } from "@/lib/online-payments";
import { queryKeys } from "@/lib/query-keys";

export function PayOnlineDialog({ studentId, childName, onClose }: { studentId: string; childName: string; onClose: () => void }) {
  const { formatDate } = useSettings();
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.portal.family.payOptions(studentId),
    queryFn: () => getPortalPayOptions(studentId),
    staleTime: 0,
  });

  return (
    <Modal open onClose={onClose} title={`Pay ${childName}'s fees online`} maxWidth="max-w-lg">
      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : error || !data ? (
        <p role="alert" className="text-sm text-destructive">
          {formErrorFrom(error, "Couldn't open online payment.")}
        </p>
      ) : !data.available ? (
        <p className="text-sm text-muted-foreground">Paying online isn&apos;t available at the moment. Please pay at the school.</p>
      ) : data.bills.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nothing is owed at the moment.</p>
      ) : (
        <PayForm studentId={studentId} options={data} formatDate={formatDate} onClose={onClose} />
      )}
    </Modal>
  );
}

function PayForm({
  studentId,
  options,
  formatDate,
  onClose,
}: {
  studentId: string;
  options: NonNullable<Awaited<ReturnType<typeof getPortalPayOptions>>>;
  formatDate: (iso: string) => string;
  onClose: () => void;
}) {
  const [picked, setPicked] = useState<Set<string>>(() => new Set(options.bills.map((b) => b.id)));
  const owedCents = useMemo(
    () => options.bills.filter((b) => picked.has(b.id)).reduce((sum, b) => sum + toCents(b.owed), 0),
    [options.bills, picked],
  );
  const [amount, setAmount] = useState(() => (owedCents / 100).toFixed(2));
  const [touched, setTouched] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [ignorePending, setIgnorePending] = useState(false);
  const m = (n: number) => formatMoney(n, options.currency);

  const value = Number(amount);
  const charge = chargeFor(Number.isFinite(value) ? value : 0, options.charge_percent, options.payer_bears_charge);

  const start = useMutation({
    mutationFn: () => startPortalPayment(studentId, { amount, bill_ids: [...picked] }),
    onSuccess: (res) => {
      // Off to the gateway's page; it sends the payer back to the portal.
      window.location.assign(res.redirect_url);
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const toggle = (id: string) => {
    const next = new Set(picked);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setPicked(next);
    setErrors({});
    if (!touched) {
      const cents = options.bills.filter((b) => next.has(b.id)).reduce((sum, b) => sum + toCents(b.owed), 0);
      setAmount((cents / 100).toFixed(2));
    }
  };

  const submit = () => {
    const next: FieldErrors = {};
    if (picked.size === 0) next.bill_ids = "Choose at least one bill.";
    const problem = amountProblem(amount, "Amount");
    if (problem) next.amount = problem;
    else if (!(value > 0)) next.amount = "Amount must be more than 0.";
    else if (value < options.minimum) next.amount = `The smallest amount you can pay online is ${m(options.minimum)}.`;
    else if (toCents(value) > owedCents) next.amount = `That is more than is owed on the chosen bills: ${m(owedCents / 100)}.`;
    setErrors(next);
    if (Object.keys(next).length === 0) start.mutate();
  };

  const banner =
    start.error && !Object.keys(fieldErrorsFrom(start.error)).length
      ? formErrorFrom(start.error, "The payment couldn't be started.")
      : null;
  const pending = options.pending;

  if (pending && !ignorePending) {
    return (
      <div className="space-y-4">
        <p className="text-sm text-foreground">
          {`A payment of ${m(pending.total)} was started in the last half hour and isn't finished.`}
        </p>
        <p className="text-sm text-muted-foreground">
          If you paid it, it may take a few minutes to show. Paying again would pay twice.
        </p>
        <div className="flex flex-wrap justify-end gap-2">
          <Link
            href={`/portal/payments/${encodeURIComponent(pending.reference)}?student=${studentId}`}
            className="flex h-9 items-center rounded-md bg-muted px-3 text-sm font-medium hover:bg-muted/70"
          >
            Check that payment
          </Link>
          <button
            type="button"
            onClick={() => setIgnorePending(true)}
            className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90"
          >
            Start a new payment
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {options.test_mode && (
        <p className="rounded-md bg-blue-500/10 px-3 py-2 text-[13px] text-blue-700 dark:text-blue-300">
          Test mode: no real money is taken.
        </p>
      )}
      {banner && (
        <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {banner}
        </p>
      )}
      <fieldset>
        <legend className="mb-2 text-[13px] text-muted-foreground">Bills</legend>
        <ul className="divide-y divide-border rounded-lg border border-border">
          {options.bills.map((b) => (
            <li key={b.id}>
              <label className="flex cursor-pointer items-center gap-3 px-3 py-2.5 text-sm">
                <input type="checkbox" checked={picked.has(b.id)} onChange={() => toggle(b.id)} className="size-4" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium" title={b.description}>
                    {b.description}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {b.number}
                    {b.due_date ? ` · Due ${formatDate(b.due_date)}` : ""}
                    {b.overdue && <span className="font-medium text-destructive"> · Overdue</span>}
                  </span>
                </span>
                <span className="tabular-nums">{m(b.owed)}</span>
              </label>
            </li>
          ))}
        </ul>
        {errors.bill_ids && <p className="mt-1 text-xs text-destructive">{errors.bill_ids}</p>}
      </fieldset>
      <div>
        <label htmlFor="pay-amount" className="text-[13px] text-foreground">
          Amount ({options.currency})
        </label>
        <input
          id="pay-amount"
          inputMode="decimal"
          className="mt-1 h-10 w-full rounded-md border border-border bg-background px-3 text-base tabular-nums"
          value={amount}
          onChange={(e) => {
            setTouched(true);
            setAmount(e.target.value);
            setErrors({});
          }}
          onBlur={() => setAmount(padAmount(amount))}
        />
        <p className="mt-1 text-xs text-muted-foreground">
          You can pay part of it. Up to {m(owedCents / 100)} on the chosen bills.
        </p>
        {errors.amount && <p className="mt-1 text-xs text-destructive">{errors.amount}</p>}
      </div>
      {charge > 0 && (
        <p className="text-sm text-muted-foreground">
          The payment service charges {options.charge_percent}%: you pay {m(value + charge)} ({m(charge)} on top).
        </p>
      )}
      <div className="flex flex-wrap items-center justify-end gap-2">
        <button
          type="button"
          onClick={onClose}
          disabled={start.isPending}
          className="h-9 rounded-md bg-muted px-3 text-sm font-medium hover:bg-muted/70 disabled:opacity-50"
        >
          Cancel
        </button>
        <button
          type="button"
          onClick={submit}
          disabled={start.isPending || picked.size === 0}
          title={picked.size === 0 ? "Choose at least one bill" : undefined}
          className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
        >
          {start.isPending ? "Opening the payment page…" : `Pay ${m((Number.isFinite(value) ? value : 0) + charge)}`}
        </button>
      </div>
      <p className="text-xs text-muted-foreground">
        You&apos;ll go to the payment service&apos;s page to pay with Mobile Money or a card, then come back here.
      </p>
    </div>
  );
}
