"use client";

/**
 * `/pay/<token>/done?reference=…`: where the payment service sends someone
 * who paid from an emailed pay link. The payment is checked, and checked
 * again every few seconds while still pending.
 */

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Clock, XCircle } from "lucide-react";

import { formatMoney } from "@/lib/fees";
import { PAYER_STATE_LABELS, getPayLinkPayment } from "@/lib/online-payments";

import { PayCard } from "./PayCard";

const POLL_FOR_MS = 3 * 60 * 1000;

export function PayLinkDone() {
  const { token } = useParams<{ token: string }>();
  const reference = useSearchParams().get("reference") ?? "";
  // Polling stops after POLL_FOR_MS; the school's own check carries on.
  const [timedOut, setTimedOut] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setTimedOut(true), POLL_FOR_MS);
    return () => window.clearTimeout(timer);
  }, []);

  const { data } = useQuery({
    queryKey: ["pay-link-payment", token, reference],
    queryFn: () => getPayLinkPayment(token, reference),
    enabled: Boolean(reference),
    retry: false,
    refetchInterval: (query) => {
      const res = query.state.data;
      return res?.ok && res.data.status === "pending" && !timedOut ? 4000 : false;
    },
  });

  if (!reference || (data && !data.ok)) {
    return (
      <PayCard title="Payment not found">
        <p className="text-sm text-muted-foreground">
          {data && !data.ok ? data.failure.message : "This page needs the payment's reference."}
        </p>
      </PayCard>
    );
  }
  if (!data) {
    return (
      <PayCard>
        <p className="text-sm text-muted-foreground">Checking your payment…</p>
      </PayCard>
    );
  }
  const p = data.data;
  const gaveUp = p.status === "pending" && timedOut;
  return (
    <PayCard>
      <div className="text-center">
        {p.status === "paid" ? (
          <CheckCircle2 className="mx-auto size-10 text-emerald-600" aria-hidden="true" />
        ) : p.status === "pending" || p.status === "problem" ? (
          <Clock className="mx-auto size-10 text-amber-600" aria-hidden="true" />
        ) : (
          <XCircle className="mx-auto size-10 text-muted-foreground" aria-hidden="true" />
        )}
        <h1 className="mt-3 text-lg font-semibold">
          {p.status === "paid" ? "Thank you, payment received" : PAYER_STATE_LABELS[p.status]}
        </h1>
        <p className="mt-1 text-2xl font-semibold tabular-nums">{formatMoney(p.total, p.currency)}</p>
        <p className="mt-1 text-sm text-muted-foreground">{p.description}</p>
        <p className="mt-4 text-sm text-muted-foreground">
          {p.status === "paid" &&
            (p.result_label ? `The school has made receipt ${p.result_label}.` : "The school has recorded it.")}
          {p.status === "pending" &&
            (gaveUp
              ? "It hasn't been confirmed yet. If money left your account, the school will see it once the payment service confirms it; you don't need to pay again."
              : "Waiting for the payment service to confirm it. If you're paying with Mobile Money, approve it on your phone.")}
          {p.status === "problem" && "The money was received. The school is checking it and will record it shortly."}
          {p.status === "failed" && "Nothing was taken."}
          {p.status === "abandoned" && "The payment wasn't finished. Nothing was taken."}
        </p>
        {p.test_mode && <p className="mt-3 text-xs text-blue-700 dark:text-blue-300">Test mode: no real money moved.</p>}
        <p className="mt-2 font-mono text-xs text-muted-foreground">Reference {p.reference}</p>
        {(p.status === "failed" || p.status === "abandoned") && (
          <Link href={`/pay/${encodeURIComponent(token)}`} className="mt-4 inline-block text-sm text-primary hover:underline">
            Try again
          </Link>
        )}
      </div>
    </PayCard>
  );
}
