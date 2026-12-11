"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Search, AlertCircle, ArrowDownAZ, ArrowUpAZ, Archive, ChevronLeft, ChevronRight, Trash2, Loader2 } from "lucide-react";

import { SALE_ORDER_SORT_FIELDS, fetchSaleOrders, bulkDeleteSaleOrders } from "@/lib/sales";
import { formatCurrency } from "@/lib/accounting";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 20;

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3"><div className="size-3.5 bg-muted rounded" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-28" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-40" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-24" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20 ml-auto" /></td>
    </tr>
  );
}

export function CancelledOrdersContent() {
  const router = useRouter();
  const qc = useQueryClient();
  const { decimalAccuracy } = useSettings();
  const [search, setSearch] = useState("");
  // Empty means "no explicit sort" — the backend's own default order
  // (newest order date first) rather than this screen forcing a field.
  const [sort, setSort] = useState("");
  const [dir, setDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string[]>([]);
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  const effectiveSort = sort ? (dir === "desc" ? `-${sort}` : sort) : undefined;

  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.sales.orders({ state: "cancel", search: search || null, sort: effectiveSort, page }),
    queryFn: () =>
      fetchSaleOrders({
        state: "cancel",
        search: search || undefined,
        sort: effectiveSort,
        page,
        size: PAGE_SIZE,
      }),
  });

  const orders = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;

  const { mutate: deleteSelected, isPending: deleting, error: deleteError } = useMutation({
    mutationFn: () => bulkDeleteSaleOrders(selected),
    onSuccess: () => {
      setSelected([]);
      setConfirmingDelete(false);
      qc.invalidateQueries({ queryKey: queryKeys.sales.all() });
    },
  });

  // Page-local selection: paging or searching swaps the visible rows out from
  // under the user, and stale ids would delete records they can no longer see.
  const resetSelection = () => setSelected([]);
  const allOnPageSelected = orders.length > 0 && orders.every((o) => selected.includes(o.id));

  function toggleAll() {
    setSelected(allOnPageSelected ? [] : orders.map((o) => o.id));
  }

  function toggleOne(id: string) {
    setSelected((prev) => (prev.includes(id) ? prev.filter((v) => v !== id) : [...prev, id]));
  }

  const deleteLabel = selected.length === 1 ? "this order" : `these ${selected.length} orders`;

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Sales</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Cancelled Orders</h1>
        </div>
        {selected.length > 0 && (
          <PermissionGate appId="sales" action="delete">
            <button
              onClick={() => setConfirmingDelete(true)}
              disabled={deleting}
              className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
            >
              {deleting ? <Loader2 className="size-3.5 animate-spin" /> : <Trash2 className="size-3.5" />}
              {deleting ? "Deleting…" : `Delete (${selected.length})`}
            </button>
          </PermissionGate>
        )}
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center px-4 py-3 border-b border-border bg-card/30 shrink-0">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search cancelled orders…"
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); resetSelection(); }}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex items-center gap-2">
          <select
            value={sort}
            onChange={(e) => { setSort(e.target.value); setPage(1); resetSelection(); }}
            aria-label="Sort by"
            className="h-8 rounded-lg border border-border bg-card px-2 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          >
            <option value="">Sort: Order Date</option>
            {SALE_ORDER_SORT_FIELDS.map((f) => (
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
              {dir === "asc" ? <ArrowUpAZ className="size-3.5" /> : <ArrowDownAZ className="size-3.5" />}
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

      <div className="flex-1 overflow-auto px-4 py-4 flex flex-col gap-3">
        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th className="px-4 py-2.5 w-10">
                    <input
                      type="checkbox"
                      aria-label="Select all cancelled orders on this page"
                      checked={allOnPageSelected}
                      onChange={toggleAll}
                      disabled={orders.length === 0}
                      className="size-3.5 accent-primary cursor-pointer disabled:cursor-not-allowed"
                    />
                  </th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Reference</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Customer</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Date</th>
                  <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Total</th>
                </tr>
              </thead>
              <tbody>
                {isLoading
                  ? Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
                  : orders.length === 0
                  ? (
                    <tr>
                      <td colSpan={5}>
                        <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
                          <Archive className="size-12 text-primary/20" />
                          <p className="text-sm font-semibold text-foreground">No cancelled orders</p>
                          <p className="text-xs text-muted-foreground">Cancelled orders will appear here.</p>
                        </div>
                      </td>
                    </tr>
                  )
                  : orders.map((order) => (
                    <tr
                      key={order.id}
                      onClick={() => router.push(`/sales/${order.id}`)}
                      className={cn(
                        "border-b border-border last:border-0 transition-colors cursor-pointer",
                        selected.includes(order.id) ? "bg-primary/5" : "hover:bg-muted/20",
                      )}
                    >
                      <td className="px-4 py-3" onClick={(e) => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          aria-label={`Select ${order.name ?? "cancelled order"}`}
                          checked={selected.includes(order.id)}
                          onChange={() => toggleOne(order.id)}
                          className="size-3.5 accent-primary cursor-pointer"
                        />
                      </td>
                      <td className="px-4 py-3 font-medium text-muted-foreground">{order.name ?? "—"}</td>
                      <td className="px-4 py-3 text-foreground">{order.partner_name}</td>
                      <td className="px-4 py-3 text-muted-foreground">{order.date_order}</td>
                      <td className="px-4 py-3 text-right font-mono text-sm tabular-nums text-muted-foreground">
                        {formatCurrency(order.amount_total, order.currency, decimalAccuracy)}
                      </td>
                    </tr>
                  ))
                }
              </tbody>
            </table>
          </div>
        </div>

        {!isLoading && totalPages > 1 && (
          <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
            <span>
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, totalItems)} of {totalItems}
            </span>
            <div className="flex items-center gap-1">
              <button
                disabled={page <= 1}
                onClick={() => { setPage((p) => p - 1); resetSelection(); }}
                className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              >
                <ChevronLeft className="size-3.5" />
              </button>
              <span className="px-2">{page} / {totalPages}</span>
              <button
                disabled={page >= totalPages}
                onClick={() => { setPage((p) => p + 1); resetSelection(); }}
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
        title="Delete cancelled order"
        message={`Delete ${deleteLabel}? This cannot be undone.`}
        confirmLabel="Delete"
        pending={deleting}
        error={deleteError}
        onCancel={() => setConfirmingDelete(false)}
        onConfirm={() => deleteSelected()}
      />
    </div>
  );
}
