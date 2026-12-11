"use client";

import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import Link from "next/link";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  CreditCard,
  ExternalLink,
  Link2,
  Plus,
  Trash2,
  Unlink,
  XCircle,
} from "lucide-react";
import { cn } from "@/lib/utils";
import {
  getPayments,
  getInvoices,
  getBills,
  fetchJournals,
  formatCurrency,
  cancelPayment,
  deletePayment,
  unreconcilePayment,
  reconcilePayment,
  type PaymentListItem,
  type InvoiceListItem,
} from "@/lib/accounting";
import { PaymentStateBadge, PaymentTypeBadge } from "../payments/components/PaymentBadges";
import { ResetOrCancelDialog, FieldErrorText } from "./InvoiceDetailContent";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SlideOver } from "@/components/shared/SlideOver";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useSettings } from "@/context/settings-context";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { useUrlFilters } from "@/lib/use-url-filters";
import { toast } from "@/lib/toast";
import { ListSearch } from "./ListSearch";
import { SortTh } from "./SortTh";

// ── Filter state ──────────────────────────────────────────────────────────────

type TypeFilter = "" | "inbound" | "outbound";
type StateFilter = "" | "draft" | "posted" | "cancelled";

const TYPE_TABS: { value: TypeFilter; label: string }[] = [
  { value: "",         label: "All" },
  { value: "inbound",  label: "Inbound" },
  { value: "outbound", label: "Outbound" },
];

const PAGE_SIZE = 20;

const TH = "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";

// Search, filters, sort and page live in the URL (CB-16).
const FILTER_DEFAULTS = {
  q: "",
  payment_type: "",
  state: "",
  date_from: "",
  date_to: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

// ── Skeleton ──────────────────────────────────────────────────────────────────

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-28" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-32" /></td>
      <td className="px-4 py-3"><div className="h-5 bg-muted rounded-full w-16" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20 ml-auto" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-24" /></td>
      <td className="px-4 py-3"><div className="h-5 bg-muted rounded-full w-16" /></td>
    </tr>
  );
}

// ── Detail content ────────────────────────────────────────────────────────────

function PaymentDetail({
  payment,
  partnerName,
  journalName,
  canCancel,
  canUnreconcile,
  canReconcile,
  onRequestCancel,
  onRequestDelete,
  onRequestUnreconcile,
  onRequestReconcile,
}: {
  payment: PaymentListItem;
  partnerName: string;
  journalName: string;
  canCancel: boolean;
  canUnreconcile: boolean;
  canReconcile: boolean;
  onRequestCancel: () => void;
  onRequestDelete: () => void;
  onRequestUnreconcile: () => void;
  onRequestReconcile: () => void;
}) {
  const { formatDate, decimalAccuracy } = useSettings();
  const fmtDate = (d: string | null) =>
    d ? formatDate(d) : <span className="text-muted-foreground">—</span>;
  const ref = payment.move_name ?? payment.ref ?? "—";
  const invoiceBase = payment.payment_type === "outbound" ? "/accounting/bills" : "/accounting/invoices";

  return (
    <div className="flex flex-col gap-6">
      {/* Badges */}
      <div className="flex items-center gap-2 flex-wrap">
        <PaymentStateBadge state={payment.state} />
        <PaymentTypeBadge paymentType={payment.payment_type} />
        {payment.state === "posted" && (
          <span
            className={cn(
              "rounded-full px-2 py-0.5 text-[11px] font-medium",
              payment.is_reconciled
                ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                : "bg-muted text-muted-foreground",
            )}
          >
            {payment.is_reconciled ? "Reconciled" : "Outstanding"}
          </span>
        )}
      </div>

      {/* Details grid */}
      <div className="rounded-xl border border-border bg-muted/20 divide-y divide-border">
        {[
          { label: "Reference", value: <span className="font-mono text-xs">{ref}</span> },
          { label: "Partner",   value: partnerName || <span className="text-muted-foreground text-xs">{payment.partner_id.slice(0, 8)}…</span> },
          { label: "Date",      value: fmtDate(payment.date) },
          { label: "Amount",    value: <span className="font-semibold">{formatCurrency(payment.amount, payment.currency, decimalAccuracy)}</span> },
          { label: "Currency",  value: payment.currency },
          { label: "Journal",   value: journalName || <span className="text-muted-foreground text-xs">{payment.journal_id.slice(0, 8)}…</span> },
          ...(payment.ref && payment.move_name ? [{ label: "Memo", value: payment.ref }] : []),
        ].map(({ label, value }) => (
          <div key={label} className="flex items-start gap-4 px-4 py-3">
            <span className="w-24 shrink-0 text-xs text-muted-foreground">{label}</span>
            <span className="flex-1 text-sm text-foreground break-words">{value}</span>
          </div>
        ))}
      </div>

      {/* Linked document */}
      {payment.invoice_id && (
        <div>
          <p className="mb-2 text-xs font-medium text-muted-foreground uppercase tracking-wide">
            Linked {payment.payment_type === "outbound" ? "Bill" : "Invoice"}
          </p>
          <Link
            href={`${invoiceBase}/${payment.invoice_id}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-2 text-sm text-foreground hover:bg-muted/40 transition-colors"
          >
            <ExternalLink className="size-3.5 text-muted-foreground" />
            View {payment.payment_type === "outbound" ? "Bill" : "Invoice"}
          </Link>
        </div>
      )}

      {/* Actions */}
      {(canCancel || canUnreconcile || canReconcile) && (
        <div className="flex flex-wrap gap-2">
          {/* Reconcile — the reverse of Unreconcile: apply this free payment
              to an invoice/bill directly from its own page */}
          {canReconcile && payment.state === "posted" && !payment.is_reconciled && (
            <button
              type="button"
              onClick={onRequestReconcile}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-border px-3 py-2 text-sm text-foreground hover:bg-muted/40 transition-colors"
            >
              <Link2 className="size-3.5" />
              Reconcile
            </button>
          )}

          {/* Unreconcile — frees the payment to be applied elsewhere; it
              stays posted, unlike Cancel */}
          {canUnreconcile && payment.state === "posted" && payment.is_reconciled && (
            <button
              type="button"
              onClick={onRequestUnreconcile}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-border px-3 py-2 text-sm text-foreground hover:bg-muted/40 transition-colors"
            >
              <Unlink className="size-3.5" />
              Unreconcile
            </button>
          )}

          {/* Cancel — a payment's only undo; it has no reset-to-draft of its own */}
          {canCancel && payment.state === "posted" && (
            <button
              type="button"
              onClick={onRequestCancel}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-destructive/30 px-3 py-2 text-sm text-destructive hover:bg-destructive/5 transition-colors"
            >
              <XCircle className="size-3.5" />
              Cancel Payment
            </button>
          )}

          {/* Delete — only once cancelled; a posted payment can't be removed directly */}
          {canCancel && payment.state === "cancelled" && (
            <button
              type="button"
              onClick={onRequestDelete}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-destructive/30 px-3 py-2 text-sm text-destructive hover:bg-destructive/5 transition-colors"
            >
              <Trash2 className="size-3.5" />
              Delete Payment
            </button>
          )}
        </div>
      )}
    </div>
  );
}


// ── Reconcile dialog ──────────────────────────────────────────────────────────

/** Apply a free payment to an invoice or bill, from the payment's own page —
 *  the reverse of Unreconcile. The payment's own `payment_type` only tells
 *  us the direction once it has already settled something once; a
 *  never-reconciled standalone payment carries neither, so this offers both
 *  of the partner's open invoices and open bills and lets the server's own
 *  account match decide which ones are real candidates. */
function ReconcilePaymentDialog({
  open,
  payment,
  pending,
  serverError,
  onClose,
  onConfirm,
}: {
  open: boolean;
  payment: PaymentListItem | null;
  pending: boolean;
  serverError?: string | null;
  onClose: () => void;
  onConfirm: (invoiceId: string) => void;
}) {
  const [invoiceId, setInvoiceId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const { decimalAccuracy } = useSettings();

  useEffect(() => {
    if (open) {
      setInvoiceId(""); // eslint-disable-line react-hooks/set-state-in-effect
      setError(null);
    }
  }, [open]);

  const partnerId = payment?.partner_id;
  const { data, isLoading } = useQuery({
    queryKey: queryKeys.accounting.invoices.list({
      status: "posted",
      partner_id: partnerId,
      reconcile_candidates: true,
    }),
    queryFn: async () => {
      const [invoices, bills] = await Promise.all([
        getInvoices({ status: "posted", partner_id: partnerId, size: 100 }),
        getBills({ status: "posted", partner_id: partnerId, size: 100 }),
      ]);
      return [...invoices.items, ...bills.items] as InvoiceListItem[];
    },
    enabled: open && Boolean(partnerId),
  });

  const options = useMemo(
    () =>
      (data ?? []).map((doc) => ({
        value: doc.id,
        label: `${doc.number} — ${formatCurrency(doc.amount_residual, doc.currency, decimalAccuracy)}${
          doc.ref ? ` (${doc.ref})` : ""
        }`,
      })),
    [data, decimalAccuracy],
  );

  function submit() {
    if (!invoiceId) {
      setError("Select a document to apply this payment to.");
      return;
    }
    onConfirm(invoiceId);
  }

  return (
    <Modal open={open} onClose={onClose} title="Reconcile payment" maxWidth="max-w-md">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          Apply this payment to an open invoice or bill — the same match the
          document&apos;s own Outstanding Credits panel would make.
        </p>
        {serverError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {serverError}
          </div>
        )}
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-foreground">Invoice / Bill</label>
          <SearchableSelect
            value={invoiceId}
            onChange={(v) => {
              setInvoiceId(v);
              if (error) setError(null);
            }}
            options={options}
            placeholder={isLoading ? "Loading…" : "Select an open invoice or bill…"}
            searchPlaceholder="Search by number…"
            disabled={isLoading}
          />
          <FieldErrorText>{error}</FieldErrorText>
          {!isLoading && options.length === 0 && (
            <p className="text-xs text-muted-foreground">
              This partner has no open invoices or bills to apply the payment to.
            </p>
          )}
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
            disabled={pending || isLoading}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {pending ? "Reconciling…" : "Reconcile"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

// ── Component ─────────────────────────────────────────────────────────────────

export function PaymentListContent() {
  const perms = useAppPermissions("accounting");
  const qc = useQueryClient();
  const { formatDate, decimalAccuracy } = useSettings();
  const fmtDate = (d: string | null) =>
    d ? formatDate(d) : <span className="text-muted-foreground">—</span>;
  const { filters, setFilters, isFiltered } = useUrlFilters(FILTER_DEFAULTS);
  const typeFilter = filters.payment_type as TypeFilter;
  const stateFilter = filters.state as StateFilter;
  const page = filters.page;
  const sortState = { sort: filters.sort, dir: filters.dir as SortDir };
  const rangeInvalid = Boolean(filters.date_from && filters.date_to && filters.date_to < filters.date_from);
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });

  const [selectedPayment, setSelectedPayment] = useState<PaymentListItem | null>(null);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelPending, setCancelPending] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);

  async function handleCancelPayment(reason: string) {
    if (!selectedPayment) return;
    setCancelPending(true);
    setCancelError(null);
    try {
      const updated = await cancelPayment(selectedPayment.id, reason);
      setSelectedPayment({
        ...selectedPayment,
        state: updated.state,
        is_reconciled: updated.is_reconciled,
      });
      setCancelOpen(false);
      toast("Payment cancelled");
      qc.invalidateQueries({ queryKey: queryKeys.accounting.payments.all() });
      if (selectedPayment.invoice_id) {
        qc.invalidateQueries({ queryKey: queryKeys.accounting.invoices.all() });
      }
    } catch (err) {
      setCancelError(err instanceof Error ? err.message : "Failed to cancel payment.");
    } finally {
      setCancelPending(false);
    }
  }

  const [unreconcileOpen, setUnreconcileOpen] = useState(false);
  const [unreconcilePending, setUnreconcilePending] = useState(false);
  const [unreconcileError, setUnreconcileError] = useState<string | null>(null);

  async function handleUnreconcilePayment(reason: string) {
    if (!selectedPayment) return;
    setUnreconcilePending(true);
    setUnreconcileError(null);
    try {
      const updated = await unreconcilePayment(selectedPayment.id, reason);
      setSelectedPayment({
        ...selectedPayment,
        state: updated.state,
        is_reconciled: updated.is_reconciled,
        invoice_id: updated.invoice_id,
      });
      setUnreconcileOpen(false);
      toast("Payment unreconciled");
      qc.invalidateQueries({ queryKey: queryKeys.accounting.payments.all() });
      if (selectedPayment.invoice_id) {
        qc.invalidateQueries({ queryKey: queryKeys.accounting.invoices.all() });
      }
    } catch (err) {
      setUnreconcileError(
        err instanceof Error ? err.message : "Failed to unreconcile payment.",
      );
    } finally {
      setUnreconcilePending(false);
    }
  }

  const [reconcileOpen, setReconcileOpen] = useState(false);
  const [reconcilePending, setReconcilePending] = useState(false);
  const [reconcileError, setReconcileError] = useState<string | null>(null);

  async function handleReconcilePayment(invoiceId: string) {
    if (!selectedPayment) return;
    setReconcilePending(true);
    setReconcileError(null);
    try {
      const updated = await reconcilePayment(selectedPayment.id, invoiceId);
      setSelectedPayment({
        ...selectedPayment,
        state: updated.state,
        is_reconciled: updated.is_reconciled,
        invoice_id: updated.invoice_id,
      });
      setReconcileOpen(false);
      toast("Payment reconciled");
      qc.invalidateQueries({ queryKey: queryKeys.accounting.payments.all() });
      qc.invalidateQueries({ queryKey: queryKeys.accounting.invoices.all() });
      qc.invalidateQueries({ queryKey: queryKeys.accounting.bills.all() });
    } catch (err) {
      setReconcileError(err instanceof Error ? err.message : "Failed to reconcile payment.");
    } finally {
      setReconcilePending(false);
    }
  }

  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deletePending, setDeletePending] = useState(false);
  const [deleteError, setDeleteError] = useState<unknown>(null);

  async function handleDeletePayment() {
    if (!selectedPayment) return;
    setDeletePending(true);
    setDeleteError(null);
    try {
      await deletePayment(selectedPayment.id);
      setDeleteOpen(false);
      setSelectedPayment(null);
      toast("Payment deleted");
      qc.invalidateQueries({ queryKey: queryKeys.accounting.payments.all() });
    } catch (err) {
      setDeleteError(err);
    } finally {
      setDeletePending(false);
    }
  }

  // ── Journals — loaded once, stale for 5 minutes ──
  const { data: journalsData } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    staleTime: 5 * 60 * 1000,
  });
  const journalMap = useMemo(
    () => new Map((journalsData ?? []).map((j) => [j.id, j.name])),
    [journalsData],
  );

  // ── Payments list — re-fetches on filter change ──
  const listParams = {
    q: filters.q || undefined,
    payment_type: typeFilter || undefined,
    state: stateFilter || undefined,
    date_from: filters.date_from || undefined,
    date_to: rangeInvalid ? undefined : filters.date_to || undefined,
    sort: sortParam(filters.sort, filters.dir as SortDir),
    page,
    size: PAGE_SIZE,
  };
  const { data, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.payments.list(listParams),
    queryFn: () => getPayments(listParams),
  });
  const items = useMemo(() => data?.items ?? [], [data]);
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;
  const error = queryError?.message ?? null;

  const slideOverTitle = selectedPayment
    ? (selectedPayment.move_name ?? selectedPayment.ref ?? "Payment")
    : "Payment";

  return (
    <>
      <div className="flex flex-col h-full">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
          <div>
            <p className="text-[11px] text-muted-foreground">
              Accounting <span className="mx-1 opacity-40">/</span> Payments
            </p>
            <h1 className="text-base font-semibold text-foreground leading-tight">Payments</h1>
          </div>
          {perms.canCreate && (
            <Link
              href="/accounting/payments/new"
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors shrink-0"
            >
              <Plus className="size-3.5" />
              New Payment
            </Link>
          )}
        </div>

        {/* Scrollable content */}
        <div className="flex-1 overflow-auto px-4 py-4 flex flex-col gap-4">
          {/* Error */}
          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {error}
            </div>
          )}

          {/* Filter bar */}
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap">
            {/* Type tabs */}
            <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
              {TYPE_TABS.map((tab) => (
                <button
                  key={tab.value}
                  onClick={() => setFilters({ payment_type: tab.value, page: 1 })}
                  className={cn(
                    "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                    typeFilter === tab.value
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {/* State select */}
            <select
              value={stateFilter}
              onChange={(e) => setFilters({ state: e.target.value, page: 1 })}
              aria-label="Filter by state"
              className="rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary shrink-0"
            >
              <option value="">All states</option>
              <option value="draft">Draft</option>
              <option value="posted">Posted</option>
              <option value="cancelled">Cancelled</option>
            </select>

            <ListSearch
              value={filters.q}
              onChange={(q) => setFilters({ q, page: 1 })}
              placeholder="Search payment #, memo or partner…"
            />

            {/* Date range */}
            <div className="flex flex-col gap-1 shrink-0">
              <div className="flex items-center gap-2">
                <input
                  type="date"
                  aria-label="From date"
                  value={filters.date_from}
                  max={filters.date_to || undefined}
                  onChange={(e) => setFilters({ date_from: e.target.value, page: 1 })}
                  className="rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                />
                <span className="text-xs text-muted-foreground">to</span>
                <input
                  type="date"
                  aria-label="To date"
                  value={filters.date_to}
                  min={filters.date_from || undefined}
                  onChange={(e) => setFilters({ date_to: e.target.value, page: 1 })}
                  className={cn(
                    "rounded-lg border bg-card px-2.5 py-1.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary",
                    rangeInvalid ? "border-destructive" : "border-border",
                  )}
                />
              </div>
              {rangeInvalid && (
                <p className="text-[11px] text-destructive">To date must be on or after From date.</p>
              )}
            </div>
          </div>

          {/* Table */}
          <div className="rounded-xl border border-border bg-card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/30">
                    <SortTh field="ref" state={sortState} onSort={onSort} className={TH}>Ref</SortTh>
                    <SortTh field="partner" state={sortState} onSort={onSort} className={TH}>Partner</SortTh>
                    <th className={TH}>Type</th>
                    <SortTh field="date" state={sortState} onSort={onSort} className={TH}>Date</SortTh>
                    <SortTh field="amount" state={sortState} onSort={onSort} align="right" className={TH}>Amount</SortTh>
                    <SortTh field="journal" state={sortState} onSort={onSort} className={TH}>Journal</SortTh>
                    <SortTh field="state" state={sortState} onSort={onSort} className={TH}>State</SortTh>
                  </tr>
                </thead>
                <tbody>
                  {loading
                    ? Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
                    : items.length === 0
                      ? (
                        <tr>
                          <td colSpan={7} className="px-4 py-16 text-center">
                            <div className="flex flex-col items-center gap-2">
                              <CreditCard className="size-10 text-muted-foreground/30" />
                              <p className="text-sm text-muted-foreground">No payments found</p>
                              {isFiltered && (
                                <p className="text-xs text-muted-foreground">Try a different search or clear the filters.</p>
                              )}
                            </div>
                          </td>
                        </tr>
                      )
                      : items.map((payment) => (
                        <tr
                          key={payment.id}
                          onClick={() => setSelectedPayment(payment)}
                          className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors cursor-pointer"
                        >
                          <td className="px-4 py-3 font-mono text-xs text-foreground">
                            {payment.move_name ?? payment.ref ?? (
                              <span className="italic text-muted-foreground">—</span>
                            )}
                          </td>
                          <td className="px-4 py-3 max-w-[180px] truncate text-foreground" title={payment.partner_name ?? undefined}>
                            {payment.partner_name ?? <span className="text-muted-foreground text-xs">—</span>}
                          </td>
                          <td className="px-4 py-3">
                            <PaymentTypeBadge paymentType={payment.payment_type} />
                          </td>
                          <td className="px-4 py-3 text-muted-foreground tabular-nums text-xs">
                            {fmtDate(payment.date)}
                          </td>
                          <td className="px-4 py-3 text-right font-medium tabular-nums">
                            {formatCurrency(payment.amount, payment.currency, decimalAccuracy)}
                          </td>
                          <td className="px-4 py-3 text-muted-foreground text-xs">
                            {journalMap.get(payment.journal_id) ?? (
                              <span className="text-muted-foreground/50">{payment.journal_id.slice(0, 8)}…</span>
                            )}
                          </td>
                          <td className="px-4 py-3">
                            <PaymentStateBadge state={payment.state} />
                          </td>
                        </tr>
                      ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Pagination */}
          {!loading && totalPages > 1 && (
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>
                Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, totalItems)} of {totalItems}
              </span>
              <div className="flex items-center gap-1">
                <button
                  disabled={page <= 1}
                  onClick={() => setFilters({ page: page - 1 })}
                  aria-label="Previous page"
                  title="Previous page"
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  <ChevronLeft className="size-3.5" />
                </button>
                <span className="px-2">
                  {page} / {totalPages}
                </span>
                <button
                  disabled={page >= totalPages}
                  onClick={() => setFilters({ page: page + 1 })}
                  aria-label="Next page"
                  title="Next page"
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  <ChevronRight className="size-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Detail slide-over */}
      <SlideOver
        open={selectedPayment !== null}
        onClose={() => setSelectedPayment(null)}
        title={slideOverTitle}
      >
        {selectedPayment && (
          <PaymentDetail
            payment={selectedPayment}
            partnerName={selectedPayment.partner_name ?? ""}
            journalName={journalMap.get(selectedPayment.journal_id) ?? ""}
            canCancel={perms.canDelete}
            canUnreconcile={perms.has("unreconcile")}
            canReconcile={perms.has("apply_outstanding")}
            onRequestCancel={() => setCancelOpen(true)}
            onRequestDelete={() => setDeleteOpen(true)}
            onRequestUnreconcile={() => setUnreconcileOpen(true)}
            onRequestReconcile={() => setReconcileOpen(true)}
          />
        )}
      </SlideOver>

      <ReconcilePaymentDialog
        open={reconcileOpen}
        payment={selectedPayment}
        pending={reconcilePending}
        serverError={reconcileError}
        onClose={() => {
          setReconcileOpen(false);
          setReconcileError(null);
        }}
        onConfirm={(invoiceId) => void handleReconcilePayment(invoiceId)}
      />

      <ResetOrCancelDialog
        open={cancelOpen}
        mode="cancel"
        what="payment"
        pending={cancelPending}
        serverError={cancelError}
        onClose={() => {
          setCancelOpen(false);
          setCancelError(null);
        }}
        onConfirm={(reason) => void handleCancelPayment(reason)}
      />

      <ResetOrCancelDialog
        open={unreconcileOpen}
        mode="unreconcile"
        what="payment"
        pending={unreconcilePending}
        serverError={unreconcileError}
        onClose={() => {
          setUnreconcileOpen(false);
          setUnreconcileError(null);
        }}
        onConfirm={(reason) => void handleUnreconcilePayment(reason)}
      />

      <ConfirmDialog
        open={deleteOpen}
        title="Delete payment"
        message="Delete this cancelled payment? This cannot be undone."
        confirmLabel="Delete"
        destructive
        pending={deletePending}
        error={deleteError}
        onCancel={() => {
          setDeleteOpen(false);
          setDeleteError(null);
        }}
        onConfirm={() => void handleDeletePayment()}
      />
    </>
  );
}
