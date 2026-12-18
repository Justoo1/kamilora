"use client";

/**
 * `/pay/sandbox?reference=…`: the development sandbox's stand-in for a
 * payment service's page (only when the server runs with
 * ONLINE_PAYMENTS_SANDBOX). Pay or Decline, then back to where the payment
 * was started, as a real gateway would send the payer.
 */

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";

import { formatMoney } from "@/lib/fees";
import { TXN_STATUS_LABELS, actOnSandboxPayment, getSandboxPayment } from "@/lib/online-payments";

import { PayCard } from "./PayCard";

export function SandboxPayPage() {
  const reference = useSearchParams().get("reference") ?? "";
  const [busy, setBusy] = useState<"pay" | "decline" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { data } = useQuery({
    queryKey: ["sandbox-payment", reference],
    queryFn: () => getSandboxPayment(reference),
    enabled: Boolean(reference),
    retry: false,
  });

  if (!reference || (data && !data.ok)) {
    return (
      <PayCard title="Test payment not found">
        <p className="text-sm text-muted-foreground">
          {data && !data.ok ? data.failure.message : "This page needs a payment reference."}
        </p>
      </PayCard>
    );
  }
  if (!data) {
    return (
      <PayCard>
        <p className="text-sm text-muted-foreground">Loading…</p>
      </PayCard>
    );
  }
  const p = data.data;

  const act = async (action: "pay" | "decline") => {
    setBusy(action);
    setError(null);
    const res = await actOnSandboxPayment(reference, action);
    if (res.ok && res.data.redirect_url) {
      window.location.assign(res.data.redirect_url);
      return;
    }
    setBusy(null);
    setError(res.ok ? `Done: ${TXN_STATUS_LABELS[res.data.status]}.` : res.failure.message);
  };

  return (
    <PayCard school={p.school} title="Test payment">
      <p className="mb-4 rounded-md bg-amber-500/10 px-3 py-2 text-[13px] text-amber-800 dark:text-amber-300">
        Development sandbox: no money moves. A real payment service shows Mobile Money and card here.
      </p>
      <p className="text-sm text-muted-foreground">{p.description}</p>
      <p className="mt-2 text-3xl font-semibold tabular-nums">{formatMoney(p.total, p.currency)}</p>
      {p.charge > 0 && (
        <p className="text-xs text-muted-foreground">
          {formatMoney(p.amount, p.currency)} and a {formatMoney(p.charge, p.currency)} charge
        </p>
      )}
      <p className="mt-1 font-mono text-xs text-muted-foreground">{p.reference}</p>
      {error && <p className="mt-3 text-sm text-destructive">{error}</p>}
      {p.status === "pending" ? (
        <div className="mt-6 grid grid-cols-2 gap-3">
          <button
            type="button"
            disabled={busy !== null}
            onClick={() => void act("decline")}
            className="h-11 rounded-md bg-muted text-sm font-medium hover:bg-muted/70 disabled:opacity-50"
          >
            {busy === "decline" ? "Declining…" : "Decline"}
          </button>
          <button
            type="button"
            disabled={busy !== null}
            onClick={() => void act("pay")}
            className="h-11 rounded-md bg-primary text-sm font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
          >
            {busy === "pay" ? "Paying…" : "Pay"}
          </button>
        </div>
      ) : (
        <div className="mt-6 text-sm">
          <p>This payment is {TXN_STATUS_LABELS[p.status].toLowerCase()}.</p>
          {p.return_url && (
            <a href={p.return_url} className="mt-2 inline-block text-primary hover:underline">
              Go back
            </a>
          )}
        </div>
      )}
    </PayCard>
  );
}
