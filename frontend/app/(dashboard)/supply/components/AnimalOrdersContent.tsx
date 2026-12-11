"use client";

/**
 * Animal Ordering — Odoo's `study.animal_order` board, worked in Kamilora again
 * (Nii, 2026-10-11: "i would want animal orders to be creatable in Kamilora, the
 * way Odoo did it").
 *
 * Opens on a board with Odoo's seven status columns, as Odoo's Animal Ordering
 * menu opened on its kanban; List shows the same orders as a table. Odoo
 * raised orders from the study's Animal Order tab; here New Animal Order asks
 * for the study first (decision A1), so the Projects page is untouched.
 * A card or a row opens the order; the request number on a card opens the
 * item request behind it.
 */

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { LayoutGrid, List as ListIcon, Plus, Rabbit } from "lucide-react";
import {
  FilterInput,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import { useSettings } from "@/context/settings-context";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";
import {
  ANIMAL_ORDER_STATE_TONES,
  animalCounts,
  fetchAnimalOrderCounts,
  fetchAnimalOrders,
  type AnimalOrder,
  type AnimalOrderListParams,
} from "@/lib/supply-ordering";

const PAGE_SIZES = [25, 50, 100];
const BOARD_PAGE = 20;
const CRUMBS = [{ label: "Supply Ordering", href: "/supply/requests?view=board" }];
const STRETCH =
  "after:absolute after:inset-0 after:rounded-md after:content-[''] focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-primary";

type View = "board" | "list";
const FILTER_DEFAULTS = { q: "", view: "board" as View, page: 1 };

function characteristics(o: AnimalOrder): string {
  return [o.male_characteristics.join("; "), o.female_characteristics.join("; ")]
    .filter(Boolean)
    .join(" / ");
}

function orderLabel(o: AnimalOrder): string {
  return o.study_number ?? o.study_title ?? "Animal order";
}

export function AnimalOrdersContent() {
  const router = useRouter();
  const { formatDate } = useSettings();
  const perms = useAppPermissions("supply_ordering");
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const [size, setSize] = useState(PAGE_SIZES[0]);
  const view: View = filters.view === "list" ? "list" : "board";
  const q = filters.q || undefined;
  const listParams: AnimalOrderListParams = { q, page: filters.page, size };

  const { data: page, isLoading, isError, isFetching } = useQuery({
    queryKey: queryKeys.supplyOrdering.animalOrders(listParams),
    queryFn: () => fetchAnimalOrders(listParams),
    enabled: view === "list",
  });
  const rows = page?.items ?? [];

  return (
    <ListPage
      title="Animal Ordering"
      crumbs={CRUMBS}
      scrollKey={filters.page}
      actions={
        perms.canCreate && (
          <PrimaryButton onClick={() => router.push("/supply/animal-orders/new")}>
            <Plus className="h-3.5 w-3.5" />
            New Animal Order
          </PrimaryButton>
        )
      }
      filters={
        <>
          <FilterInput
            placeholder="Study, species, strain or request…"
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
            aria-label="Search"
          />
          {filters.q !== "" && (
            // Clears the search only: the hook's reset() also drops `view`,
            // which sent a reader on the list back to the board.
            <button
              onClick={() => setFilters({ q: "", page: 1 })}
              className="text-xs text-muted-foreground hover:text-foreground"
            >
              Clear
            </button>
          )}
          <div role="tablist" aria-label="View" className="ml-auto flex rounded-md border border-border">
            <button
              role="tab"
              aria-selected={view === "list"}
              onClick={() => setFilters({ view: "list", page: 1 })}
              className={cn(
                "flex h-7 items-center gap-1 px-2 text-xs",
                view === "list" ? "bg-muted text-foreground" : "text-muted-foreground",
              )}
            >
              <ListIcon className="h-3.5 w-3.5" /> List
            </button>
            <button
              role="tab"
              aria-selected={view === "board"}
              onClick={() => setFilters({ view: "board", page: 1 })}
              className={cn(
                "flex h-7 items-center gap-1 px-2 text-xs",
                view === "board" ? "bg-muted text-foreground" : "text-muted-foreground",
              )}
            >
              <LayoutGrid className="h-3.5 w-3.5" /> Board
            </button>
          </div>
        </>
      }
      footer={
        view === "list" &&
        !isLoading &&
        page && (
          <Pager
            page={filters.page}
            pages={page.pages}
            size={size}
            total={page.total}
            busy={isFetching}
            onPage={(next) => setFilters({ page: next })}
            sizes={PAGE_SIZES}
            onSize={(next) => {
              setSize(next);
              setFilters({ page: 1 });
            }}
            noun="orders"
          />
        )
      }
    >
      {view === "board" ? (
        <AnimalBoard q={q} formatDate={formatDate} />
      ) : isLoading ? (
        <div className="p-6 text-sm text-muted-foreground">Loading…</div>
      ) : isError ? (
        <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
          Could not load the animal orders.
        </div>
      ) : rows.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-2 py-16 text-center">
          <Rabbit className="h-6 w-6 text-muted-foreground" />
          <p className="text-sm text-muted-foreground">
            {filters.q ? "No animal order matches." : "No animal orders yet."}
          </p>
        </div>
      ) : (
        <ListTable
          head={
            <>
              <Th>Study</Th>
              <Th>Species / strain</Th>
              <Th>Animals</Th>
              <Th>Characteristics</Th>
              <Th>Needed</Th>
              <Th>Request</Th>
              <Th>Room</Th>
              <Th>Status</Th>
              <Th>Director</Th>
            </>
          }
        >
          {rows.map((o) => (
            <Tr key={o.id} onClick={() => router.push(`/supply/animal-orders/${o.id}`)}>
              <Td>
                <Link
                  href={`/supply/animal-orders/${o.id}`}
                  onClick={(e) => e.stopPropagation()}
                  className="font-mono text-xs text-primary hover:underline"
                >
                  {orderLabel(o)}
                </Link>
                {o.is_glp && <StatusPill tone="info">GLP</StatusPill>}
              </Td>
              <Td>
                {o.species_label ?? "—"}
                {o.strain_label && <span className="text-muted-foreground"> · {o.strain_label}</span>}
              </Td>
              <Td>{animalCounts(o.male_count, o.female_count)}</Td>
              <Td>
                <span className="text-xs text-muted-foreground">{characteristics(o) || "—"}</span>
              </Td>
              <Td>
                <span className="text-xs text-muted-foreground">{formatDate(o.date_needed)}</span>
              </Td>
              <Td>
                <RequestRef order={o} />
              </Td>
              <Td><span className="text-xs text-muted-foreground">{o.room_name ?? "—"}</span></Td>
              <Td>
                <StatusPill tone={ANIMAL_ORDER_STATE_TONES[o.state]}>{o.status_label}</StatusPill>
              </Td>
              <Td><span className="text-xs text-muted-foreground">{o.study_director_name ?? "—"}</span></Td>
            </Tr>
          ))}
        </ListTable>
      )}
    </ListPage>
  );
}

/** The item request behind an order. `raised` keeps it clickable above a
 *  card's stretched order link. */
function RequestRef({ order, raised = false }: { order: AnimalOrder; raised?: boolean }) {
  return order.item_request_id ? (
    <Link
      href={`/supply/requests/${order.item_request_id}`}
      onClick={(e) => e.stopPropagation()}
      className={cn("font-mono text-xs text-primary hover:underline", raised && "relative z-10")}
    >
      {order.item_request_name ?? "request"}
    </Link>
  ) : (
    <span className="text-xs text-muted-foreground">{order.request_number ?? "—"}</span>
  );
}

// ── Board ─────────────────────────────────────────────────────────────────────

function AnimalBoard({ q, formatDate }: { q?: string; formatDate: (iso: string) => string }) {
  const { data: summary, isLoading, isError } = useQuery({
    queryKey: queryKeys.supplyOrdering.animalOrderCounts({ q }),
    queryFn: () => fetchAnimalOrderCounts({ q }),
  });
  if (isLoading) return <div className="p-6 text-sm text-muted-foreground">Loading…</div>;
  if (isError || !summary) {
    return (
      <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
        Could not load the animal orders.
      </div>
    );
  }
  return (
    <div className="flex h-full min-w-max gap-3 p-3">
      {summary.columns.map((column) => (
        <AnimalColumn
          key={column.state}
          state={column.state}
          label={column.label}
          total={column.count}
          q={q}
          formatDate={formatDate}
        />
      ))}
    </div>
  );
}

function AnimalColumn({
  state,
  label,
  total,
  q,
  formatDate,
}: {
  state: string;
  label: string;
  total: number;
  q?: string;
  formatDate: (iso: string) => string;
}) {
  // Grows the page rather than turning it, so the column stays one query
  // and the cards keep their order — the same pattern as Supply Ordering.
  const [shown, setShown] = useState(BOARD_PAGE);
  const params: AnimalOrderListParams = { q, state: [state], page: 1, size: shown };
  const { data: page, isLoading, isFetching } = useQuery({
    queryKey: queryKeys.supplyOrdering.animalOrders(params),
    queryFn: () => fetchAnimalOrders(params),
    enabled: total > 0,
  });
  const rows = page?.items ?? [];
  const remaining = total - rows.length;

  return (
    <section
      aria-label={label}
      className="flex w-64 shrink-0 flex-col rounded-md border border-border bg-muted/30"
    >
      <header className="flex items-center justify-between gap-2 border-b border-border px-3 py-2">
        <h2 className="text-xs font-semibold text-foreground">{label}</h2>
        <span className="rounded-full bg-muted px-2 text-[11px] text-muted-foreground">{total}</span>
      </header>
      <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-auto p-2">
        {total === 0 ? (
          <p className="p-2 text-xs text-muted-foreground">None</p>
        ) : isLoading ? (
          <p className="p-2 text-xs text-muted-foreground">Loading…</p>
        ) : (
          rows.map((o) => <AnimalCard key={o.id} order={o} formatDate={formatDate} />)
        )}
        {remaining > 0 && !isLoading && (
          <button
            onClick={() => setShown((n) => n + BOARD_PAGE)}
            disabled={isFetching}
            className="mt-1 rounded-md border border-border bg-card px-2 py-1 text-xs text-muted-foreground hover:text-foreground disabled:opacity-60"
          >
            Show {Math.min(BOARD_PAGE, remaining)} more
          </button>
        )}
      </div>
    </section>
  );
}

function AnimalCard({
  order,
  formatDate,
}: {
  order: AnimalOrder;
  formatDate: (iso: string) => string;
}) {
  const traits = characteristics(order);
  return (
    // The whole card opens the order (its study link's ::after covers it);
    // the request number sits above that layer and opens the request.
    <article className="relative rounded-md border border-border bg-card p-2.5 text-xs shadow-sm transition-colors hover:border-primary/60">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-1">
          <Link
            href={`/supply/animal-orders/${order.id}`}
            className={cn("font-mono text-xs text-primary hover:underline", STRETCH)}
          >
            {orderLabel(order)}
          </Link>
          {order.is_glp && <StatusPill tone="info">GLP</StatusPill>}
        </span>
        <span className="text-muted-foreground">{formatDate(order.date_needed)}</span>
      </div>
      <p className="mt-1 font-medium text-foreground">
        {order.species_label ?? "—"}
        {order.strain_label && (
          <span className="font-normal text-muted-foreground"> · {order.strain_label}</span>
        )}
      </p>
      <p className="text-foreground">{animalCounts(order.male_count, order.female_count)}</p>
      {traits && <p className="text-muted-foreground">{traits}</p>}
      <div className="mt-1 flex items-center justify-between gap-2 text-muted-foreground">
        <span className="truncate">{order.study_director_name ?? "—"}</span>
        <RequestRef order={order} raised />
      </div>
    </article>
  );
}
