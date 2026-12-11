"use client";

import { useState, useEffect, useMemo } from "react";
import { useRouter, useParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle,
  Trash2,
  CreditCard,
  FileX,
  Loader2,
  Eye,
  ExternalLink,
  Printer,
  RotateCcw,
  Ban,
} from "lucide-react";
import { cn } from "@/lib/utils";
import {
  fetchInvoice,
  fetchBill,
  fetchInvoicePdf,
  confirmInvoice,
  confirmBill,
  deleteInvoice,
  deleteBill,
  resetInvoiceToDraft,
  resetBillToDraft,
  cancelInvoice,
  cancelBill,
  reverseInvoice,
  reverseBill,
  registerPayment,
  fetchInvoicePayments,
  fetchJournals,
  fetchAccounts,
  fetchTaxes,
  updateInvoice,
  updateBill,
  getPartner,
  formatCurrency,
  formatQuantity,
  cleanDecimalInput,
  decimalsIn,
  getPaymentState,
  MAX_AMOUNT,
  INVOICE_PAGER_SCOPE,
  BILL_PAGER_SCOPE,
  fetchInvoicePagerPage,
  fetchBillPagerPage,
  type InvoiceType,
  type InvoiceResponse,
  type JournalResponse,
  type TaxResponse,
  type ReverseInvoiceData,
  type ResetOrCancelData,
} from "@/lib/accounting";
import {
  InvoiceLineEditor,
  clearLineError,
  computeLineTotal,
  emptyLine,
  headerErrorsFromApi,
  lineErrorsFromApi,
  lineItemFromInvoiceLine,
  roundMoney,
  validateLineItems,
  type LineErrorMap,
  type LineItem,
} from "../invoices/new/components/InvoiceLineEditor";
import { InvoiceStatusBadge } from "../invoices/components/InvoiceStatusBadge";
import { OutstandingCreditsPanel } from "./OutstandingCreditsPanel";
import { AppliedCreditsPanel } from "./AppliedCreditsPanel";
import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { isRichTextEmpty, richTextToPlain } from "@/lib/rich-text";
import { useAppPermissions } from "@/lib/use-app-permissions";
import type { FetchRecordPage } from "@/lib/record-pager";
import { queryKeys } from "@/lib/query-keys";
import { useSettings } from "@/context/settings-context";
import { todayIsoInZone } from "@/lib/format";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";

// ── Shared helpers (also used by the credit-note detail and payment form) ────

/** Chatter thread of every invoice, bill and credit note. */
export const INVOICE_RES_MODEL = "invoices";

/**
 * Reload a document's Activity (Chatter) panel after a mutation (CB-25). The
 * shared Chatter widget refetches when this event names its record — the same
 * event the live Synapse stream dispatches.
 */
export function refreshInvoiceActivity(id: string): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent(SYNAPSE_CHATTER_EVENT, { detail: { res_model: INVOICE_RES_MODEL, res_id: id } }),
  );
}

/** Mirrors PaymentCreate.amount: > 0, ≤ MAX_AMOUNT, at most 2 decimals. */
export function paymentAmountError(amount: string): string | undefined {
  const raw = amount.trim();
  const amt = parseFloat(raw);
  if (raw === "" || !isFinite(amt)) return "Amount is required.";
  if (amt <= 0) return "Amount must be greater than 0.";
  if (amt > MAX_AMOUNT) return "Amount must be 9,999,999,999.99 or less.";
  if (decimalsIn(raw) > 2) return "Amount can have at most 2 decimal places.";
  return undefined;
}

/** A unit price as stored (up to 6 dp) — at least cents, never rounded away. */
export function formatUnitPrice(value: string, currency: string): string {
  const dp = Math.min(Math.max(decimalsIn(cleanDecimalInput(value, 6)), 2), 6);
  return formatCurrency(value, currency, dp);
}

/** "12.5%" — or "—" for no discount. */
export function formatDiscount(value: string | null | undefined): string {
  return parseFloat(value ?? "0") > 0 ? `${formatQuantity(value ?? "0", 2)}%` : "—";
}

/** The plain message to show for a failed action, field messages included. */
export function actionErrorText(err: unknown, fallback: string): string {
  return formErrorFrom(err, fallback) ?? Object.values(fieldErrorsFrom(err)).join(" ");
}

export const MAX_NOTE_LENGTH = 20_000;

export function FieldErrorText({ children }: { children?: string | null }) {
  if (!children) return null;
  return <p className="text-xs text-destructive">{children}</p>;
}

// ── Config ────────────────────────────────────────────────────────────────────

const CONFIGS = {
  out_invoice: {
    backPath: "/accounting/invoices",
    backLabel: "Invoices",
    what: "invoice",
    draftLabel: "Draft Invoice",
    cardTitle: "Invoice Details",
    numberLabel: "Invoice #",
    dateLabel: "Invoice Date",
    dateRuleLabel: "Invoice date",
    fetchFn: fetchInvoice,
    confirmFn: confirmInvoice,
    deleteFn: deleteInvoice,
    resetFn: resetInvoiceToDraft,
    cancelFn: cancelInvoice,
    reverseFn: reverseInvoice,
    deleteConfirm: "Delete this draft invoice? This cannot be undone.",
    afterDeletePath: "/accounting/invoices",
    afterReversePath: (id: string) => `/accounting/credit-notes/${id}`,
    updateFn: updateInvoice,
    pagerScope: INVOICE_PAGER_SCOPE,
    fetchPagerPage: fetchInvoicePagerPage,
  },
  in_invoice: {
    backPath: "/accounting/bills",
    backLabel: "Bills",
    what: "bill",
    draftLabel: "Draft Bill",
    cardTitle: "Bill Details",
    numberLabel: "Bill #",
    dateLabel: "Bill Date",
    dateRuleLabel: "Bill date",
    fetchFn: fetchBill,
    confirmFn: confirmBill,
    deleteFn: deleteBill,
    resetFn: resetBillToDraft,
    cancelFn: cancelBill,
    reverseFn: reverseBill,
    deleteConfirm: "Delete this draft bill? This cannot be undone.",
    afterDeletePath: "/accounting/bills",
    afterReversePath: (id: string) => `/accounting/credit-notes/${id}`,
    updateFn: updateBill,
    pagerScope: BILL_PAGER_SCOPE,
    fetchPagerPage: fetchBillPagerPage,
  },
} as const satisfies Record<
  Extract<InvoiceType, "out_invoice" | "in_invoice">,
  {
    backPath: string;
    backLabel: string;
    what: string;
    draftLabel: string;
    cardTitle: string;
    numberLabel: string;
    dateLabel: string;
    dateRuleLabel: string;
    fetchFn: (id: string) => Promise<InvoiceResponse>;
    confirmFn: (id: string) => Promise<InvoiceResponse>;
    deleteFn: (id: string) => Promise<void>;
    resetFn: (id: string, data: ResetOrCancelData) => Promise<InvoiceResponse>;
    cancelFn: (id: string, data: ResetOrCancelData) => Promise<InvoiceResponse>;
    reverseFn: (id: string, data: ReverseInvoiceData) => Promise<InvoiceResponse>;
    updateFn: (id: string, data: Parameters<typeof updateInvoice>[1]) => Promise<InvoiceResponse>;
    deleteConfirm: string;
    afterDeletePath: string;
    afterReversePath: (id: string) => string;
    pagerScope: string;
    fetchPagerPage: FetchRecordPage;
  }
>;

// ── Skeleton ──────────────────────────────────────────────────────────────────

function SkeletonBlock({ className }: { className?: string }) {
  return <div className={cn("bg-muted rounded animate-pulse", className)} />;
}

function DetailSkeleton() {
  return (
    <div className="flex flex-col gap-5">
      <div className="rounded-xl border border-border bg-card p-5 space-y-4">
        <SkeletonBlock className="h-5 w-40" />
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-4">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="space-y-1.5">
              <SkeletonBlock className="h-3 w-16" />
              <SkeletonBlock className="h-4 w-28" />
            </div>
          ))}
        </div>
      </div>
      <div className="rounded-xl border border-border bg-card overflow-hidden">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="flex gap-4 px-4 py-3 border-b border-border last:border-0 animate-pulse">
            <SkeletonBlock className="h-3 flex-1" />
            <SkeletonBlock className="h-3 w-10" />
            <SkeletonBlock className="h-3 w-16" />
            <SkeletonBlock className="h-3 w-20" />
          </div>
        ))}
      </div>
    </div>
  );
}

// ── Register Payment Modal ────────────────────────────────────────────────────

const PAYMENT_MODAL_FIELDS = new Set(["amount", "journal_id", "date", "ref"]);

export function RegisterPaymentModal({
  open,
  invoice,
  journals,
  onClose,
  onSuccess,
}: {
  open: boolean;
  invoice: InvoiceResponse;
  journals: JournalResponse[];
  onClose: () => void;
  onSuccess: () => void;
}) {
  const { settings } = useSettings();
  const cashBankJournals = journals.filter(
    (j) => j.type === "cash" || j.type === "bank",
  );

  const today = todayIsoInZone(settings.timezone);
  // Pre-fill a sensible reference, e.g. "Payment of RINV/2026/000002".
  const defaultRef =
    invoice.number && invoice.number !== "/" ? `Payment of ${invoice.number}` : "";
  const [amount, setAmount] = useState(cleanDecimalInput(invoice.amount_residual));
  const [journalId, setJournalId] = useState(cashBankJournals[0]?.id ?? "");
  const [date, setDate] = useState(today);
  const [ref, setRef] = useState(defaultRef);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // A fresh form every time the dialog opens (CB-20).
  useEffect(() => {
    if (open) {
      setAmount(cleanDecimalInput(invoice.amount_residual));
      setJournalId(cashBankJournals[0]?.id ?? "");
      setDate(today);
      setRef(defaultRef);
      setError(null);
      setFieldErrors({});
    }
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  function clear(field: string) {
    setFieldErrors((prev) => clearField(prev, field));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const errs: FieldErrors = {};
    if (!journalId) errs.journal_id = "Journal is required.";
    if (!date) errs.date = "Date is required.";
    const amountErr = paymentAmountError(amount);
    if (amountErr) errs.amount = amountErr;
    setFieldErrors(errs);
    setError(null);
    if (Object.keys(errs).length > 0) return;
    setSubmitting(true);
    try {
      await registerPayment({
        partner_id: invoice.partner_id,
        journal_id: journalId,
        invoice_id: invoice.id,
        date,
        amount: amount.trim(),
        currency: invoice.currency,
        ref: ref.trim() || undefined,
      });
      toast("Payment registered");
      onSuccess();
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      setFieldErrors(fields);
      const unplaced = Object.entries(fields)
        .filter(([k]) => !PAYMENT_MODAL_FIELDS.has(k))
        .map(([, v]) => v)
        .join(" ");
      setError(formErrorFrom(err, "Couldn't register the payment. Please try again.") ?? (unplaced || null));
    } finally {
      setSubmitting(false);
    }
  }

  const inputCls = (err?: string) =>
    cn(
      "w-full rounded-lg border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary",
      err ? "border-destructive" : "border-border",
    );

  return (
    <Modal open={open} onClose={onClose} title="Register Payment" maxWidth="max-w-md">
      <form onSubmit={handleSubmit} noValidate className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}

        <div className="space-y-1">
          <label className="text-xs font-medium text-muted-foreground">Amount</label>
          <div className="relative">
            <span className="absolute left-3 top-1/2 -translate-y-1/2 text-xs text-muted-foreground">
              {invoice.currency}
            </span>
            <input
              type="number"
              inputMode="decimal"
              step="0.01"
              min="0.01"
              max={MAX_AMOUNT}
              value={amount}
              onChange={(e) => {
                setAmount(e.target.value);
                clear("amount");
              }}
              className={cn(inputCls(fieldErrors.amount), "pl-12")}
            />
          </div>
          <FieldErrorText>{fieldErrors.amount}</FieldErrorText>
          <p className="text-[11px] text-muted-foreground">
            Outstanding: {formatCurrency(invoice.amount_residual, invoice.currency)}
          </p>
        </div>

        <div className="space-y-1">
          <label className="text-xs font-medium text-muted-foreground">Journal</label>
          <select
            value={journalId}
            onChange={(e) => {
              setJournalId(e.target.value);
              clear("journal_id");
            }}
            className={inputCls(fieldErrors.journal_id)}
          >
            {cashBankJournals.length === 0 && (
              <option value="">No cash/bank journals found</option>
            )}
            {cashBankJournals.map((j) => (
              <option key={j.id} value={j.id}>
                {j.name} ({j.code})
              </option>
            ))}
          </select>
          <FieldErrorText>{fieldErrors.journal_id}</FieldErrorText>
        </div>

        <div className="space-y-1">
          <label className="text-xs font-medium text-muted-foreground">Date</label>
          <input
            type="date"
            value={date}
            onChange={(e) => {
              setDate(e.target.value);
              clear("date");
            }}
            className={inputCls(fieldErrors.date)}
          />
          <FieldErrorText>{fieldErrors.date}</FieldErrorText>
        </div>

        <div className="space-y-1">
          <label className="text-xs font-medium text-muted-foreground">Reference (optional)</label>
          <input
            type="text"
            value={ref}
            onChange={(e) => {
              setRef(e.target.value);
              clear("ref");
            }}
            placeholder="e.g. check #1234"
            maxLength={255}
            className={inputCls(fieldErrors.ref)}
          />
          <FieldErrorText>{fieldErrors.ref}</FieldErrorText>
        </div>

        <div className="flex gap-2 pt-1">
          <button
            type="button"
            onClick={onClose}
            className="flex-1 rounded-lg border border-border px-4 py-2 text-sm font-medium hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting || cashBankJournals.length === 0}
            title={cashBankJournals.length === 0 ? "Create a cash or bank journal first" : undefined}
            className="flex-1 flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {submitting && <Loader2 className="size-3.5 animate-spin" />}
            {submitting ? "Processing…" : "Register Payment"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// ── Credit Note (reversal) Modal ──────────────────────────────────────────────

function CreditNoteModal({
  open,
  invoiceId,
  what,
  onClose,
  onSuccess,
  reverseFn,
}: {
  open: boolean;
  invoiceId: string;
  what: string;
  onClose: () => void;
  onSuccess: (creditNoteId: string) => void;
  reverseFn: (id: string, data: ReverseInvoiceData) => Promise<InvoiceResponse>;
}) {
  const { settings } = useSettings();
  const today = todayIsoInZone(settings.timezone);
  const [date, setDate] = useState(today);
  const [ref, setRef] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // A fresh form every time the dialog opens (CB-20).
  useEffect(() => {
    if (open) { setDate(today); setRef(""); setError(null); setFieldErrors({}); }
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!date) {
      setFieldErrors({ date: "Credit note date is required." });
      return;
    }
    setSubmitting(true);
    setError(null);
    setFieldErrors({});
    try {
      const creditNote = await reverseFn(invoiceId, { date, ref: ref.trim() || undefined });
      toast("Credit note created");
      onSuccess(creditNote.id);
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      setFieldErrors(fields);
      const unplaced = Object.entries(fields)
        .filter(([k]) => k !== "date" && k !== "ref")
        .map(([, v]) => v)
        .join(" ");
      setError(formErrorFrom(err, "Couldn't create the credit note. Please try again.") ?? (unplaced || null));
    } finally {
      setSubmitting(false);
    }
  }

  const inputCls = (err?: string) =>
    cn(
      "w-full rounded-lg border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary",
      err ? "border-destructive" : "border-border",
    );

  return (
    <Modal open={open} onClose={onClose} title="Create Credit Note" maxWidth="max-w-sm">
      <form onSubmit={handleSubmit} noValidate className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}

        <p className="text-sm text-muted-foreground">
          This will create a credit note that reverses this {what}.
        </p>

        <div className="space-y-1">
          <label className="text-xs font-medium text-muted-foreground">Credit Note Date</label>
          <input
            type="date"
            value={date}
            onChange={(e) => {
              setDate(e.target.value);
              setFieldErrors((prev) => clearField(prev, "date"));
            }}
            className={inputCls(fieldErrors.date)}
          />
          <FieldErrorText>{fieldErrors.date}</FieldErrorText>
        </div>

        <div className="space-y-1">
          <label className="text-xs font-medium text-muted-foreground">Reference (optional)</label>
          <input
            type="text"
            value={ref}
            onChange={(e) => {
              setRef(e.target.value);
              setFieldErrors((prev) => clearField(prev, "ref"));
            }}
            placeholder="Reason for reversal"
            maxLength={255}
            className={inputCls(fieldErrors.ref)}
          />
          <FieldErrorText>{fieldErrors.ref}</FieldErrorText>
        </div>

        <div className="flex gap-2 pt-1">
          <button
            type="button"
            onClick={onClose}
            className="flex-1 rounded-lg border border-border px-4 py-2 text-sm font-medium hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="flex-1 flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {submitting && <Loader2 className="size-3.5 animate-spin" />}
            {submitting ? "Creating…" : "Create Credit Note"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// ── Reset to Draft / Cancel ───────────────────────────────────────────────────

/**
 * Odoo 17's button_draft / button_cancel (account_move.py). The reason is a
 * recorded audit value (CLAUDE.md), so it's a real form, never
 * `window.prompt`. Shared by invoices, bills (via InvoiceDetailContent) and
 * the separate credit-note detail page.
 */
export function ResetOrCancelDialog({
  open,
  mode,
  what,
  pending,
  serverError,
  onClose,
  onConfirm,
}: {
  open: boolean;
  mode: "reset" | "cancel" | "unreconcile";
  /** "invoice" | "bill" | "credit note" | "payment" — for the message copy. */
  what: string;
  pending: boolean;
  /** Set after a failed submit (CB-18: a banner for what no field owns). */
  serverError?: string | null;
  onClose: () => void;
  onConfirm: (reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      // A fresh form every time the dialog opens (CB-20), same pattern as
      // RegisterPaymentModal above.
      setReason(""); // eslint-disable-line react-hooks/set-state-in-effect
      setError(null);
    }
  }, [open]);

  const title =
    mode === "reset"
      ? "Reset to Draft"
      : mode === "unreconcile"
        ? "Unreconcile"
        : `Cancel ${what}`;
  const message =
    mode === "reset"
      ? `This undoes the posting: any payment or credit note applied to this ${what} is unreconciled, and its journal entry is removed. The ${what} becomes editable again and keeps its number.`
      : mode === "unreconcile"
        ? `This removes the match between this ${what} and whatever it settled. The ${what} stays posted — its journal entry is untouched — and is freed to be applied elsewhere.`
        : `This voids the ${what}. If it's posted, it's unreconciled and its journal entry is removed first, the same as Reset to Draft — the number is kept, but the document can no longer be used.`;

  function submit() {
    if (!reason.trim()) {
      setError("A reason is required.");
      return;
    }
    onConfirm(reason.trim());
  }

  return (
    <Modal open={open} onClose={onClose} title={title} maxWidth="max-w-md">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">{message}</p>
        {serverError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {serverError}
          </div>
        )}
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-foreground">Reason</label>
          <textarea
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              if (error) setError(null);
            }}
            maxLength={2000}
            rows={3}
            autoFocus
            className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder={
              mode === "reset"
                ? "Why reset this to draft?"
                : mode === "unreconcile"
                  ? "Why unreconcile this?"
                  : "Why cancel this?"
            }
          />
          <FieldErrorText>{error}</FieldErrorText>
        </div>
        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={onClose}
            disabled={pending}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={submit}
            disabled={pending}
            className={cn(
              "flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-60",
              mode === "cancel"
                ? "bg-destructive text-destructive-foreground hover:bg-destructive/90"
                : "bg-primary text-primary-foreground hover:bg-primary/90",
            )}
          >
            {pending && <Loader2 className="size-3.5 animate-spin" />}
            {pending
              ? "Working…"
              : mode === "reset"
                ? "Reset to Draft"
                : mode === "unreconcile"
                  ? "Unreconcile"
                  : "Cancel document"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

// ── Detail field helper ───────────────────────────────────────────────────────

export function DetailField({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="min-w-0 space-y-0.5">
      <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">{label}</p>
      <div className="truncate text-sm text-foreground" title={typeof value === "string" ? value : undefined}>
        {value ?? <span className="text-muted-foreground">—</span>}
      </div>
    </div>
  );
}

// ── Line table + totals (read-only view) ──────────────────────────────────────

export function DocumentLinesTable({
  doc,
  accountsById,
  onViewDescription,
}: {
  doc: InvoiceResponse;
  accountsById: Map<string, { code: string; name: string }>;
  onViewDescription: (html: string) => void;
}) {
  const th = "px-4 py-2.5 text-xs font-medium text-muted-foreground uppercase tracking-wide";
  return (
    <div className="overflow-x-auto">
      <table className="w-full table-fixed text-sm">
        <thead>
          <tr className="border-b border-border bg-muted/30">
            <th className={cn(th, "w-[27%] text-left")}>Description</th>
            <th className={cn(th, "w-[21%] text-left")}>Account</th>
            <th className={cn(th, "w-[9%] text-right")}>Qty</th>
            <th className={cn(th, "w-[16%] text-right")}>Unit Price</th>
            <th className={cn(th, "w-[12%] text-right")}>Disc %</th>
            <th className={cn(th, "w-[15%] text-right")}>Subtotal</th>
          </tr>
        </thead>
        <tbody>
          {doc.lines.length === 0 ? (
            <tr>
              <td colSpan={6} className="px-4 py-6 text-center text-sm text-muted-foreground">
                No line items
              </td>
            </tr>
          ) : (
            doc.lines.map((line) => {
              const plain = richTextToPlain(line.description);
              const acct = accountsById.get(line.account_id);
              return (
                <tr key={line.id} className="border-b border-border last:border-0">
                  <td className="max-w-0 px-4 py-3">
                    <button
                      type="button"
                      onClick={() => onViewDescription(line.description)}
                      title={plain || "View description"}
                      className="flex w-full cursor-pointer items-center gap-1.5 text-left text-sm text-foreground hover:text-primary transition-colors"
                    >
                      <span className="min-w-0 flex-1 truncate">
                        {plain || <span className="text-muted-foreground italic">No description</span>}
                      </span>
                      <Eye className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
                    </button>
                  </td>
                  <td className="max-w-0 px-4 py-3 text-sm text-muted-foreground">
                    {acct ? (
                      <span className="block truncate" title={`${acct.code} — ${acct.name}`}>
                        {acct.code} — {acct.name}
                      </span>
                    ) : (
                      <span className="text-muted-foreground/60">—</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums text-muted-foreground truncate">
                    {formatQuantity(line.quantity)}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums text-muted-foreground truncate">
                    {formatUnitPrice(line.price_unit, doc.currency)}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums text-muted-foreground">
                    {formatDiscount(line.discount)}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums font-medium truncate">
                    {formatCurrency(line.subtotal, doc.currency)}
                  </td>
                </tr>
              );
            })
          )}
        </tbody>
      </table>
    </div>
  );
}

export function DocumentTotals({ doc }: { doc: InvoiceResponse }) {
  // Gross is summed per line at cents, as shown; discount and tax are what the
  // server's totals imply and can never read below zero (CB-06 / CB-09).
  const grossSubtotal = doc.lines.reduce(
    (sum, l) => sum + roundMoney((parseFloat(l.quantity) || 0) * (parseFloat(l.price_unit) || 0)),
    0,
  );
  const untaxed = parseFloat(doc.amount_untaxed) || 0;
  const discountTotal = Math.max(roundMoney(grossSubtotal - untaxed), 0);
  const taxTotal = Math.max(roundMoney((parseFloat(doc.amount_total) || 0) - untaxed), 0);
  const residual = parseFloat(doc.amount_residual) || 0;
  return (
    <div className="border-t border-border px-5 py-4">
      <div className="ml-auto max-w-xs space-y-2">
        <div className="flex justify-between text-sm text-muted-foreground">
          <span>Subtotal</span>
          <span className="tabular-nums">{formatCurrency(grossSubtotal, doc.currency)}</span>
        </div>
        {discountTotal > 0 && (
          <div className="flex justify-between text-sm text-muted-foreground">
            <span>Discount</span>
            <span className="tabular-nums text-destructive">-{formatCurrency(discountTotal, doc.currency)}</span>
          </div>
        )}
        {taxTotal > 0 && (
          <div className="flex justify-between text-sm text-muted-foreground">
            <span>Tax</span>
            <span className="tabular-nums">{formatCurrency(taxTotal, doc.currency)}</span>
          </div>
        )}
        <div className="flex justify-between text-sm font-semibold text-foreground border-t border-border pt-2">
          <span>Total</span>
          <span className="tabular-nums">{formatCurrency(doc.amount_total, doc.currency)}</span>
        </div>
        {doc.status !== "draft" && (
          <div className={cn(
            "flex justify-between text-sm font-bold pt-1",
            residual > 0 ? "text-amber-600 dark:text-amber-400" : "text-emerald-600 dark:text-emerald-400",
          )}>
            <span>Amount Due</span>
            <span className="tabular-nums">{formatCurrency(Math.max(residual, 0), doc.currency)}</span>
          </div>
        )}
      </div>
    </div>
  );
}

// ── Draft edit state (shared with the credit-note detail) ─────────────────────

/** Header fields the inline edit form has an input for (API error keys). */
const EDIT_FIELDS = new Set([
  "date",
  "due_date",
  "ref",
  "po_number",
  "study_number",
  "note",
  "lines",
]);

/**
 * Everything the inline "edit a draft" form needs: field state, validation
 * that mirrors the API (CB-01/06/09/18), per-field + per-line API errors,
 * dirty tracking with the unsaved-changes guard (CB-22), and the save itself
 * (toast + Activity refresh, CB-21/25).
 */
export function useDocumentEdit({
  doc,
  updateFn,
  dateRuleLabel,
  taxScope,
  onSaved,
}: {
  doc: InvoiceResponse | null | undefined;
  updateFn: (id: string, data: Parameters<typeof updateInvoice>[1]) => Promise<InvoiceResponse>;
  /** "Invoice date", "Bill date", "Credit note date" — used in the date-order message. */
  dateRuleLabel: string;
  taxScope: "sale" | "purchase";
  onSaved: (updated: InvoiceResponse) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [taxes, setTaxes] = useState<TaxResponse[]>([]);
  const [date, setDate] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [ref, setRef] = useState("");
  const [poNumber, setPoNumber] = useState("");
  const [studyNumber, setStudyNumber] = useState("");
  const [note, setNote] = useState("");
  const [lines, setLines] = useState<LineItem[]>([emptyLine()]);
  const [snapshot, setSnapshot] = useState("");
  const [saving, setSaving] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [lineErrors, setLineErrors] = useState<LineErrorMap>({});
  const [formError, setFormError] = useState<string | null>(null);

  const current = JSON.stringify({ date, dueDate, ref, poNumber, studyNumber, note, lines });
  const dirty = editing && current !== snapshot;
  const { guard, dialog } = useUnsavedChanges(dirty && !saving);

  function resetErrors() {
    setFieldErrors({});
    setLineErrors({});
    setFormError(null);
  }

  async function start() {
    if (!doc) return;
    const startLines =
      doc.lines.length > 0 ? doc.lines.map((l) => lineItemFromInvoiceLine(l)) : [emptyLine()];
    const startState = {
      date: doc.date,
      dueDate: doc.due_date ?? "",
      ref: doc.ref ?? "",
      poNumber: doc.po_number ?? "",
      studyNumber: doc.study_number ?? "",
      note: doc.note ?? "",
      lines: startLines,
    };
    setDate(startState.date);
    setDueDate(startState.dueDate);
    setRef(startState.ref);
    setPoNumber(startState.poNumber);
    setStudyNumber(startState.studyNumber);
    setNote(startState.note);
    setLines(startState.lines);
    setSnapshot(JSON.stringify(startState));
    resetErrors();
    if (taxes.length === 0) {
      try {
        const tList = await fetchTaxes();
        setTaxes(tList.filter((t) => t.type_tax_use === taxScope));
      } catch {
        // non-fatal — tax selector will be empty
      }
    }
    setEditing(true);
  }

  /** Leave edit mode, asking first if anything changed (CB-22). */
  function cancel() {
    guard(() => {
      setEditing(false);
      resetErrors();
    });
  }

  function clear(field: string) {
    setFieldErrors((prev) => clearField(prev, field));
  }

  function validate(): FieldErrors {
    const errs: FieldErrors = {};
    if (!date) errs.date = `${dateRuleLabel} is required.`;
    if (date && dueDate && dueDate < date) errs.due_date = `Due date must be on or after ${dateRuleLabel}.`;
    if (note.length > MAX_NOTE_LENGTH) errs.note = `Notes must be ${MAX_NOTE_LENGTH} characters or fewer.`;
    if (lines.length === 0) errs.lines = "At least one line item is required.";
    return errs;
  }

  async function save() {
    if (!doc) return;
    const headerErrs = validate();
    const lineErrs = validateLineItems(lines);
    setFieldErrors(headerErrs);
    setLineErrors(lineErrs);
    setFormError(null);
    if (Object.keys(headerErrs).length > 0 || Object.keys(lineErrs).length > 0) return;
    setSaving(true);
    try {
      const updated = await updateFn(doc.id, {
        date,
        due_date: dueDate || null,
        ref: ref.trim() || null,
        po_number: poNumber.trim() || null,
        study_number: studyNumber.trim() || null,
        note: isRichTextEmpty(note) ? null : note.trim(),
        lines: lines.map((l) => ({
          account_id: l.account_id,
          description: l.description.trim(),
          quantity: l.quantity.trim(),
          price_unit: l.price_unit.trim(),
          discount: l.discount.trim() || "0",
          tax_ids: l.tax_ids,
        })),
      });
      setEditing(false);
      resetErrors();
      onSaved(updated);
      refreshInvoiceActivity(doc.id);
      toast("Saved");
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      const header = headerErrorsFromApi(fields);
      setFieldErrors(header);
      setLineErrors(lineErrorsFromApi(fields, lines));
      const unplaced = Object.entries(header)
        .filter(([k]) => !EDIT_FIELDS.has(k))
        .map(([, v]) => v)
        .join(" ");
      setFormError(formErrorFrom(err, "Couldn't save the changes. Please try again.") ?? (unplaced || null));
    } finally {
      setSaving(false);
    }
  }

  const liveTotal = Math.max(
    lines.reduce((sum, l) => sum + roundMoney(computeLineTotal(l)), 0),
    0,
  );

  return {
    editing,
    dirty,
    saving,
    taxes,
    date,
    dueDate,
    ref,
    poNumber,
    studyNumber,
    note,
    lines,
    fieldErrors,
    lineErrors,
    formError,
    liveTotal,
    dialog,
    guard,
    start,
    cancel,
    save,
    setDate: (v: string) => { setDate(v); clear("date"); clear("due_date"); },
    setDueDate: (v: string) => { setDueDate(v); clear("due_date"); },
    setRef: (v: string) => { setRef(v); clear("ref"); },
    setPoNumber: (v: string) => { setPoNumber(v); clear("po_number"); },
    setStudyNumber: (v: string) => { setStudyNumber(v); clear("study_number"); },
    setNote: (v: string) => { setNote(v); clear("note"); },
    setLines: (next: LineItem[]) => { setLines(next); clear("lines"); },
    clearLineField: (key: string, field: Parameters<typeof clearLineError>[2]) =>
      setLineErrors((prev) => clearLineError(prev, key, field)),
  };
}

// ── Component ─────────────────────────────────────────────────────────────────

export function InvoiceDetailContent({ moveType }: { moveType: "out_invoice" | "in_invoice" }) {
  const cfg = CONFIGS[moveType];
  const router = useRouter();
  const params = useParams<{ id: string }>();
  const id = params.id;
  const perms = useAppPermissions("accounting");
  const qc = useQueryClient();
  const { formatDate } = useSettings();

  // Determine correct query key based on moveType
  const invoiceKey = moveType === "out_invoice"
    ? queryKeys.accounting.invoices.detail(id)
    : queryKeys.accounting.bills.detail(id);
  const listKey = moveType === "out_invoice"
    ? queryKeys.accounting.invoices.all()
    : queryKeys.accounting.bills.all();

  const { data: invoice = null, isLoading: invoiceLoading, error: invoiceError } = useQuery({
    queryKey: invoiceKey,
    queryFn: () => cfg.fetchFn(id),
    staleTime: 0,
    retry: (n, e) => !isNotFound(e) && n < 2,
  });

  const { data: paymentsData = [], isLoading: paymentsLoading } = useQuery({
    queryKey: queryKeys.accounting.invoicePayments(id),
    queryFn: () => fetchInvoicePayments(id),
    staleTime: 0,
    enabled: !!invoice,
  });
  const payments = paymentsData;

  const { data: journalsData = [] } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    staleTime: 5 * 60 * 1000,
  });
  const journals = journalsData;

  const { data: accountsData = [] } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccounts(),
    staleTime: 5 * 60 * 1000,
  });
  const accounts = accountsData;

  const accountsById = useMemo(
    () => new Map(accounts.map((a) => [a.id, a])),
    [accounts],
  );

  const journalNames = useMemo(() => {
    const m = new Map<string, string>();
    for (const j of journals) m.set(j.id, j.name);
    return m;
  }, [journals]);

  const loading = invoiceLoading || (!!invoice && paymentsLoading);
  const error = invoiceError ? actionErrorText(invoiceError, `Couldn't load this ${cfg.what}.`) : null;

  const [partnerName, setPartnerName] = useState<string | null>(null);

  const [confirmOpen, setConfirmOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [confirmError, setConfirmError] = useState<unknown>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false);
  const [deleteError, setDeleteError] = useState<unknown>(null);
  const [paymentModalOpen, setPaymentModalOpen] = useState(false);
  const [creditNoteModalOpen, setCreditNoteModalOpen] = useState(false);
  const [hiddenActions, setHiddenActions] = useState<Set<string>>(new Set());
  const [pdfLoading, setPdfLoading] = useState(false);
  const [resetCancelMode, setResetCancelMode] = useState<"reset" | "cancel" | null>(null);
  const [resetCancelPending, setResetCancelPending] = useState(false);
  const [resetCancelError, setResetCancelError] = useState<string | null>(null);

  async function handlePrint() {
    if (!invoice || pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchInvoicePdf(invoice.id, true);
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener");
    } finally {
      setPdfLoading(false);
    }
  }

  const [viewDescHtml, setViewDescHtml] = useState<string | null>(null);

  const edit = useDocumentEdit({
    doc: invoice,
    updateFn: cfg.updateFn,
    dateRuleLabel: cfg.dateRuleLabel,
    taxScope: moveType === "in_invoice" ? "purchase" : "sale",
    onSaved: (updated) => {
      qc.setQueryData(invoiceKey, updated);
      qc.invalidateQueries({ queryKey: listKey });
    },
  });

  useEffect(() => {
    if (!invoice) return;
    let cancelled = false;
    getPartner(invoice.partner_id).then((p) => {
      if (!cancelled) setPartnerName(p.name);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, [invoice?.partner_id]); // eslint-disable-line react-hooks/exhaustive-deps

  function afterMutation() {
    qc.invalidateQueries({ queryKey: listKey });
    refreshInvoiceActivity(id);
  }

  async function handleConfirm() {
    setConfirming(true);
    setConfirmError(null);
    try {
      const updated = await cfg.confirmFn(id);
      qc.setQueryData(invoiceKey, updated);
      afterMutation();
      setConfirmOpen(false);
      toast(`${cfg.what === "bill" ? "Bill" : "Invoice"} confirmed`);
    } catch (err: unknown) {
      if ((err as { status?: number }).status === 403) {
        setHiddenActions((prev) => new Set(prev).add("confirm"));
      }
      setConfirmError(new Error(actionErrorText(err, `Couldn't confirm this ${cfg.what}. Please try again.`)));
    } finally {
      setConfirming(false);
    }
  }

  async function handleDelete() {
    setDeleting(true);
    setDeleteError(null);
    try {
      await cfg.deleteFn(id);
      qc.invalidateQueries({ queryKey: listKey });
      toast(`${cfg.what === "bill" ? "Bill" : "Invoice"} deleted`);
      router.push(cfg.afterDeletePath);
    } catch (err: unknown) {
      if ((err as { status?: number }).status === 403) {
        setHiddenActions((prev) => new Set(prev).add("delete"));
      }
      setDeleteError(new Error(actionErrorText(err, `Couldn't delete this ${cfg.what}. Please try again.`)));
      setDeleting(false);
    }
  }

  async function handleResetOrCancel(reason: string) {
    if (!resetCancelMode) return;
    setResetCancelPending(true);
    setResetCancelError(null);
    try {
      const fn = resetCancelMode === "reset" ? cfg.resetFn : cfg.cancelFn;
      const updated = await fn(id, { reason });
      qc.setQueryData(invoiceKey, updated);
      afterMutation();
      setResetCancelMode(null);
      toast(resetCancelMode === "reset" ? "Reset to draft" : "Cancelled");
    } catch (err) {
      setResetCancelError(
        actionErrorText(
          err,
          resetCancelMode === "reset"
            ? `Couldn't reset this ${cfg.what} to draft. Please try again.`
            : `Couldn't cancel this ${cfg.what}. Please try again.`,
        ),
      );
    } finally {
      setResetCancelPending(false);
    }
  }

  function fmt(d: string | null) {
    if (!d) return "—";
    return formatDate(d);
  }

  if (isNotFound(invoiceError)) {
    return <RecordNotFound listHref={cfg.backPath} listLabel={cfg.backLabel} what={cfg.what} />;
  }

  const paymentState = invoice
    ? getPaymentState(invoice.status, invoice.amount_total, invoice.amount_residual)
    : null;
  const docNumber = invoice ? (invoice.number === "/" ? cfg.draftLabel : invoice.number) : "…";
  const lockedReason = invoice && invoice.status !== "draft"
    ? `Only draft ${cfg.what}s can be edited. This one is ${invoice.status === "reversed" ? "reversed" : "posted"} — issue a credit note to correct it.`
    : null;

  return (
    <div className="flex flex-col h-full">
      {/* Header bar */}
      <div className="flex items-center justify-between px-5 py-3 border-b border-border bg-card/50 shrink-0 gap-4 flex-wrap">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={() => edit.guard(() => router.push(cfg.backPath))}
            className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors shrink-0"
          >
            <ArrowLeft className="size-3.5" />
            {cfg.backLabel}
          </button>
          <span className="text-muted-foreground/40 text-xs">/</span>
          <p className="text-xs text-muted-foreground truncate" title={docNumber}>
            {docNumber}
          </p>
          {invoice && (
            <InvoiceStatusBadge
              status={invoice.status}
              amountTotal={invoice.amount_total}
              amountResidual={invoice.amount_residual}
            />
          )}
          {invoice && (
            <OverdueBadge
              due={invoice.due_date}
              open={invoice.status === "posted" && parseFloat(invoice.amount_residual) > 0}
            />
          )}
        </div>

        <div className="flex items-center gap-3 shrink-0 flex-wrap">
          <RecordPager
            scope={cfg.pagerScope}
            id={id}
            fetchPage={cfg.fetchPagerPage}
            hrefFor={(recordId) => `${cfg.backPath}/${recordId}`}
          />

          {/* Action buttons */}
          {invoice && !loading && (
            <div className="flex items-center gap-2 shrink-0 flex-wrap">
              <button
                onClick={handlePrint}
                disabled={pdfLoading}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                {pdfLoading
                  ? <Loader2 className="size-3.5 animate-spin" />
                  : <Printer className="size-3.5" />}
                {pdfLoading ? "Generating…" : "Print"}
              </button>
              {invoice.status === "draft" && !edit.editing && (
                <>
                  {perms.canUpdate && (
                    <button
                      onClick={() => void edit.start()}
                      className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
                    >
                      Edit
                    </button>
                  )}
                  {perms.canUpdate && !hiddenActions.has("confirm") && (
                    <button
                      onClick={() => { setConfirmError(null); setConfirmOpen(true); }}
                      disabled={confirming}
                      className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
                    >
                      {confirming
                        ? <Loader2 className="size-3.5 animate-spin" />
                        : <CheckCircle className="size-3.5" />}
                      Confirm
                    </button>
                  )}
                  {perms.canDelete && !hiddenActions.has("delete") && (
                    <button
                      onClick={() => { setDeleteError(null); setDeleteConfirmOpen(true); }}
                      disabled={deleting}
                      className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
                    >
                      {deleting
                        ? <Loader2 className="size-3.5 animate-spin" />
                        : <Trash2 className="size-3.5" />}
                      Delete
                    </button>
                  )}
                </>
              )}
              {invoice.status === "draft" && edit.editing && (
                <>
                  <button
                    onClick={edit.cancel}
                    disabled={edit.saving}
                    className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors disabled:opacity-50"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={() => void edit.save()}
                    disabled={edit.saving || !edit.dirty}
                    title={!edit.dirty ? "Nothing has changed yet" : undefined}
                    className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
                  >
                    {edit.saving && <Loader2 className="size-3.5 animate-spin" />}
                    Save Changes
                  </button>
                </>
              )}
              {invoice.status !== "draft" && perms.canUpdate && (
                <button
                  disabled
                  title={lockedReason ?? undefined}
                  aria-label={lockedReason ?? "Edit"}
                  className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium opacity-50 cursor-not-allowed"
                >
                  Edit
                </button>
              )}
              {(invoice.status === "posted" || invoice.status === "paid") && perms.canCreate && (
                <>
                  {(paymentState === "unpaid" || paymentState === "partial") && (
                    <button
                      onClick={() => setPaymentModalOpen(true)}
                      className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
                    >
                      <CreditCard className="size-3.5" />
                      Register Payment
                    </button>
                  )}
                  {/* A credit note (reversal) can be issued against any posted
                      document, including one that is already fully paid. */}
                  <button
                    onClick={() => setCreditNoteModalOpen(true)}
                    className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
                  >
                    <FileX className="size-3.5" />
                    Credit Note
                  </button>
                </>
              )}
              {invoice.status !== "draft" && perms.has("update") && (
                <button
                  onClick={() => setResetCancelMode("reset")}
                  className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
                >
                  <RotateCcw className="size-3.5" />
                  Reset to Draft
                </button>
              )}
              {invoice.status !== "cancelled" && perms.has("delete") && (
                <button
                  onClick={() => setResetCancelMode("cancel")}
                  className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
                >
                  <Ban className="size-3.5" />
                  Cancel
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Scrollable content */}
      <div className="flex-1 overflow-auto px-4 py-5 space-y-5">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        {loading ? (
          <DetailSkeleton />
        ) : invoice ? (
          <>
            {/* Edit error banner — only what no field owns (CB-18) */}
            {edit.formError && (
              <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
                <AlertCircle className="size-4 shrink-0" />
                {edit.formError}
              </div>
            )}

            {/* Header card — read-only or edit form */}
            <div className="rounded-xl border border-border bg-card p-5 space-y-4">
              <h2 className="text-sm font-semibold text-foreground">{cfg.cardTitle}</h2>

              {edit.editing ? (
                <div className="space-y-4">
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-foreground">{cfg.dateLabel}</label>
                      <input
                        type="date"
                        value={edit.date}
                        onChange={(e) => edit.setDate(e.target.value)}
                        className={cn(
                          "h-9 w-full rounded-md border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring",
                          edit.fieldErrors.date ? "border-destructive" : "border-input",
                        )}
                      />
                      <FieldErrorText>{edit.fieldErrors.date}</FieldErrorText>
                    </div>
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-foreground">Due Date</label>
                      <input
                        type="date"
                        value={edit.dueDate}
                        onChange={(e) => edit.setDueDate(e.target.value)}
                        min={edit.date || undefined}
                        className={cn(
                          "h-9 w-full rounded-md border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring",
                          edit.fieldErrors.due_date ? "border-destructive" : "border-input",
                        )}
                      />
                      <FieldErrorText>{edit.fieldErrors.due_date}</FieldErrorText>
                    </div>
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-foreground">Reference</label>
                      <input
                        type="text"
                        value={edit.ref}
                        onChange={(e) => edit.setRef(e.target.value)}
                        maxLength={255}
                        className={cn(
                          "h-9 w-full rounded-md border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring",
                          edit.fieldErrors.ref ? "border-destructive" : "border-input",
                        )}
                      />
                      <FieldErrorText>{edit.fieldErrors.ref}</FieldErrorText>
                    </div>
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-foreground">P.O Number</label>
                      <input
                        type="text"
                        value={edit.poNumber}
                        onChange={(e) => edit.setPoNumber(e.target.value)}
                        placeholder="Optional"
                        maxLength={100}
                        className={cn(
                          "h-9 w-full rounded-md border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring",
                          edit.fieldErrors.po_number ? "border-destructive" : "border-input",
                        )}
                      />
                      <FieldErrorText>{edit.fieldErrors.po_number}</FieldErrorText>
                    </div>
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-foreground">Study Number</label>
                      <input
                        type="text"
                        value={edit.studyNumber}
                        onChange={(e) => edit.setStudyNumber(e.target.value)}
                        placeholder="Optional"
                        maxLength={100}
                        className={cn(
                          "h-9 w-full rounded-md border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring",
                          edit.fieldErrors.study_number ? "border-destructive" : "border-input",
                        )}
                      />
                      <FieldErrorText>{edit.fieldErrors.study_number}</FieldErrorText>
                    </div>
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-xs font-medium text-foreground">Notes</label>
                    <RichTextEditor
                      value={edit.note}
                      onChange={edit.setNote}
                      disabled={edit.saving}
                      placeholder="Internal notes or instructions…"
                    />
                    <FieldErrorText>{edit.fieldErrors.note}</FieldErrorText>
                  </div>
                </div>
              ) : (
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-x-6 gap-y-4">
                  <DetailField label="Partner" value={invoice.partner_name ?? partnerName ?? "…"} />
                  <DetailField label={cfg.numberLabel} value={invoice.number === "/" ? <span className="italic text-muted-foreground">Draft</span> : invoice.number} />
                  <DetailField label="Journal" value={journalNames.get(invoice.journal_id) ?? "…"} />
                  <DetailField label={cfg.dateLabel} value={fmt(invoice.date)} />
                  <DetailField label="Due Date" value={invoice.due_date ? fmt(invoice.due_date) : null} />
                  <DetailField label="Currency" value={invoice.currency} />
                  {invoice.ref && <DetailField label="Reference" value={invoice.ref} />}
                  {invoice.po_number && <DetailField label="P.O Number" value={invoice.po_number} />}
                  {invoice.study_number && <DetailField label="Study Number" value={invoice.study_number} />}
                  {invoice.move_id && (
                    <div className="space-y-0.5">
                      <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">Journal Entry</p>
                      <button
                        onClick={() => router.push(`/accounting/journal-entries?entry=${invoice.move_id}`)}
                        className="flex items-center gap-1 text-sm text-primary hover:underline"
                      >
                        View entry
                        <ExternalLink className="size-3" aria-hidden="true" />
                      </button>
                    </div>
                  )}
                  {!isRichTextEmpty(invoice.note) && (
                    <div className="col-span-2 sm:col-span-3 space-y-1">
                      <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">Notes</p>
                      <RichTextEditor value={invoice.note ?? ""} onChange={() => {}} readOnly />
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Line items */}
            <div className="rounded-xl border border-border bg-card overflow-hidden">
              <div className="px-5 py-3 border-b border-border">
                <h2 className="text-sm font-semibold text-foreground">Line Items</h2>
              </div>

              {edit.editing ? (
                <div className="p-5">
                  {edit.fieldErrors.lines && (
                    <p className="mb-3 text-xs text-destructive">{edit.fieldErrors.lines}</p>
                  )}
                  <InvoiceLineEditor
                    lines={edit.lines}
                    accounts={accounts}
                    accountTypes={moveType === "in_invoice" ? ["expense", "income"] : ["income"]}
                    taxes={edit.taxes}
                    currency={invoice.currency}
                    errors={edit.lineErrors}
                    onChange={edit.setLines}
                    onFieldChange={edit.clearLineField}
                    disabled={edit.saving}
                  />
                  {/* Totals preview in edit mode */}
                  <div className="mt-4 flex justify-end">
                    <div className="text-sm font-semibold text-foreground tabular-nums">
                      Total (before tax): {formatCurrency(edit.liveTotal, invoice.currency)}
                    </div>
                  </div>
                </div>
              ) : (
                <DocumentLinesTable
                  doc={invoice}
                  accountsById={accountsById}
                  onViewDescription={setViewDescHtml}
                />
              )}

              {/* Totals — hidden in edit mode; live total shown inline in editor */}
              {!edit.editing && <DocumentTotals doc={invoice} />}
            </div>

            {/* Payment history */}
            {invoice.status !== "draft" && (
              <div className="rounded-xl border border-border bg-card overflow-hidden">
                <div className="px-5 py-3 border-b border-border">
                  <h2 className="text-sm font-semibold text-foreground">Payment History</h2>
                </div>
                {payments.length === 0 ? (
                  <p className="px-5 py-6 text-sm text-muted-foreground text-center">No payments recorded</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="border-b border-border bg-muted/30">
                          {["Date", "Journal", "Reference", "Amount"].map((col, i) => (
                            <th
                              key={col}
                              className={cn(
                                "px-4 py-2.5 text-xs font-medium text-muted-foreground uppercase tracking-wide",
                                i === 3 ? "text-right" : "text-left",
                              )}
                            >
                              {col}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {payments.map((pay) => (
                          <tr key={pay.id} className="border-b border-border last:border-0">
                            <td className="px-4 py-3 text-muted-foreground tabular-nums text-xs whitespace-nowrap">
                              {fmt(pay.date)}
                            </td>
                            <td className="max-w-[12rem] px-4 py-3 text-foreground">
                              <span className="block truncate" title={journalNames.get(pay.journal_id)}>
                                {journalNames.get(pay.journal_id) ?? "—"}
                              </span>
                            </td>
                            <td className="max-w-[16rem] px-4 py-3 text-muted-foreground font-mono text-xs">
                              <span className="block truncate" title={pay.ref ?? undefined}>
                                {pay.ref ?? "—"}
                              </span>
                            </td>
                            <td className="px-4 py-3 text-right font-medium tabular-nums text-emerald-600 dark:text-emerald-400">
                              {formatCurrency(pay.amount, pay.currency)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {/* Outstanding credits / less payment — invoice ↔ payment matching */}
            {invoice.status === "posted" && parseFloat(invoice.amount_residual) > 0 && (
              <OutstandingCreditsPanel
                invoiceId={invoice.id}
                canApply={perms.has("apply_outstanding")}
                onApplied={() => {
                  qc.invalidateQueries({ queryKey: invoiceKey });
                  afterMutation();
                }}
              />
            )}
            {(invoice.status === "posted" || invoice.status === "paid") && (
              <AppliedCreditsPanel
                invoiceId={invoice.id}
                currency={invoice.currency}
                canUnreconcile={perms.has("unreconcile")}
                onUnreconciled={() => {
                  qc.invalidateQueries({ queryKey: invoiceKey });
                  afterMutation();
                }}
              />
            )}

            {/* Activity — every change to the document, logged by the API (CB-24) */}
            <Chatter resModel={INVOICE_RES_MODEL} resId={invoice.id} />
          </>
        ) : null}
      </div>

      {/* Modals */}
      {invoice && (
        <>
          <RegisterPaymentModal
            open={paymentModalOpen}
            invoice={invoice}
            journals={journals}
            onClose={() => setPaymentModalOpen(false)}
            onSuccess={() => {
              qc.invalidateQueries({ queryKey: invoiceKey });
              qc.invalidateQueries({ queryKey: queryKeys.accounting.invoicePayments(id) });
              qc.invalidateQueries({ queryKey: queryKeys.accounting.payments.all() });
              afterMutation();
              setPaymentModalOpen(false);
            }}
          />
          <CreditNoteModal
            open={creditNoteModalOpen}
            invoiceId={invoice.id}
            what={cfg.what}
            reverseFn={cfg.reverseFn}
            onClose={() => setCreditNoteModalOpen(false)}
            onSuccess={(creditNoteId) => {
              setCreditNoteModalOpen(false);
              qc.invalidateQueries({ queryKey: invoiceKey });
              qc.invalidateQueries({ queryKey: queryKeys.accounting.creditNotes.all() });
              afterMutation();
              router.push(cfg.afterReversePath(creditNoteId));
            }}
          />
          <Modal
            open={viewDescHtml !== null}
            onClose={() => setViewDescHtml(null)}
            title="Line Description"
            maxWidth="max-w-2xl"
          >
            <RichTextEditor value={viewDescHtml ?? ""} onChange={() => {}} readOnly maxHeightClass="max-h-[60vh]" />
            <div className="mt-4 flex justify-end">
              <button
                type="button"
                onClick={() => setViewDescHtml(null)}
                className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
              >
                Close
              </button>
            </div>
          </Modal>
          <ConfirmDialog
            open={confirmOpen}
            title={`Confirm ${cfg.what}`}
            message={`Post this ${cfg.what} to the ledger? Once confirmed it can no longer be edited or deleted — corrections are made with a credit note.`}
            confirmLabel="Confirm"
            destructive={false}
            pending={confirming}
            error={confirmError}
            onCancel={() => { setConfirmOpen(false); setConfirmError(null); }}
            onConfirm={() => void handleConfirm()}
          />
          <ConfirmDialog
            open={deleteConfirmOpen}
            title={`Delete ${cfg.what}`}
            message={cfg.deleteConfirm}
            confirmLabel="Delete"
            pending={deleting}
            error={deleteError}
            onCancel={() => { setDeleteConfirmOpen(false); setDeleteError(null); }}
            onConfirm={() => void handleDelete()}
          />
          <ResetOrCancelDialog
            open={resetCancelMode !== null}
            mode={resetCancelMode ?? "reset"}
            what={cfg.what}
            pending={resetCancelPending}
            serverError={resetCancelError}
            onClose={() => { setResetCancelMode(null); setResetCancelError(null); }}
            onConfirm={(reason) => void handleResetOrCancel(reason)}
          />
        </>
      )}
      {edit.dialog}
    </div>
  );
}
