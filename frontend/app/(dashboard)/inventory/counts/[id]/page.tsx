"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { AlertCircle, Check, Loader2, Trash2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ProductCombobox } from "@/components/shared/ProductCombobox";
import { ScanBox } from "@/components/shared/ScanBox";
import { cn } from "@/lib/utils";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  Breadcrumbs,
  ListTable,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import {
  addStockCountLine,
  applyStockCount,
  cancelStockCount,
  deleteStockCountLine,
  getStockCount,
  setStockCountLine,
  type StockCount,
  type StockCountLine,
  type StockCountState,
  type ScanResult,
} from "@/lib/inventory";
import { SHOW_SCANNING } from "@/lib/inventory-ui-flags";
import { INVENTORY_CRUMB, STOCK_COUNTS_CRUMB } from "@/lib/inventory-crumbs";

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

/** Trim trailing zeros so 10.000000 reads as 10, but 2.5 stays 2.5. */
function formatQty(value: string | null): string {
  if (value === null) return "";
  const n = Number(value);
  if (!Number.isFinite(n)) return value;
  return String(Number(n.toFixed(6)));
}

/** The discrepancy cell. Blank while uncounted — there is no difference yet. */
function Discrepancy({ line }: { line: StockCountLine }) {
  if (line.discrepancy === null) {
    return <span className="text-muted-foreground">—</span>;
  }
  const n = Number(line.discrepancy);
  if (n === 0) {
    return <span className="text-muted-foreground">0</span>;
  }
  return (
    <span
      className={cn(
        "font-medium",
        n > 0
          ? "text-emerald-600 dark:text-emerald-400"
          : "text-destructive",
      )}
    >
      {n > 0 ? "+" : ""}
      {formatQty(line.discrepancy)}
    </span>
  );
}

export default function StockCountDetailPage() {
  const params = useParams<{ id: string }>();
  const countId = params.id;
  const perms = useAppPermissions("inventory");

  const [count, setCount] = useState<StockCount | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  // Local text per line so typing isn't fought by every refetch.
  const [drafts, setDrafts] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setCount(await getStockCount(countId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load the count.");
    } finally {
      setLoading(false);
    }
  }, [countId]);

  useEffect(() => {
    void load();
  }, [load]);

  const editable = count?.state === "draft" && perms.canUpdate;

  async function run(action: () => Promise<StockCount>, failure: string) {
    setBusy(true);
    setError(null);
    try {
      setCount(await action());
    } catch (err) {
      setError(err instanceof Error ? err.message : failure);
    } finally {
      setBusy(false);
    }
  }

  async function commitLine(line: StockCountLine) {
    const raw = drafts[line.id];
    if (raw === undefined) return;
    // An empty box clears the figure. That is un-counting the line, which is
    // not the same as counting zero — the server keeps them apart too.
    const value = raw.trim() === "" ? null : raw.trim();
    if (value === (line.counted_quantity ?? null)) return;
    setDrafts((d) => {
      const next = { ...d };
      delete next[line.id];
      return next;
    });
    await run(
      () => setStockCountLine(countId, line.id, value),
      "Failed to save that figure.",
    );
  }

  /** Counting by scanning: each scan is one more of that thing on the shelf.
   *
   *  Deliberately additive rather than "set to 1" — a counter walks the aisle
   *  scanning every box, and the running total is the count. Typing the figure
   *  by hand still works for anyone who would rather.
   */
  async function onScan(result: ScanResult): Promise<string> {
    if (!count) throw new Error("Nothing open to count onto.");

    if (result.kind === "location") {
      throw new Error(
        "This sheet counts one shelf. Open a count for that shelf instead.",
      );
    }

    // A lot scan matches the line for that batch; a product scan matches the
    // untracked line for that product. Both fall back to "not on this sheet",
    // because a count is of what the sheet lists.
    const line =
      result.kind === "lot"
        ? count.lines.find((l) => l.lot_id === result.id)
        : count.lines.find(
            (l) => l.product_id === result.product_id && l.lot_id === null,
          );

    if (!line) {
      throw new Error(
        `${result.label} is not on this sheet. Add it above, then scan again.`,
      );
    }

    const next = String(Number(line.counted_quantity ?? "0") + 1);
    setCount(await setStockCountLine(countId, line.id, next));
    return `${line.product_name}${line.lot_name ? ` · ${line.lot_name}` : ""} → ${next}`;
  }

  async function apply() {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const result = await applyStockCount(countId);
      setCount(result.count);
      setNotice(
        `Applied. ${result.adjusted_count} line${
          result.adjusted_count === 1 ? "" : "s"
        } changed on-hand.`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to apply the count.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24 text-sm text-muted-foreground">
        <Loader2 className="mr-2 size-4 animate-spin" />
        Loading…
      </div>
    );
  }

  if (!count) {
    return (
      <div className="px-6 py-10">
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {error ?? "That count could not be found."}
        </div>
      </div>
    );
  }

  const counted = count.line_count - count.uncounted_count;
  const hasLots = count.lines.some((l) => l.lot_name !== null);

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <Breadcrumbs className="text-xs" trail={[INVENTORY_CRUMB, STOCK_COUNTS_CRUMB]} current={count.name} />
        <span
          className={cn(
            "inline-flex rounded-md px-2 py-0.5 text-xs font-medium",
            STATE_STYLES[count.state],
          )}
        >
          {STATE_LABELS[count.state]}
        </span>
      </div>

      <div className="flex-1 overflow-auto px-6 py-5 space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}
        {notice && (
          <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/5 px-4 py-3 text-sm text-emerald-700 dark:text-emerald-400">
            <Check className="size-4 shrink-0" />
            {notice}
          </div>
        )}

        <div className="grid gap-4 sm:grid-cols-3 max-w-2xl">
          <div className="grid gap-1">
            <span className="text-xs font-medium text-muted-foreground">
              Shelf
            </span>
            <span className="text-sm">{count.location_name ?? "—"}</span>
          </div>
          <div className="grid gap-1">
            <span className="text-xs font-medium text-muted-foreground">
              Counted
            </span>
            <span className="text-sm tabular-nums">
              {counted} of {count.line_count}
            </span>
          </div>
          <div className="grid gap-1">
            <span className="text-xs font-medium text-muted-foreground">
              Applied by
            </span>
            <span className="text-sm">{count.applied_by_name ?? "—"}</span>
          </div>
        </div>

        {SHOW_SCANNING && editable && (
          <div className="max-w-2xl">
            <ScanBox
              onResolved={onScan}
              hint="Each scan adds one. Scan a batch label to count that batch."
            />
          </div>
        )}

        {editable && (
          <div className="max-w-md">
            <ProductCombobox
              variantsOnly
              placeholder="Add a product to the sheet…"
              onSelect={(result) => {
                if (result.variant_id) {
                  void run(
                    () => addStockCountLine(countId, result.variant_id as string),
                    "Failed to add that product.",
                  );
                }
              }}
            />
            <p className="mt-1.5 text-xs text-muted-foreground">
              Products this shelf shows none of can be added here — that is
              how you record finding something.
            </p>
          </div>
        )}

        <div className="rounded-xl border border-border overflow-hidden">
          {count.lines.length === 0 ? (
            <div className="px-4 py-14 text-center text-sm text-muted-foreground">
              Nothing on this sheet yet. Add a product above to start counting.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <ListTable
                minWidth="min-w-[680px]"
                head={
                  <>
                    <Th>Product</Th>
                    <Th>Batch / Serial</Th>
                    <Th align="right">System</Th>
                    <Th align="right">Counted</Th>
                    <Th align="right">Difference</Th>
                    <Th />
                  </>
                }
              >
                  {count.lines.map((line) => (
                    <Tr key={line.id}>
                      <Td>
                        <span className="font-medium text-foreground">
                          {line.product_name}
                        </span>
                        {line.product_default_code && (
                          <span className="ml-2 rounded-md bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                            {line.product_default_code}
                          </span>
                        )}
                      </Td>
                      {hasLots && (
                        <Td>
                          {line.lot_name ? (
                            <span
                              className={cn(
                                line.lot_expired
                                  ? "font-medium text-destructive"
                                  : "text-foreground",
                              )}
                            >
                              {line.lot_name}
                              {line.lot_expired && (
                                <span className="ml-1.5 text-xs">expired</span>
                              )}
                            </span>
                          ) : (
                            <span className="text-muted-foreground">—</span>
                          )}
                        </Td>
                      )}
                      <Td align="right" className="tabular-nums text-muted-foreground">
                        {formatQty(line.system_quantity)}
                      </Td>
                      <Td align="right">
                        {editable ? (
                          <Input
                            aria-label={`Counted quantity for ${line.product_name}`}
                            type="number"
                            min="0"
                            step="any"
                            className="h-8 w-28 ml-auto text-right"
                            value={
                              drafts[line.id] ??
                              formatQty(line.counted_quantity)
                            }
                            onChange={(e) =>
                              setDrafts((d) => ({
                                ...d,
                                [line.id]: e.target.value,
                              }))
                            }
                            onBlur={() => void commitLine(line)}
                            disabled={busy}
                          />
                        ) : (
                          <span className="tabular-nums">
                            {line.counted_quantity === null
                              ? "—"
                              : formatQty(line.counted_quantity)}
                          </span>
                        )}
                      </Td>
                      <Td align="right" className="tabular-nums">
                        <Discrepancy line={line} />
                      </Td>
                      {editable && (
                        <Td align="right">
                          <button
                            aria-label={`Remove ${line.product_name}`}
                            onClick={() =>
                              void run(
                                () => deleteStockCountLine(countId, line.id),
                                "Failed to remove that line.",
                              )
                            }
                            disabled={busy}
                            className="text-muted-foreground hover:text-destructive disabled:opacity-50"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </Td>
                      )}
                    </Tr>
                  ))}
                </ListTable>
            </div>
          )}
        </div>

        {editable && (
          <div className="flex items-center gap-2">
            <Button onClick={apply} disabled={busy || counted === 0}>
              {busy && <Loader2 className="mr-2 size-4 animate-spin" />}
              Apply Count
            </Button>
            <Button
              variant="outline"
              onClick={() =>
                void run(
                  () => cancelStockCount(countId),
                  "Failed to cancel the count.",
                )
              }
              disabled={busy}
            >
              <X className="mr-1.5 size-3.5" />
              Cancel Count
            </Button>
            {count.uncounted_count > 0 && (
              <p className="text-xs text-muted-foreground">
                {count.uncounted_count} line
                {count.uncounted_count === 1 ? "" : "s"} not counted — they will
                be left alone.
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
