"use client";

import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { useRouter } from "next/navigation";
import { AlertCircle, ArrowLeft, Loader2 } from "lucide-react";
import {
  registerPayment,
  fetchJournals,
  fetchAccountsFiltered,
  MAX_AMOUNT,
  type PartnerSummary,
} from "@/lib/accounting";
import { useSettings } from "@/context/settings-context";
import { todayIsoInZone } from "@/lib/format";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { PartnerCombobox } from "@/components/shared/PartnerCombobox";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { paymentAmountError } from "../../components/InvoiceDetailContent";

const CURRENCIES = ["USD", "EUR", "GBP", "CAD", "AUD", "JPY", "CHF"];
/** Fields with an input on this form (API error keys). */
const FORM_FIELDS = new Set([
  "partner_id",
  "journal_id",
  "date",
  "amount",
  "currency",
  "ref",
  "credit_account_id",
  "invoice_id",
]);

function FieldError({ children }: { children?: string | null }) {
  if (!children) return null;
  return <p className="text-xs text-destructive">{children}</p>;
}

function NewPaymentPageContent() {
  const router = useRouter();
  const qc = useQueryClient();
  const { defaultCurrency, settings } = useSettings();

  // Form fields
  const [initialDate] = useState(() => todayIsoInZone(settings.timezone));
  const [partner, setPartner] = useState<PartnerSummary | null>(null);
  const [journalIdOverride, setJournalIdOverride] = useState("");
  const [paymentDate, setPaymentDate] = useState(initialDate);
  const [amount, setAmount] = useState("");
  const [currencyOverride, setCurrencyOverride] = useState<string | null>(null);
  const currency = currencyOverride ?? defaultCurrency;
  const currencyOptions = CURRENCIES.includes(currency) ? CURRENCIES : [currency, ...CURRENCIES];
  const [ref, setRef] = useState("");
  const [creditAccountId, setCreditAccountId] = useState("");
  const [invoiceId, setInvoiceId] = useState("");

  // Config data
  const { data: allJournals = [], isLoading: journalsLoading } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: allAccounts = [], isLoading: accountsLoading } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccountsFiltered(true),
    staleTime: 5 * 60 * 1000,
  });
  const journals = useMemo(
    () => allJournals.filter((j) => j.type === "cash" || j.type === "bank"),
    [allJournals],
  );
  const accounts = useMemo(
    () => allAccounts.filter((a) => a.is_reconcilable),
    [allAccounts],
  );
  const defaultJournalId = useMemo(() => journals[0]?.id ?? "", [journals]);
  const journalId = journalIdOverride || defaultJournalId;
  const dataLoading = journalsLoading || accountsLoading;

  // UI state
  const [submitting, setSubmitting] = useState(false);
  const [saved, setSaved] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const isDirty =
    partner !== null ||
    journalIdOverride !== "" ||
    paymentDate !== initialDate ||
    amount !== "" ||
    currencyOverride !== null ||
    ref !== "" ||
    creditAccountId !== "" ||
    invoiceId !== "";
  const { guard, dialog } = useUnsavedChanges(isDirty && !submitting && !saved);

  function clear(field: string) {
    setErrors((prev) => clearField(prev, field));
  }

  function validate(): FieldErrors {
    const errs: FieldErrors = {};
    if (!partner) errs.partner_id = "Partner is required.";
    if (!journalId) errs.journal_id = "A cash or bank journal is required.";
    if (!paymentDate) errs.date = "Payment date is required.";
    const amountErr = paymentAmountError(amount);
    if (amountErr) errs.amount = amountErr;
    return errs;
  }

  async function handleSubmit() {
    const errs = validate();
    setErrors(errs);
    setFormError(null);
    if (Object.keys(errs).length > 0) return;
    setSubmitting(true);
    try {
      await registerPayment({
        partner_id: partner!.id,
        journal_id: journalId,
        invoice_id: invoiceId.trim() || undefined,
        credit_account_id: creditAccountId || undefined,
        date: paymentDate,
        amount: amount.trim(),
        currency,
        ref: ref.trim() || undefined,
      });
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      setErrors(fields);
      const unplaced = Object.entries(fields)
        .filter(([k]) => !FORM_FIELDS.has(k))
        .map(([, v]) => v)
        .join(" ");
      setFormError(formErrorFrom(err, "Couldn't register the payment. Please try again.") ?? (unplaced || null));
      setSubmitting(false);
      return;
    }
    // Saved: stop guarding before navigating away (CB-22).
    setSaved(true);
    qc.invalidateQueries({ queryKey: queryKeys.accounting.payments.all() });
    toast("Saved");
    router.push("/accounting/payments");
  }

  const inputClass = (hasError?: string) =>
    `h-9 w-full rounded-md border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50 ${
      hasError ? "border-destructive" : "border-input"
    }`;

  return (
    <div className="flex flex-col h-full">
      {/* Page header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0 gap-4 flex-wrap">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={() => guard(() => router.push("/accounting/payments"))}
            className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors shrink-0"
          >
            <ArrowLeft className="size-3.5" />
            Payments
          </button>
          <span className="text-muted-foreground/40 text-xs">/</span>
          <p className="text-xs font-medium text-foreground truncate">New Payment</p>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => guard(() => router.push("/accounting/payments"))}
            disabled={submitting}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={handleSubmit}
            disabled={submitting || dataLoading}
            title={dataLoading ? "Loading journals and accounts…" : undefined}
            className="rounded-lg bg-primary text-primary-foreground px-3 py-1.5 text-xs font-medium hover:bg-primary/90 transition-colors disabled:opacity-50 flex items-center gap-1.5"
          >
            {submitting && <Loader2 className="size-3 animate-spin" />}
            Register Payment
          </button>
        </div>
      </div>

      {/* Scrollable form body */}
      <div className="flex-1 overflow-auto px-5 py-5">
        {formError && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {formError}
          </div>
        )}

        <div className="rounded-lg border border-border bg-card/50 p-5 mb-5 max-w-3xl">
          <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-4">
            Payment Details
          </h2>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {/* Partner */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">
                Partner <span className="text-destructive">*</span>
              </label>
              <PartnerCombobox
                value={partner}
                onChange={(p) => {
                  setPartner(p);
                  clear("partner_id");
                }}
                error={errors.partner_id}
                disabled={submitting}
              />
            </div>

            {/* Journal */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">
                Cash / Bank Journal <span className="text-destructive">*</span>
              </label>
              <select
                value={journalId}
                onChange={(e) => {
                  setJournalIdOverride(e.target.value);
                  clear("journal_id");
                }}
                disabled={submitting || dataLoading}
                className={inputClass(errors.journal_id)}
              >
                <option value="">Select journal…</option>
                {journals.map((j) => (
                  <option key={j.id} value={j.id}>
                    {j.name} ({j.code})
                  </option>
                ))}
              </select>
              <FieldError>{errors.journal_id}</FieldError>
            </div>

            {/* Date */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">
                Payment Date <span className="text-destructive">*</span>
              </label>
              <input
                type="date"
                value={paymentDate}
                onChange={(e) => {
                  setPaymentDate(e.target.value);
                  clear("date");
                }}
                disabled={submitting}
                className={inputClass(errors.date)}
              />
              <FieldError>{errors.date}</FieldError>
            </div>

            {/* Amount */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">
                Amount <span className="text-destructive">*</span>
              </label>
              <input
                type="number"
                inputMode="decimal"
                min="0.01"
                max={MAX_AMOUNT}
                step="0.01"
                value={amount}
                onChange={(e) => {
                  setAmount(e.target.value);
                  clear("amount");
                }}
                placeholder="0.00"
                disabled={submitting}
                className={inputClass(errors.amount)}
              />
              <FieldError>{errors.amount}</FieldError>
            </div>

            {/* Currency */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">Currency</label>
              <select
                value={currency}
                onChange={(e) => {
                  setCurrencyOverride(e.target.value);
                  clear("currency");
                }}
                disabled={submitting}
                className={inputClass(errors.currency)}
              >
                {currencyOptions.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
              <FieldError>{errors.currency}</FieldError>
            </div>

            {/* Reference */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">Reference</label>
              <input
                type="text"
                value={ref}
                onChange={(e) => {
                  setRef(e.target.value);
                  clear("ref");
                }}
                placeholder="e.g. wire #, cheque #"
                maxLength={255}
                disabled={submitting}
                className={inputClass(errors.ref)}
              />
              <FieldError>{errors.ref}</FieldError>
            </div>

            {/* AR/AP account */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">AR / AP Account</label>
              <select
                value={creditAccountId}
                onChange={(e) => {
                  setCreditAccountId(e.target.value);
                  clear("credit_account_id");
                }}
                disabled={submitting || dataLoading}
                className={inputClass(errors.credit_account_id)}
              >
                <option value="">Derive from linked invoice journal</option>
                {accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.code} — {a.name}
                  </option>
                ))}
              </select>
              <FieldError>{errors.credit_account_id}</FieldError>
              <p className="text-[11px] text-muted-foreground">
                The receivable/payable account to settle against. Leave blank for invoice-linked payments.
              </p>
            </div>

            {/* Invoice / bill link */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">Invoice / Bill ID</label>
              <input
                type="text"
                value={invoiceId}
                onChange={(e) => {
                  setInvoiceId(e.target.value);
                  clear("invoice_id");
                }}
                placeholder="Optional — leave blank for a standalone payment"
                maxLength={36}
                disabled={submitting}
                className={inputClass(errors.invoice_id)}
              />
              <FieldError>{errors.invoice_id}</FieldError>
              <p className="text-[11px] text-muted-foreground">
                Optional. Provide the document ID to settle a specific invoice or bill.
              </p>
            </div>
          </div>
        </div>
      </div>
      {dialog}
    </div>
  );
}

export default function NewPaymentPage() {
  return (
    <PermissionGate appId="accounting" action="create" fallback={<AccessDenied />}>
      <NewPaymentPageContent />
    </PermissionGate>
  );
}
