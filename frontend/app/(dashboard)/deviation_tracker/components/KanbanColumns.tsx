"use client";

/**
 * Lightweight, read-only Kanban column view — "drag-free status viewing at
 * minimum" per the epic AC (drag-to-transition is explicitly a stretch, not
 * required). Shared by both the Deviations and CAPAs list pages: fetch the
 * full filtered result set client-side (via `fetchAllPages` below, since
 * `lib/deviation-tracker.ts` doesn't ship its own — it's off-limits to
 * extend this sprint), group by `state`, render one column per state in
 * `order`, each a simple card list. Clicking a card navigates to its detail
 * page; there are no drag handlers.
 */

import type { Page } from "@/lib/deviation-tracker";

// Backend caps `size` at 100 (fastapi-pagination default Params) — mirrors
// the identical helper in lib/hr.ts, lib/accounting.ts, lib/sop-tracker.ts.
export async function fetchAllPages<T>(
  fetcher: (page: number) => Promise<Page<T>>,
): Promise<T[]> {
  const first = await fetcher(1);
  const items = [...first.items];
  if (first.pages > 1) {
    const rest = await Promise.all(
      Array.from({ length: first.pages - 1 }, (_, i) => fetcher(i + 2)),
    );
    for (const p of rest) items.push(...p.items);
  }
  return items;
}

/** The cards in on-screen order — column by column, as `KanbanColumns` lays
 *  them out — so a card's record pager steps through the board as shown. */
export function kanbanOrder<T, S extends string>(
  items: T[],
  stateOf: (item: T) => S,
  order: readonly S[],
): T[] {
  return order.flatMap((state) => items.filter((item) => stateOf(item) === state));
}

function CardSkeleton() {
  return (
    <div className="rounded-lg border border-border bg-card p-3 animate-pulse flex flex-col gap-2">
      <div className="h-3 bg-muted rounded w-20" />
      <div className="h-2.5 bg-muted rounded w-full" />
    </div>
  );
}

export function KanbanColumns<T extends { id: string }, S extends string>({
  items,
  loading,
  stateOf,
  order,
  labels,
  onCardClick,
  renderCard,
}: {
  items: T[];
  loading: boolean;
  stateOf: (item: T) => S;
  order: readonly S[];
  labels: Record<S, string>;
  onCardClick: (item: T) => void;
  renderCard: (item: T) => React.ReactNode;
}) {
  const columns = order.map((state) => ({
    state,
    items: items.filter((item) => stateOf(item) === state),
  }));

  return (
    <div className="flex-1 overflow-auto p-4">
      <div className="flex gap-4 min-w-max">
        {columns.map((col) => (
          <div key={col.state} className="flex flex-col w-72 shrink-0">
            <div className="flex items-center justify-between px-1 pb-2">
              <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                {labels[col.state]}
              </h3>
              <span className="flex items-center justify-center min-w-5 h-5 px-1 rounded-full bg-muted text-[10px] font-medium text-muted-foreground">
                {loading ? "…" : col.items.length}
              </span>
            </div>
            <div className="flex flex-col gap-2 rounded-xl border border-border bg-muted/10 p-2 min-h-24">
              {loading
                ? Array.from({ length: 2 }).map((_, i) => <CardSkeleton key={i} />)
                : col.items.length === 0
                  ? <p className="px-2 py-3 text-xs text-muted-foreground">No items</p>
                  : col.items.map((item) => (
                      <div
                        key={item.id}
                        onClick={() => onCardClick(item)}
                        className="rounded-lg border border-border bg-card p-3 cursor-pointer hover:bg-muted/20 transition-colors"
                      >
                        {renderCard(item)}
                      </div>
                    ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
