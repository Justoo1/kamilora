"use client";

/**
 * `/portal/payments/<reference>?student=<id>`: where the payment service
 * sends a parent back after paying. The payment is checked with the
 * service, and checked again every few seconds while it is still pending
 * (Mobile Money can take a minute to confirm on the phone).
 */

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { CheckCircle2, Clock, XCircle } from "lucide-react";

import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import { formatMoney } from "@/lib/fees";
import { PAYER_STATE_LABELS, getPortalPayment } from "@/lib/online-payments";
import { queryKeys } from "@/lib/query-keys";

/** Stop asking after this long; the school's own check carries on. */
const POLL_FOR_MS = 3 * 60 * 1000;

export function PaymentReturn() {
  const { reference } = useParams<{ reference: string }>();
  const studentId = useSearchParams().get("student");
  const queryClient = useQueryClient();
  const [timedOut, setTimedOut] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setTimedOut(true), POLL_FOR_MS);
    return () => window.clearTimeout(timer);
  }, []);

  const { data, error } = useQuery({
    queryKey: queryKeys.portal.family.payment(reference),
    queryFn: () => getPortalPayment(reference),
    retry: (count, err) => !isNotFound(err) && count < 2,
    refetchInterval: (query) =>
      query.state.data?.status === "pending" && !timedOut ? 4000 : false,
  });

  // Paid: the child's balance and receipts have changed.
  useEffect(() => {
    if (data && data.status !== "pending") {
      queryClient.invalidateQueries({ queryKey: ["portal", "family"] });
    }
  }, [data, queryClient]);

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/portal" listLabel="Home" what="payment" />;
  }
  const back = studentId ? `/portal/students/${studentId}?tab=fees` : "/portal";
  const gaveUp = data?.status === "pending" && timedOut;

  return (
    <div className="mx-auto max-w-lg space-y-5 py-6">
      {error && !data && (
        <p role="alert" className="text-sm text-destructive">
          {formErrorFrom(error, "Couldn't check the payment.")}
        </p>
      )}
      {!data && !error && <p className="text-sm text-muted-foreground">Checking your payment…</p>}
      {data && (
        <section className="rounded-xl border border-border bg-card p-6 text-center">
          {data.status === "paid" ? (
            <CheckCircle2 className="mx-auto size-10 text-emerald-600" aria-hidden="true" />
          ) : data.status === "pending" || data.status === "problem" ? (
            <Clock className="mx-auto size-10 text-amber-600" aria-hidden="true" />
          ) : (
            <XCircle className="mx-auto size-10 text-muted-foreground" aria-hidden="true" />
          )}
          <h1 className="mt-3 text-lg font-semibold text-foreground">
            {data.status === "paid" ? "Thank you, payment received" : PAYER_STATE_LABELS[data.status]}
          </h1>
          <p className="mt-1 text-2xl font-semibold tabular-nums">{formatMoney(data.total, data.currency)}</p>
          <p className="mt-1 text-sm text-muted-foreground">{data.description}</p>
          <p className="mt-4 text-sm text-muted-foreground">
            {data.status === "paid" &&
              (data.result_label
                ? `Receipt ${data.result_label} has been made. You can download it from the Fees tab.`
                : "The school has recorded it.")}
            {data.status === "paid" &&
              data.credit_amount > 0 &&
              ` ${formatMoney(data.credit_amount, data.currency)} of it is more than was owed and is held by the school.`}
            {data.status === "pending" &&
              (gaveUp
                ? "It hasn't been confirmed yet. If money left your account, it will show here once the payment service confirms it; you don't need to pay again."
                : "Waiting for the payment service to confirm it. If you're paying with Mobile Money, approve it on your phone.")}
            {data.status === "problem" && "The money was received. The school is checking it and will record it shortly."}
            {data.status === "failed" && "Nothing was taken. You can try again from the Fees tab."}
            {data.status === "abandoned" && "The payment wasn't finished. Nothing was taken."}
          </p>
          {data.test_mode && <p className="mt-3 text-xs text-blue-700 dark:text-blue-300">Test mode: no real money moved.</p>}
          <p className="mt-2 font-mono text-xs text-muted-foreground">Reference {data.reference}</p>
        </section>
      )}
      <div className="text-center">
        <Link href={back} className="text-sm text-primary hover:underline">
          Back to fees
        </Link>
      </div>
    </div>
  );
}
