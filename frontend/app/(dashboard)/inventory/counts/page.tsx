"use client";

import { useEffect, useRef, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertCircle, ClipboardList, Loader2, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/shared/Modal";
import { cn } from "@/lib/utils";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { queryKeys } from "@/lib/query-keys";
import { pageNumber, useListState } from "@/lib/use-list-state";
import {
  Breadcrumbs,
  ListTable,
  Pager,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import {
  createStockCount,
  fetchStockCounts,
  fetchStockLocations,
  type StockCountListItem,
  type StockCountState,
  type StockLocation,
} from "@/lib/inventory";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

const STATE_LABELS: Record<StockCountState, string> = {
  draft: "In progress",
  done: "Applied",
  cancel: "Cancelled",
};

const STATE_STYLES: Record<StockCountState, string> = {
  draft: "bg-amber-500/10 text-amber-600 dark:text-amber-400",
  done: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
  cancel: "bg-muted text-muted-foreground",
};

const inputCls =
  "w-full rounded-lg border border-border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary";

function formatDate(value: string | null): string {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleString();
}

/** Mounted only while open, so its state starts fresh each time and there is
 *  no reset effect to keep in step with the open flag. */
function NewCountModal({
  locations,
  onClose,
}: {
  locations: StockLocation[];
  onClose: () => void;
}) {
  const router = useRouter();
  const [locationId, setLocationId] = useState("");
  const [addAll, setAddAll] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    if (!locationId) return;
    setSubmitting(true);
    setError(null);
    try {
      const count = await createStockCount({
        locationId,
        addAllProducts: addAll,
      });
      router.push(`/inventory/counts/${count.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to open the count.");
      setSubmitting(false);
    }
  }

  return (
    <Modal open onClose={onClose} title="New Stock Count">
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}

        <div className="space-y-1.5">
          <label
            htmlFor="count-location"
            className="text-xs font-medium text-muted-foreground"
          >
            Shelf
          </label>
          <select
            id="count-location"
            className={inputCls}
            value={locationId}
            onChange={(e) => setLocationId(e.target.value)}
          >
            <option value="">Choose a shelf…</option>
            {locations
              .filter((l) => l.usage === "internal")
              .map((l) => (
                <option key={l.id} value={l.id}>
                  {l.complete_name}
                </option>
              ))}
          </select>
        </div>

        <label className="flex items-start gap-2.5 text-sm">
          <input
            type="checkbox"
            checked={addAll}
            onChange={(e) => setAddAll(e.target.checked)}
            className="mt-0.5 size-4 shrink-0 rounded-[3px] accent-[hsl(var(--foreground))]"
          />
          <span>
            Start with everything on hand there
            <span className="block text-xs text-muted-foreground">
              You can still add products the shelf shows none of.
            </span>
          </span>
        </label>

        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={!locationId || submitting}>
            {submitting && <Loader2 className="mr-2 size-4 animate-spin" />}
            Open Count
          </Button>
        </div>
      </div>
    </Modal>
  );
}

const COUNT_PAGE_SIZE = 50;

const LIST_DEFAULTS = { page: "1" };

export default function StockCountsPage() {
  const perms = useAppPermissions("inventory");
  const [creating, setCreating] = useState(false);
  const [list, setList] = useListState(LIST_DEFAULTS);
  const page = pageNumber(list.page);

  /* One page of counts, newest first, from the server. It used to ask for the
     first hundred and stop — the hundred-and-first count simply did not
     appear. */
  const params = { page, size: COUNT_PAGE_SIZE };
  const countsQuery = useQuery({
    queryKey: queryKeys.inventory.counts(params),
    queryFn: () => fetchStockCounts(params),
    placeholderData: keepPreviousData,
  });
  const locationsQuery = useQuery({
    queryKey: queryKeys.inventory.locations({}),
    queryFn: () => fetchStockLocations(),
  });
  const rows: StockCountListItem[] = countsQuery.data?.items ?? [];
  const locations: StockLocation[] = locationsQuery.data ?? [];
  const loading = countsQuery.isPending;
  const pages = countsQuery.data?.pages ?? 1;
  const error = countsQuery.error
    ? countsQuery.error instanceof Error
      ? countsQuery.error.message
      : "Failed to load counts."
    : null;

  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    body.current?.scrollTo?.({ top: 0 });
  }, [page]);

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3 shrink-0">
        <Breadcrumbs className="flex-1" trail={[INVENTORY_CRUMB]} current="Stock Counts" />
      </div>

      <div ref={body} className="flex-1 overflow-auto">
        {error && (
          <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-card px-4 py-2.5">
          <p className="text-sm text-muted-foreground max-w-prose">
            Count a whole shelf on one sheet, then apply it in one go.
            Anything you don&apos;t count is left alone.
          </p>
          {perms.canCreate && (
            <Button
              size="sm"
              className="h-8 text-xs shrink-0"
              onClick={() => setCreating(true)}
            >
              <Plus className="mr-1.5 size-3.5" />
              New Count
            </Button>
          )}
        </div>

        <div
          className={cn(
            "overflow-x-auto border-t border-border transition-opacity",
            countsQuery.isPlaceholderData && "opacity-60",
          )}
        >
          {loading ? (
            <div className="flex items-center justify-center py-16 text-sm text-muted-foreground">
              <Loader2 className="mr-2 size-4 animate-spin" />
              Loading…
            </div>
          ) : rows.length === 0 ? (
            <div className="px-4 py-16 text-center">
              <ClipboardList className="mx-auto mb-3 size-8 text-muted-foreground/40" />
              <p className="text-sm text-muted-foreground">
                No stock counts yet. Open one to start counting a shelf.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <ListTable
                minWidth="min-w-[720px]"
                head={
                  <>
                    <Th>Reference</Th>
                    <Th>Shelf</Th>
                    <Th>Progress</Th>
                    <Th>Applied</Th>
                    <Th>Status</Th>
                  </>
                }
              >
                  {rows.map((row) => (
                    <Tr key={row.id}>
                      <Td className="py-3 whitespace-nowrap">
                        <Link
                          href={`/inventory/counts/${row.id}`}
                          className="font-medium text-foreground underline-offset-2 hover:underline"
                        >
                          {row.name}
                        </Link>
                      </Td>
                      <Td className="py-3 text-muted-foreground">
                        {row.location_name ?? "—"}
                      </Td>
                      <Td className="py-3 tabular-nums text-muted-foreground">
                        {row.line_count - row.uncounted_count} / {row.line_count}
                      </Td>
                      <Td className="py-3 whitespace-nowrap text-muted-foreground">
                        {row.state === "done" ? (
                          <>
                            {formatDate(row.date_done)}
                            {row.applied_by_name && (
                              <span className="block text-xs">
                                by {row.applied_by_name}
                              </span>
                            )}
                          </>
                        ) : (
                          "—"
                        )}
                      </Td>
                      <Td className="py-3">
                        <span
                          className={cn(
                            "inline-flex rounded-md px-2 py-0.5 text-xs font-medium",
                            STATE_STYLES[row.state],
                          )}
                        >
                          {STATE_LABELS[row.state]}
                        </span>
                      </Td>
                    </Tr>
                  ))}
                </ListTable>
            </div>
          )}
        </div>
      </div>
      {!loading && (
        <div className="flex shrink-0 items-center border-t border-border bg-card px-4 py-2.5">
          <Pager
            page={page}
            pages={pages}
            size={COUNT_PAGE_SIZE}
            total={countsQuery.data?.total ?? 0}
            busy={countsQuery.isFetching}
            onPage={(next) => setList({ page: String(next) })}
            noun="counts"
          />
        </div>
      )}

      {creating && (
        <NewCountModal
          locations={locations}
          onClose={() => setCreating(false)}
        />
      )}
    </div>
  );
}
