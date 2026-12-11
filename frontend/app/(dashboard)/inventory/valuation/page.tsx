"use client";

import { useState, useEffect, useCallback, useMemo, useRef } from "react";

import {
  fetchProductCategories,
  type ProductCategory,
} from "@/lib/products";
import {
  AlertCircle,
  Loader2,
  Coins,
  CheckCircle2,
  AlertTriangle,
  Printer,
  ChevronRight,
  ChevronDown,
} from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import {
  Breadcrumbs,
  ListTable,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import {
  fetchValuationPdf,
  fetchValuationReport,
  openPdfBlob,
  type ValuationReport,
} from "@/lib/inventory";
import { INVENTORY_CRUMB, REPORTING_CRUMB } from "@/lib/inventory-crumbs";

function money(value: string): string {
  const n = Number(value);
  return Number.isFinite(n)
    ? n.toLocaleString(undefined, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    : value;
}

/** A figure whose digits roll to their new value, like an odometer.
 *
 *  Each digit is a reel of 0–9 shifted by CSS, so a change animates without a
 *  timer or a re-render per frame. Aligned from the right, so the units stay
 *  in place when a number grows a digit. Screen readers get the plain figure;
 *  anyone who asked for reduced motion gets the new number without the roll. */
function RollingNumber({ text }: { text: string }) {
  const chars = [...text];
  return (
    <span className="inline-flex tabular-nums" aria-label={text} role="text">
      {chars.map((ch, i) => {
        // Keyed from the right so a digit keeps its reel as the number grows.
        const key = chars.length - i;
        if (!/\d/.test(ch)) {
          // Same box as a digit reel, so "." and "," sit on the digits'
          // baseline rather than dropping below it.
          return (
            <span
              key={`s${key}`}
              aria-hidden="true"
              className="inline-block h-[1.2em] leading-[1.2em]"
            >
              {ch}
            </span>
          );
        }
        return (
          <span
            key={`d${key}`}
            aria-hidden="true"
            className="relative inline-block h-[1.2em] overflow-hidden leading-[1.2em]"
          >
            <span
              className="flex flex-col transition-transform duration-700 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none"
              style={{ transform: `translateY(-${Number(ch) * 1.2}em)` }}
            >
              {"0123456789".split("").map((d) => (
                <span key={d} className="h-[1.2em]">
                  {d}
                </span>
              ))}
            </span>
          </span>
        );
      })}
    </span>
  );
}

/** Pick any number of categories; each brings its subtree, server-side.
 *  Empty is "all". The trigger names one choice outright and counts several,
 *  so the selection is readable without opening it. */
function CategoryMultiSelect({
  categories,
  selected,
  onChange,
}: {
  categories: ProductCategory[];
  selected: string[];
  onChange: (ids: string[]) => void;
}) {
  const chosen = new Set(selected);
  const label =
    selected.length === 0
      ? "All categories"
      : selected.length === 1
        ? (() => {
            const c = categories.find((x) => x.id === selected[0]);
            return c ? (c.complete_name ?? c.name) : "1 category";
          })()
        : `${selected.length} categories`;

  const toggle = (id: string) =>
    onChange(chosen.has(id) ? selected.filter((x) => x !== id) : [...selected, id]);

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-labelledby="valuation-category-label"
          disabled={categories.length === 0}
          className="flex h-8 min-w-56 items-center justify-between gap-2 rounded-md border border-border bg-card px-2 text-sm text-foreground disabled:opacity-60"
        >
          <span className="truncate">{label}</span>
          <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-72 p-1">
        <ul className="max-h-72 overflow-y-auto" role="listbox" aria-multiselectable="true">
          {categories.map((c) => (
            <li key={c.id}>
              <label className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm hover:bg-muted/60">
                <input
                  type="checkbox"
                  checked={chosen.has(c.id)}
                  onChange={() => toggle(c.id)}
                  className="size-3.5"
                />
                {/* The subtree count, which is what the filter will return —
                    showing the direct count here would promise a different
                    number from the one the table lands on. */}
                <span className="flex-1 truncate">{c.complete_name ?? c.name}</span>
                <span className="text-xs tabular-nums text-muted-foreground">
                  {c.product_count}
                </span>
              </label>
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  );
}

function qty(value: string): string {
  const n = Number(value);
  return Number.isFinite(n) ? String(Number(n.toFixed(6))) : value;
}

/** The three numbers that matter, with the difference given the most weight —
 *  it's the one that tells you something is wrong. */
function Reconciliation({
  report,
  filtered,
}: {
  report: ValuationReport;
  filtered: boolean;
}) {
  /* Filtered, all three follow the selection: its stock value against what
     those products' movements posted to the account. The whole-company
     account balance cannot be sliced, so the filtered figure comes from the
     movements themselves (selection_account_balance). */
  const scoped = filtered && report.selection_account_balance !== null;
  const stock = scoped ? report.selection_value : report.total_value;
  const account = scoped ? report.selection_account_balance! : report.account_balance;
  const differenceText = scoped ? report.selection_difference! : report.difference;
  const difference = Number(differenceText);
  const balanced = difference === 0;
  const suffix = scoped ? " · selected" : "";

  return (
    <div className="mb-6">
    <div className="grid gap-3 sm:grid-cols-3">
      <div className="rounded-xl border border-border px-4 py-3">
        <p className="text-xs text-muted-foreground">Stock on hand{suffix}</p>
        <p className="mt-0.5 text-lg font-semibold tabular-nums text-foreground">
          <RollingNumber text={money(stock)} />
        </p>
      </div>
      <div className="rounded-xl border border-border px-4 py-3">
        <p className="text-xs text-muted-foreground">Stock Valuation account{suffix}</p>
        <p className="mt-0.5 text-lg font-semibold tabular-nums text-foreground">
          <RollingNumber text={money(account)} />
        </p>
      </div>
      <div
        className={cn(
          "rounded-xl border px-4 py-3",
          balanced
            ? "border-emerald-500/30 bg-emerald-500/5"
            : "border-amber-500/40 bg-amber-500/5",
        )}
      >
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          {balanced ? (
            <CheckCircle2 className="size-3.5 text-emerald-600 dark:text-emerald-400" />
          ) : (
            <AlertTriangle className="size-3.5 text-amber-600 dark:text-amber-400" />
          )}
          Difference{suffix}
        </p>
        <p
          className={cn(
            "mt-0.5 text-lg font-semibold tabular-nums",
            balanced
              ? "text-emerald-700 dark:text-emerald-300"
              : "text-amber-700 dark:text-amber-300",
          )}
        >
          <RollingNumber text={money(differenceText)} />
        </p>
      </div>
    </div>
    {/* Said, not hidden. Older movements were split out of the ledger where
        their entry held one category; the ones left were posted on transfers
        mixing several, which the ledger cannot divide, so the filtered
        account figure is short by them. */}
    {scoped && report.selection_unsplit_moves > 0 && (
      <p className="mt-2 text-xs text-muted-foreground">
        {report.selection_unsplit_moves} older movement
        {report.selection_unsplit_moves === 1 ? " was" : "s were"} posted on
        transfers that mixed categories, so {report.selection_unsplit_moves === 1 ? "it" : "they"}{" "}
        can&apos;t be split out of the account and {report.selection_unsplit_moves === 1 ? "is" : "are"}{" "}
        not in this figure — part of the difference is history rather than an
        error. Clear the filter to reconcile the whole account.
      </p>
    )}
    </div>
  );
}

export default function ValuationReportPage() {
  const [report, setReport] = useState<ValuationReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  /* Which categories to show. Empty means everything (NAP-214).
     Selecting a parent brings its whole subtree, because that is already what
     "this category" means here — the Products count on the category screen is
     a subtree count, and a filter that disagreed with the number people click
     would be wrong on arrival. */
  const [categoryIds, setCategoryIds] = useState<string[]>([]);
  const [categories, setCategories] = useState<ProductCategory[]>([]);
  const [pdfLoading, setPdfLoading] = useState(false);
  /* Which category groups are open. Collapsed by default — the category
     totals ARE the report and the product rows are the working. */
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  /* Memoised so the grouping below is not rebuilt on every render — a
     fresh [] each time would invalidate it constantly. */
  const rows = useMemo(() => report?.lines ?? [], [report]);

  /* The full-page spinner is for the first load only. After that a filter
     change keeps the page on screen and swaps the figures in place — the
     cards roll to their new values — with a small "Updating" note meanwhile.
     Each request is numbered so a slow answer to an older filter can never
     overwrite the newer one when categories are ticked in quick succession. */
  const [refreshing, setRefreshing] = useState(false);
  const latestRequest = useRef(0);

  const load = useCallback(async () => {
    const request = ++latestRequest.current;
    setRefreshing(true);
    setError(null);
    try {
      const next = await fetchValuationReport(
        categoryIds.length ? categoryIds : undefined,
      );
      if (request === latestRequest.current) setReport(next);
    } catch (err) {
      if (request === latestRequest.current) {
        setError(err instanceof Error ? err.message : "Failed to load the report.");
      }
    } finally {
      if (request === latestRequest.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [categoryIds]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    /* A failed lookup leaves the filter empty rather than taking the report
       down — the numbers are the point of this screen, the filter is not. */
    void (async () => {
      try {
        setCategories(await fetchProductCategories());
      } catch {
        setCategories([]);
      }
    })();
  }, []);

  /* Group the product lines by their category. Derived rather than read off
     `report.by_category`, so the header total and the rows under it can never
     disagree — they are the same numbers added up once. */
  const groups = useMemo(() => {
    const map = new Map<
      string,
      { key: string; name: string; value: number; lines: typeof rows }
    >();
    for (const line of rows) {
      const key = line.category_id ?? "uncategorised";
      const group = map.get(key) ?? {
        key,
        name: line.category_name ?? "Uncategorised",
        value: 0,
        lines: [] as typeof rows,
      };
      group.value += Number(line.value ?? 0);
      group.lines.push(line);
      map.set(key, group);
    }
    return [...map.values()].sort((a, b) => a.name.localeCompare(b.name));
  }, [rows]);

  const allOpen = groups.length > 0 && groups.every((g) => expanded.has(g.key));

  /* A single group opens itself: collapsing the only thing on screen shows
     nothing at all, which is a worse first impression than a long list. */
  useEffect(() => {
    if (groups.length === 1) setExpanded(new Set([groups[0].key]));
  }, [groups]);

  async function handlePrint() {
    if (pdfLoading) return;
    setPdfLoading(true);
    try {
      openPdfBlob(
        await fetchValuationPdf(categoryIds.length ? categoryIds : undefined),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not produce the PDF.");
    } finally {
      setPdfLoading(false);
    }
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center gap-1.5 px-6 py-3 border-b border-border bg-card/50 shrink-0 text-xs text-muted-foreground">
        <Breadcrumbs className="text-xs" trail={[INVENTORY_CRUMB, REPORTING_CRUMB]} current="Stock Valuation" />
      </div>

      {/* Category filter and Print (NAP-214).
          The filter is how this screen answers "show me everything under a
          category" — the table already carries product, category, on-hand and
          value, so narrowing it is the whole feature. */}
      <div className="flex flex-wrap items-center gap-2 border-b border-border bg-card px-6 py-2.5 shrink-0">
        <span className="text-xs text-muted-foreground" id="valuation-category-label">
          Categories
        </span>
        <CategoryMultiSelect
          categories={categories}
          selected={categoryIds}
          onChange={setCategoryIds}
        />
        {categoryIds.length > 0 && (
          <button
            onClick={() => setCategoryIds([])}
            className="rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-muted/60"
          >
            Clear
          </button>
        )}
        {refreshing && !loading && (
          <span
            className="inline-flex items-center gap-1 text-xs text-muted-foreground"
            role="status"
          >
            <Loader2 className="size-3 animate-spin" />
            Updating…
          </span>
        )}
        <button
          onClick={() => void handlePrint()}
          disabled={pdfLoading}
          className="ml-auto inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-muted/50 disabled:opacity-60"
        >
          {pdfLoading ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <Printer className="size-3.5" />
          )}
          {pdfLoading ? "Generating…" : "Print"}
        </button>
      </div>

      <div className="flex-1 overflow-auto">
        {error && (
          <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        {loading ? (
          <div className="flex items-center justify-center py-16 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        ) : !report ? null : (
          <div className="px-6 py-5">
            <Reconciliation report={report} filtered={categoryIds.length > 0} />

            {!report.reconcilable && (
              <div className="flex items-start gap-2 rounded-lg border border-border bg-muted/30 px-4 py-3 mb-5 text-xs text-muted-foreground">
                <AlertTriangle className="size-4 shrink-0 mt-0.5" />
                <span>
                  Valued categories post to more than one Stock Valuation
                  account, so a single balance isn&apos;t a like-for-like
                  comparison. The difference below reflects how the accounts are
                  split as much as anything else.
                </span>
              </div>
            )}

            {/* One section, not two (NAP-214).
                "By category" and "By product" were the same figures cut two
                ways, and a reader had to hold one table in their head to make
                sense of the other. The category is now the group header and
                carries its own total, so the summary and the detail are the
                same object — open the one you care about.

                Collapsed by default, because the totals ARE the report; the
                product rows are the working. A single group opens itself,
                since collapsing the only thing on screen shows nothing. */}
            <div className="mb-2 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Coins className="size-4 text-muted-foreground" />
                {/* Not "Stock on hand" — the reconciliation tile above
                    already carries that name, and two things on one page
                    answering to it is how a reader ends up comparing the
                    wrong pair of numbers. */}
                <h2 className="text-sm font-semibold text-foreground">
                  Stock by category
                </h2>
                <span className="text-xs text-muted-foreground">
                  {report.lines.length} product
                  {report.lines.length === 1 ? "" : "s"} in {groups.length}{" "}
                  categor{groups.length === 1 ? "y" : "ies"}
                </span>
              </div>
              {groups.length > 1 && (
                <button
                  onClick={() =>
                    setExpanded(
                      allOpen ? new Set() : new Set(groups.map((g) => g.key)),
                    )
                  }
                  className="rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-muted/60"
                >
                  {allOpen ? "Collapse all" : "Expand all"}
                </button>
              )}
            </div>

            {report.lines.length === 0 ? (
              <div className="rounded-xl border border-border py-12 text-center text-sm text-muted-foreground">
                Nothing to value here. Stock only appears once its product
                category has valuation turned on.
              </div>
            ) : (
              <div className="overflow-hidden rounded-xl border border-border">
                {groups.map((group) => {
                  const open = expanded.has(group.key);
                  return (
                    <div
                      key={group.key}
                      className="border-b border-border last:border-0"
                    >
                      <button
                        onClick={() =>
                          setExpanded((current) => {
                            const next = new Set(current);
                            if (next.has(group.key)) next.delete(group.key);
                            else next.add(group.key);
                            return next;
                          })
                        }
                        aria-expanded={open}
                        className="flex w-full items-center gap-2 bg-muted/30 px-4 py-2.5 text-left transition-colors hover:bg-muted/50"
                      >
                        <ChevronRight
                          className={cn(
                            "size-3.5 shrink-0 text-muted-foreground transition-transform",
                            open && "rotate-90",
                          )}
                        />
                        <span className="text-sm font-medium text-foreground">
                          {group.name}
                        </span>
                        <span className="text-xs text-muted-foreground">
                          {group.lines.length}
                        </span>
                        <span className="ml-auto text-sm font-semibold tabular-nums text-foreground">
                          {money(String(group.value))}
                        </span>
                      </button>

                      {open && (
                        <div className="overflow-x-auto">
                          <ListTable
                            head={
                              <>
                                <Th>Product</Th>
                                <Th align="right">On Hand</Th>
                                <Th align="right">Unit Cost</Th>
                                <Th align="right">Value</Th>
                              </>
                            }
                          >
                            {group.lines.map((line) => (
                              <Tr key={line.product_id}>
                                <Td className="py-2.5 font-medium text-foreground">
                                  {line.product_name}
                                </Td>
                                <Td
                                  align="right"
                                  className="py-2.5 tabular-nums text-muted-foreground"
                                >
                                  {qty(line.quantity)}
                                </Td>
                                <Td
                                  align="right"
                                  className="py-2.5 tabular-nums text-muted-foreground"
                                >
                                  {money(line.unit_cost)}
                                </Td>
                                <Td
                                  align="right"
                                  className="py-2.5 tabular-nums font-medium text-foreground"
                                >
                                  {money(line.value)}
                                </Td>
                              </Tr>
                            ))}
                          </ListTable>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
