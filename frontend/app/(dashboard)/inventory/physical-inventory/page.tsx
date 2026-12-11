"use client";

import { useState, useEffect, useMemo, useCallback, useRef } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  Search,
  AlertCircle,
  Loader2,
  Boxes,
  MapPin,
  Package,
  MoveRight,
  Scale,
  ScanLine,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/shared/Modal";
import { cn } from "@/lib/utils";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { queryKeys } from "@/lib/query-keys";
import { pageNumber, useDebouncedValue, useListState } from "@/lib/use-list-state";
import {
  adjustQuant,
  announceStockAlerts,
  fetchStockLocations,
  fetchQuantReservations,
  fetchStockQuantGroups,
  fetchStockQuantPage,
  fetchStockQuantSummary,
  relocateQuant,
  type ReservationHolder,
  type ScanResult,
  type StockLocation,
  type StockQuant,
} from "@/lib/inventory";
import { ScanBox } from "@/components/shared/ScanBox";
import {
  Breadcrumbs,
  ListTable,
  Pager,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { SHOW_SCANNING, SHOW_STOCK_COUNTS } from "@/lib/inventory-ui-flags";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

type GroupBy = "none" | "product" | "location";

const GROUPS: { key: GroupBy; label: string }[] = [
  { key: "none", label: "Flat" },
  { key: "product", label: "By Product" },
  { key: "location", label: "By Shelf" },
];

/** Trim trailing zeros so 10.000000 reads as 10, but 2.5 stays 2.5. */
function formatQty(value: string): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return value;
  return String(Number(n.toFixed(6)));
}

const inputCls =
  "w-full rounded-lg border border-border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary";

/** Count a product in at a shelf, whether or not the system shows any there.
 *
 *  The Adjust button on a row can only correct stock that is already listed,
 *  and a row disappears the moment it reaches zero — so finding something on a
 *  shelf the system calls empty needs its own way in (NAP-182).
 */
function AdjustModal({
  quant,
  onClose,
  onDone,
}: {
  quant: StockQuant | null;
  onClose: () => void;
  onDone: () => void;
}) {
  const [counted, setCounted] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (quant) {
      setCounted(formatQty(quant.quantity));
      setError(null);
    }
  }, [quant]);

  async function submit() {
    if (!quant) return;
    setSubmitting(true);
    setError(null);
    try {
      await adjustQuant(quant.id, counted);
      onDone();
      void announceStockAlerts([quant.product_id]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to adjust.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal open={quant !== null} onClose={onClose} title="Adjust Quantity">
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <p className="text-sm text-muted-foreground">
          <span className="font-medium text-foreground">
            {quant?.product_name}
          </span>{" "}
          at {quant?.location_name}. The system says{" "}
          {quant ? formatQty(quant.quantity) : ""} — enter what you actually
          counted.
        </p>
        {/* A stock count applies line by line through this same code, so the
            two are one mechanism at different scales. The difference that
            matters to whoever is standing at the shelf is that this one is
            live and immediate, and a count sheet is a snapshot someone works
            through and applies in one go. */}
        <p className="rounded-lg border border-border bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
          This corrects one line against the figure above, as it stands right
          now.
          {/* Only while Stock Counts is on the menu — otherwise this points at
              a screen nobody can reach from the sidebar. */}
          {SHOW_STOCK_COUNTS && (
            <>
              {" "}Counting a whole shelf — many lines, filled in as you walk
              the shelves and applied together — is a{" "}
              <Link
                href="/inventory/counts"
                className="font-medium text-primary underline-offset-2 hover:underline"
              >
                stock count
              </Link>
              .
            </>
          )}
        </p>
        <div className="space-y-1.5">
          <label
            htmlFor="counted-qty"
            className="text-xs font-medium text-muted-foreground"
          >
            Counted Quantity
          </label>
          <Input
            id="counted-qty"
            type="number"
            step="any"
            min="0"
            value={counted}
            onChange={(e) => setCounted(e.target.value)}
            disabled={submitting}
            autoFocus
          />
          <p className="text-[11px] text-muted-foreground">
            The difference is recorded against the inventory-adjustment
            location, so nothing disappears without a trace.
          </p>
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button size="sm" onClick={submit} disabled={submitting}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            Apply Count
          </Button>
        </div>

        {/* The history of this product being counted and carried about, and
            somewhere to say why (NAP-210).

            Every adjustment and relocation writes itself here automatically,
            so the thread answers the question a stock move never can: "three
            went missing" and "three were written off after the freezer
            failed" are the same movement row.

            Anchored on the product rather than the quant on purpose — a quant
            row is deleted the moment its shelf empties, which is exactly when
            the discussion matters most. */}
        {quant && (
          <div className="border-t border-border pt-3">
            <Chatter resModel="product.template" resId={quant.product_tmpl_id} />
          </div>
        )}
      </div>
    </Modal>
  );
}

/** Who is holding this shelf, and how much each has.
 *
 *  The reserved figure was a total with no story: 140 held, by nobody nameable.
 *  This is the story, and it is read-only on purpose — breaking a promise is
 *  done on the document that made it, where the customer and the rest of the
 *  order are in front of you, not from a stock list.
 */
function HoldersModal({
  quant,
  onClose,
}: {
  quant: StockQuant | null;
  onClose: () => void;
}) {
  const router = useRouter();
  const [rows, setRows] = useState<ReservationHolder[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!quant) return;
    let cancelled = false;
    fetchQuantReservations(quant.id)
      .then((found) => {
        if (!cancelled) setRows(found);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err instanceof Error ? err.message : "Failed to load the holders.",
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, [quant]);

  if (!quant) return null;

  const board: Record<string, string> = {
    outgoing: "deliveries",
    incoming: "receipts",
    internal: "internal-transfers",
  };

  return (
    <Modal open onClose={onClose} title="What is holding this stock">
      <div className="space-y-3">
        <p className="text-xs text-muted-foreground">
          {quant.product_name} at {quant.location_name} —{" "}
          {formatQty(quant.reserved_quantity)} of{" "}
          {formatQty(quant.quantity)} held.
        </p>

        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}

        {rows === null && !error && (
          <div className="flex justify-center py-6 text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
          </div>
        )}

        {rows?.length === 0 && (
          <p className="py-4 text-center text-sm text-muted-foreground">
            Nothing is holding it.
          </p>
        )}

        {rows && rows.length > 0 && (
          <>
            <div className="overflow-x-auto rounded-md border border-border">
              <ListTable
                head={
                  <>
                    <Th>Document</Th>
                    <Th>For</Th>
                    <Th align="right">Held</Th>
                  </>
                }
              >
                {rows.map((row) => (
                  <Tr
                    key={row.picking_id}
                    onClick={() =>
                      router.push(
                        `/inventory/${board[row.picking_type_code] ?? "deliveries"}/${row.picking_id}`,
                      )
                    }
                  >
                    <Td className="font-medium text-foreground">
                      {row.picking_name}
                    </Td>
                    <Td className="text-muted-foreground">
                      {row.partner_name ?? "—"}
                    </Td>
                    <Td align="right" className="tabular-nums text-foreground">
                      {formatQty(row.quantity)}
                    </Td>
                  </Tr>
                ))}
              </ListTable>
            </div>
            {/* The order is load-bearing, not cosmetic: a recount below what is
                promised trims the newest hold first, so the top row is what a
                shortfall takes from. */}
            <p className="text-[11px] text-muted-foreground">
              Newest promise first — the order a recount would trim them in.
              Open one to release or change it.
            </p>
          </>
        )}
      </div>
    </Modal>
  );
}

function RelocateModal({
  quant,
  locations,
  onClose,
  onDone,
}: {
  quant: StockQuant | null;
  locations: StockLocation[];
  onClose: () => void;
  onDone: () => void;
}) {
  const [destination, setDestination] = useState("");
  const [quantity, setQuantity] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (quant) {
      setDestination("");
      setQuantity(formatQty(quant.quantity));
      setError(null);
    }
  }, [quant]);

  const options = useMemo(
    () => locations.filter((l) => l.id !== quant?.location_id),
    [locations, quant],
  );

  async function submit() {
    if (!quant) return;
    if (!destination) {
      setError("Pick a destination shelf.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await relocateQuant(quant.id, destination, quantity);
      onDone();
      void announceStockAlerts([quant.product_id]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to relocate.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal open={quant !== null} onClose={onClose} title="Relocate Stock">
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <p className="text-sm text-muted-foreground">
          Move{" "}
          <span className="font-medium text-foreground">
            {quant?.product_name}
          </span>{" "}
          off {quant?.location_name}.
        </p>
        {/* Relocate and an internal transfer both end as internal -> internal
            movements with no journal entry, so from the ledger's side they are
            the same thing. What differs is whether there is a document: this
            one shelf-to-shelf correction happens the moment you confirm it,
            with nothing to prepare, hand over or receive. Saying so here is
            cheaper than making someone discover it. */}
        <p className="rounded-lg border border-border bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
          This moves it now — one product, one batch, no paperwork. Moving
          several products, or handing the job to someone else to pick and
          receive, is an{" "}
          <Link
            href="/inventory/internal-transfers"
            className="font-medium text-primary underline-offset-2 hover:underline"
          >
            internal transfer
          </Link>{" "}
          instead.
        </p>
        <div className="space-y-1.5">
          <label
            htmlFor="relocate-dest"
            className="text-xs font-medium text-muted-foreground"
          >
            Destination <span className="text-destructive">*</span>
          </label>
          <select
            id="relocate-dest"
            value={destination}
            onChange={(e) => setDestination(e.target.value)}
            disabled={submitting}
            className={inputCls}
          >
            <option value="">— Select a shelf —</option>
            {options.map((l) => (
              <option key={l.id} value={l.id}>
                {l.complete_name ?? l.name}
              </option>
            ))}
          </select>
        </div>
        <div className="space-y-1.5">
          <label
            htmlFor="relocate-qty"
            className="text-xs font-medium text-muted-foreground"
          >
            Quantity
          </label>
          <Input
            id="relocate-qty"
            type="number"
            step="any"
            min="0"
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
            disabled={submitting}
          />
          <p className="text-[11px] text-muted-foreground">
            Move less than the full amount to split it across two shelves.
          </p>
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button size="sm" onClick={submit} disabled={submitting}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            Move Stock
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function Rows({
  rows,
  showProduct,
  showLocation,
  showBatch = false,
  canEdit,
  onAdjust,
  onRelocate,
  onShowHolders,
  highlightProductId,
}: {
  rows: StockQuant[];
  showProduct: boolean;
  showLocation: boolean;
  showBatch?: boolean;
  canEdit: boolean;
  onAdjust: (q: StockQuant) => void;
  onRelocate: (q: StockQuant) => void;
  onShowHolders: (q: StockQuant) => void;
  /** Every row for the product that was just scanned (NAP-190). */
  highlightProductId?: string | null;
}) {
  return (
    <>
      {rows.map((row) => (
        <Tr key={row.id}
          // The search already narrows the list; this marks which rows the
          // scanner actually meant when the filter catches others too.
          data-scanned={
            row.product_id === highlightProductId ? "true" : undefined
          }>
          {showProduct && (
            <Td className="py-3">
              <div className="flex items-center gap-2.5">
                <div className="flex items-center justify-center size-7 rounded-lg bg-muted shrink-0">
                  <Package className="size-3.5 text-muted-foreground" />
                </div>
                <span className="font-medium text-foreground">
                  {row.product_name}
                </span>
                {row.product_default_code && (
                  <span className="rounded-md bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                    {row.product_default_code}
                  </span>
                )}
              </div>
            </Td>
          )}
          {showLocation && (
            <Td className="py-3 text-muted-foreground">
              {row.location_name}
            </Td>
          )}
          {showBatch && (
            <Td className="py-3 text-muted-foreground">
              {row.lot_name ?? "—"}
              {row.lot_expiration_date && (
                <span className="block text-[11px]">exp {row.lot_expiration_date}</span>
              )}
            </Td>
          )}
          <Td align="right" className="py-3 font-medium tabular-nums text-foreground">
            {formatQty(row.quantity)}
            {/* The same number said the way a store person says it (NAP-211).
                Under the figure rather than replacing it: units are what
                everything else counts in, and the batch reading is a second
                way of reading the same shelf, not a different shelf. Absent
                entirely when the product does not come in batches — a dash
                here would be noise on most rows. */}
            {row.quantity_packs && (
              <span className="block text-[11px] font-normal text-muted-foreground">
                {row.quantity_packs}
              </span>
            )}
          </Td>
          {/* Shown even when zero (NAP-189). A blank would read as "no
              reservations here", which is the same thing the column existed to
              stop people assuming about On Hand. */}
          <Td align="right" className="py-3 tabular-nums text-muted-foreground">
            {Number(row.reserved_quantity) > 0 ? (
              /* A way in, not just a number. The figure alone said 140 held and
                 gave nobody a way to ask by whom — which is the question that
                 matters when deciding whether a promise can be broken, or
                 reading a count that trimmed somebody's hold away (NAP-196). */
              <button
                type="button"
                onClick={() => onShowHolders(row)}
                className="tabular-nums underline decoration-dotted underline-offset-4 hover:text-foreground"
                title="See which documents are holding this"
              >
                {formatQty(row.reserved_quantity)}
              </button>
            ) : (
              formatQty(row.reserved_quantity)
            )}
          </Td>
          <Td className={cn(
              "px-4 py-3 text-right font-medium tabular-nums",
              Number(row.available_quantity) <= 0
                ? "text-amber-600 dark:text-amber-400"
                : "text-foreground",
            )}>
            {formatQty(row.available_quantity)}
          </Td>
          <Td className="py-3">
            {canEdit && (
              <div className="flex items-center justify-end gap-1.5">
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-7 gap-1 px-2 text-xs"
                  onClick={() => onRelocate(row)}
                  title="Move this stock to another shelf"
                >
                  <MoveRight className="size-3.5" />
                  Relocate
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-7 gap-1 px-2 text-xs"
                  onClick={() => onAdjust(row)}
                  title="Correct the counted quantity"
                >
                  <Scale className="size-3.5" />
                  Adjust
                </Button>
              </div>
            )}
          </Td>
        </Tr>
      ))}
    </>
  );
}

/** Rows per page when flat, and whole groups per page when grouped. */
const QUANT_PAGE_SIZE = 50;
const QUANT_GROUP_PAGE_SIZE = 20;

const LIST_DEFAULTS = { page: "1", q: "", group: "none" };

export default function PhysicalInventoryPage() {
  const perms = useAppPermissions("inventory");
  const queryClient = useQueryClient();
  /* Page, search and grouping, mirrored into the URL. `?q=` is also how the
     global scanner lands here on something specific (NAP-190). */
  const [list, setList] = useListState(LIST_DEFAULTS);
  const page = pageNumber(list.page);
  const search = list.q;
  const groupBy: GroupBy = GROUPS.some((g) => g.key === list.group)
    ? (list.group as GroupBy)
    : "none";
  const debouncedSearch = useDebouncedValue(search.trim(), 300);
  const narrow = useCallback(
    (patch: Partial<typeof LIST_DEFAULTS>) => setList({ ...patch, page: "1" }),
    [setList],
  );

  // The row a scan just landed on (NAP-190). Held by product rather than by
  // quant id: one product can sit on several shelves and the operator wants
  // to see all of them, not guess which row the scanner meant.
  const [scannedProductId, setScannedProductId] = useState<string | null>(null);
  const [scanOpen, setScanOpen] = useState(false);
  const [adjustTarget, setAdjustTarget] = useState<StockQuant | null>(null);
  const [relocateTarget, setRelocateTarget] = useState<StockQuant | null>(null);
  const [holdersTarget, setHoldersTarget] = useState<StockQuant | null>(null);

  /* Three questions, each asked of the server: the header's totals for every
   * matching row, and either a page of rows or a page of whole groups.
   *
   * This screen used to load every stock row in the tenant — page after page
   * — and filter, total and group them here, which took over a minute on a
   * warehouse with a thousand rows. `keepPreviousData` keeps what is on screen
   * while the next page or search is on its way, so the list updates in place
   * rather than blanking to a spinner. */
  const filter = { q: debouncedSearch || undefined };
  const summaryQuery = useQuery({
    queryKey: queryKeys.inventory.quantSummary(filter),
    queryFn: () => fetchStockQuantSummary(filter),
    placeholderData: keepPreviousData,
  });
  const flatParams = { ...filter, page, size: QUANT_PAGE_SIZE };
  const rowsQuery = useQuery({
    queryKey: queryKeys.inventory.quantPage(flatParams),
    queryFn: () => fetchStockQuantPage(flatParams),
    placeholderData: keepPreviousData,
    enabled: groupBy === "none",
  });
  const groupParams = {
    ...filter,
    by: groupBy === "location" ? ("location" as const) : ("product" as const),
    page,
    size: QUANT_GROUP_PAGE_SIZE,
  };
  const groupsQuery = useQuery({
    queryKey: queryKeys.inventory.quantGroups(groupParams),
    queryFn: () => fetchStockQuantGroups(groupParams),
    placeholderData: keepPreviousData,
    enabled: groupBy !== "none",
  });
  const locationsQuery = useQuery({
    queryKey: queryKeys.inventory.locations({ usage: "internal", includeShared: false }),
    queryFn: () => fetchStockLocations({ usage: "internal", includeShared: false }),
  });
  const locations: StockLocation[] = locationsQuery.data ?? [];

  const active = groupBy === "none" ? rowsQuery : groupsQuery;
  const loading = active.isPending;
  const loadError = active.error ?? summaryQuery.error;
  const error = loadError
    ? loadError instanceof Error
      ? loadError.message
      : "Failed to load on-hand stock."
    : null;

  const rows: StockQuant[] = useMemo(
    () => rowsQuery.data?.items ?? [],
    [rowsQuery.data],
  );
  const grouped = useMemo(
    () => (groupBy === "none" ? null : (groupsQuery.data?.items ?? [])),
    [groupBy, groupsQuery.data],
  );
  const onScreen = useMemo(
    () => (grouped ? grouped.flatMap((g) => g.rows) : rows),
    [grouped, rows],
  );
  const total = active.data?.total ?? 0;
  const pages = active.data?.pages ?? 1;
  const pageSize = groupBy === "none" ? QUANT_PAGE_SIZE : QUANT_GROUP_PAGE_SIZE;

  // A narrower search can leave fewer pages than the one we are on.
  useEffect(() => {
    if (active.data && !active.isPlaceholderData && page > Math.max(pages, 1)) {
      setList({ page: String(Math.max(pages, 1)) });
    }
  }, [active.data, active.isPlaceholderData, page, pages, setList]);

  // Page three opens at its first row, not where page two was left.
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    body.current?.scrollTo?.({ top: 0 });
  }, [page, groupBy]);

  // Adjust and relocate can prune a row or split it across two locations, so
  // re-ask the server rather than trying to patch the list in place. Every
  // quant query — rows, groups and the totals — is stale after either.
  function afterMutation() {
    setAdjustTarget(null);
    setRelocateTarget(null);
    void queryClient.invalidateQueries({ queryKey: ["inventory", "quants"] });
  }

  // Correcting counts is day-to-day operations, not warehouse configuration.
  const canEdit = perms.canUpdate;

  /** A scan here is a way to find a row, not a way to change one (NAP-190).
   *
   *  Filtering rather than jumping, because a product on four shelves has four
   *  rows and picking one for the operator would be a guess. Adjusting still
   *  goes through the same dialog a mouse would open, so every rule already
   *  written still applies.
   */
  async function onScan(result: ScanResult): Promise<string> {
    if (result.kind === "location") {
      narrow({ q: result.label });
      setScannedProductId(null);
      return `showing ${result.label}`;
    }

    const productId = result.product_id;
    if (!productId) throw new Error("That code names no product.");

    const name = result.product_name ?? result.label;
    narrow({ q: name });
    setScannedProductId(productId);

    // Say so rather than showing an empty table: nothing on hand is a real
    // answer, and it names the way to fix it. A receipt, not a count —
    // this screen only corrects rows that already exist. Asked of the
    // server, because the page on screen is not every shelf.
    const onHand = await fetchStockQuantPage({ productId, page: 1, size: 1 });
    if (onHand.total === 0) {
      return `${name} — none on hand. Receive some to put it on a shelf.`;
    }
    return `${name} — ${onHand.total} ${onHand.total === 1 ? "shelf" : "shelves"}`;
  }

  // The header speaks for every row the search matches, not this page.
  const totalOnHand = Number(summaryQuery.data?.quantity ?? 0);
  // Only worth saying when something is actually held — a permanent
  // "0 reserved" is noise on a system nobody reserves on (NAP-189).
  const totalReserved = Number(summaryQuery.data?.reserved_quantity ?? 0);

  // One row per batch: without the batch, two rows of the same product on the
  // same shelf look identical. Only shown when something here has one, so a
  // company that tracks nothing by batch keeps its narrower table.
  const showBatch = useMemo(() => onScreen.some((r) => r.lot_name), [onScreen]);
  const filtered = onScreen;

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3 shrink-0">
        <Breadcrumbs className="flex-1" trail={[INVENTORY_CRUMB]} current="Physical Inventory" />
        {summaryQuery.data && (
          <span className="text-xs text-muted-foreground">
            {formatQty(String(totalOnHand))} units on hand
            {totalReserved > 0 && (
              <>
                {" · "}
                {formatQty(String(totalReserved))} reserved
                {" · "}
                {formatQty(String(totalOnHand - totalReserved))} available
              </>
            )}
          </span>
        )}
      </div>

      <div ref={body} className="flex-1 overflow-auto">
        {error && (
          <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-card px-4 py-2.5">
          <div className="flex items-center gap-2">
            <div className="relative max-w-xs w-full">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
              <Input
                value={search}
                onChange={(e) => narrow({ q: e.target.value })}
                aria-label="Search stock"
                placeholder="Search products or shelves…"
                className="h-8 rounded-md border-transparent bg-muted/70 pl-8 text-sm focus:bg-card"
              />
            </div>
            {/* Folded away by default. Physical Inventory is mostly read
                with a mouse; the scanner is for the aisle, and a permanent
                scan box would take the focus every page load. Off entirely
                until there is hardware — see `inventory-ui-flags`. */}
            {SHOW_SCANNING && (
              <Button
                variant={scanOpen ? "default" : "outline"}
                size="sm"
                className="h-8 gap-1.5 text-xs"
                onClick={() => setScanOpen((open) => !open)}
                aria-pressed={scanOpen}
              >
                <ScanLine className="size-3.5" />
                Scan
              </Button>
            )}
            {/* Count Stock In is gone (NAP-214). Adjust is the one way to set
                a number on this screen.

                Worth knowing: Adjust works on a row that already exists
                (`adjust_quant` takes a quant id), so stock can no longer be
                counted in at a shelf the system shows as empty — it has to
                arrive on a receipt first. That is the normal way stock enters;
                it only bites on an opening balance. */}
          </div>

          <div className="flex items-center gap-0.5 rounded-md bg-muted p-0.5">
            {GROUPS.map((g) => (
              <button
                key={g.key}
                onClick={() => narrow({ group: g.key })}
                className={cn(
                  "rounded px-2.5 py-1 text-xs transition-colors",
                  groupBy === g.key
                    ? "bg-accent text-accent-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {g.label}
              </button>
            ))}
          </div>
        </div>

        {SHOW_SCANNING && scanOpen && (
          <div className="mb-4 max-w-2xl">
            <ScanBox
              onResolved={onScan}
              placeholder="Scan a product or a shelf…"
              hint="A scan filters this list. Adjusting still happens in the dialog."
            />
          </div>
        )}

        <div
          className={cn(
            "overflow-x-auto border-t border-border transition-opacity",
            active.isPlaceholderData && "opacity-60",
          )}
        >
          {loading ? (
            <div className="flex items-center justify-center py-16 text-muted-foreground">
              <Loader2 className="size-5 animate-spin" />
            </div>
          ) : filtered.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
              <Boxes className="size-10 text-primary/20" />
              <p className="text-sm font-medium text-foreground">
                {search ? `No results for "${search}"` : "No stock on hand yet."}
              </p>
              <p className="text-xs text-muted-foreground max-w-sm">
                {search
                  ? "Try a different product or shelf."
                  : "Only products with Track Inventory switched on appear here. Receive some stock to see it."}
              </p>
            </div>
          ) : grouped ? (
            <div className="divide-y divide-border">
              {/* Whole groups, a page of them at a time, with the server's
                  subtotal — a group never straddles two pages. */}
              {grouped.map((group) => (
                <div key={group.key}>
                  <div className="flex items-center justify-between gap-2 bg-muted/40 px-4 py-2">
                    <div className="flex items-center gap-2">
                      {groupBy === "product" ? (
                        <Package className="size-3.5 text-muted-foreground" />
                      ) : (
                        <MapPin className="size-3.5 text-muted-foreground" />
                      )}
                      <span className="text-xs font-semibold text-foreground">
                        {group.label}
                      </span>
                    </div>
                    <span className="text-xs tabular-nums text-muted-foreground">
                      {formatQty(group.quantity)}
                      {Number(group.reserved_quantity) > 0 && (
                        <>
                          {" · "}
                          {formatQty(group.available_quantity)} available
                        </>
                      )}
                    </span>
                  </div>
                  <table className="w-full text-sm">
                    <tbody>
                      <Rows
                        rows={group.rows}
                        showProduct={groupBy !== "product"}
                        showLocation={groupBy !== "location"}
                        showBatch={showBatch}
                        canEdit={canEdit}
                        highlightProductId={scannedProductId}
                        onAdjust={setAdjustTarget}
                        onRelocate={setRelocateTarget}
                        onShowHolders={setHoldersTarget}
                      />
                    </tbody>
                  </table>
                </div>
              ))}
            </div>
          ) : (
            <ListTable
              head={
                <>
                  <Th>Product</Th>
                  <Th>Shelf</Th>
                  {showBatch && <Th>Batch</Th>}
                  <Th align="right">On Hand</Th>
                  <Th align="right" title="Held for a confirmed delivery and not yet gone">Reserved</Th>
                  <Th align="right" title="On hand minus reserved — what a new delivery can take">Available</Th>
                  <Th />
                </>
              }
            >
                <Rows
                  rows={filtered}
                  showProduct
                  showLocation
                  showBatch={showBatch}
                  canEdit={canEdit}
                  highlightProductId={scannedProductId}
                  onAdjust={setAdjustTarget}
                  onRelocate={setRelocateTarget}
                  onShowHolders={setHoldersTarget}
                />
              </ListTable>
          )}
        </div>
      </div>
      {!loading && (
        <div className="flex shrink-0 items-center border-t border-border bg-card px-4 py-2.5">
          <Pager
            page={page}
            pages={pages}
            size={pageSize}
            total={total}
            busy={active.isFetching}
            onPage={(next) => setList({ page: String(next) })}
            noun={groupBy === "none" ? "stock rows" : groupBy === "product" ? "products" : "shelves"}
          />
        </div>
      )}


      <AdjustModal
        quant={adjustTarget}
        onClose={() => setAdjustTarget(null)}
        onDone={afterMutation}
      />
      <RelocateModal
        quant={relocateTarget}
        locations={locations}
        onClose={() => setRelocateTarget(null)}
        onDone={afterMutation}
      />
      {/* Keyed on the quant so each open starts clean. Clearing the rows in an
          effect instead would mean resetting state during render for a modal
          that is not even on screen — the remount says the same thing without
          the ceremony. */}
      <HoldersModal
        key={holdersTarget?.id ?? "none"}
        quant={holdersTarget}
        onClose={() => setHoldersTarget(null)}
      />
    </div>
  );
}
