"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Search, AlertCircle, ArrowDownAZ, ArrowUpAZ, FileText, ChevronLeft, ChevronRight, Trash2, Loader2, ThumbsDown } from "lucide-react";

import {
  SALE_ORDER_SORT_FIELDS,
  fetchSaleOrders,
  bulkDeleteSaleOrders,
  bulkMarkSaleOrdersLost,
  formatProbability,
  OPEN_QUOTATION_STATES,
  SALE_STATE_LABELS,
  SALE_STATE_COLORS,
  type SaleOrderState,
  type SaleOrderMarkLostPayload,
} from "@/lib/sales";
import { formatCurrency } from "@/lib/accounting";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { cn } from "@/lib/utils";
import { MarkLostDialog } from "./MarkLostDialog";

const PAGE_SIZE = 20;

/** What the Status filter shows. "Open" is the working list; lost quotations
 * stay out of it unless asked for, as the sales team's Odoo list did. */
type StatusFilter = "open" | "draft" | "sent" | "lost" | "all";

const STATUS_STATES: Record<StatusFilter, SaleOrderState[]> = {
  open: ["draft", "sent"],
  draft: ["draft"],
  sent: ["sent"],
  lost: ["lost"],
  all: ["draft", "sent", "lost"],
};

const STATUS_OPTIONS: { value: StatusFilter; label: string }[] = [
  { value: "open", label: "Open (Quotation + Sent)" },
  { value: "draft", label: "Quotation" },
  { value: "sent", label: "Quotation Sent" },
  { value: "lost", label: "Lost" },
  { value: "all", label: "All incl. lost" },
];

/** The tag the sales team's "Not A Grant" filter hides, by name. */
const GRANT_TAG = "GRANT";

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3"><div className="size-3.5 bg-muted rounded" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-28" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-40" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-24" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-16" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-10 ml-auto" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20 ml-auto" /></td>
    </tr>
  );
}

function FilterChip({
  on,
  onToggle,
  children,
}: {
  on: boolean;
  onToggle: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onToggle}
      className={cn(
        "rounded-full border px-3 py-1 text-xs font-medium transition-colors whitespace-nowrap",
        on
          ? "border-primary bg-primary/10 text-primary"
          : "border-border text-muted-foreground hover:text-foreground hover:bg-muted/40",
      )}
    >
      {children}
    </button>
  );
}

/** `initialMine` lets CRM's "My Quotations" entry open this same list already
 * narrowed to the signed-in salesperson (decision N7: reuse, not a copy). */
export function QuotationsContent({ initialMine = false }: { initialMine?: boolean } = {}) {
  const router = useRouter();
  const qc = useQueryClient();
  const { decimalAccuracy } = useSettings();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string[]>([]);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [markingLost, setMarkingLost] = useState(false);
  // The sales team's Odoo working filters: mine, "Higher Probabilities"
  // (≥ 70 %), "Not A Grant", and lost quotations hidden. Off by default
  // here until the team says otherwise (SPEC q6) — a filter nobody asked
  // for hides rows nobody knows are missing.
  const [status, setStatus] = useState<StatusFilter>("open");
  const [mine, setMine] = useState(initialMine);
  const [hot, setHot] = useState(false);
  const [hideGrants, setHideGrants] = useState(false);
  // Empty means "no explicit sort" — the backend's own default order
  // (newest order date first) rather than this screen forcing a field.
  const [sort, setSort] = useState("");
  const [dir, setDir] = useState<"asc" | "desc">("desc");

  const states = STATUS_STATES[status];
  const effectiveSort = sort ? (dir === "desc" ? `-${sort}` : sort) : undefined;
  const listParams = {
    state: states,
    search: search || undefined,
    sort: effectiveSort,
    page,
    size: PAGE_SIZE,
    ...(mine ? { mine: true } : {}),
    ...(hot ? { min_probability: 70 } : {}),
    ...(hideGrants ? { without_tag: GRANT_TAG } : {}),
  };

  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.sales.orders({
      state: states,
      search: search || null,
      sort: effectiveSort,
      page,
      mine,
      hot,
      hideGrants,
    }),
    queryFn: () => fetchSaleOrders(listParams),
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

  const markLostMutation = useMutation({
    mutationFn: (payload: SaleOrderMarkLostPayload) => bulkMarkSaleOrdersLost(selected, payload),
    onSuccess: () => {
      setSelected([]);
      setMarkingLost(false);
      qc.invalidateQueries({ queryKey: queryKeys.sales.all() });
    },
  });

  // Selection is page-local: paging or searching replaces the visible rows, so
  // carrying ids forward would let a user act on records they can no longer see.
  const resetSelection = () => setSelected([]);
  const allOnPageSelected = orders.length > 0 && orders.every((o) => selected.includes(o.id));
  // Only an open quotation can be marked lost; a selection holding a lost
  // one is told so on the button rather than by a failed request.
  const selectedAllOpen = selected.every((id) => {
    const row = orders.find((o) => o.id === id);
    return row ? OPEN_QUOTATION_STATES.includes(row.state) : true;
  });

  function toggleAll() {
    setSelected(allOnPageSelected ? [] : orders.map((o) => o.id));
  }

  function toggleOne(id: string) {
    setSelected((prev) => (prev.includes(id) ? prev.filter((v) => v !== id) : [...prev, id]));
  }

  function changeFilter(apply: () => void) {
    apply();
    setPage(1);
    resetSelection();
  }

  const deleteLabel = selected.length === 1 ? "this quotation" : `these ${selected.length} quotations`;
  const lostLabel = selected.length === 1 ? "this quotation" : `these ${selected.length} quotations`;

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Sales</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Quotations</h1>
        </div>
        <div className="flex items-center gap-2">
          {selected.length > 0 && (
            <PermissionGate appId="sales" action="update">
              <button
                onClick={() => setMarkingLost(true)}
                disabled={!selectedAllOpen || markLostMutation.isPending}
                title={selectedAllOpen ? undefined : "Only open quotations can be marked lost — unselect the lost ones."}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 disabled:cursor-not-allowed transition-colors"
              >
                <ThumbsDown className="size-3.5" />
                {`Mark lost (${selected.length})`}
              </button>
            </PermissionGate>
          )}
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
          <PermissionGate appId="sales" action="create">
            <button
              onClick={() => router.push("/sales/new")}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
            >
              <Plus className="size-3.5" />
              New Quotation
            </button>
          </PermissionGate>
        </div>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center px-4 py-3 border-b border-border bg-card/30 shrink-0">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search quotations…"
            value={search}
            onChange={(e) => changeFilter(() => setSearch(e.target.value))}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <select
          aria-label="Status"
          value={status}
          onChange={(e) => changeFilter(() => setStatus(e.target.value as StatusFilter))}
          className="rounded-lg border border-border bg-card px-3 py-1.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer"
        >
          {STATUS_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </select>
        <select
          aria-label="Sort by"
          value={sort}
          onChange={(e) => changeFilter(() => setSort(e.target.value))}
          className="rounded-lg border border-border bg-card px-3 py-1.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer"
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
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground hover:bg-muted/50"
          >
            {dir === "asc" ? <ArrowUpAZ className="size-3.5" /> : <ArrowDownAZ className="size-3.5" />}
          </button>
        )}
        <div className="flex items-center gap-1.5 overflow-x-auto">
          <FilterChip on={mine} onToggle={() => changeFilter(() => setMine((v) => !v))}>Mine</FilterChip>
          <FilterChip on={hot} onToggle={() => changeFilter(() => setHot((v) => !v))}>≥ 70 %</FilterChip>
          <FilterChip on={hideGrants} onToggle={() => changeFilter(() => setHideGrants((v) => !v))}>Hide grants</FilterChip>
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
                      aria-label="Select all quotations on this page"
                      checked={allOnPageSelected}
                      onChange={toggleAll}
                      disabled={orders.length === 0}
                      className="size-3.5 accent-primary cursor-pointer disabled:cursor-not-allowed"
                    />
                  </th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Reference</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Customer</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Date</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Status</th>
                  <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Probability</th>
                  <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Total</th>
                </tr>
              </thead>
              <tbody>
                {isLoading
                  ? Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
                  : orders.length === 0
                  ? (
                    <tr>
                      <td colSpan={7}>
                        <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
                          <FileText className="size-12 text-primary/20" />
                          <p className="text-sm font-semibold text-foreground">No quotations found</p>
                          <p className="text-xs text-muted-foreground">
                            {mine || hot || hideGrants || status !== "open"
                              ? "Try widening the filters, or create a new quotation."
                              : "Try a different search or create your first quotation."}
                          </p>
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
                          aria-label={`Select ${order.name ?? "draft quotation"}`}
                          checked={selected.includes(order.id)}
                          onChange={() => toggleOne(order.id)}
                          className="size-3.5 accent-primary cursor-pointer"
                        />
                      </td>
                      <td className="px-4 py-3 font-medium text-primary">{order.name ?? "Draft"}</td>
                      <td className="px-4 py-3 text-foreground">{order.partner_name}</td>
                      <td className="px-4 py-3 text-muted-foreground">{order.date_order}</td>
                      <td className="px-4 py-3">
                        <div className="flex flex-col items-start gap-0.5">
                          <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-medium", SALE_STATE_COLORS[order.state])}>
                            {SALE_STATE_LABELS[order.state]}
                          </span>
                          {order.state === "lost" && order.lost_reason_name && (
                            <span className="text-[11px] text-muted-foreground">{order.lost_reason_name}</span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-sm tabular-nums text-muted-foreground">
                        {formatProbability(order.probability)}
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
        title="Delete quotation"
        message={`Delete ${deleteLabel}? This cannot be undone.`}
        confirmLabel="Delete"
        pending={deleting}
        error={deleteError}
        onCancel={() => setConfirmingDelete(false)}
        onConfirm={() => deleteSelected()}
      />

      <MarkLostDialog
        open={markingLost}
        message={`Mark ${lostLabel} as lost? They leave the open pipeline; a Sales Manager can restore them later.`}
        confirmLabel={selected.length === 1 ? "Mark lost" : `Mark ${selected.length} lost`}
        pending={markLostMutation.isPending}
        error={markLostMutation.error}
        onCancel={() => { setMarkingLost(false); markLostMutation.reset(); }}
        onConfirm={(payload) => markLostMutation.mutate(payload)}
      />
    </div>
  );
}
