"use client";

/**
 * `/pay/<token>`: the "Pay online" link in a bill or reminder email. No
 * sign-in: the signed token names one bill. The payer chooses how much (up
 * to what the bill still owes) and an email for the payment receipt, then
 * goes to the payment service's page; it sends them back to
 * `/pay/<token>/done?reference=…`.
 */

import { useState } from "react";
import { useParams } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";

import { formatMoney, toCents } from "@/lib/fees";
import { OPAY_LIMITS, amountProblem, chargeFor, getPayLink, padAmount, startPayLink, type PayLinkInfo } from "@/lib/online-payments";

import { PayCard } from "./PayCard";

export function PayLinkPage() {
  const { token } = useParams<{ token: string }>();
  const { data, isLoading } = useQuery({
    queryKey: ["pay-link", token],
    queryFn: () => getPayLink(token),
    retry: false,
  });

  if (isLoading || !data) {
    return (
      <PayCard>
        <p className="text-sm text-muted-foreground">Opening…</p>
      </PayCard>
    );
  }
  if (!data.ok) {
    return (
      <PayCard title="This link can't be used">
        <p className="text-sm text-muted-foreground">{data.failure.message}</p>
      </PayCard>
    );
  }
  const info = data.data;
  return (
    <PayCard school={info.school} logo={info.logo_url} title={`Fees for ${info.student}`}>
      <BillSummary info={info} />
      {info.state === "open" ? (
        <PayForm token={token} info={info} />
      ) : (
        <p className="mt-4 text-sm text-muted-foreground">
          {info.state === "paid" && "This bill has been paid in full. Thank you."}
          {info.state === "cancelled" && "This bill was cancelled by the school; there is nothing to pay."}
          {info.state === "unavailable" && "Paying online isn't available at the moment. Please pay at the school."}
        </p>
      )}
    </PayCard>
  );
}

function BillSummary({ info }: { info: PayLinkInfo }) {
  return (
    <dl className="grid grid-cols-2 gap-3 rounded-lg bg-muted/50 p-3 text-sm">
      <div>
        <dt className="text-xs text-muted-foreground">Bill</dt>
        <dd className="font-mono text-xs">{info.bill_number}</dd>
      </div>
      <div>
        <dt className="text-xs text-muted-foreground">For</dt>
        <dd>{info.description}</dd>
      </div>
      {info.due_date && (
        <div>
          <dt className="text-xs text-muted-foreground">Due</dt>
          {/* Already in the school's date format: this page has no company settings. */}
          <dd>{info.due_date}</dd>
        </div>
      )}
      <div>
        <dt className="text-xs text-muted-foreground">Still owed</dt>
        <dd className="font-semibold tabular-nums">{formatMoney(info.owed, info.currency)}</dd>
      </div>
    </dl>
  );
}

function PayForm({ token, info }: { token: string; info: PayLinkInfo }) {
  const [amount, setAmount] = useState(info.owed.toFixed(2));
  const [email, setEmail] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [banner, setBanner] = useState<string | null>(null);
  const m = (n: number) => formatMoney(n, info.currency);
  const value = Number(amount);
  const charge = chargeFor(Number.isFinite(value) ? value : 0, info.charge_percent, info.payer_bears_charge);

  const start = useMutation({
    mutationFn: () => startPayLink(token, { amount, email: email.trim() || null }),
    onSuccess: (res) => {
      if (res.ok) {
        window.location.assign(res.data.redirect_url);
        return;
      }
      setErrors(res.failure.fields);
      setBanner(Object.keys(res.failure.fields).length ? null : res.failure.message);
    },
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const next: Record<string, string> = {};
    const problem = amountProblem(amount, "Amount");
    if (problem) next.amount = problem;
    else if (!(value > 0)) next.amount = "Amount must be more than 0.";
    else if (value < info.minimum) next.amount = `The smallest amount you can pay online is ${m(info.minimum)}.`;
    else if (toCents(value) > toCents(info.owed)) next.amount = `That is more than is owed: ${m(info.owed)}.`;
    if (email.trim() && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) next.email = "Email is not an email address.";
    setErrors(next);
    setBanner(null);
    if (Object.keys(next).length === 0) start.mutate();
  };

  return (
    <form onSubmit={submit} className="mt-4 space-y-4">
      {info.test_mode && (
        <p className="rounded-md bg-blue-500/10 px-3 py-2 text-[13px] text-blue-700 dark:text-blue-300">
          Test mode: no real money is taken.
        </p>
      )}
      {banner && (
        <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {banner}
        </p>
      )}
      <div>
        <label htmlFor="pay-amount" className="text-[13px] text-foreground">
          Amount ({info.currency})
        </label>
        <input
          id="pay-amount"
          inputMode="decimal"
          className="mt-1 h-10 w-full rounded-md border border-border bg-background px-3 text-base tabular-nums"
          value={amount}
          onChange={(e) => {
            setAmount(e.target.value);
            setErrors((prev) => ({ ...prev, amount: "" }));
          }}
          onBlur={() => setAmount(padAmount(amount))}
        />
        <p className="mt-1 text-xs text-muted-foreground">You can pay part of it.</p>
        {errors.amount && <p className="mt-1 text-xs text-destructive">{errors.amount}</p>}
      </div>
      <div>
        <label htmlFor="pay-email" className="text-[13px] text-foreground">
          Email for the receipt <span className="text-muted-foreground">(optional)</span>
        </label>
        <input
          id="pay-email"
          type="email"
          autoComplete="email"
          maxLength={OPAY_LIMITS.email}
          className="mt-1 h-10 w-full rounded-md border border-border bg-background px-3 text-base"
          value={email}
          onChange={(e) => {
            setEmail(e.target.value);
            setErrors((prev) => ({ ...prev, email: "" }));
          }}
        />
        <p className="mt-1 text-xs text-muted-foreground">Blank: the address the school has for the family.</p>
        {errors.email && <p className="mt-1 text-xs text-destructive">{errors.email}</p>}
      </div>
      {charge > 0 && (
        <p className="text-sm text-muted-foreground">
          The payment service charges {info.charge_percent}%: you pay {m(value + charge)} ({m(charge)} on top).
        </p>
      )}
      <button
        type="submit"
        disabled={start.isPending}
        className="h-11 w-full rounded-md bg-primary text-sm font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
      >
        {start.isPending ? "Opening the payment page…" : `Pay ${m((Number.isFinite(value) ? value : 0) + charge)}`}
      </button>
      <p className="text-center text-xs text-muted-foreground">
        Mobile Money or card, on the payment service&apos;s own page. Please don&apos;t forward this link.
      </p>
    </form>
  );
}
