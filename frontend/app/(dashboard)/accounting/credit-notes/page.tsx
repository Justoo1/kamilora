"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Plus,
  FileX,
  Trash2,
} from "lucide-react";
import { cn } from "@/lib/utils";
import {
  getCreditNotes,
  deleteCreditNote,
  formatCurrency,
  CREDIT_NOTE_PAGER_SCOPE,
  type InvoiceStatus,
} from "@/lib/accounting";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { useUrlFilters } from "@/lib/use-url-filters";
import { rememberRecordList } from "@/lib/record-pager";
import { toast } from "@/lib/toast";
import { InvoiceStatusBadge } from "../invoices/components/InvoiceStatusBadge";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useSettings } from "@/context/settings-context";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { ListSearch } from "../components/ListSearch";
import { SortTh } from "../components/SortTh";

const cfg = {
  detailBase: "/accounting/credit-notes",
  noun: "credit note",
  deleteFn: deleteCreditNote,
};

// ── Skeleton ──────────────────────────────────────────────────────────────────

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-4" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-28" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-24" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-32" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20 ml-auto" /></td>
      <td className="px-4 py-3"><div className="h-5 bg-muted rounded-full w-16" /></td>
    </tr>
  );
}

// ── Filter state ──────────────────────────────────────────────────────────────

type StatusFilter = "" | InvoiceStatus;

const STATUS_TABS: { value: StatusFilter; label: string }[] = [
  { value: "",          label: "All" },
  { value: "draft",     label: "Draft" },
  { value: "posted",    label: "Posted" },
  { value: "paid",      label: "Paid" },
  { value: "cancelled", label: "Cancelled" },
];

const TYPE_TABS: { value: string; label: string }[] = [
  { value: "",           label: "All" },
  { value: "out_refund", label: "Customer" },
  { value: "in_refund",  label: "Vendor" },
];

const PAGE_SIZE = 20;

const TH = "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";

// Search, filters, sort and page all live in the URL, so a filtered view is a
// shareable link (CB-16).
const FILTER_DEFAULTS = {
  q: "",
  status: "",
  invoice_type: "",
  date_from: "",
  date_to: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

// ── Component ─────────────────────────────────────────────────────────────────

function CreditNotesPageContent() {
  const router = useRouter();
  const qc = useQueryClient();
  const perms = useAppPermissions("accounting");
  const { formatDate: fmtDate, decimalAccuracy } = useSettings();

  const { filters, setFilters, isFiltered } = useUrlFilters(FILTER_DEFAULTS);
  const statusFilter = filters.status as StatusFilter;
  const page = filters.page;
  const sortState = { sort: filters.sort, dir: filters.dir as SortDir };
  const rangeInvalid = Boolean(filters.date_from && filters.date_to && filters.date_to < filters.date_from);

  // The list's query without its page — the record pager re-runs it for other pages.
  const listQuery = {
    q: filters.q || undefined,
    status: statusFilter || undefined,
    invoice_type: filters.invoice_type || undefined,
    date_from: filters.date_from || undefined,
    // A backwards range is refused client-side (CB-01) rather than sent.
    date_to: rangeInvalid ? undefined : filters.date_to || undefined,
    sort: sortParam(filters.sort, filters.dir as SortDir),
  };
  const listParams = { ...listQuery, page, size: PAGE_SIZE };
  const listKey = queryKeys.accounting.creditNotes.list(listParams);
  const allKey = queryKeys.accounting.creditNotes.all();

  const { data, isLoading: loading, error: queryError } = useQuery({
    queryKey: listKey,
    queryFn: () => getCreditNotes(listParams),
  });
  const items = useMemo(() => data?.items ?? [], [data]);
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;
  const error = queryError?.message ?? null;

  // Opening a credit note saves this page and the list's query, so the detail
  // page's ‹ › step through the register in this order, loading further pages as needed.
  function openRecord(recordId: string) {
    rememberRecordList(
      CREDIT_NOTE_PAGER_SCOPE,
      { total: totalItems, pageSize: PAGE_SIZE, pages: { [data?.page ?? page]: items.map((i) => i.id) }, query: listQuery },
      recordId,
    );
    router.push(`${cfg.detailBase}/${recordId}`);
  }

  // ── Bulk delete (drafts only — posted documents are reversed, not deleted) ──
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const draftIds = useMemo(() => items.filter((i) => i.status === "draft").map((i) => i.id), [items]);
  const selectedOnPage = draftIds.filter((id) => selected.has(id));
  const allDraftsSelected = draftIds.length > 0 && selectedOnPage.length === draftIds.length;

  const bulkDelete = useMutation({
    mutationFn: async (ids: string[]) => {
      const results = await Promise.allSettled(ids.map((id) => cfg.deleteFn(id)));
      const failed = results.filter((r) => r.status === "rejected").length;
      if (failed) {
        throw new Error(
          `${failed} of ${ids.length} ${cfg.noun}(s) couldn't be deleted. Only drafts can be deleted.`,
        );
      }
      return ids.length;
    },
    onSuccess: (count) => {
      toast(`Deleted ${count} ${cfg.noun}(s)`);
      setSelected(new Set());
      setConfirmOpen(false);
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: allKey });
      qc.invalidateQueries({ queryKey: queryKeys.accounting.dashboard() });
    },
  });

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleAll() {
    setSelected((prev) => {
      const next = new Set(prev);
      if (allDraftsSelected) draftIds.forEach((id) => next.delete(id));
      else draftIds.forEach((id) => next.add(id));
      return next;
    });
  }

  function onSort(field: string) {
    setFilters({ ...nextSort(sortState, field), page: 1 });
  }

  function fmt(d: string | null) {
    if (!d) return <span className="text-muted-foreground">—</span>;
    return fmtDate(d);
  }

  const canDelete = perms.canDelete;
  const colCount = canDelete ? 8 : 7;

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">
            Accounting <span className="mx-1 opacity-40">/</span> Credit Notes
          </p>
          <h1 className="text-base font-semibold text-foreground leading-tight truncate">Credit Notes</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canDelete && selected.size > 0 && (
            <button
              type="button"
              onClick={() => { bulkDelete.reset(); setConfirmOpen(true); }}
              className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
            >
              <Trash2 className="size-3.5" />
              Delete ({selected.size})
            </button>
          )}
          {perms.canCreate && (
            <button
              onClick={() => router.push("/accounting/credit-notes/new")}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
            >
              <Plus className="size-3.5" />
              New Credit Note
            </button>
          )}
        </div>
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
          {/* Status tabs */}
          <div className="flex flex-wrap items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
            {STATUS_TABS.map((tab) => (
              <button
                key={tab.value}
                onClick={() => setFilters({ status: tab.value, page: 1 })}
                className={cn(
                  "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                  statusFilter === tab.value
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {/* Type tabs */}
          <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
            {TYPE_TABS.map((tab) => (
              <button
                key={tab.value}
                onClick={() => setFilters({ invoice_type: tab.value, page: 1 })}
                className={cn(
                  "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                  filters.invoice_type === tab.value
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <ListSearch
            value={filters.q}
            onChange={(q) => setFilters({ q, page: 1 })}
            placeholder="Search credit note #, reference or partner…"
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
                  {canDelete && (
                    <th className="w-10 px-4 py-2.5">
                      <input
                        type="checkbox"
                        aria-label="Select all drafts on this page"
                        title={draftIds.length ? "Select all drafts on this page" : "Only drafts can be deleted"}
                        checked={allDraftsSelected}
                        disabled={draftIds.length === 0}
                        onChange={toggleAll}
                        className="size-3.5 accent-primary"
                      />
                    </th>
                  )}
                  <SortTh field="number" state={sortState} onSort={onSort} className={TH}>Credit Note #</SortTh>
                  <SortTh field="invoice_type" state={sortState} onSort={onSort} className={TH}>Type</SortTh>
                  <SortTh field="partner" state={sortState} onSort={onSort} className={TH}>Partner</SortTh>
                  <SortTh field="ref" state={sortState} onSort={onSort} className={TH}>Reference</SortTh>
                  <SortTh field="date" state={sortState} onSort={onSort} className={TH}>Date</SortTh>
                  <SortTh field="amount_total" state={sortState} onSort={onSort} align="right" className={TH}>Total</SortTh>
                  <SortTh field="status" state={sortState} onSort={onSort} className={TH}>Status</SortTh>
                </tr>
              </thead>
              <tbody>
                {loading
                  ? Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
                  : items.length === 0
                    ? (
                      <tr>
                        <td colSpan={colCount} className="px-4 py-16 text-center">
                          <div className="flex flex-col items-center gap-2">
                            <FileX className="size-10 text-muted-foreground/30" />
                            <p className="text-sm text-muted-foreground">No credit notes found</p>
                            {isFiltered && (
                              <p className="text-xs text-muted-foreground">Try a different search or clear the filters.</p>
                            )}
                          </div>
                        </td>
                      </tr>
                    )
                    : items.map((inv) => {
                      const partner = inv.partner_name ?? "";
                      return (
                        <tr
                          key={inv.id}
                          onClick={() => openRecord(inv.id)}
                          className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors cursor-pointer"
                        >
                          {canDelete && (
                            <td className="px-4 py-3" onClick={(e) => e.stopPropagation()}>
                              <input
                                type="checkbox"
                                aria-label={`Select ${inv.number === "/" ? "draft" : inv.number}`}
                                title={inv.status === "draft" ? "Select" : "Only drafts can be deleted"}
                                disabled={inv.status !== "draft"}
                                checked={selected.has(inv.id)}
                                onChange={() => toggle(inv.id)}
                                className="size-3.5 accent-primary"
                              />
                            </td>
                          )}
                          <td className="px-4 py-3 font-mono text-xs text-foreground whitespace-nowrap">
                            {inv.number === "/"
                              ? <span className="italic text-muted-foreground">Draft</span>
                              : inv.number}
                          </td>
                          <td className="px-4 py-3">
                            <span className={inv.invoice_type === "out_refund"
                              ? "inline-flex items-center rounded-full bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-blue-700 dark:bg-blue-950 dark:text-blue-300"
                              : "inline-flex items-center rounded-full bg-orange-50 px-2 py-0.5 text-[10px] font-medium text-orange-700 dark:bg-orange-950 dark:text-orange-300"
                            }>
                              {inv.invoice_type === "out_refund" ? "Customer" : "Vendor"}
                            </span>
                          </td>
                          <td className="px-4 py-3 max-w-[180px] truncate text-foreground" title={partner || undefined}>
                            {partner || <span className="text-muted-foreground text-xs">—</span>}
                          </td>
                          <td className="px-4 py-3 font-mono text-xs text-muted-foreground max-w-[160px] truncate" title={inv.ref ?? undefined}>
                            {inv.ref ?? <span className="text-muted-foreground/50">—</span>}
                          </td>
                          <td className="px-4 py-3 text-muted-foreground tabular-nums text-xs whitespace-nowrap">
                            {fmt(inv.date)}
                          </td>
                          <td className="px-4 py-3 text-right font-medium tabular-nums whitespace-nowrap">
                            {formatCurrency(inv.amount_total, inv.currency, decimalAccuracy)}
                          </td>
                          <td className="px-4 py-3">
                            <InvoiceStatusBadge
                              status={inv.status}
                              amountTotal={inv.amount_total}
                              amountResidual={inv.amount_residual}
                            />
                          </td>
                        </tr>
                      );
                    })}
              </tbody>
            </table>
          </div>
        </div>

        {/* Pagination */}
        {!loading && totalItems > 0 && (
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, totalItems)} of {totalItems}
              {isFiltered && filters.q ? " (filtered)" : ""}
            </span>
            {totalPages > 1 && (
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
            )}
          </div>
        )}
      </div>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} draft ${cfg.noun}(s)?`}
        message={`The selected draft ${cfg.noun}(s) will be permanently deleted. Posted documents can't be deleted — post a reversing entry instead.`}
        confirmLabel="Delete"
        pending={bulkDelete.isPending}
        error={bulkDelete.error}
        onConfirm={() => bulkDelete.mutate([...selected])}
        onCancel={() => setConfirmOpen(false)}
      />
    </div>
  );
}

export default function CreditNotesPage() {
  return (
    <PermissionGate appId="accounting" action="read" fallback={<AccessDenied />}>
      <CreditNotesPageContent />
    </PermissionGate>
  );
}
