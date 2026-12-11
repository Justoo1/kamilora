"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import {
  AlertCircle,
  ArrowRight,
  History,
  Loader2,
  Package,
  Search,
  X,
  Printer,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import {
  Breadcrumbs,
  ListTable,
  Pager,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import {
  fetchProductMovesPdf,
  openPdfBlob,
  fetchPickingTypes,
  fetchProductMoves,
  fetchStockLocations,
  type PickingState,
  type PickingTypeCode,
  type ProductMove,
  type StockLocation,
  type StockPickingType,
} from "@/lib/inventory";
import { INVENTORY_CRUMB, REPORTING_CRUMB } from "@/lib/inventory-crumbs";

const PAGE_SIZE = 50;

/** The three states a movement can be filtered to.
 *
 *  "Open" spans draft AND confirmed, matching the Receipts and Deliveries
 *  boards. It has to be resolved server-side rather than by filtering the page
 *  in the browser, because the page is only 50 of possibly thousands of rows. */
type StateFilter = "all" | "open" | "done";

const STATE_FILTERS: { key: StateFilter; label: string; states?: PickingState[] }[] = [
  // Odoo's Product Moves action opens on `search_default_done`. Ours opens on
  // everything instead: our own Operations boards all default to All, and a
  // report that silently hides the transfer you just drafted is the kind of
  // thing you spend twenty minutes not finding.
  { key: "all", label: "All" },
  { key: "open", label: "Open", states: ["draft", "confirmed", "in_transit"] },
  { key: "done", label: "Done", states: ["done"] },
];

const STATE_STYLES: Record<PickingState, string> = {
  draft: "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  confirmed: "bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300",
  // On the van: owned, real, and not on either shelf (NAP-188).
  in_transit:
    "bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300",
  done: "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300",
  cancel: "bg-muted text-muted-foreground",
};

const STATE_LABELS: Record<PickingState, string> = {
  draft: "Draft",
  confirmed: "Ready",
  in_transit: "In transit",
  done: "Done",
  cancel: "Cancelled",
};

/** Which board owns a transfer's detail page. The three kinds share one
 *  component but not one route, so the reference can only link when we know the
 *  direction. */
const DETAIL_ROUTE: Record<PickingTypeCode, string> = {
  incoming: "receipts",
  outgoing: "deliveries",
  internal: "internal-transfers",
};

const selectCls =
  "rounded-lg border border-border bg-card px-3 py-2 text-xs font-medium text-foreground focus:outline-none focus:ring-1 focus:ring-primary";

/** Trim trailing zeros so 10.000000 reads as 10, but 2.5 stays 2.5. */
function formatQty(value: string): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return value;
  return String(Number(n.toFixed(6)));
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "—";
  return `${d.toLocaleDateString()} ${d.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  })}`;
}

/** A `<input type="date">` gives a bare day. Widen it to cover that whole day,
 *  or a `date_to` of today would exclude everything that happened today.
 *
 *  The day boundary is UTC, the same simplification NAP-157's "late" cutoff
 *  makes. Correct for Africa/Accra; worth revisiting alongside that one if
 *  other timezones ever matter. */
function dayBound(day: string, edge: "start" | "end"): string | undefined {
  if (!day) return undefined;
  return edge === "start" ? `${day}T00:00:00Z` : `${day}T23:59:59.999Z`;
}

/** One end of a movement. When that end is somebody outside the warehouse —
 *  a vendor, a customer, the study or room stock was issued to — their name
 *  leads, with the location underneath saying what kind of end it is ("a
 *  return from a customer", not "a purchase"). Our own shelves read as before. */
function MoveEnd({
  party,
  location,
}: {
  party: string | null;
  location: string | null;
}) {
  if (!party) return <>{location ?? "—"}</>;
  return (
    <span className="flex flex-col leading-tight">
      <span className="font-medium text-foreground">{party}</span>
      <span className="text-[11px] text-muted-foreground">{location ?? "—"}</span>
    </span>
  );
}

function ReferenceCell({ row }: { row: ProductMove }) {
  const label = row.reference ?? "—";

  // An adjustment or relocation has no transfer document (NAP-134), so there is
  // nothing to open — it gets named, not linked.
  if (!row.picking_id || !row.picking_type_code) {
    return (
      <span className="rounded-md bg-muted px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground">
        {label}
      </span>
    );
  }

  return (
    <Link
      href={`/inventory/${DETAIL_ROUTE[row.picking_type_code]}/${row.picking_id}`}
      className="font-medium text-foreground underline-offset-2 hover:underline"
    >
      {label}
    </Link>
  );
}

export default function ProductMovesPage() {
  const [error, setError] = useState<string | null>(null);

  const [locations, setLocations] = useState<StockLocation[]>([]);
  const [pickingTypes, setPickingTypes] = useState<StockPickingType[]>([]);

  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [stateFilter, setStateFilter] = useState<StateFilter>("all");
  const [pickingTypeId, setPickingTypeId] = useState("");
  const [sourceId, setSourceId] = useState("");
  const [destId, setDestId] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [page, setPage] = useState(1);

  // Set by clicking a product in the table. A typeahead would be the obvious
  // control, but the only one we have is backed by `/products/search` — a
  // different app's endpoint — and this report has to open for an operator with
  // no catalogue rights at all.
  const [product, setProduct] = useState<{ id: string; name: string } | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(search);
      setPage(1);
    }, 250);
    return () => clearTimeout(timer);
  }, [search]);

  // Filter sources. Both are `/inventory` reads, so an operator can populate
  // them; a products-owned picker here would 403 for exactly the person the
  // report is for.
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const [locs, types] = await Promise.all([
          fetchStockLocations(),
          fetchPickingTypes(),
        ]);
        if (cancelled) return;
        setLocations(locs);
        setPickingTypes(types);
      } catch {
        // A filter we couldn't populate is a missing dropdown, not a broken
        // report — the history below still loads and still says what moved.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const states = useMemo(
    () => STATE_FILTERS.find((f) => f.key === stateFilter)?.states,
    [stateFilter],
  );

  /* One page of history, keyed on every filter and the page.
   *
   *  It was a hand-rolled fetch that swapped the whole table for a spinner on
   *  every page turn, and had no guard against an older, slower answer
   *  landing after a newer one. The query cache keys each page by its filters,
   *  so a late answer can only ever fill its own page, and `keepPreviousData`
   *  holds the rows on screen until the next page arrives. */
  // The filters on screen, shared by the list and by Print.
  const filters = {
    q: debouncedSearch.trim() || undefined,
    productId: product?.id,
    locationId: sourceId || undefined,
    locationDestId: destId || undefined,
    pickingTypeId: pickingTypeId || undefined,
    state: states,
    dateFrom: dayBound(dateFrom, "start"),
    dateTo: dayBound(dateTo, "end"),
  };
  const params = {
    ...filters,
    page,
    size: PAGE_SIZE,
  };
  const query = useQuery({
    queryKey: queryKeys.inventory.moves(params),
    queryFn: () => fetchProductMoves(params),
    placeholderData: keepPreviousData,
  });
  const rows: ProductMove[] = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const totalPages = query.data?.pages || 1;
  const loading = query.isPending;
  const loadError = query.error
    ? query.error instanceof Error
      ? query.error.message
      : "Failed to load product moves."
    : null;

  // Page three opens at its first row, not where page two was left.
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    body.current?.scrollTo?.({ top: 0 });
  }, [page]);

  const filtered =
    Boolean(debouncedSearch.trim()) ||
    product !== null ||
    sourceId !== "" ||
    destId !== "" ||
    pickingTypeId !== "" ||
    dateFrom !== "" ||
    dateTo !== "" ||
    stateFilter !== "all";

  function narrow(fn: () => void) {
    fn();
    setPage(1);
  }

  function clearFilters() {
    setSearch("");
    setDebouncedSearch("");
    setStateFilter("all");
    setPickingTypeId("");
    setSourceId("");
    setDestId("");
    setDateFrom("");
    setDateTo("");
    setProduct(null);
    setPage(1);
  }

  const [pdfLoading, setPdfLoading] = useState(false);
  /* Print, the same way the SOP reports do it: the server renders, the browser
     opens the blob in a tab. Inline rather than a download — a report you have
     to dig out of Downloads is one nobody prints twice (NAP-214). */
  async function handlePrint() {
    if (pdfLoading) return;
    setPdfLoading(true);
    try {
      // The same filters the list is showing — Print is what is on screen,
      // every page of it, not the whole history.
      openPdfBlob(await fetchProductMovesPdf(filters));
    } catch (err) {
      /* Said out loud. Without this the button simply stopped spinning and
         nothing happened, which reads as "the feature is broken" and gives
         nobody anything to report. */
      setError(err instanceof Error ? err.message : "Could not produce the PDF.");
    } finally {
      setPdfLoading(false);
    }
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3 shrink-0">
        <Breadcrumbs className="flex-1" trail={[INVENTORY_CRUMB, REPORTING_CRUMB]} current="Product Moves" />
        {!loading && (
          <span className="text-xs text-muted-foreground">
            {total.toLocaleString()} movement{total === 1 ? "" : "s"}
          </span>
        )}
        <button
          onClick={() => void handlePrint()}
          disabled={pdfLoading}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-muted/50 disabled:opacity-60"
        >
          {pdfLoading ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <Printer className="size-3.5" />
          )}
          {pdfLoading ? "Generating…" : "Print"}
        </button>

      </div>

      <div ref={body} className="flex-1 overflow-auto">
        {(error ?? loadError) && (
          <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error ?? loadError}
          </div>
        )}

        <div className="mx-6 mt-5 flex items-start gap-2 rounded-lg border border-border bg-muted/30 px-4 py-3 text-xs text-muted-foreground">
          <History className="size-4 shrink-0 mt-0.5" />
          <span>
            Every stock movement, newest first — receipts, deliveries, internal
            transfers, and the adjustments and relocations that have no transfer
            document behind them. Click a product to see only its history.
          </span>
        </div>

        {/* Filters */}
        <div className="flex flex-wrap items-center gap-2 border-b border-border bg-card px-4 py-2.5">
          <div className="relative w-full max-w-xs">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search products or references…"
              className="h-8 rounded-md border-transparent bg-muted/70 pl-8 text-sm focus:bg-card"
              aria-label="Search product moves"
            />
          </div>

          <div className="flex items-center gap-0.5 rounded-md bg-muted p-0.5">
            {STATE_FILTERS.map((f) => (
              <button
                key={f.key}
                onClick={() => narrow(() => setStateFilter(f.key))}
                className={cn(
                  "rounded px-2.5 py-1 text-xs transition-colors",
                  stateFilter === f.key
                    ? "bg-accent text-accent-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {f.label}
              </button>
            ))}
          </div>

          <select
            value={pickingTypeId}
            onChange={(e) => narrow(() => setPickingTypeId(e.target.value))}
            className={selectCls}
            aria-label="Filter by operation type"
          >
            <option value="">All operations</option>
            {pickingTypes.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>

          <select
            value={sourceId}
            onChange={(e) => narrow(() => setSourceId(e.target.value))}
            className={selectCls}
            aria-label="Filter by source shelf"
          >
            <option value="">From anywhere</option>
            {locations.map((l) => (
              <option key={l.id} value={l.id}>
                {l.complete_name}
              </option>
            ))}
          </select>

          <select
            value={destId}
            onChange={(e) => narrow(() => setDestId(e.target.value))}
            className={selectCls}
            aria-label="Filter by destination shelf"
          >
            <option value="">To anywhere</option>
            {locations.map((l) => (
              <option key={l.id} value={l.id}>
                {l.complete_name}
              </option>
            ))}
          </select>

          <input
            type="date"
            value={dateFrom}
            onChange={(e) => narrow(() => setDateFrom(e.target.value))}
            className={selectCls}
            aria-label="Moved on or after"
          />
          <input
            type="date"
            value={dateTo}
            onChange={(e) => narrow(() => setDateTo(e.target.value))}
            className={selectCls}
            aria-label="Moved on or before"
          />

          {product && (
            <button
              onClick={() => narrow(() => setProduct(null))}
              className="flex items-center gap-1.5 rounded-lg border border-border bg-accent px-2.5 py-1.5 text-xs font-medium text-accent-foreground"
              title="Stop filtering by this product"
            >
              <Package className="size-3.5" />
              {product.name}
              <X className="size-3" />
            </button>
          )}

          {filtered && (
            <button
              onClick={clearFilters}
              className="text-xs font-medium text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
            >
              Clear filters
            </button>
          )}
        </div>

        <div
          className={cn(
            "overflow-x-auto border-t border-border transition-opacity",
            query.isPlaceholderData && "opacity-60",
          )}
        >
          {loading ? (
            <div className="flex items-center justify-center py-16 text-muted-foreground">
              <Loader2 className="size-5 animate-spin" />
            </div>
          ) : rows.length === 0 ? (
            <div className="px-4 py-16 text-center text-sm text-muted-foreground">
              {filtered
                ? "No movement matches these filters."
                : "There's no product move yet. Validate a receipt or a delivery and it will show up here."}
            </div>
          ) : (
            <ListTable
              head={
                <>
                  <Th>Date</Th>
                  <Th>Reference</Th>
                  <Th>Product</Th>
                  <Th>From</Th>
                  <Th>To</Th>
                  <Th align="right">Quantity</Th>
                  {/* "Done by" was only ever true on a done row. On a draft
                      it named nobody, and on a cancelled one anything it named
                      would be a claim that somebody did something they did not.
                      One column, one honest question: who answers for this. */}
                  <Th title="Who the transfer is assigned to, or who made the movement when there is no transfer">
                    Responsible
                  </Th>
                  <Th>Status</Th>
                </>
              }
            >
                {rows.map((row) => (
                  <Tr key={row.id}>
                    <Td className="py-3 whitespace-nowrap text-muted-foreground tabular-nums">
                      {formatDate(row.date)}
                    </Td>
                    <Td className="py-3 whitespace-nowrap">
                      <ReferenceCell row={row} />
                    </Td>
                    <Td className="py-3">
                      <button
                        onClick={() =>
                          narrow(() =>
                            setProduct({
                              id: row.product_id,
                              name: row.product_name,
                            }),
                          )
                        }
                        className="text-left font-medium text-foreground underline-offset-2 hover:underline"
                        title="Show only this product's movements"
                      >
                        {row.product_name}
                      </button>
                      {row.product_default_code && (
                        <span className="ml-2 rounded-md bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                          {row.product_default_code}
                        </span>
                      )}
                    </Td>
                    <Td className="py-3 text-muted-foreground">
                      <MoveEnd party={row.location_party} location={row.location_name} />
                    </Td>
                    <Td className="py-3 text-muted-foreground">
                      <span className="flex items-center gap-1.5">
                        <ArrowRight className="size-3 shrink-0 opacity-50" />
                        <MoveEnd
                          party={row.location_dest_party}
                          location={row.location_dest_name}
                        />
                      </span>
                    </Td>
                    <Td align="right" className="py-3 font-medium tabular-nums text-foreground">
                      {formatQty(row.quantity)}
                    </Td>
                    {/* The assignee first, because that is the question the
                        column asks and it is answerable at every stage. Who
                        acted fills in for a movement that has no transfer to be
                        assigned — an adjustment or a relocation, where the
                        person who did it is the person who answers for it.

                        Blank only when neither exists: rows recorded before
                        either column was captured. */}
                    <Td className="py-3 whitespace-nowrap text-muted-foreground">
                      {row.responsible_name ?? row.user_name ?? "—"}
                    </Td>
                    <Td className="py-3">
                      <span
                        className={cn(
                          "rounded-md px-1.5 py-0.5 text-[10px] font-semibold",
                          STATE_STYLES[row.state],
                        )}
                      >
                        {STATE_LABELS[row.state]}
                      </span>
                    </Td>
                  </Tr>
                ))}
              </ListTable>
          )}
        </div>

      </div>
      {!loading && (
        <div className="flex shrink-0 items-center border-t border-border bg-card px-4 py-2.5">
          <Pager
            page={page}
            pages={totalPages}
            size={PAGE_SIZE}
            total={total}
            busy={query.isFetching}
            onPage={setPage}
            noun="movements"
          />
        </div>
      )}
    </div>
  );
}
