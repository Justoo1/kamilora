"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Plus,
  Trash2,
  Loader2,
  ChevronLeft,
  ChevronRight,
  Search,
  AlertCircle,
  ArrowDownAZ,
  ArrowUpAZ,
  FileText,
} from "lucide-react";

import {
  fetchPurchaseOrders,
  bulkDeletePurchaseOrders,
  PO_STATE_LABELS,
  PO_STATE_COLORS,
  PURCHASE_ORDER_SORT_FIELDS,
  type PurchaseOrderState,
} from "@/lib/purchasing";
import { formatCurrency } from "@/lib/accounting";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";

const PAGE_SIZE = 20;

interface PurchaseListContentProps {
  /** Heading shown above the table. */
  title: string;
  /** Which states this list shows — also part of the cache key. */
  states: PurchaseOrderState[];
  emptyTitle: string;
  emptyHint: string;
  /** Label for the create button; omit to hide it. */
  createLabel?: string;
  /** Whether rows can be bulk-deleted (only drafts are deletable server-side). */
  allowDelete?: boolean;
}

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3"><div className="h-4 w-4 bg-muted rounded" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-28" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-40" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-24" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-16" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20 ml-auto" /></td>
    </tr>
  );
}

export function PurchaseListContent({
  title,
  states,
  emptyTitle,
  emptyHint,
  createLabel,
  allowDelete = true,
}: PurchaseListContentProps) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { decimalAccuracy } = useSettings();
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  // Empty means "no explicit sort" — the backend's own default order
  // (newest created first) rather than this screen forcing a field.
  const [sort, setSort] = useState("");
  const [dir, setDir] = useState<"asc" | "desc">("desc");
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [isDeleting, setIsDeleting] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleteError, setDeleteError] = useState<unknown>(null);

  const effectiveSort = sort ? (dir === "desc" ? `-${sort}` : sort) : undefined;

  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.purchase.orders({ page, search, state: states, sort: effectiveSort }),
    queryFn: () =>
      fetchPurchaseOrders({
        search: search || undefined,
        sort: effectiveSort,
        page,
        size: PAGE_SIZE,
        state: states,
      }),
  });

  const orders = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;

  // Only drafts are deletable server-side, so don't let anything else be
  // selected — the delete would come straight back as a 409.
  const deletable = orders.filter((o) => o.state === "draft");

  const handleSelectAll = (checked: boolean) => {
    setSelectedIds(checked ? new Set(deletable.map((o) => o.id)) : new Set());
  };

  const handleSelectOne = (id: string, checked: boolean) => {
    const next = new Set(selectedIds);
    if (checked) next.add(id);
    else next.delete(id);
    setSelectedIds(next);
  };

  const handleBulkDelete = async () => {
    setIsDeleting(true);
    setDeleteError(null);
    try {
      await bulkDeletePurchaseOrders(Array.from(selectedIds));
      setSelectedIds(new Set());
      setConfirmingDelete(false);
      // Deleting moves rows out of every list, not just this one.
      queryClient.invalidateQueries({ queryKey: queryKeys.purchase.all() });
    } catch (e) {
      // The server names which orders blocked it (confirmed ones must be reset
      // to draft first), so show that rather than a generic failure.
      setDeleteError(e);
    } finally {
      setIsDeleting(false);
    }
  };

  const showCheckboxes = allowDelete;

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Purchase</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">{title}</h1>
        </div>
        <div className="flex items-center gap-2">
          {showCheckboxes && selectedIds.size > 0 && (
            <PermissionGate appId="purchase" action="delete">
              <button
                onClick={() => { setDeleteError(null); setConfirmingDelete(true); }}
                disabled={isDeleting}
                className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
              >
                {isDeleting ? <Loader2 className="size-3.5 animate-spin" /> : <Trash2 className="size-3.5" />}
                {isDeleting ? "Deleting…" : `Delete (${selectedIds.size})`}
              </button>
            </PermissionGate>
          )}
          {createLabel && (
            <PermissionGate appId="purchase" action="create">
              <button
                onClick={() => router.push("/purchase/new")}
                className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
              >
                <Plus className="size-3.5" />
                {createLabel}
              </button>
            </PermissionGate>
          )}
        </div>
      </div>

      {/* Filter Bar */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center px-4 py-3 border-b border-border bg-card/30 shrink-0">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search orders…"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex items-center gap-2">
          <select
            value={sort}
            onChange={(e) => {
              setSort(e.target.value);
              setPage(1);
            }}
            aria-label="Sort by"
            className="h-8 rounded-lg border border-border bg-card px-2 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          >
            <option value="">Sort: Date Created</option>
            {PURCHASE_ORDER_SORT_FIELDS.map((f) => (
              <option key={f.value} value={f.value}>
                Sort: {f.label}
              </option>
            ))}
          </select>
          {sort !== "" && (
            <button
              type="button"
              onClick={() => setDir((d) => (d === "asc" ? "desc" : "asc"))}
              aria-label={dir === "asc" ? "Ascending" : "Descending"}
              title={dir === "asc" ? "Ascending — click for descending" : "Descending — click for ascending"}
              className="flex h-8 w-8 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground hover:bg-muted/50"
            >
              {dir === "asc" ? (
                <ArrowUpAZ className="size-3.5" />
              ) : (
                <ArrowDownAZ className="size-3.5" />
              )}
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="mx-4 mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {error.message}
        </div>
      )}

      {/* Table */}
      <div className="flex-1 overflow-auto px-4 py-4 flex flex-col gap-3">
        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  {showCheckboxes && (
                    <th className="px-4 py-2.5 text-left">
                      <input
                        type="checkbox"
                        checked={
                          selectedIds.size === deletable.length && deletable.length > 0
                        }
                        onChange={(e) => handleSelectAll(e.target.checked)}
                        disabled={deletable.length === 0}
                        className="size-3.5 accent-primary cursor-pointer disabled:cursor-not-allowed disabled:opacity-40"
                        aria-label="Select all deletable"
                      />
                    </th>
                  )}
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Reference</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Vendor</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Date</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Status</th>
                  <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Total</th>
                </tr>
              </thead>
              <tbody>
                {isLoading ? (
                  Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
                ) : orders.length === 0 ? (
                  <tr>
                    <td colSpan={showCheckboxes ? 6 : 5}>
                      <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
                        <FileText className="size-12 text-primary/20" />
                        <p className="text-sm font-semibold text-foreground">{emptyTitle}</p>
                        <p className="text-xs text-muted-foreground">{emptyHint}</p>
                      </div>
                    </td>
                  </tr>
                ) : (
                  orders.map((order) => (
                    <tr
                      key={order.id}
                      className={cn(
                        "border-b border-border last:border-0 transition-colors cursor-pointer",
                        selectedIds.has(order.id) ? "bg-primary/5" : "hover:bg-muted/20",
                      )}
                      onClick={() => router.push(`/purchase/orders/${order.id}`)}
                    >
                      {showCheckboxes && (
                        <td className="px-4 py-3" onClick={(e) => e.stopPropagation()}>
                          <input
                            type="checkbox"
                            checked={selectedIds.has(order.id)}
                            onChange={(e) => handleSelectOne(order.id, e.target.checked)}
                            disabled={order.state !== "draft"}
                            title={
                              order.state !== "draft"
                                ? "Only draft orders can be deleted — reset to draft first"
                                : undefined
                            }
                            className="size-3.5 accent-primary cursor-pointer disabled:cursor-not-allowed disabled:opacity-40"
                          />
                        </td>
                      )}
                      <td className="px-4 py-3 font-medium text-primary">{order.name ?? "Draft"}</td>
                      <td className="px-4 py-3 text-foreground text-xs">{order.vendor_name ?? "Unknown"}</td>
                      <td className="px-4 py-3 text-muted-foreground text-xs">{order.date_order}</td>
                      <td className="px-4 py-3">
                        <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-medium", PO_STATE_COLORS[order.state])}>
                          {PO_STATE_LABELS[order.state]}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-sm tabular-nums">
                        {formatCurrency(order.amount_total, order.currency ?? "USD", decimalAccuracy)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Pagination */}
        {!isLoading && totalPages > 1 && (
          <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
            <span>
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, totalItems)} of {totalItems}
            </span>
            <div className="flex items-center gap-1">
              <button
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
                className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              >
                <ChevronLeft className="size-3.5" />
              </button>
              <span className="px-2">{page} / {totalPages}</span>
              <button
                disabled={page >= totalPages}
                onClick={() => setPage((p) => p + 1)}
                className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              >
                <ChevronRight className="size-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>

      <ConfirmDialog
        open={confirmingDelete}
        title="Delete purchase order"
        message={`Delete ${selectedIds.size} order(s)? This cannot be undone.`}
        confirmLabel="Delete"
        pending={isDeleting}
        error={deleteError}
        onCancel={() => setConfirmingDelete(false)}
        onConfirm={handleBulkDelete}
      />
    </div>
  );
}
