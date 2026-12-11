"use client";

/**
 * Customer advances on one study (spec 9.3).
 *
 * The distinction this section exists to make visible: an advance is real money
 * held, a liability the CRO owes back until it is earned. It is *not* the same
 * as the "deferred" figure on the revenue block, which merely infers "billed
 * ahead of the work" from the variance. The legacy system could only ever see
 * the inference, and called it deferred revenue.
 *
 * Every action here posts a balanced journal entry, so the accounts and the
 * journal are asked for rather than guessed — the same shape the invoice queue
 * uses, and for the same reason.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Banknote, Plus } from "lucide-react";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { fetchAccounts, fetchJournals } from "@/lib/accounting";
import { queryKeys } from "@/lib/query-keys";
import {
  applyAdvance,
  closeAdvance,
  fetchAdvances,
  fetchInvoiceSchedule,
  formatMoney,
  recordAdvance,
  type AdvanceAppliedTo,
  type CustomerAdvance,
  type Study,
} from "@/lib/study-radar";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { cn } from "@/lib/utils";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

const STATUS_STYLES: Record<CustomerAdvance["status"], string> = {
  open: "bg-sky-500/10 text-sky-700 dark:text-sky-400 border-sky-500/30",
  partially_applied:
    "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/30",
  applied:
    "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/30",
  closed: "bg-muted text-muted-foreground border-border",
};

const STATUS_LABELS: Record<CustomerAdvance["status"], string> = {
  open: "Unapplied",
  partially_applied: "Part applied",
  applied: "Fully applied",
  closed: "Closed",
};

/** Sales journals for receipts and postings; the accounts the entries touch. */
function useLedgerPickers() {
  const { data: journals = [] } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: fetchJournals,
  });
  const { data: accounts = [] } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: fetchAccounts,
  });
  return {
    journals,
    // Customer deposits is a liability. Offering income accounts here is the
    // mistake spec 9.3 exists to prevent, so the list is narrowed.
    liabilityAccounts: accounts.filter(
      (a) => a.type === "liability" && a.is_active,
    ),
    bankAccounts: accounts.filter((a) => a.type === "asset" && a.is_active),
    revenueAccounts: accounts.filter((a) => a.type === "income" && a.is_active),
  };
}

function AccountSelect({
  id,
  label,
  value,
  onChange,
  options,
  hint,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: { id: string; code: string; name: string }[];
  hint?: string;
}) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="text-xs font-medium text-muted-foreground">
        {label} <span className="text-destructive">*</span>
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
      >
        <option value="">Choose…</option>
        {options.map((option) => (
          <option key={option.id} value={option.id}>
            {option.code} — {option.name}
          </option>
        ))}
      </select>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

function ErrorBox({ error }: { error: unknown }) {
  if (error == null) return null;
  return (
    <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{messageFor(error)}</span>
    </div>
  );
}

// ── Recording a receipt ──────────────────────────────────────────────────────

function ReceiptDialog({
  currency,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  currency: string;
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (data: {
    amount: string;
    received_date: string;
    reference: string | null;
    bank_account_id: string;
    liability_account_id: string;
    journal_id: string;
  }) => void;
}) {
  const { journals, bankAccounts, liabilityAccounts } = useLedgerPickers();
  const [amount, setAmount] = useState("");
  const [receivedDate, setReceivedDate] = useState(today());
  const [reference, setReference] = useState("");
  const [bankAccountId, setBankAccountId] = useState("");
  const [liabilityAccountId, setLiabilityAccountId] = useState("");
  const [journalId, setJournalId] = useState("");

  const ready =
    Number(amount) > 0 &&
    bankAccountId !== "" &&
    liabilityAccountId !== "" &&
    journalId !== "";

  return (
    <Modal open onClose={onCancel} title="Record an advance" maxWidth="max-w-lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ready || pending) return;
          onSubmit({
            amount,
            received_date: receivedDate,
            reference: reference.trim() || null,
            bank_account_id: bankAccountId,
            liability_account_id: liabilityAccountId,
            journal_id: journalId,
          });
        }}
      >
        <p className="text-sm text-muted-foreground">
          Posts the receipt as it records it: debit the bank, credit customer
          deposits. The money is a liability until it is earned, never income on
          arrival.
        </p>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label
              htmlFor="sr-adv-amount"
              className="text-xs font-medium text-muted-foreground"
            >
              Amount ({currency}) <span className="text-destructive">*</span>
            </label>
            <DecimalInput
              id="sr-adv-amount"
              value={amount}
              onChange={setAmount}
              decimalPlaces={2}
              placeholder="0.00"
              autoFocus
              className="h-9"
            />
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor="sr-adv-date"
              className="text-xs font-medium text-muted-foreground"
            >
              Received <span className="text-destructive">*</span>
            </label>
            <Input
              id="sr-adv-date"
              type="date"
              value={receivedDate}
              onChange={(e) => setReceivedDate(e.target.value)}
              className="h-9"
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="sr-adv-ref"
            className="text-xs font-medium text-muted-foreground"
          >
            Reference
          </label>
          <Input
            id="sr-adv-ref"
            value={reference}
            onChange={(e) => setReference(e.target.value)}
            placeholder="Wire reference, cheque number…"
            className="h-9"
          />
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <AccountSelect
            id="sr-adv-bank"
            label="Bank account (debit)"
            value={bankAccountId}
            onChange={setBankAccountId}
            options={bankAccounts}
          />
          <AccountSelect
            id="sr-adv-liability"
            label="Customer deposits (credit)"
            value={liabilityAccountId}
            onChange={setLiabilityAccountId}
            options={liabilityAccounts}
            hint="A liability, not a revenue account."
          />
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="sr-adv-journal"
            className="text-xs font-medium text-muted-foreground"
          >
            Journal <span className="text-destructive">*</span>
          </label>
          <select
            id="sr-adv-journal"
            value={journalId}
            onChange={(e) => setJournalId(e.target.value)}
            className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
          >
            <option value="">Choose…</option>
            {journals.map((journal) => (
              <option key={journal.id} value={journal.id}>
                {journal.code} — {journal.name}
              </option>
            ))}
          </select>
        </div>

        <ErrorBox error={error} />

        <div className="flex justify-end gap-2 pt-2">
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={pending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={!ready || pending}>
            {pending ? "Posting…" : "Record and post"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ── Applying ─────────────────────────────────────────────────────────────────

function ApplyDialog({
  advance,
  studyId,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  advance: CustomerAdvance;
  studyId: string;
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (data: {
    applied_to: AdvanceAppliedTo;
    amount: string;
    applied_date: string;
    journal_id: string;
    invoice_id: string | null;
    revenue_account_id: string | null;
  }) => void;
}) {
  const { journals, revenueAccounts } = useLedgerPickers();
  const { data: containers = [] } = useQuery({
    queryKey: queryKeys.studyRadar.invoiceSchedule(studyId),
    queryFn: () => fetchInvoiceSchedule(studyId),
  });

  const [appliedTo, setAppliedTo] = useState<AdvanceAppliedTo>("invoice");
  const [amount, setAmount] = useState(advance.remaining_balance);
  const [appliedDate, setAppliedDate] = useState(today());
  const [journalId, setJournalId] = useState("");
  const [invoiceId, setInvoiceId] = useState("");
  const [revenueAccountId, setRevenueAccountId] = useState("");

  // Only containers that were actually billed carry an invoice to settle.
  const invoices = containers.filter((c) => c.invoice_id);

  const remaining = Number(advance.remaining_balance);
  const overdrawn = Number(amount) > remaining;
  const ready =
    Number(amount) > 0 &&
    !overdrawn &&
    journalId !== "" &&
    (appliedTo === "invoice" ? invoiceId !== "" : revenueAccountId !== "");

  return (
    <Modal open onClose={onCancel} title="Apply the advance" maxWidth="max-w-lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ready || pending) return;
          onSubmit({
            applied_to: appliedTo,
            amount,
            applied_date: appliedDate,
            journal_id: journalId,
            invoice_id: appliedTo === "invoice" ? invoiceId : null,
            revenue_account_id:
              appliedTo === "direct_recognition" ? revenueAccountId : null,
          });
        }}
      >
        <div className="rounded-md border border-border bg-muted/40 px-3 py-2 text-sm">
          <span className="text-muted-foreground">Unapplied: </span>
          <span className="font-semibold tabular-nums text-foreground">
            {formatMoney(advance.remaining_balance, advance.currency)}
          </span>
        </div>

        <fieldset className="space-y-2">
          <legend className="text-xs font-medium text-muted-foreground">
            What is it being applied to?
          </legend>
          <label className="flex items-start gap-2 text-sm">
            <input
              type="radio"
              checked={appliedTo === "invoice"}
              onChange={() => setAppliedTo("invoice")}
              className="mt-1"
            />
            <span>
              <span className="text-foreground">Settle an invoice</span>
              <span className="block text-xs text-muted-foreground">
                Debit customer deposits, credit the receivable.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-2 text-sm">
            <input
              type="radio"
              checked={appliedTo === "direct_recognition"}
              onChange={() => setAppliedTo("direct_recognition")}
              className="mt-1"
            />
            <span>
              <span className="text-foreground">Recognise as revenue</span>
              <span className="block text-xs text-muted-foreground">
                Debit customer deposits, credit revenue. No invoice raised.
              </span>
            </span>
          </label>
        </fieldset>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label
              htmlFor="sr-apply-amount"
              className="text-xs font-medium text-muted-foreground"
            >
              Amount <span className="text-destructive">*</span>
            </label>
            <DecimalInput
              id="sr-apply-amount"
              value={amount}
              onChange={setAmount}
              decimalPlaces={2}
              className="h-9"
            />
            {overdrawn && (
              <p className="text-xs text-destructive">
                Only {formatMoney(advance.remaining_balance, advance.currency)}{" "}
                is unapplied.
              </p>
            )}
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor="sr-apply-date"
              className="text-xs font-medium text-muted-foreground"
            >
              Date <span className="text-destructive">*</span>
            </label>
            <Input
              id="sr-apply-date"
              type="date"
              value={appliedDate}
              onChange={(e) => setAppliedDate(e.target.value)}
              className="h-9"
            />
          </div>
        </div>

        {appliedTo === "invoice" ? (
          <div className="space-y-1.5">
            <label
              htmlFor="sr-apply-invoice"
              className="text-xs font-medium text-muted-foreground"
            >
              Invoice <span className="text-destructive">*</span>
            </label>
            <select
              id="sr-apply-invoice"
              value={invoiceId}
              onChange={(e) => setInvoiceId(e.target.value)}
              className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
            >
              <option value="">Choose…</option>
              {invoices.map((container) => (
                <option key={container.id} value={container.invoice_id!}>
                  {container.name} —{" "}
                  {formatMoney(container.amount_to_invoice, advance.currency)}
                </option>
              ))}
            </select>
            {invoices.length === 0 && (
              <p className="text-xs text-muted-foreground">
                Nothing on this study has been invoiced yet.
              </p>
            )}
          </div>
        ) : (
          <AccountSelect
            id="sr-apply-revenue"
            label="Revenue account (credit)"
            value={revenueAccountId}
            onChange={setRevenueAccountId}
            options={revenueAccounts}
          />
        )}

        <div className="space-y-1.5">
          <label
            htmlFor="sr-apply-journal"
            className="text-xs font-medium text-muted-foreground"
          >
            Journal <span className="text-destructive">*</span>
          </label>
          <select
            id="sr-apply-journal"
            value={journalId}
            onChange={(e) => setJournalId(e.target.value)}
            className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
          >
            <option value="">Choose…</option>
            {journals.map((journal) => (
              <option key={journal.id} value={journal.id}>
                {journal.code} — {journal.name}
              </option>
            ))}
          </select>
        </div>

        <ErrorBox error={error} />

        <div className="flex justify-end gap-2 pt-2">
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={pending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={!ready || pending}>
            {pending ? "Posting…" : "Apply and post"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ── The section ──────────────────────────────────────────────────────────────

type Dialog =
  | { kind: "receipt" }
  | { kind: "apply"; advance: CustomerAdvance }
  | null;

export function AdvancesSection({
  study,
  currency,
}: {
  study: Study;
  currency: string;
}) {
  const queryClient = useQueryClient();
  const permissions = useAppPermissions("study_radar");
  const [dialog, setDialog] = useState<Dialog>(null);
  const [banner, setBanner] = useState<string | null>(null);

  const { data: advances = [] } = useQuery({
    queryKey: queryKeys.studyRadar.advances(study.id),
    queryFn: () => fetchAdvances({ study_id: study.id }),
  });

  function invalidate() {
    for (const key of [
      queryKeys.studyRadar.advances(study.id),
      queryKeys.studyRadar.revenue(study.id),
      queryKeys.studyRadar.invoiceSchedule(study.id),
      queryKeys.studyRadar.studies.detail(study.id),
    ]) {
      queryClient.invalidateQueries({ queryKey: key });
    }
  }

  const record = useMutation({
    mutationFn: (data: Parameters<typeof recordAdvance>[0]) =>
      recordAdvance(data),
    onSuccess: () => {
      setDialog(null);
      invalidate();
    },
  });

  const apply = useMutation({
    mutationFn: ({
      advance,
      data,
    }: {
      advance: CustomerAdvance;
      data: Parameters<typeof applyAdvance>[1];
    }) => applyAdvance(advance.id, data),
    onSuccess: () => {
      setDialog(null);
      invalidate();
    },
  });

  const close = useMutation({
    mutationFn: ({ advance, reason }: { advance: CustomerAdvance; reason: string }) =>
      closeAdvance(advance.id, reason),
    onSuccess: invalidate,
    onError: (err) => setBanner(messageFor(err)),
  });

  const canCost = permissions.has("manage_costing");

  return (
    <div>
      <div className="mb-1 flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-foreground">
          Customer advances
        </h3>
        <PermissionGate appId="study_radar" action="manage_costing">
          <Button
            size="sm"
            variant="outline"
            onClick={() => setDialog({ kind: "receipt" })}
          >
            <Plus className="mr-1.5 h-3.5 w-3.5" />
            Record an advance
          </Button>
        </PermissionGate>
      </div>
      <div className="mb-4 border-b border-border" />

      {banner && (
        <div className="mb-3 flex items-start justify-between gap-3 rounded-md border border-border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
          <span>{banner}</span>
          <button
            type="button"
            onClick={() => setBanner(null)}
            className="text-xs underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {advances.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-1 py-10 text-center">
          <Banknote className="mb-1 h-5 w-5 text-muted-foreground" />
          <p className="text-sm text-foreground">No advances received</p>
          <p className="text-xs text-muted-foreground">
            Money received before an invoice exists is a liability, and is
            recorded here rather than inferred from the revenue variance.
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full">
            <thead className="bg-muted/40">
              <tr className="border-b border-border">
                {["Received", "Reference", "Amount", "Unapplied", "State", ""].map(
                  (h, i) => (
                    <th
                      key={h || `spacer-${i}`}
                      scope="col"
                      className="px-3 py-2 text-left text-xs font-semibold text-muted-foreground"
                    >
                      {h}
                    </th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {advances.map((advance) => (
                <tr
                  key={advance.id}
                  className="border-b border-border align-top last:border-0"
                >
                  <td className="px-3 py-2 text-sm text-muted-foreground">
                    {advance.received_date}
                  </td>
                  <td className="px-3 py-2 text-sm text-foreground">
                    {advance.reference ?? "—"}
                    {advance.applications.length > 0 && (
                      <span className="block text-xs text-muted-foreground">
                        {advance.applications.length} application(s)
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-sm tabular-nums text-foreground">
                    {formatMoney(advance.amount, advance.currency)}
                  </td>
                  <td className="px-3 py-2 text-sm tabular-nums text-foreground">
                    {formatMoney(advance.remaining_balance, advance.currency)}
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={cn(
                        "inline-flex rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
                        STATUS_STYLES[advance.status],
                      )}
                    >
                      {STATUS_LABELS[advance.status]}
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap justify-end gap-1.5">
                      {canCost &&
                        advance.status !== "closed" &&
                        Number(advance.remaining_balance) > 0 && (
                          <>
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={apply.isPending}
                              onClick={() =>
                                setDialog({ kind: "apply", advance })
                              }
                            >
                              Apply
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={close.isPending}
                              onClick={() =>
                                close.mutate({
                                  advance,
                                  reason: "No reason provided.",
                                })
                              }
                            >
                              Close
                            </Button>
                          </>
                        )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {dialog?.kind === "receipt" && (
        <ReceiptDialog
          currency={currency}
          pending={record.isPending}
          error={record.error}
          onCancel={() => {
            record.reset();
            setDialog(null);
          }}
          onSubmit={(data) => record.mutate({ study_id: study.id, ...data })}
        />
      )}

      {dialog?.kind === "apply" && (
        <ApplyDialog
          key={dialog.advance.id}
          advance={dialog.advance}
          studyId={study.id}
          pending={apply.isPending}
          error={apply.error}
          onCancel={() => {
            apply.reset();
            setDialog(null);
          }}
          onSubmit={(data) =>
            apply.mutate({ advance: dialog.advance, data })
          }
        />
      )}
    </div>
  );
}
