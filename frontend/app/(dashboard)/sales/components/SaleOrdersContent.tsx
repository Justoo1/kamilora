"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Search, AlertCircle, ArrowDownAZ, ArrowUpAZ, ShoppingCart, ChevronLeft, ChevronRight, Lock } from "lucide-react";

import { SALE_ORDER_SORT_FIELDS, fetchSaleOrders, SALE_STATE_COLORS } from "@/lib/sales";
import { formatCurrency } from "@/lib/accounting";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 20;

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-28" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-40" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-24" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-16" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20 ml-auto" /></td>
    </tr>
  );
}

export function SaleOrdersContent() {
  const router = useRouter();
  const { decimalAccuracy } = useSettings();
  const [search, setSearch] = useState("");
  // Empty means "no explicit sort" — the backend's own default order
  // (newest order date first) rather than this screen forcing a field.
  const [sort, setSort] = useState("");
  const [dir, setDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);

  const effectiveSort = sort ? (dir === "desc" ? `-${sort}` : sort) : undefined;

  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.sales.orders({ state: "sale", search: search || null, sort: effectiveSort, page }),
    queryFn: () =>
      fetchSaleOrders({
        state: "sale",
        search: search || undefined,
        sort: effectiveSort,
        page,
        size: PAGE_SIZE,
      }),
  });

  const orders = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Sales</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Sales Orders</h1>
        </div>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center px-4 py-3 border-b border-border bg-card/30 shrink-0">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search orders…"
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); }}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex items-center gap-2">
          <select
            value={sort}
            onChange={(e) => { setSort(e.target.value); setPage(1); }}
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
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Order #</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Customer</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Date</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Status</th>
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
                          <ShoppingCart className="size-12 text-primary/20" />
                          <p className="text-sm font-semibold text-foreground">No confirmed sales orders yet</p>
                          <p className="text-xs text-muted-foreground">Confirm a quotation to create a sales order.</p>
                        </div>
                      </td>
                    </tr>
                  )
                  : orders.map((order) => (
                    <tr
                      key={order.id}
                      onClick={() => router.push(`/sales/${order.id}`)}
                      className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors cursor-pointer"
                    >
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2 font-medium text-primary">
                          {order.name}
                          {order.is_locked && <Lock className="size-3 text-muted-foreground" />}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-foreground">{order.partner_name}</td>
                      <td className="px-4 py-3 text-muted-foreground">{order.date_order}</td>
                      <td className="px-4 py-3">
                        <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-medium", SALE_STATE_COLORS[order.state])}>
                          Sales Order
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-sm tabular-nums">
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
    </div>
  );
}
