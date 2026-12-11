"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  Plus,
  Search,
  ShoppingCart,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Breadcrumbs,
  FilterCheck,
  ListTable,
  Pager,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { ProductCombobox } from "@/components/shared/ProductCombobox";
import { cn } from "@/lib/utils";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { queryKeys } from "@/lib/query-keys";
import {
  pageNumber,
  useDebouncedValue,
  useListState,
} from "@/lib/use-list-state";
import {
  createReorderRule,
  deleteReorderRule,
  fetchReorderRules,
  fetchReorderRulesSummary,
  fetchStockLocations,
  replenishAll,
  replenishRule,
  updateReorderRule,
  type ReorderRule,
  type ReplenishmentResult,
  type StockLocation,
} from "@/lib/inventory";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

const inputCls =
  "w-full rounded-lg border border-border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary";

/** Trim trailing zeros so 10.000000 reads as 10, but 2.5 stays 2.5. */
function formatQty(value: string | null): string {
  if (value === null) return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return value;
  return String(Number(n.toFixed(6)));
}

/** Mounted only while open, so its state starts fresh each time. */
function NewRuleModal({
  locations,
  onClose,
  onDone,
}: {
  locations: StockLocation[];
  onClose: () => void;
  onDone: () => void;
}) {
  const [product, setProduct] = useState<{ id: string; name: string } | null>(
    null,
  );
  const [locationId, setLocationId] = useState("");
  const [minQty, setMinQty] = useState("");
  const [maxQty, setMaxQty] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ready = product !== null && locationId !== "" && minQty.trim() !== "";

  async function submit() {
    if (!product || !locationId) return;
    setSubmitting(true);
    setError(null);
    try {
      await createReorderRule({
        productId: product.id,
        locationId,
        minQty: minQty.trim(),
        maxQty: maxQty.trim() === "" ? null : maxQty.trim(),
      });
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save the rule.");
      setSubmitting(false);
    }
  }

  return (
    <Modal open onClose={onClose} title="New Reordering Rule">
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}

        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">
            Product
          </label>
          {product ? (
            <div className="flex items-center justify-between rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm">
              <span className="font-medium">{product.name}</span>
              <button
                type="button"
                onClick={() => setProduct(null)}
                className="text-xs text-muted-foreground underline-offset-2 hover:underline"
              >
                Change
              </button>
            </div>
          ) : (
            <ProductCombobox
              variantsOnly
              placeholder="Search a product…"
              onSelect={(result) => {
                if (result.variant_id) {
                  setProduct({
                    id: result.variant_id,
                    name: result.display_name,
                  });
                }
              }}
            />
          )}
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="rule-location"
            className="text-xs font-medium text-muted-foreground"
          >
            Shelf
          </label>
          <select
            id="rule-location"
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
          <p className="text-[11px] text-muted-foreground">
            Stock on any shelf beneath this one counts towards the minimum.
          </p>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1.5">
            <label
              htmlFor="rule-min"
              className="text-xs font-medium text-muted-foreground"
            >
              Minimum
            </label>
            <Input
              id="rule-min"
              type="number"
              min="0"
              step="any"
              value={minQty}
              onChange={(e) => setMinQty(e.target.value)}
              placeholder="0"
            />
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor="rule-max"
              className="text-xs font-medium text-muted-foreground"
            >
              Top up to <span className="font-normal">(optional)</span>
            </label>
            <Input
              id="rule-max"
              type="number"
              min="0"
              step="any"
              value={maxQty}
              onChange={(e) => setMaxQty(e.target.value)}
              placeholder="—"
            />
          </div>
        </div>

        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={!ready || submitting}>
            {submitting && <Loader2 className="mr-2 size-4 animate-spin" />}
            Save Rule
          </Button>
        </div>
      </div>
    </Modal>
  );
}

const RULE_PAGE_SIZE = 50;

const LIST_DEFAULTS = { page: "1", q: "", below: "" };

export default function ReorderRulesPage() {
  const perms = useAppPermissions("inventory");
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [list, setList] = useListState(LIST_DEFAULTS);
  const page = pageNumber(list.page);
  const search = list.q;
  const belowOnly = list.below !== "";
  const debouncedSearch = useDebouncedValue(search.trim(), 300);
  const narrow = (patch: Partial<typeof LIST_DEFAULTS>) =>
    setList({ ...patch, page: "1" });
  const setBelowOnly = (on: boolean) => narrow({ below: on ? "1" : "" });

  /* One page of rules and the header's count of the ones below, both from the
   * server. The order — shortest of stock first — is decided over every rule
   * there, so the rules that matter are on page one however many there are.
   * The screen used to fetch every rule and every location on each visit. */
  const filter = {
    belowOnly: belowOnly || undefined,
    q: debouncedSearch || undefined,
  };
  const pageParams = { ...filter, page, size: RULE_PAGE_SIZE };
  const rulesQuery = useQuery({
    queryKey: queryKeys.inventory.reorderRules(pageParams),
    queryFn: () => fetchReorderRules(pageParams),
    placeholderData: keepPreviousData,
  });
  const summaryQuery = useQuery({
    queryKey: queryKeys.inventory.reorderSummary(filter),
    queryFn: () => fetchReorderRulesSummary(filter),
    placeholderData: keepPreviousData,
  });
  // For the New Rule form. Asked for up front so the form never opens with an
  // empty Location list; cached, so revisiting the screen does not re-ask.
  const [creating, setCreating] = useState(false);
  const locationsQuery = useQuery({
    queryKey: queryKeys.inventory.locations({}),
    queryFn: () => fetchStockLocations(),
  });
  const locations: StockLocation[] = locationsQuery.data ?? [];
  const rows: ReorderRule[] = rulesQuery.data?.items ?? [];
  const loading = rulesQuery.isPending;
  const pages = rulesQuery.data?.pages ?? 1;
  const loadError = rulesQuery.error
    ? rulesQuery.error instanceof Error
      ? rulesQuery.error.message
      : "Failed to load rules."
    : null;

  // A narrower filter can leave fewer pages than the one we are on.
  useEffect(() => {
    if (rulesQuery.data && !rulesQuery.isPlaceholderData && page > Math.max(pages, 1)) {
      setList({ page: String(Math.max(pages, 1)) });
    }
  }, [rulesQuery.data, rulesQuery.isPlaceholderData, page, pages, setList]);

  // Page three opens at its first row, not where page two was left.
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    body.current?.scrollTo?.({ top: 0 });
  }, [page]);

  /** On-hand, Coming and the order all move together, so every rules query —
   *  pages and the header — is stale after a save, a delete or a replenish. */
  const load = useCallback(
    () =>
      queryClient.invalidateQueries({ queryKey: ["inventory", "reorder-rules"] }),
    [queryClient],
  );
  const [busy, setBusy] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [result, setResult] = useState<ReplenishmentResult | null>(null);
  // Replenish asks first: it raises RFQs in Purchase (Nii, 2026-10-20).
  const [confirming, setConfirming] = useState<{ ruleId?: string; product?: string } | null>(
    null,
  );
  // Raising a draft needs no Purchase right; opening it does.
  const purchasePerms = useAppPermissions("purchase");

  /** Raise draft RFQs in Purchase (NAP-192; draft receipts before 2026-10-20).
   *
   *  Nothing is sent and no stock moves — a buyer opens each RFQ, checks it
   *  and sends it; the receipt comes from the order. Safe to press twice: what
   *  is already on order is subtracted first.
   */
  async function runReplenish(ruleId?: string) {
    setConfirming(null);
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const out = ruleId ? await replenishRule(ruleId) : await replenishAll();
      setResult(out);
      // Inbound has changed, so every Order figure on screen is now stale.
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not replenish.");
    } finally {
      setBusy(false);
    }
  }

  async function saveMin(rule: ReorderRule) {
    const raw = drafts[rule.id];
    if (raw === undefined || raw.trim() === "") return;
    if (raw.trim() === formatQty(rule.min_qty)) return;
    setBusy(true);
    setError(null);
    try {
      await updateReorderRule(rule.id, { minQty: raw.trim() });
      // A new minimum can flip the flag and so move the rule up or down the
      // order, which only the server can say.
      await load();
      setDrafts((d) => {
        const next = { ...d };
        delete next[rule.id];
        return next;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(rule: ReorderRule) {
    setBusy(true);
    setError(null);
    try {
      await deleteReorderRule(rule.id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete.");
    } finally {
      setBusy(false);
    }
  }

  // Every rule below its minimum, not only the ones on this page.
  const lowCount = summaryQuery.data?.below ?? 0;

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3 shrink-0">
        <Breadcrumbs className="flex-1" trail={[INVENTORY_CRUMB]} current="Reordering Rules" />
        {!loading && lowCount > 0 && (
          <span className="flex items-center gap-1.5 text-xs font-medium text-amber-600 dark:text-amber-400">
            <TriangleAlert className="size-3.5" />
            {lowCount} below minimum
          </span>
        )}
      </div>

      {/* `relative`, so the visually-hidden "Below minimum" labels are placed
          inside this scroller. Absolutely positioned with no positioned
          ancestor, they sat at their rows' depth against the page itself —
          fifty rows down — and made the whole page scroll past its footer. */}
      <div ref={body} className="relative flex-1 overflow-auto">
        {(error ?? loadError) && (
          <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error ?? loadError}
          </div>
        )}

        {result && (
          <div className="mx-6 mt-5 space-y-2 rounded-lg border border-border bg-muted/20 px-4 py-3 text-sm">
            {result.orders.length > 0 ? (
              <>
                <p className="flex items-center gap-1.5 font-medium text-emerald-700 dark:text-emerald-300">
                  <CheckCircle2 className="size-4 shrink-0" />
                  {result.orders.length} RFQ
                  {result.orders.length === 1 ? "" : "s"} raised in Purchase.
                </p>
                <ul className="space-y-1">
                  {result.orders.map((order) => (
                    <li key={order.id}>
                      {purchasePerms.canRead ? (
                        <Link
                          href={`/purchase/orders/${order.id}`}
                          className="font-mono text-primary hover:underline"
                        >
                          {order.name}
                        </Link>
                      ) : (
                        <span className="font-mono">{order.name}</span>
                      )}
                      <span className="text-muted-foreground">
                        {" "}
                        — {order.vendor_name ?? "no vendor named"},{" "}
                        {order.line_count} line
                        {order.line_count === 1 ? "" : "s"}
                      </span>
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              <p className="text-muted-foreground">Nothing to order.</p>
            )}

            {/* Said out loud rather than dropped. A replenishment screen that
                quietly does nothing is the one everybody stops trusting. */}
            {result.skipped.length > 0 && (
              <>
                <p className="pt-1 font-medium text-amber-700 dark:text-amber-300">
                  Passed over:
                </p>
                <ul className="space-y-1 text-muted-foreground">
                  {result.skipped.map((skip) => (
                    <li key={skip.rule_id}>
                      <span className="text-foreground">
                        {skip.product_name}
                      </span>
                      {skip.location_name ? ` at ${skip.location_name}` : ""} —{" "}
                      {skip.reason}
                      {/* The figures, not just the sentence. "Already on
                          order" is true and unhelpful on its own: the
                          operator is standing in front of a rule that says it
                          is short, and what settles it is seeing that more is
                          already coming than is needed. Both numbers are in
                          the response and were being dropped here. */}
                      <span className="block text-xs tabular-nums">
                        {formatQty(skip.needed)} needed ·{" "}
                        {formatQty(skip.already_inbound)} already on the way
                      </span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-card px-4 py-2.5">
          <div className="flex items-center gap-3">
            <div className="relative w-64">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={search}
                onChange={(e) => narrow({ q: e.target.value })}
                placeholder="Search products…"
                aria-label="Search rules"
                className="h-8 rounded-md border-transparent bg-muted/70 pl-8 text-sm focus:bg-card"
              />
            </div>
            <FilterCheck
              label="Only show what has run low"
              checked={belowOnly}
              onChange={setBelowOnly}
            />
          </div>
          <div className="flex items-center gap-2">
            {/* `create`, not `configure`: setting a minimum is warehouse
                configuration, raising an order against one is ordinary
                operations (NAP-192). */}
            {perms.canCreate && lowCount > 0 && (
              <Button
                size="sm"
                variant="outline"
                className="h-8 text-xs shrink-0"
                onClick={() => setConfirming({})}
                disabled={busy}
              >
                {busy ? (
                  <Loader2 className="mr-1.5 size-3.5 animate-spin" />
                ) : (
                  <ShoppingCart className="mr-1.5 size-3.5" />
                )}
                Replenish all
              </Button>
            )}
            {perms.has("configure") && (
              <Button
                size="sm"
                className="h-8 text-xs shrink-0"
                onClick={() => setCreating(true)}
              >
                <Plus className="mr-1.5 size-3.5" />
                New Rule
              </Button>
            )}
          </div>
        </div>

        <div
          className={cn(
            "overflow-x-auto border-t border-border transition-opacity",
            rulesQuery.isPlaceholderData && "opacity-60",
          )}
        >
          {loading ? (
            <div className="flex items-center justify-center py-16 text-sm text-muted-foreground">
              <Loader2 className="mr-2 size-4 animate-spin" />
              Loading…
            </div>
          ) : rows.length === 0 ? (
            <div className="px-4 py-16 text-center text-sm text-muted-foreground">
              {search.trim()
                ? `No rules match "${search.trim()}".`
                : belowOnly
                ? "Nothing has dropped below its minimum."
                : "No reordering rules yet. Set a minimum so you get told before something runs out."}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <ListTable
                minWidth="min-w-[720px]"
                head={
                  <>
                    <Th>Product</Th>
                    <Th>Shelf</Th>
                    <Th align="right">On hand</Th>
                    <Th align="right">Minimum</Th>
                    <Th align="right" title="Already on order: open RFQs, orders and receipts">Coming</Th>
                    {/* The shelf gap, not the order: it stays checkable against
                        the shelf, with Coming beside it rather than netted off.
                        Headed "Order", a 77 next to 77 Coming read as "order 77
                        more" while Replenish said nothing was needed. */}
                    <Th align="right" title="How far below the top-up level the shelf is. Replenish orders this minus what is already on order.">Short</Th>
                    <Th />
                  </>
                }
              >
                  {rows.map((rule) => (
                    <Tr key={rule.id}>
                      <Td>
                        <span className="flex items-center gap-1.5">
                          {rule.below_minimum && (
                            <>
                              {/* Real text rather than an aria-label on the
                                  icon: the state must not be colour-only, and
                                  lucide does not surface a label on its svg. */}
                              <span className="sr-only">Below minimum</span>
                              <TriangleAlert
                                aria-hidden="true"
                                className="size-3.5 shrink-0 text-amber-600 dark:text-amber-400"
                              />
                            </>
                          )}
                          <span className="font-medium text-foreground">
                            {rule.product_name}
                          </span>
                        </span>
                      </Td>
                      <Td className="text-muted-foreground">
                        {rule.location_name ?? "—"}
                      </Td>
                      <Td className={cn(
                          "px-4 py-2.5 text-right tabular-nums",
                          rule.below_minimum
                            ? "font-medium text-amber-700 dark:text-amber-400"
                            : "text-muted-foreground",
                        )}>
                        {formatQty(rule.on_hand)}
                      </Td>
                      <Td align="right">
                        {perms.has("configure") ? (
                          <Input
                            aria-label={`Minimum for ${rule.product_name}`}
                            type="number"
                            min="0"
                            step="any"
                            className="h-8 w-24 ml-auto text-right"
                            value={drafts[rule.id] ?? formatQty(rule.min_qty)}
                            onChange={(e) =>
                              setDrafts((d) => ({
                                ...d,
                                [rule.id]: e.target.value,
                              }))
                            }
                            onBlur={() => void saveMin(rule)}
                            disabled={busy}
                          />
                        ) : (
                          <span className="tabular-nums">
                            {formatQty(rule.min_qty)}
                          </span>
                        )}
                      </Td>
                      <Td align="right" className="tabular-nums text-muted-foreground">
                        {Number(rule.inbound_qty) > 0
                          ? formatQty(rule.inbound_qty)
                          : "—"}
                      </Td>
                      <Td align="right" className="tabular-nums font-medium">
                        {rule.below_minimum
                          ? formatQty(rule.suggested_order_qty)
                          : "—"}
                      </Td>
                      {(perms.canCreate || perms.canDelete) && (
                        <Td>
                          <div className="flex items-center justify-end gap-2">
                            {perms.canCreate && rule.below_minimum && (
                              <button
                                aria-label={`Replenish ${rule.product_name}`}
                                title="Raise an RFQ to the vendor"
                                onClick={() =>
                                  setConfirming({ ruleId: rule.id, product: rule.product_name })
                                }
                                disabled={busy}
                                className="text-muted-foreground hover:text-primary disabled:opacity-50"
                              >
                                <ShoppingCart className="size-3.5" />
                              </button>
                            )}
                            {perms.canDelete && (
                              <button
                                aria-label={`Delete rule for ${rule.product_name}`}
                                onClick={() => void remove(rule)}
                                disabled={busy}
                                className="text-muted-foreground hover:text-destructive disabled:opacity-50"
                              >
                                <Trash2 className="size-3.5" />
                              </button>
                            )}
                          </div>
                        </Td>
                      )}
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
            size={RULE_PAGE_SIZE}
            total={rulesQuery.data?.total ?? 0}
            busy={rulesQuery.isFetching}
            onPage={(next) => setList({ page: String(next) })}
            noun="rules"
          />
        </div>
      )}

      <ConfirmDialog
        open={confirming !== null}
        title={confirming?.ruleId ? "Create an RFQ?" : "Create RFQs?"}
        message={
          confirming?.ruleId
            ? `A draft RFQ in Purchase for ${confirming.product ?? "this product"}, to its vendor.`
            : "One draft RFQ per vendor, in Purchase, for everything below its minimum."
        }
        confirmLabel={confirming?.ruleId ? "Create RFQ" : "Create RFQs"}
        destructive={false}
        pending={busy}
        onConfirm={() => void runReplenish(confirming?.ruleId)}
        onCancel={() => setConfirming(null)}
      />

      {creating && (
        <NewRuleModal
          locations={locations}
          onClose={() => setCreating(false)}
          onDone={() => {
            setCreating(false);
            void load();
          }}
        />
      )}
    </div>
  );
}
