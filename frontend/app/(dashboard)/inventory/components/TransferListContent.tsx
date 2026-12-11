"use client";

import { useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertCircle, Loader2, Truck, Plus, X } from "lucide-react";
import {
  EmptyState,
  FilterInput,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { cn } from "@/lib/utils";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { queryKeys } from "@/lib/query-keys";
import { pageNumber, useDebouncedValue, useListState } from "@/lib/use-list-state";
import {
  fetchPickingTypes,
  fetchTransferPage,
  PICKING_STATE_LABELS,
  type PickingState,
  type StockPickingListItem,
  type TransferKind,
  type TransferView,
} from "@/lib/inventory";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

/** Rows per page. Fifty fills a laptop screen without scrolling far. */
export const TRANSFER_PAGE_SIZE = 50;

const LIST_DEFAULTS = { page: "1", q: "", filter: "all" };

/** The All / Draft / Done chips, as the states the server filters on. Draft
 *  includes confirmed: both are work still on someone's desk. */
const FILTER_STATES: Record<string, PickingState[] | undefined> = {
  all: undefined,
  draft: ["draft", "confirmed"],
  done: ["done"],
};

const VIEWS: TransferView[] = ["open", "late", "backorders"];

/** Everything that differs between the two boards, in one place. */
const COPY: Record<
  TransferKind,
  {
    heading: string;
    partyColumn: string;
    locationColumn: string;
    newLabel: string;
    emptyTitle: string;
    emptyHint: string;
    /** The operation-type code this board needs to exist before New can do
     *  anything. A fresh tenant is seeded with incoming and outgoing only, so
     *  the internal board is the one that routinely has none. */
    typeCode: string;
  }
> = {
  receipts: {
    heading: "Receipts",
    partyColumn: "From",
    locationColumn: "Destination",
    newLabel: "New Receipt",
    emptyTitle: "No receipts yet.",
    emptyHint: "Create one to record stock arriving from a vendor.",
    typeCode: "incoming",
  },
  deliveries: {
    heading: "Deliveries",
    partyColumn: "To",
    locationColumn: "Source",
    newLabel: "New Delivery",
    emptyTitle: "No deliveries yet.",
    emptyHint: "Create one to record stock going out to a customer.",
    typeCode: "outgoing",
  },
  "internal-transfers": {
    heading: "Internal Transfers",
    partyColumn: "Contact",
    // Both ends are ours here, so naming one column "Source" or "Destination"
    // would be arbitrary — the board shows the whole hop instead.
    locationColumn: "From → To",
    newLabel: "New Transfer",
    emptyTitle: "No internal transfers yet.",
    emptyHint: "Create one to move stock between your own shelves.",
    typeCode: "internal",
  },
};

type Filter = "all" | "draft" | "done";



const STATE_STYLES: Record<PickingState, string> = {
  draft: "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  confirmed: "bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300",
  // On the van: owned, real, and not on either shelf (NAP-188).
  in_transit:
    "bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300",
  done: "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300",
  cancel: "bg-muted text-muted-foreground",
};

/* One set of names for all three boards (NAP-214). It used to vary by
   direction only so that `draft` could read "To Ship" / "To Receive" / "To
   Process"; now every badge names its state, so there is nothing left to
   vary. Shared from lib/inventory.ts. */
const STATE_LABELS = PICKING_STATE_LABELS;

function formatDate(value: string | null): string {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleDateString();
}

/** Late = still open and scheduled before today. Drives the red date. */
function isLate(row: StockPickingListItem): boolean {
  if (row.state === "done" || row.state === "cancel") return false;
  if (!row.scheduled_date) return false;
  const scheduled = new Date(row.scheduled_date);
  if (Number.isNaN(scheduled.getTime())) return false;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return scheduled < today;
}

export function TransferListContent({ kind }: { kind: TransferKind }) {
  const router = useRouter();
  const perms = useAppPermissions("inventory");
  const copy = COPY[kind];
  const filters: { key: Filter; label: string }[] = [
    { key: "all", label: "All" },
    { key: "draft", label: "Draft" },
    { key: "done", label: "Done" },
  ];
  const labels = STATE_LABELS;
  /* The page, the search and the chip live in the URL as well as in state, so
     coming back from a document lands on the same page of the same filter. */
  const [list, setList] = useListState(LIST_DEFAULTS);
  const page = pageNumber(list.page);
  const search = list.q;
  const filter = (list.filter in FILTER_STATES ? list.filter : "all") as Filter;
  const debouncedSearch = useDebouncedValue(search.trim(), 300);

  // Operation-type narrowing arrives in the URL, because it comes from the
  // Overview cards linking in (NAP-157) — and being in the URL is what makes
  // that link shareable and survive a refresh. Server-side so it survives
  // paging, which a client-side filter would not.
  const searchParams = useSearchParams();
  const pickingTypeId = searchParams.get("picking_type_id");
  /* A narrower cut of the same board, arrived at from an Overview card.
   *
   *  The counts there were a dead end: a card could tell you three transfers
   *  were late and give you no way to see which three. Read from the URL rather
   *  than held in state so the view is linkable and survives a refresh — the
   *  whole point is that someone can be sent one. */
  const rawView = searchParams.get("view");
  const view = VIEWS.includes(rawView as TransferView)
    ? (rawView as TransferView)
    : null;

  /* One page, asked of the server with every filter the board shows.
   *
   *  It used to fetch every transfer the tenant had ever raised — page after
   *  page of a hundred — and filter them here, so the board took longer to open
   *  every month. `keepPreviousData` holds the current rows on screen while the
   *  next page or filter is on its way: the board never blanks to a spinner
   *  between pages, it just updates. */
  const params = {
    page,
    size: TRANSFER_PAGE_SIZE,
    q: debouncedSearch || undefined,
    states: FILTER_STATES[filter],
    view: view ?? undefined,
    picking_type_id: pickingTypeId ?? undefined,
  };
  const query = useQuery({
    queryKey: queryKeys.inventory.transfers(kind, params),
    queryFn: () => fetchTransferPage(kind, params),
    placeholderData: keepPreviousData,
  });
  const rows: StockPickingListItem[] = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const pages = query.data?.pages ?? 1;
  // Only the very first load has nothing to show. After that the old rows
  // stay up while the next ones load.
  const loading = query.isPending;
  const error = query.error
    ? query.error instanceof Error
      ? query.error.message
      : `Failed to load ${copy.heading.toLowerCase()}.`
    : null;

  // A narrower filter can leave the board with fewer pages than the one we
  // are on; step back to the last real page rather than show an empty one.
  useEffect(() => {
    if (query.data && !query.isPlaceholderData && page > Math.max(pages, 1)) {
      setList({ page: String(Math.max(pages, 1)) });
    }
  }, [query.data, query.isPlaceholderData, page, pages, setList]);

  // Leaving a page for another filter starts at its first page.
  const narrow = (patch: Partial<typeof LIST_DEFAULTS>) =>
    setList({ ...patch, page: "1" });

  /* The operation types, asked for only when something needs them: to label
   * the chip when the board is narrowed to one, or to explain an empty board.
   *
   * An empty board has two quite different causes and only ever gave one
   * answer. "Create one to move stock between your own locations" is useless
   * advice on a fresh tenant: the seed creates incoming and outgoing operation
   * types and no internal one, so New Transfer opens a form whose Operation
   * Type dropdown has nothing in it and the trail ends there. A board with
   * rows and no chip pays nothing for this. */
  const typesQuery = useQuery({
    queryKey: queryKeys.inventory.pickingTypes(),
    queryFn: () => fetchPickingTypes(),
    enabled: Boolean(pickingTypeId) || (!loading && rows.length === 0),
  });
  // A failed lookup says nothing rather than blaming a missing type, and the
  // chip falls back to generic wording — the list itself is still correct.
  const pickingTypeName = pickingTypeId
    ? (typesQuery.data?.find((t) => t.id === pickingTypeId)?.name ?? null)
    : null;
  /* Whether this direction has an operation type at all. Null while unknown,
     so an empty board never flashes the wrong reason for being empty. */
  const hasType = typesQuery.data
    ? typesQuery.data.some((t) => t.code === copy.typeCode)
    : null;

  return (
    <ListPage
      crumbs={[INVENTORY_CRUMB]}
      title={copy.heading}
      actions={
        perms.canCreate && (
          /* Carry the board's operation type onto the new document (NAP-214).
             The form shows Operation Type read-only, so it has to arrive with
             the one the operator was already looking at — otherwise a filtered
             board would silently raise a transfer for a different type. */
          <PrimaryButton
            onClick={() =>
              router.push(
                pickingTypeId
                  ? `/inventory/${kind}/new?picking_type_id=${pickingTypeId}`
                  : `/inventory/${kind}/new`,
              )
            }
          >
            <Plus className="size-3.5" />
            {copy.newLabel}
          </PrimaryButton>
        )
      }
      filters={
        <>
          {/* One box (NAP-216). There used to be a partner picker beside this
              one, which rendered its own "Search vendors…" input — two search
              boxes side by side, and the second answered a question this one
              already covers: the predicate above matches `partner_name` along
              with the reference and the source document. */}
          <FilterInput
            value={search}
            onChange={(e) => narrow({ q: e.target.value })}
            aria-label="Search transfers"
            placeholder="Search reference, PO, source or partner…"
            className="sm:w-72"
          />
          {/* A board silently missing most of its rows reads as a bug, so the
              operation-type filter is shown and can be cleared here. */}
          {pickingTypeId && (
            <button
              onClick={() =>
                router.push(
                  view
                    ? `/inventory/${kind}?view=${view}`
                    : `/inventory/${kind}`,
                )
              }
              className="flex h-8 shrink-0 items-center gap-1.5 rounded-md bg-foreground px-2.5 text-[13px] font-medium text-background"
              title="Show all operation types"
            >
              {pickingTypeName ?? "Filtered by operation type"}
              <X className="size-3" />
            </button>
          )}
          {/* Its own chip, cleared on its own. Arriving from an Overview card
              usually narrows twice — this operation type, and only the late
              ones — and folding both into one chip would make dropping either
              mean dropping both. */}
          {view && (
            <button
              onClick={() =>
                router.push(
                  pickingTypeId
                    ? `/inventory/${kind}?picking_type_id=${pickingTypeId}`
                    : `/inventory/${kind}`,
                )
              }
              className="flex h-8 shrink-0 items-center gap-1.5 rounded-md bg-foreground px-2.5 text-[13px] font-medium text-background"
              title="Show everything, not just this"
            >
              {view === "late"
                ? "Late"
                : view === "backorders"
                  ? "Backorders"
                  : "Still to process"}
              <X className="size-3" />
            </button>
          )}
          <div className="ml-auto flex items-center gap-0.5 rounded-md bg-muted p-0.5">
            {filters.map((f) => (
              <button
                key={f.key}
                onClick={() => narrow({ filter: f.key })}
                className={cn(
                  "rounded px-2.5 py-1 text-xs transition-colors",
                  filter === f.key
                    ? "bg-card font-medium text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {f.label}
              </button>
            ))}
          </div>
        </>
      }
      footer={
        !loading && (
          <Pager
            page={page}
            pages={pages}
            size={TRANSFER_PAGE_SIZE}
            total={total}
            busy={query.isFetching}
            onPage={(next) => setList({ page: String(next) })}
            noun={copy.heading.toLowerCase()}
          />
        )
      }
      scrollKey={page}
    >
      {error && (
        <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {error}
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-20 text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : rows.length === 0 ? (
        <EmptyState
          icon={<Truck className="size-8 text-muted-foreground/40" />}
          title={
            search || filter !== "all"
              ? "Nothing matches this view."
              : hasType === false
                ? `No ${copy.heading.toLowerCase()} operation type yet.`
                : copy.emptyTitle
          }
          hint={
            hasType === false && !search && filter === "all" ? (
              <>
                A transfer is raised against an operation type, and this
                warehouse has none for this direction yet — so there would be
                nothing to pick.{" "}
                <Link
                  href="/inventory/config/operation-types"
                  className="font-medium text-primary underline-offset-2 hover:underline"
                >
                  Create one under Operation Types
                </Link>
                , then come back.
              </>
            ) : (
              copy.emptyHint
            )
          }
        />
      ) : (
        /* Dimmed, not replaced, while the next page loads: the rows stay
           readable and the list never jumps. */
        <div
          className={cn(
            "transition-opacity",
            query.isPlaceholderData && "opacity-60",
          )}
        >
        <ListTable
          head={
            <>
              <Th>Reference</Th>
              <Th>{copy.partyColumn}</Th>
              <Th>{copy.locationColumn}</Th>
              <Th>Scheduled</Th>
              <Th>Status</Th>
            </>
          }
        >
                {rows.map((row) => (
                  <Tr
                    key={row.id}
                    onClick={() => router.push(`/inventory/${kind}/${row.id}`)}
                  >
                    <td className="px-4 py-2.5">
                      <div className="flex items-center gap-2">
                        <span className="font-medium text-foreground">
                          {row.name}
                        </span>
                        {/* The order a receipt was raised from, on the same
                            line as its reference: a link, not typed text, so
                            unlike the source document it is always right. */}
                        {row.purchase_order_name && (
                          <span
                            className="font-mono text-xs text-muted-foreground"
                            title="Purchase order"
                          >
                            {row.purchase_order_name}
                          </span>
                        )}
                        {row.backorder_id && (
                          <span
                            className="rounded-md bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                            title="Created for the shortfall on an earlier receipt"
                          >
                            Backorder
                          </span>
                        )}
                      </div>
                      {/* The source document is deliberately absent here
                          (NAP-214). It is free text a person typed, it is on
                          the document itself, and a second line under every
                          reference made the list twice as tall to carry
                          something almost nobody scans a board for. Still
                          searchable — the filter below reads it. */}
                    </td>
                    <Td className="text-muted-foreground">
                      {/* An issue has no partner: it is for a study or a
                          room (NAP-213), so the row names that instead. */}
                      {row.partner_name ?? row.issued_for ?? "—"}
                    </Td>
                    <Td className="text-muted-foreground">
                      {/* Show the end that is ours. An internal transfer has
                          two, so it shows the hop rather than picking one. */}
                      {kind === "internal-transfers"
                        ? `${row.location_name ?? "—"} → ${row.location_dest_name ?? "—"}`
                        : ((kind === "deliveries"
                            ? row.location_name
                            : row.location_dest_name) ?? "—")}
                    </Td>
                    <Td
                      className={cn(
                        isLate(row)
                          ? "font-medium text-destructive"
                          : "text-muted-foreground",
                      )}
                    >
                      {formatDate(row.scheduled_date)}
                    </Td>
                    <Td>
                      <span
                        className={cn(
                          "rounded-md px-1.5 py-0.5 text-xs font-medium",
                          STATE_STYLES[row.state],
                        )}
                      >
                        {labels[row.state]}
                      </span>
                    </Td>
                  </Tr>
                ))}
        </ListTable>
        </div>
      )}
    </ListPage>
  );
}
