"use client";

import { useState } from "react";
import Link from "next/link";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowDownToLine,
  ArrowUpFromLine,
  CheckCircle2,
  Loader2,
  Printer,
  X,
} from "lucide-react";
import { cn } from "@/lib/utils";
import {
  EmptyState,
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import { pageNumber, useDebouncedValue, useListState } from "@/lib/use-list-state";
import {
  fetchReconciliationLines,
  fetchReconciliationPartners,
  fetchReconciliationPdf,
  fetchReconciliationSummary,
  openPdfBlob,
  type ReconciliationFilter,
  type ReconciliationKind,
  type ReconciliationLine,
  type ReconciliationPartnerRow,
  type ReconciliationSort,
} from "@/lib/inventory";
import { INVENTORY_CRUMB, REPORTING_CRUMB } from "@/lib/inventory-crumbs";

const PAGE_SIZE = 50;

/* Everything the view is narrowed by, in the URL so a refresh or Back from a
   transfer lands on the same slice. `pname` only labels the partner chip. */
const LIST_DEFAULTS = {
  tab: "input",
  q: "",
  age: "",
  partner: "",
  pname: "",
  nopartner: "",
  sort: "age",
  page: "1",
};

type Tab = ReconciliationKind | "partners";

const AGES: { key: string; label: string }[] = [
  { key: "", label: "Any age" },
  { key: "30", label: "30+ days" },
  { key: "90", label: "90+ days" },
];

const SORTS: { key: ReconciliationSort; label: string }[] = [
  { key: "age", label: "Oldest first" },
  { key: "value", label: "Largest value" },
  { key: "partner", label: "Partner" },
  { key: "transfer", label: "Transfer" },
];

function money(value: string): string {
  const n = Number(value);
  return Number.isFinite(n)
    ? n.toLocaleString(undefined, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    : value;
}

function qty(value: string): string {
  const n = Number(value);
  return Number.isFinite(n) ? String(Number(n.toFixed(6))) : value;
}

/** The board a line's transfer lives on. A return runs the other way from
 *  the side it settles on: a vendor return is a delivery that sits in Stock
 *  Input, a customer return a receipt that sits in Stock Output. */
function transferBoard(line: ReconciliationLine): "receipts" | "deliveries" {
  const incoming = line.kind === "input" ? !line.is_return : line.is_return;
  return incoming ? "receipts" : "deliveries";
}

/** Old balances are the ones worth chasing, so age gets visual weight. */
function ageTone(days: number | null): string {
  if (days === null) return "text-muted-foreground";
  if (days >= 90) return "font-medium text-destructive";
  if (days >= 30) return "text-amber-700 dark:text-amber-400";
  return "text-muted-foreground";
}

function age(days: number | null): string {
  return days === null ? "—" : `${days}d`;
}

/** One clearing account: what is in it, and how many lines make it up.
 *  Doubles as the way onto that side's lines. */
function SideTile({
  label,
  hint,
  icon,
  total,
  lines,
  active,
  onSelect,
}: {
  label: string;
  hint: string;
  icon: React.ReactNode;
  total: string | undefined;
  lines: number | undefined;
  active: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={active}
      className={cn(
        "flex flex-1 items-start justify-between gap-4 rounded-lg border px-4 py-3 text-left transition-colors",
        active
          ? "border-primary/50 bg-primary/5"
          : "border-border bg-card hover:bg-muted/40",
      )}
    >
      <span className="flex items-start gap-2.5">
        <span className="mt-0.5 text-muted-foreground">{icon}</span>
        <span>
          <span className="block text-sm font-semibold text-foreground">
            {label}
          </span>
          <span className="block text-xs text-muted-foreground">{hint}</span>
        </span>
      </span>
      <span className="text-right">
        <span className="block text-base font-semibold tabular-nums text-foreground">
          {total === undefined ? "—" : money(total)}
        </span>
        <span className="block text-xs tabular-nums text-muted-foreground">
          {lines === undefined
            ? ""
            : `${lines} line${lines === 1 ? "" : "s"}`}
        </span>
      </span>
    </button>
  );
}

export default function ReconciliationPage() {
  const [list, setList] = useListState(LIST_DEFAULTS);
  const tab: Tab =
    list.tab === "output" || list.tab === "partners" ? list.tab : "input";
  const page = pageNumber(list.page);
  const sort = (SORTS.some((s) => s.key === list.sort) ? list.sort : "age") as ReconciliationSort;
  const debouncedSearch = useDebouncedValue(list.q.trim(), 300);
  // Anything that changes what is listed starts again from the first page.
  const narrow = (patch: Partial<typeof LIST_DEFAULTS>) =>
    setList({ ...patch, page: "1" });

  /* One filter for every view on the page: both sides, the partners and the
     printout are the same set, so their figures agree with each other. */
  const filter: ReconciliationFilter = {
    q: debouncedSearch || undefined,
    partnerId: list.partner || undefined,
    noPartner: list.nopartner === "1" || undefined,
    minAgeDays: list.age ? Number(list.age) : undefined,
  };
  const filtered = Boolean(
    filter.q || filter.partnerId || filter.noPartner || filter.minAgeDays,
  );

  const summaryQuery = useQuery({
    queryKey: queryKeys.inventory.reconciliationSummary(filter),
    queryFn: () => fetchReconciliationSummary(filter),
    placeholderData: keepPreviousData,
  });
  const linesParams = {
    ...filter,
    kind: (tab === "partners" ? "input" : tab) as ReconciliationKind,
    sort,
    page,
    size: PAGE_SIZE,
  };
  const linesQuery = useQuery({
    queryKey: queryKeys.inventory.reconciliationLines(linesParams),
    queryFn: () => fetchReconciliationLines(linesParams),
    placeholderData: keepPreviousData,
    enabled: tab !== "partners",
  });
  const partnersParams = { ...filter, page, size: PAGE_SIZE };
  const partnersQuery = useQuery({
    queryKey: queryKeys.inventory.reconciliationPartners(partnersParams),
    queryFn: () => fetchReconciliationPartners(partnersParams),
    placeholderData: keepPreviousData,
    enabled: tab === "partners",
  });
  const active = tab === "partners" ? partnersQuery : linesQuery;

  const [printError, setPrintError] = useState<string | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  /* Print what is on screen: this side (or both, from the partner view) under
     these filters, every page of it. The server renders; the browser opens
     the blob in a tab (NAP-214). */
  async function handlePrint() {
    if (pdfLoading) return;
    setPdfLoading(true);
    setPrintError(null);
    try {
      openPdfBlob(
        await fetchReconciliationPdf({
          ...filter,
          kind: tab === "partners" ? undefined : tab,
          sort,
        }),
      );
    } catch (err) {
      setPrintError(
        err instanceof Error ? err.message : "Could not produce the PDF.",
      );
    } finally {
      setPdfLoading(false);
    }
  }

  const loadError = active.error ?? summaryQuery.error;
  const error =
    printError ??
    (loadError
      ? loadError instanceof Error
        ? loadError.message
        : "Failed to load the report."
      : null);

  /** From the partner view into that partner's lines, on whichever side they
   *  owe most — the drill-down the summary exists for. */
  function openPartner(row: ReconciliationPartnerRow) {
    const side: ReconciliationKind =
      Number(row.output_value) > Number(row.input_value) ? "output" : "input";
    narrow({
      tab: side,
      partner: row.partner_id ?? "",
      nopartner: row.partner_id ? "" : "1",
      pname: row.partner_name,
    });
  }

  const summary = summaryQuery.data;
  const allClear =
    !filtered &&
    summary !== undefined &&
    summary.input_lines === 0 &&
    summary.output_lines === 0;

  const tabs: { key: Tab; label: string; count?: number }[] = [
    { key: "input", label: "Stock Input", count: summary?.input_lines },
    { key: "output", label: "Stock Output", count: summary?.output_lines },
    { key: "partners", label: "By partner" },
  ];

  return (
    <ListPage
      crumbs={[INVENTORY_CRUMB, REPORTING_CRUMB]}
      title="Stock Reconciliation"
      actions={
        <GhostButton
          onClick={() => void handlePrint()}
          disabled={pdfLoading}
          title="Print what is shown here, every page of it"
        >
          {pdfLoading ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <Printer className="size-3.5" />
          )}
          {pdfLoading ? "Generating…" : "Print"}
        </GhostButton>
      }
      filters={
        <>
          <div className="flex items-center gap-0.5 rounded-md bg-muted p-0.5" role="tablist">
            {tabs.map((t) => (
              <button
                key={t.key}
                role="tab"
                aria-selected={tab === t.key}
                onClick={() => narrow({ tab: t.key })}
                className={cn(
                  "rounded px-2.5 py-1 text-xs transition-colors",
                  tab === t.key
                    ? "bg-card font-medium text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {t.label}
                {t.count !== undefined && (
                  <span className="ml-1.5 tabular-nums text-muted-foreground">
                    {t.count}
                  </span>
                )}
              </button>
            ))}
          </div>
          <FilterInput
            value={list.q}
            onChange={(e) => narrow({ q: e.target.value })}
            aria-label="Search the reconciliation"
            placeholder="Transfer, product or partner…"
            className="sm:w-56"
          />
          <div className="flex items-center gap-0.5 rounded-md bg-muted p-0.5">
            {AGES.map((a) => (
              <button
                key={a.key}
                onClick={() => narrow({ age: a.key })}
                aria-pressed={list.age === a.key}
                className={cn(
                  "rounded px-2.5 py-1 text-xs transition-colors",
                  list.age === a.key
                    ? "bg-card font-medium text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {a.label}
              </button>
            ))}
          </div>
          {(list.partner || list.nopartner) && (
            <button
              onClick={() => narrow({ partner: "", nopartner: "", pname: "" })}
              className="flex h-8 shrink-0 items-center gap-1.5 rounded-md bg-foreground px-2.5 text-[13px] font-medium text-background"
              title="Show every partner"
            >
              {list.pname || (list.nopartner ? "No partner" : "One partner")}
              <X className="size-3" />
            </button>
          )}
          {tab !== "partners" && (
            <select
              aria-label="Sort lines"
              value={sort}
              onChange={(e) => narrow({ sort: e.target.value })}
              className="ml-auto h-8 rounded-md border border-border bg-card px-2 text-[13px] text-foreground"
            >
              {SORTS.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.label}
                </option>
              ))}
            </select>
          )}
        </>
      }
      footer={
        !active.isPending &&
        !allClear && (
          <Pager
            page={page}
            pages={active.data?.pages ?? 1}
            size={PAGE_SIZE}
            total={active.data?.total ?? 0}
            busy={active.isFetching}
            onPage={(next) => setList({ page: String(next) })}
            noun={tab === "partners" ? "partners" : "lines"}
          />
        )
      }
      scrollKey={`${tab}-${page}`}
    >
      {error && (
        <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {error}
        </div>
      )}

      {/* The two clearing accounts, under the same filters as the list. */}
      <div className="flex flex-col gap-3 border-b border-border px-4 py-3 sm:flex-row">
        <SideTile
          label="Stock Input"
          hint="Received, not yet billed by the vendor"
          icon={<ArrowDownToLine className="size-4" />}
          total={summary?.input_total}
          lines={summary?.input_lines}
          active={tab === "input"}
          onSelect={() => narrow({ tab: "input" })}
        />
        <SideTile
          label="Stock Output"
          hint="Delivered, not yet invoiced to the customer"
          icon={<ArrowUpFromLine className="size-4" />}
          total={summary?.output_total}
          lines={summary?.output_lines}
          active={tab === "output"}
          onSelect={() => narrow({ tab: "output" })}
        />
      </div>

      {allClear ? (
        <EmptyState
          icon={
            <CheckCircle2 className="size-8 text-emerald-600 dark:text-emerald-400" />
          }
          title="Nothing is waiting on paperwork."
          hint="Everything that moved has been billed or invoiced, so Stock Input and Stock Output should both read zero."
        />
      ) : active.isPending ? (
        <div className="flex items-center justify-center py-16 text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : (active.data?.items.length ?? 0) === 0 ? (
        <EmptyState
          title={
            filtered ? "Nothing matches these filters." : "Nothing outstanding here."
          }
          hint={
            filtered
              ? "Clear the search or the age filter to see more."
              : tab === "output"
                ? "Every delivery has been invoiced."
                : "Every receipt has been billed."
          }
        />
      ) : (
        <div
          className={cn(
            "transition-opacity",
            active.isPlaceholderData && "opacity-60",
          )}
        >
          {tab === "partners" ? (
            <PartnerTable
              rows={partnersQuery.data?.items ?? []}
              onOpen={openPartner}
            />
          ) : (
            <LineTable rows={linesQuery.data?.items ?? []} />
          )}
        </div>
      )}
    </ListPage>
  );
}

function LineTable({ rows }: { rows: ReconciliationLine[] }) {
  return (
    <ListTable
      head={
        <>
          <Th>Transfer</Th>
          <Th>Partner</Th>
          <Th>Product</Th>
          <Th align="right">Outstanding</Th>
          <Th align="right">Value</Th>
          <Th align="right">Age</Th>
        </>
      }
    >
      {rows.map((line) => (
        <Tr key={line.stock_move_id}>
          <Td className="py-3">
            {/* To the document itself: the first thing anyone does with an
                old unbilled receipt is open it. */}
            <Link
              href={`/inventory/${transferBoard(line)}/${line.picking_id}`}
              className="font-medium text-foreground underline-offset-2 hover:underline"
            >
              {line.picking_name}
            </Link>
            {line.is_return && (
              <span
                className="ml-2 rounded-md bg-blue-500/10 px-1.5 py-0.5 text-[11px] font-medium text-blue-700 dark:text-blue-300"
                title="Owed back to us. A credit note settles it, not a bill or an invoice."
              >
                Return
              </span>
            )}
          </Td>
          <Td className="py-3 text-muted-foreground">
            {line.partner_name ?? "—"}
          </Td>
          <Td className="py-3 text-muted-foreground">{line.product_name}</Td>
          <Td align="right" className="py-3 tabular-nums text-muted-foreground">
            {/* The value carries the sign; the quantity reads as goods. */}
            {qty(String(Math.abs(Number(line.quantity_outstanding))))} of{" "}
            {qty(line.quantity_moved)}
          </Td>
          <Td align="right" className="py-3 tabular-nums font-medium text-foreground">
            {money(line.value_outstanding)}
          </Td>
          <Td
            align="right"
            className={cn("py-3 tabular-nums", ageTone(line.age_days))}
          >
            {age(line.age_days)}
          </Td>
        </Tr>
      ))}
    </ListTable>
  );
}

function PartnerTable({
  rows,
  onOpen,
}: {
  rows: ReconciliationPartnerRow[];
  onOpen: (row: ReconciliationPartnerRow) => void;
}) {
  return (
    <ListTable
      head={
        <>
          <Th>Partner</Th>
          <Th align="right" title="Received, not yet billed">
            Stock Input
          </Th>
          <Th align="right" title="Delivered, not yet invoiced">
            Stock Output
          </Th>
          <Th align="right" title="How long the oldest line has waited">
            Oldest
          </Th>
        </>
      }
    >
      {rows.map((row) => (
        <Tr key={row.partner_id ?? "none"} onClick={() => onOpen(row)}>
          <Td className="py-3 font-medium text-foreground">
            {row.partner_name}
          </Td>
          <Td align="right" className="py-3 tabular-nums">
            {Number(row.input_value) > 0 ? (
              <>
                <span className="text-foreground">{money(row.input_value)}</span>
                <span className="ml-1.5 text-xs text-muted-foreground">
                  {row.input_lines} line{row.input_lines === 1 ? "" : "s"}
                </span>
              </>
            ) : (
              <span className="text-muted-foreground">—</span>
            )}
          </Td>
          <Td align="right" className="py-3 tabular-nums">
            {Number(row.output_value) > 0 ? (
              <>
                <span className="text-foreground">{money(row.output_value)}</span>
                <span className="ml-1.5 text-xs text-muted-foreground">
                  {row.output_lines} line{row.output_lines === 1 ? "" : "s"}
                </span>
              </>
            ) : (
              <span className="text-muted-foreground">—</span>
            )}
          </Td>
          <Td
            align="right"
            className={cn("py-3 tabular-nums", ageTone(row.oldest_age_days))}
          >
            {age(row.oldest_age_days)}
          </Td>
        </Tr>
      ))}
    </ListTable>
  );
}
