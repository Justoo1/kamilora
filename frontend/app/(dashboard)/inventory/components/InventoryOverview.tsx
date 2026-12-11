"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Boxes,
  Truck,
  Send,
  MapPin,
  Loader2,
  AlertCircle,
  ArrowLeftRight,
  Clock,
  Layers,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import {
  fetchExpiringBatches,
  fetchOperationTypeOverview,
  fetchStockLocationPage,
  fetchStockQuantSummary,
  fetchTransferPage,
  type ExpiringBatchSummary,
  type OperationTypeOverview,
  type PickingTypeCode,
} from "@/lib/inventory";
import { cn } from "@/lib/utils";

type Stat = {
  key: string;
  label: string;
  value: string;
  hint: string;
  icon: LucideIcon;
  href: string;
};

/** Trim trailing zeros so 26.000000 reads as 26, but 2.5 stays 2.5. */
function formatQty(value: number): string {
  if (!Number.isFinite(value)) return "0";
  return String(Number(value.toFixed(6)));
}

/**
 * A handful of headline numbers is a KPI row of stat tiles, not a chart.
 *
 * Nothing here encodes data by hue, so the tiles wear text tokens only — a
 * coloured number would imply a series that doesn't exist. Values use the
 * font's proportional figures; tabular-nums is for columns that must align.
 */
function StatTile({ stat }: { stat: Stat }) {
  const router = useRouter();
  const Icon = stat.icon;
  return (
    <button
      onClick={() => router.push(stat.href)}
      className="flex flex-col gap-1 rounded-xl border border-border bg-card p-4 text-left transition-colors hover:bg-muted/40 focus:outline-none focus:ring-2 focus:ring-primary"
    >
      <span className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
        <Icon className="size-3.5" />
        {stat.label}
      </span>
      <span className="text-2xl font-semibold text-foreground">{stat.value}</span>
      <span className="text-xs text-muted-foreground">{stat.hint}</span>
    </button>
  );
}

/** Which transfer board an operation type's counts link through to.
 *
 *  Internal transfers used to have no board and so no link — a card with three
 *  numbers and nothing to click. They have had one since NAP-185, and the card
 *  had not caught up. */
const BOARD_FOR: Record<PickingTypeCode, string> = {
  incoming: "receipts",
  outgoing: "deliveries",
  internal: "internal-transfers",
};

/** How each board reads in a sentence — "Open every internal transfer". */
const BOARD_LABEL: Record<PickingTypeCode, string> = {
  incoming: "receipt",
  outgoing: "delivery",
  internal: "internal transfer",
};

const ICON_FOR: Record<PickingTypeCode, LucideIcon> = {
  incoming: Truck,
  outgoing: Send,
  internal: ArrowLeftRight,
};

/**
 * One card per operation type — the Odoo Inventory Overview (NAP-157).
 *
 * Process is the headline because it is the number you act on; late and
 * backorder are secondary and only earn emphasis when they are non-zero. A zero
 * is deliberately rendered muted rather than hidden, so the row of cards keeps
 * the same shape as work moves through it.
 */
function OperationTypeCard({ row }: { row: OperationTypeOverview }) {
  const router = useRouter();
  const board = BOARD_FOR[row.code];
  const Icon = ICON_FOR[row.code];

  /** Open this operation type's board, optionally narrowed further.
   *
   *  Every figure on the card is a question, and each one now has an answer:
   *  "three late" was a fact you could not act on without going and finding
   *  them yourself. */
  const open = (view?: "late" | "backorders") => {
    const params = new URLSearchParams({ picking_type_id: row.picking_type_id });
    if (view) params.set("view", view);
    router.push(`/inventory/${board}?${params.toString()}`);
  };

  /** What the board is called in a sentence, for the title's tooltip. */
  const copy = { plural: BOARD_LABEL[row.code] };

  /* A zero is not a link. There is nothing behind it, and a click that lands on
     an empty list teaches people the numbers lie. */
  const countClass = (count: number, emphasis: string) =>
    count > 0
      ? `flex items-center gap-1 rounded font-medium ${emphasis} underline decoration-dotted underline-offset-4 hover:opacity-80 focus:outline-none focus:ring-2 focus:ring-primary`
      : "flex items-center gap-1 text-muted-foreground";

  return (
    <div className="flex flex-col rounded-xl border border-border bg-card p-4">
      <span className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
        <Icon className="size-3.5" />
        {/* The widest view on the card, and the top of a hierarchy the figures
            below narrow: the whole board, then this type's open work, then the
            late or backordered part of it. Unfiltered on purpose — a warehouse
            can hold several types of one direction ("Receipts" and "Returns"
            are both incoming), and the question a title answers is "show me
            these transfers", not "show me this type's". */}
        <button
          onClick={() => router.push(`/inventory/${board}`)}
          title={`Open every ${copy.plural}`}
          className="rounded font-medium underline decoration-dotted underline-offset-4 hover:text-foreground focus:outline-none focus:ring-2 focus:ring-primary"
        >
          {row.name}
        </button>
        {row.warehouse_name && (
          <span className="text-muted-foreground/70">· {row.warehouse_name}</span>
        )}
      </span>

      <button
        onClick={() => open()}
        title={`Open every ${row.name} transfer still to process`}
        className="mt-1 w-fit text-left text-2xl font-semibold text-foreground transition-colors hover:text-primary focus:outline-none focus:ring-2 focus:ring-primary rounded"
      >
        {row.process_count}
      </button>
      <span className="text-xs text-muted-foreground">
        {row.process_count === 1 ? "transfer to process" : "transfers to process"}
      </span>

      <div className="mt-3 flex items-center gap-4 border-t border-border pt-2.5 text-xs">
        {row.late_count > 0 ? (
          <button
            onClick={() => open("late")}
            className={countClass(row.late_count, "text-destructive")}
            title="Show which ones are late"
          >
            <Clock className="size-3.5" />
            {row.late_count} late
          </button>
        ) : (
          <span className={countClass(0, "")}>
            <Clock className="size-3.5" />
            0 late
          </span>
        )}
        {row.backorder_count > 0 ? (
          <button
            onClick={() => open("backorders")}
            className={countClass(row.backorder_count, "text-foreground")}
            title="Show which ones are backorders"
          >
            <Layers className="size-3.5" />
            {row.backorder_count} backorder
            {row.backorder_count === 1 ? "" : "s"}
          </button>
        ) : (
          <span className={countClass(0, "")}>
            <Layers className="size-3.5" />
            0 backorders
          </span>
        )}
      </div>
    </div>
  );
}

/**
 * Batches running out of time (NAP-207).
 *
 * Expiry has always been recorded and flagged, but only for somebody already
 * looking at the batch register. Stock does not expire on the days people
 * happen to open that screen, so it is surfaced where they already are.
 *
 * The daily digest email answers the same question through the same endpoint,
 * so the two can never disagree — a card saying 4 beside an email that said 6
 * is worse than having neither.
 */
function ExpiringCard({ data }: { data: ExpiringBatchSummary }) {
  const router = useRouter();

  return (
    <div className="mt-6">
      <h2 className="mb-3 text-sm font-semibold text-foreground">
        Expiring stock
      </h2>
      <div
        className={cn(
          "rounded-xl border px-4 py-3.5",
          data.expired > 0 ? "border-destructive/40" : "border-border",
        )}
      >
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <span className="text-2xl font-semibold tabular-nums text-foreground">
            {data.total}
          </span>
          <span className="text-sm text-muted-foreground">
            {/* No "within N days" any more: with a horizon per category
                (NAP-208) there is no single number the card could honestly
                print, and "within 30 days" above a row flagged at 180 would
                be a lie the UI told on the API's behalf. */}
            {`${data.total === 1 ? "batch" : "batches"} nearing expiry`}
          </span>
          {/* Called out separately because it is a different job: something
              already out of date with stock on it needs a decision today. */}
          {data.expired > 0 && (
            <span className="text-sm font-medium text-destructive">
              · {data.expired} already expired
            </span>
          )}
        </div>

        <ul className="mt-3 space-y-1.5">
          {data.rows.map((row) => (
            <li key={row.lot_id} className="flex flex-wrap items-baseline gap-x-2 text-xs">
              <span className="font-medium text-foreground">
                {row.product_name}
              </span>
              <span className="font-mono text-muted-foreground">
                {row.lot_name}
              </span>
              <span className="tabular-nums text-muted-foreground">
                {formatQty(Number(row.quantity))}
              </span>
              <span
                className={cn(
                  "ml-auto",
                  row.expired ? "text-destructive" : "text-muted-foreground",
                )}
                title={`This category warns ${row.horizon_days} days ahead`}
              >
                {row.expired
                  ? `expired ${Math.abs(row.days_left)}d ago`
                  : `in ${row.days_left}d`}
              </span>
            </li>
          ))}
        </ul>

        {data.total > data.rows.length && (
          <p className="mt-2 text-xs text-muted-foreground">
            and {data.total - data.rows.length} more
          </p>
        )}

        <button
          type="button"
          // `expiring=1` is a flag, not a window: the register applies each
          // batch's own category horizon, which is the only way it shows the
          // same set this card just counted.
          onClick={() => router.push("/inventory/lots?expiring=1")}
          className="mt-3 text-xs font-medium text-primary underline-offset-2 hover:underline"
        >
          Open the batch register
        </button>
      </div>
    </div>
  );
}

export function InventoryOverview() {
  const [stats, setStats] = useState<Stat[] | null>(null);
  const [operationTypes, setOperationTypes] = useState<
    OperationTypeOverview[] | null
  >(null);
  const [error, setError] = useState<string | null>(null);
  const [expiring, setExpiring] = useState<ExpiringBatchSummary | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setError(null);
      try {
        /* Four counts, each asked of the server as a count.
         *
         * This used to download every stock row, every receipt and every
         * delivery the tenant had — fifty-odd requests and thousands of rows
         * on a real-sized warehouse, over a minute before the landing page
         * drew — only to add them up here. Each tile now asks for one row of
         * the list it links to and reads `total`, so the figure is by
         * construction the same set the list opens on. */
        const [quants, receipts, deliveries, locations, byType] =
          await Promise.all([
            fetchStockQuantSummary({}),
            fetchTransferPage("receipts", { view: "open", page: 1, size: 1 }),
            fetchTransferPage("deliveries", { view: "open", page: 1, size: 1 }),
            fetchStockLocationPage({ usage: "internal", page: 1, size: 1 }),
            fetchOperationTypeOverview(),
          ]);
        if (cancelled) return;

        setOperationTypes(byType);

        /* Separately, and deliberately not in the Promise.all above: a tenant
           tracking nothing by batch has no use for this, and a failure here
           must not take the whole overview down with it. */
        try {
          const soon = await fetchExpiringBatches({ limit: 4 });
          if (!cancelled) setExpiring(soon);
        } catch {
          // Silent. The card simply does not appear.
        }

        const onHand = Number(quants.quantity);
        const openReceipts = receipts.total;
        const openDeliveries = deliveries.total;
        const locationCount = locations.total;
        setStats([
          {
            key: "on-hand",
            label: "On Hand",
            value: formatQty(onHand),
            hint: `across ${locationCount} ${locationCount === 1 ? "shelf" : "shelves"}`,
            icon: Boxes,
            href: "/inventory/physical-inventory",
          },
          {
            key: "receipts",
            label: "To Receive",
            value: String(openReceipts),
            hint: openReceipts === 1 ? "open receipt" : "open receipts",
            icon: Truck,
            href: "/inventory/receipts?view=open",
          },
          {
            key: "deliveries",
            label: "To Deliver",
            value: String(openDeliveries),
            hint: openDeliveries === 1 ? "open delivery" : "open deliveries",
            icon: Send,
            href: "/inventory/deliveries?view=open",
          },
          {
            key: "locations",
            label: "Shelves",
            value: String(locationCount),
            hint: "where stock is kept",
            icon: MapPin,
            href: "/inventory/config/locations",
          },
        ]);
      } catch (err) {
        if (!cancelled)
          setError(
            err instanceof Error ? err.message : "Failed to load inventory stats.",
          );
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  if (error) {
    return (
      <div className="mx-6 mt-5 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        <AlertCircle className="size-4 shrink-0" />
        {error}
      </div>
    );
  }

  if (!stats) {
    return (
      <div className="flex items-center justify-center py-24 text-muted-foreground">
        <Loader2 className="size-5 animate-spin" />
      </div>
    );
  }

  return (
    <div className="px-6 py-5">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {stats.map((stat) => (
          <StatTile key={stat.key} stat={stat} />
        ))}
      </div>

      {/* Only when there is something to say. A card reading "0 batches
          expiring" every day is a permanent reassurance nobody reads, and it
          would sit there on every tenant that tracks nothing by batch. */}
      {expiring !== null && expiring.total > 0 && (
        <ExpiringCard data={expiring} />
      )}

      {/* Operation types (NAP-157). An empty array is a real state — a tenant
          whose warehouse has no operation types yet — and says so rather than
          rendering an unexplained gap. */}
      {operationTypes !== null && (
        <div className="mt-6">
          <h2 className="mb-3 text-sm font-semibold text-foreground">
            Operations
          </h2>
          {operationTypes.length === 0 ? (
            <p className="rounded-xl border border-border px-4 py-6 text-center text-xs text-muted-foreground">
              No operation types yet. Creating a warehouse sets up its receipt
              and delivery types.
            </p>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {operationTypes.map((row) => (
                <OperationTypeCard key={row.picking_type_id} row={row} />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
