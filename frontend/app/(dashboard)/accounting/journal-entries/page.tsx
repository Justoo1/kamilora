"use client";

import { useState, useEffect, useMemo } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  X,
  FileX,
  Check,
  BookOpen,
  Plus,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { cn } from "@/lib/utils";
import {
  getJournalEntries,
  fetchJournalEntry,
  fetchJournals,
  fetchAccounts,
  fetchAllPages,
  formatCurrency,
  journalEntryDocumentHref,
  type AccountMoveResponse,
} from "@/lib/accounting";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useSettings } from "@/context/settings-context";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { ListSearch } from "../components/ListSearch";
import { SortTh } from "../components/SortTh";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { richTextToPlain } from "@/lib/rich-text";
import { getPartners } from "@/lib/partners";
import { queryKeys } from "@/lib/query-keys";
import {
  AccountingPageHeader,
  MoveTypeTag,
  StatePill,
  Money,
  ledger as t,
} from "../components/ui";

type AccountInfo = { code: string; name: string };

const PAGE_SIZE = 25;

const MOVE_TYPE_OPTS = [
  { value: "",            label: "All Types" },
  { value: "out_invoice", label: "Customer Invoice" },
  { value: "in_invoice",  label: "Vendor Bill" },
  { value: "out_refund",  label: "Customer Credit Note" },
  { value: "in_refund",   label: "Vendor Credit Note" },
  { value: "payment",     label: "Payment" },
  // Stock postings: `misc` entries in the Inventory Valuation journal, picked
  // out by journal — and kept out of "Miscellaneous" — rather than by a type.
  { value: "stock",       label: "Inventory Valuation" },
  { value: "misc",        label: "Miscellaneous" },
];

/** The journal stock valuation posts into. */
const STOCK_JOURNAL_CODE = "STJ";

/** What the Type column and the panel call an entry. */
function entryType(entry: { move_type: string; journal_id: string }, stockJournalId?: string): string {
  return stockJournalId && entry.journal_id === stockJournalId ? "stock" : entry.move_type;
}

/** The source-document link's wording. */
function documentLinkLabel(documentType: string | null | undefined): string {
  if (documentType === "receipt") return "Open receipt →";
  if (documentType === "delivery") return "Open delivery →";
  return "Open source document →";
}

const STATE_TABS = [
  { value: "",       label: "All" },
  { value: "draft",  label: "Draft" },
  { value: "posted", label: "Posted" },
];

/** Dates in the company's format (CB-04). */
function useFmt() {
  const { formatDate } = useSettings();
  return function fmtDate(d: string | null) {
    return d ? formatDate(d) : <span className="text-muted-foreground">—</span>;
  };
}

// Search, filters, sort and page live in the URL (CB-16).
const FILTER_DEFAULTS = {
  q: "",
  state: "",
  type: "",
  partner: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

function sumLines(entry: AccountMoveResponse, field: "debit" | "credit"): number {
  return entry.lines.reduce((acc, l) => acc + parseFloat(l[field] || "0"), 0);
}

/** Whether an entry is a refund/reversal — used for reference-column display. */
function isReversal(entry: AccountMoveResponse): boolean {
  return entry.move_type === "out_refund" || entry.move_type === "in_refund";
}

/**
 * Cash-flow display sign (positive = money in to the company):
 *   Customer Invoice (out_invoice) + / Vendor Bill Reversal (in_refund) +
 *   Vendor Bill (in_invoice) − / Customer Credit Note (out_refund) −
 *   Payment / Misc → neutral (+).
 */
function displaySign(moveType: string): 1 | -1 {
  return moveType === "in_invoice" || moveType === "out_refund" ? -1 : 1;
}

// ── Detail slide-over (entry editor) ──────────────────────────────────────────

function EntrySlideOver({
  entryId,
  journals,
  accounts,
  stockJournalId,
  onClose,
}: {
  entryId: string;
  journals: Map<string, string>;
  accounts: Map<string, AccountInfo>;
  stockJournalId?: string;
  onClose: () => void;
}) {
  const router = useRouter();
  const fmt = useFmt();

  const { data: entry, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.journalEntries.detail(entryId),
    queryFn: () => fetchJournalEntry(entryId),
  });
  const error = queryError?.message ?? null;

  useEffect(() => {
    const handler = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", handler);
    return () => { document.removeEventListener("keydown", handler); };
  }, [onClose]);

  const drTotal = entry ? sumLines(entry, "debit") : 0;
  const crTotal = entry ? sumLines(entry, "credit") : 0;
  const balanced = Math.abs(drTotal - crTotal) < 0.01;

  return (
    <>
      <div className="fixed inset-0 z-40 bg-black/40" onClick={onClose} aria-hidden="true" />
      <div
        className="fixed inset-y-0 right-0 z-50 flex w-full flex-col bg-card shadow-xl sm:w-[min(64vw,900px)]"
        role="dialog"
        aria-modal="true"
      >
        {/* Header */}
        <div className="flex shrink-0 items-center justify-between border-b border-border px-6 py-4">
          <div className="flex items-center gap-3">
            <span className="font-mono text-base font-semibold text-foreground">
              {entry ? (entry.name === "/" ? "Draft Entry" : entry.name) : "…"}
            </span>
            {entry && <StatePill state={entry.state} />}
          </div>
          <button
            onClick={onClose}
            className="rounded-md p-1 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            aria-label="Close panel"
          >
            <X className="size-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {error}
            </div>
          )}

          {loading ? (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                {Array.from({ length: 4 }).map((_, i) => (
                  <div key={i} className="space-y-1.5">
                    <div className="h-3 w-16 animate-pulse rounded bg-muted" />
                    <div className="h-4 w-28 animate-pulse rounded bg-muted" />
                  </div>
                ))}
              </div>
              <div className="h-40 animate-pulse rounded-xl bg-muted" />
            </div>
          ) : entry ? (
            <>
              {/* Meta grid */}
              <div className="grid grid-cols-2 gap-x-6 gap-y-4 rounded-xl border border-border bg-card p-5 sm:grid-cols-4">
                {[
                  ["Journal", journals.get(entry.journal_id) ?? entry.journal_id.slice(0, 8) + "…"],
                  // Not "Customer": this list holds vendor bills and stock
                  // entries too, and a receipt from a supplier showing under a
                  // column headed Customer reads as the wrong record.
                  ["Contact", entry.partner_name ?? "—"],
                  ["Date", fmt(entry.date)],
                  ["Reference", isReversal(entry) ? (entry.source_number ?? entry.ref ?? "—") : (entry.ref ?? "—")],
                  ["Type", <MoveTypeTag key="t" type={entryType(entry, stockJournalId)} />],
                ].map(([label, value], i) => (
                  <div key={i} className="min-w-0">
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{label}</p>
                    <div className="mt-1 truncate text-sm font-medium text-foreground">{value}</div>
                  </div>
                ))}
              </div>

              {/* Source document link */}
              {(() => {
                const href = journalEntryDocumentHref(entry);
                return href ? (
                  <Link href={href} className="inline-flex items-center gap-1 text-sm text-primary hover:underline">
                    {documentLinkLabel(entry.document_type)}
                  </Link>
                ) : null;
              })()}

              {/* Journal items */}
              <div>
                <h3 className="mb-3 flex items-center gap-2 text-base font-semibold text-foreground">
                  <BookOpen className="size-4 text-muted-foreground" />
                  Journal Items
                </h3>
                <div className={t.card}>
                  <div className={t.scroll}>
                    <table className={t.table}>
                      <thead>
                        <tr>
                          <th className={t.th} style={{ width: 220 }}>Account</th>
                          <th className={t.th}>Label</th>
                          <th className={t.thRight} style={{ width: 130 }}>Debit</th>
                          <th className={t.thRight} style={{ width: 130 }}>Credit</th>
                        </tr>
                      </thead>
                      <tbody>
                        {entry.lines.length === 0 ? (
                          <tr>
                            <td colSpan={4} className="px-4 py-6 text-center text-sm text-muted-foreground">No lines</td>
                          </tr>
                        ) : (
                          entry.lines.map((line) => {
                            const acct = accounts.get(line.account_id);
                            return (
                              <tr key={line.id} className={cn(t.row)}>
                                <td className={t.cell}>
                                  {acct ? (
                                    <span className="inline-flex items-baseline gap-1.5">
                                      <span className="font-mono text-xs text-muted-foreground">{acct.code}</span>
                                      <button
                                        type="button"
                                        onClick={() => router.push(`/accounting/chart-of-accounts/${line.account_id}`)}
                                        className="font-medium text-primary hover:underline"
                                      >
                                        {acct.name}
                                      </button>
                                    </span>
                                  ) : (
                                    <span className="font-mono text-xs text-muted-foreground">{line.account_id.slice(0, 8)}…</span>
                                  )}
                                </td>
                                <td className={cn(t.cell, t.muted)}>{richTextToPlain(line.name)}</td>
                                <td className={cn(t.cell, "text-right")}>
                                  <Money value={line.debit} dashZero />
                                </td>
                                <td className={cn(t.cell, "text-right")}>
                                  <Money value={line.credit} dashZero />
                                </td>
                              </tr>
                            );
                          })
                        )}
                      </tbody>
                      {entry.lines.length > 0 && (
                        <tfoot>
                          <tr className={t.subtotalRow}>
                            <td colSpan={2} className="px-4 py-2.5 text-right text-xs font-semibold uppercase tracking-wider text-muted-foreground">Totals</td>
                            <td className="px-4 py-2.5 text-right"><Money value={drTotal} strong /></td>
                            <td className="px-4 py-2.5 text-right"><Money value={crTotal} strong /></td>
                          </tr>
                        </tfoot>
                      )}
                    </table>
                  </div>
                </div>
              </div>

              {/* Balance bar */}
              {entry.lines.length > 0 && (
                <div
                  className={cn(
                    "flex items-center gap-3 rounded-lg px-4 py-3 text-sm font-semibold",
                    balanced
                      ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
                      : "bg-rose-50 text-rose-700 dark:bg-rose-950/50 dark:text-rose-300",
                  )}
                >
                  {balanced ? <Check className="size-4" /> : <X className="size-4" />}
                  {balanced ? "Entry is balanced" : "Entry is not balanced"}
                  <span className="ml-auto font-mono text-xs">Debit {formatCurrency(drTotal, "USD")}</span>
                  <span className="opacity-40">=</span>
                  <span className="font-mono text-xs">Credit {formatCurrency(crTotal, "USD")}</span>
                </div>
              )}
            </>
          ) : null}
        </div>
      </div>
    </>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

function JournalEntriesPageContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const fmt = useFmt();
  const perms = useAppPermissions("journal_entries");
  const { filters, setFilters, isFiltered } = useUrlFilters(FILTER_DEFAULTS);
  const stateFilter = filters.state;
  const typeFilter = filters.type;
  const partnerFilter = filters.partner;
  const page = filters.page;
  const sortState = { sort: filters.sort, dir: filters.dir as SortDir };
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });
  const sort = sortParam(filters.sort, filters.dir as SortDir);

  const [selectedId, setSelectedId] = useState<string | null>(null);

  // Deep link: /accounting/journal-entries?entry=<moveId> opens that entry.
  useEffect(() => {
    const entryId = searchParams.get("entry");
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (entryId) setSelectedId(entryId);
  }, [searchParams]);

  const { data: journalsData } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    staleTime: 5 * 60 * 1000,
  });

  const { data: accountsData } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccounts(),
    staleTime: 5 * 60 * 1000,
  });

  const { data: partners = [] } = useQuery({
    queryKey: queryKeys.partners.all(),
    queryFn: () => fetchAllPages((p) => getPartners({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const stockJournalId = journalsData?.find((j) => j.code === STOCK_JOURNAL_CODE)?.id;
  /* "Inventory Valuation" and "Miscellaneous" are both `misc` entries, told
     apart by journal; every other choice is a move type as before. */
  const typeParams =
    typeFilter === "stock"
      ? { journal_id: stockJournalId }
      : typeFilter === "misc"
        ? { move_type: "misc", exclude_journal_id: stockJournalId }
        : { move_type: typeFilter || undefined };

  const { data, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.journalEntries.list({
      q: filters.q,
      state: stateFilter,
      move_type: typeFilter,
      partner_id: partnerFilter,
      sort,
      page,
      size: PAGE_SIZE,
    }),
    queryFn: () => getJournalEntries({
      q: filters.q || undefined,
      state: stateFilter || undefined,
      ...typeParams,
      partner_id: partnerFilter || undefined,
      sort,
      page,
      size: PAGE_SIZE,
    }),
    // The stock journal's id comes from the journals list; wait for it rather
    // than briefly showing every entry under "Inventory Valuation".
    enabled: typeFilter !== "stock" || Boolean(stockJournalId),
  });

  const entries = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;
  const error = queryError?.message ?? null;

  const journalMap = useMemo(
    () => new Map((journalsData ?? []).map((j) => [j.id, j.name])),
    [journalsData],
  );
  const accountMap = useMemo(
    () => new Map((accountsData ?? []).map((a) => [a.id, { code: a.code, name: a.name }])),
    [accountsData],
  );

  return (
    <div className="flex h-full flex-col overflow-auto">
      <div className="mx-auto flex w-full max-w-370 flex-col gap-5 p-6">
        <AccountingPageHeader
          crumb={[{ label: "Accounting", href: "/accounting" }, { label: "Journal Entries" }]}
          title="Journal Entries"
          actions={
            <div className="flex items-center gap-3">
              {!loading && (
                <span className="text-sm font-medium text-muted-foreground">
                  {totalItems.toLocaleString()} entries
                </span>
              )}
              {perms.canCreate && (
              <Link
                href="/accounting/journal-entries/new"
                className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-2 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90"
              >
                <Plus className="size-4" /> New Entry
              </Link>
              )}
            </div>
          }
        />

        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        {/* Filters */}
        <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
          <div className="flex items-center gap-1 rounded-lg border border-border bg-card p-1 shrink-0">
            {STATE_TABS.map((tab) => (
              <button
                key={tab.value}
                onClick={() => setFilters({ state: tab.value, page: 1 })}
                className={cn(
                  "rounded-md px-3.5 py-1.5 text-xs font-semibold transition-colors",
                  stateFilter === tab.value
                    ? "bg-accent text-accent-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="w-52 shrink-0" aria-label="Filter by type">
            <SearchableSelect
              value={typeFilter}
              onChange={(v) => setFilters({ type: v, page: 1 })}
              options={MOVE_TYPE_OPTS}
              placeholder="All Types"
            />
          </div>

          <div className="w-56 shrink-0" aria-label="Filter by partner">
            <SearchableSelect
              value={partnerFilter}
              onChange={(v) => setFilters({ partner: v, page: 1 })}
              options={[
                { value: "", label: "All partners" },
                ...partners.map((p) => ({ value: p.id, label: p.name })),
              ]}
              placeholder="All partners"
            />
          </div>

          <ListSearch
            value={filters.q}
            onChange={(q) => setFilters({ q, page: 1 })}
            placeholder="Search entry #, reference or contact…"
          />
        </div>

        {/* Table */}
        <div className={t.card}>
          <div className="max-h-[64vh] overflow-auto">
            <table className={t.table}>
              <thead>
                <tr>
                  <SortTh field="name" state={sortState} onSort={onSort} className={t.th} style={{ width: 150 }}>Entry #</SortTh>
                  <SortTh field="date" state={sortState} onSort={onSort} className={t.th} style={{ width: 120 }}>Date</SortTh>
                  <SortTh field="journal" state={sortState} onSort={onSort} className={t.th}>Journal</SortTh>
                  <SortTh field="partner" state={sortState} onSort={onSort} className={t.th}>Contact</SortTh>
                  <SortTh field="ref" state={sortState} onSort={onSort} className={t.th}>Reference</SortTh>
                  <SortTh field="move_type" state={sortState} onSort={onSort} className={t.th} style={{ width: 170 }}>Type</SortTh>
                  <SortTh field="state" state={sortState} onSort={onSort} className={t.th} style={{ width: 110 }}>State</SortTh>
                  <th className={t.thCenter} style={{ width: 70 }}>Lines</th>
                  <th className={t.thRight} style={{ width: 140 }}>Total</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  Array.from({ length: 10 }).map((_, i) => (
                    <tr key={i} className="animate-pulse border-b border-border">
                      {Array.from({ length: 9 }).map((__, j) => (
                        <td key={j} className="px-4 py-3"><div className="h-3 w-full rounded bg-muted" /></td>
                      ))}
                    </tr>
                  ))
                ) : entries.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="px-4 py-16 text-center">
                      <div className="flex flex-col items-center gap-2">
                        <FileX className="size-10 text-muted-foreground/30" />
                        <p className="text-sm text-muted-foreground">No journal entries found</p>
                        {isFiltered && (
                          <p className="text-xs text-muted-foreground">Try a different search or clear the filters.</p>
                        )}
                      </div>
                    </td>
                  </tr>
                ) : (
                  entries.map((entry) => {
                    const signed = displaySign(entry.move_type) * sumLines(entry, "debit");
                    return (
                      <tr
                        key={entry.id}
                        onClick={() => setSelectedId(entry.id)}
                        className={cn(t.row, t.rowClickable)}
                      >
                        <td className={t.cell}>
                          {entry.name === "/" ? (
                            <span className="italic text-muted-foreground">Draft</span>
                          ) : (() => {
                            const href = journalEntryDocumentHref(entry);
                            return href ? (
                              <button
                                type="button"
                                onClick={(e) => { e.stopPropagation(); router.push(href); }}
                                className={t.ref}
                                title="Open source document"
                              >
                                {entry.name}
                              </button>
                            ) : (
                              <span className={t.ref}>{entry.name}</span>
                            );
                          })()}
                        </td>
                        <td className={cn(t.cell, "font-mono text-xs", t.muted)}>{fmt(entry.date)}</td>
                        <td className={cn(t.cell, "font-medium")}>
                          {journalMap.get(entry.journal_id) ?? (
                            <span className="text-muted-foreground">{entry.journal_id.slice(0, 8)}…</span>
                          )}
                        </td>
                        <td className={cn(t.cell, "max-w-45 truncate")} title={entry.partner_name ?? undefined}>
                          {entry.partner_name ?? <span className="text-muted-foreground/50">—</span>}
                        </td>
                        <td className={cn(t.cell, t.muted, "max-w-45 truncate")}>
                          {(() => {
                            const reference = isReversal(entry) ? (entry.source_number ?? entry.ref) : entry.ref;
                            return reference
                              ? <span className={isReversal(entry) && entry.source_number ? "font-mono" : undefined}>{reference}</span>
                              : <span className="text-muted-foreground/50">—</span>;
                          })()}
                        </td>
                        <td className={t.cell}><MoveTypeTag type={entryType(entry, stockJournalId)} /></td>
                        <td className={t.cell}><StatePill state={entry.state} /></td>
                        <td className={cn(t.cell, "text-center font-mono text-xs", t.muted)}>{entry.lines.length}</td>
                        <td className={cn(t.cell, "text-right")}>
                          <Money value={signed} strong sign={signed < 0} reversed={isReversal(entry)} />
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
              {!loading && entries.length > 0 && (() => {
                const pageTotal = entries.reduce((acc, e) => {
                  const amt = sumLines(e, "debit");
                  return acc + (isReversal(e) ? -amt : displaySign(e.move_type) * amt);
                }, 0);
                return (
                  <tfoot>
                    <tr className={t.subtotalRow}>
                      <td colSpan={8} className="px-4 py-2.5 text-right text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                        Page total
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <Money value={pageTotal} strong sign={pageTotal < 0} />
                      </td>
                    </tr>
                  </tfoot>
                );
              })()}
            </table>
          </div>
        </div>

        {/* Pagination */}
        {!loading && totalPages > 1 && (
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, totalItems)} of {totalItems}
            </span>
            <div className="flex items-center gap-1">
              <button
                disabled={page <= 1}
                onClick={() => setFilters({ page: page - 1 })}
                aria-label="Previous page"
                title="Previous page"
                className="flex size-7 items-center justify-center rounded-md border border-border transition-colors hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <ChevronLeft className="size-3.5" />
              </button>
              <span className="px-2">{page} / {totalPages}</span>
              <button
                disabled={page >= totalPages}
                onClick={() => setFilters({ page: page + 1 })}
                aria-label="Next page"
                title="Next page"
                className="flex size-7 items-center justify-center rounded-md border border-border transition-colors hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <ChevronRight className="size-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Detail slide-over */}
      {selectedId && (
        <EntrySlideOver
          key={selectedId}
          entryId={selectedId}
          journals={journalMap}
          accounts={accountMap}
          stockJournalId={stockJournalId}
          onClose={() => setSelectedId(null)}
        />
      )}
    </div>
  );
}

export default function JournalEntriesPage() {
  return (
    <PermissionGate appId="accounting" action="read" fallback={<AccessDenied />}>
      <JournalEntriesPageContent />
    </PermissionGate>
  );
}
