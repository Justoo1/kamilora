"use client";

/**
 * Journal Items: every debit/credit line, with the Matching column/filter and
 * the Unreconciled definition redefined from Odoo's own (spec 5 / 9.2) --
 * `reconciled = false AND amount_residual <> 0`, so a half-paid line doesn't
 * read as settled. No bulk delete: posted items are immutable: selection
 * exists only inside the matching-group drawer, not here.
 */

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, ChevronLeft, ChevronRight, FileX } from "lucide-react";
import { cn } from "@/lib/utils";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { fetchAccounts, fetchAllPages } from "@/lib/accounting";
import { fetchJournalItems, type JournalItemResponse } from "@/lib/accounting-reconciliation";
import { getPartners } from "@/lib/partners";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { AccountingPageHeader, Money, StatePill, ledger as t } from "../components/ui";
import { ListSearch } from "../components/ListSearch";
import { SortTh } from "../components/SortTh";
import { MatchingGroupDrawer } from "./components/MatchingGroupDrawer";

const PAGE_SIZE = 50;

const MATCHING_OPTS = [
  { value: "", label: "Any matching state" },
  { value: "any", label: "Fully or partially matched" },
  { value: "A", label: "Fully matched" },
  { value: "P", label: "Partially matched" },
  { value: "none", label: "Unmatched" },
];

const STATE_TABS = [
  { value: "posted", label: "Posted" },
  { value: "draft", label: "Draft" },
  { value: "all", label: "All" },
];

const FILTER_DEFAULTS = {
  q: "",
  state: "posted" as "posted" | "draft" | "all",
  account: "",
  partner: "",
  matching: "",
  unreconciled: false,
  receivable: false,
  payable: false,
  overdue: false,
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

function MatchingBadge({
  item,
  onOpen,
}: {
  item: JournalItemResponse;
  onOpen: () => void;
}) {
  if (!item.matching_number) {
    return <span className="text-muted-foreground/50">—</span>;
  }
  const isFull = item.matching_number !== "P";
  return (
    <button
      type="button"
      onClick={onOpen}
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 font-mono text-xs transition-colors",
        isFull
          ? "border border-emerald-500/40 bg-emerald-50 text-emerald-700 hover:bg-emerald-100 dark:bg-emerald-950/50 dark:text-emerald-300"
          : "border border-amber-500/40 bg-transparent text-amber-700 hover:bg-amber-50 dark:text-amber-300",
      )}
      title="Open matching group"
    >
      {item.matching_number}
    </button>
  );
}

function JournalItemsPageContent() {
  const perms = useAppPermissions("accounting");
  const { formatDate } = useSettings();
  const { filters, setFilters, reset, isFiltered } = useUrlFilters(FILTER_DEFAULTS);
  const sortState = { sort: filters.sort, dir: filters.dir as SortDir };
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });
  const sort = sortParam(filters.sort, filters.dir as SortDir);

  const [groupLineId, setGroupLineId] = useState<string | null>(null);
  const [groupCode, setGroupCode] = useState<string | null>(null);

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

  const accountMap = useMemo(
    () => new Map((accountsData ?? []).map((a) => [a.id, { code: a.code, name: a.name }])),
    [accountsData],
  );

  // Typing a code directly ("A123") jumps to that group instead of a text
  // search — the search box doubles as the matching-code lookup (spec 5.2).
  const typedCode = /^a\d+$/i.test(filters.q.trim()) ? filters.q.trim().toUpperCase() : null;

  const params = {
    q: typedCode ? undefined : filters.q || undefined,
    matching: typedCode ?? (filters.matching || undefined),
    state: filters.state,
    account_id: filters.account || undefined,
    partner_id: filters.partner || undefined,
    unreconciled: filters.unreconciled || undefined,
    receivable: filters.receivable || undefined,
    payable: filters.payable || undefined,
    overdue: filters.overdue || undefined,
    sort,
    page: filters.page,
    size: PAGE_SIZE,
  };

  const { data, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.journalItems.list(params),
    queryFn: () => fetchJournalItems(params),
  });

  const items = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;
  const error = queryError?.message ?? null;

  const pageTotals = items.reduce(
    (acc, item) => {
      acc.debit += parseFloat(item.debit || "0");
      acc.credit += parseFloat(item.credit || "0");
      acc.balance += parseFloat(item.balance || "0");
      acc.open += parseFloat(item.amount_residual || "0");
      return acc;
    },
    { debit: 0, credit: 0, balance: 0, open: 0 },
  );

  return (
    <div className="flex h-full flex-col overflow-auto">
      <div className="mx-auto flex w-full max-w-370 flex-col gap-5 p-6">
        <AccountingPageHeader
          crumb={[{ label: "Accounting", href: "/accounting" }, { label: "Journal Items" }]}
          title="Journal Items"
          actions={
            !loading && (
              <span className="text-sm font-medium text-muted-foreground">
                {totalItems.toLocaleString()} items
              </span>
            )
          }
        />

        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        {/* Filters */}
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <div className="flex items-center gap-1 rounded-lg border border-border bg-card p-1 shrink-0">
              {STATE_TABS.map((tab) => (
                <button
                  key={tab.value}
                  onClick={() => setFilters({ state: tab.value as typeof filters.state, page: 1 })}
                  className={cn(
                    "rounded-md px-3.5 py-1.5 text-xs font-semibold transition-colors",
                    filters.state === tab.value
                      ? "bg-accent text-accent-foreground"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <div className="w-56 shrink-0" aria-label="Filter by account">
              <SearchableSelect
                value={filters.account}
                onChange={(v) => setFilters({ account: v, page: 1 })}
                options={[
                  { value: "", label: "All accounts" },
                  ...(accountsData ?? []).map((a) => ({
                    value: a.id,
                    label: `${a.code} — ${a.name}`,
                  })),
                ]}
                placeholder="All accounts"
              />
            </div>

            <div className="w-56 shrink-0" aria-label="Filter by partner">
              <SearchableSelect
                value={filters.partner}
                onChange={(v) => setFilters({ partner: v, page: 1 })}
                options={[
                  { value: "", label: "All partners" },
                  ...partners.map((p) => ({ value: p.id, label: p.name })),
                ]}
                placeholder="All partners"
              />
            </div>

            <div className="w-52 shrink-0" aria-label="Filter by matching state">
              <SearchableSelect
                value={filters.matching}
                onChange={(v) => setFilters({ matching: v, page: 1 })}
                options={MATCHING_OPTS}
                placeholder="Any matching state"
              />
            </div>

            <ListSearch
              value={filters.q}
              onChange={(q) => setFilters({ q, page: 1 })}
              placeholder="Search label, reference, account… or a matching code like A123"
            />
          </div>

          <div className="flex flex-wrap items-center gap-4 text-xs text-muted-foreground">
            {[
              ["unreconciled", "Unreconciled (open residual)"],
              ["receivable", "Receivable accounts"],
              ["payable", "Payable accounts"],
              ["overdue", "Overdue"],
            ].map(([key, label]) => (
              <label key={key} className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={filters[key as keyof typeof FILTER_DEFAULTS] as boolean}
                  onChange={(e) => setFilters({ [key]: e.target.checked, page: 1 } as never)}
                />
                {label}
              </label>
            ))}
            {isFiltered && (
              <button onClick={reset} className="text-primary hover:underline">
                Clear filters
              </button>
            )}
          </div>
        </div>

        {/* Table */}
        <div className={t.card}>
          <div className="max-h-[64vh] overflow-auto">
            <table className={t.table}>
              <thead>
                <tr>
                  <SortTh field="date" state={sortState} onSort={onSort} className={t.th} style={{ width: 110 }}>Date</SortTh>
                  <SortTh field="journal" state={sortState} onSort={onSort} className={t.th}>Journal</SortTh>
                  <SortTh field="account" state={sortState} onSort={onSort} className={t.th}>Account</SortTh>
                  <SortTh field="partner" state={sortState} onSort={onSort} className={t.th}>Partner</SortTh>
                  <SortTh field="name" state={sortState} onSort={onSort} className={t.th}>Label</SortTh>
                  <th className={t.th} style={{ width: 90 }}>Matching</th>
                  <SortTh field="due_date" state={sortState} onSort={onSort} className={t.th} style={{ width: 100 }}>Due</SortTh>
                  <SortTh field="debit" state={sortState} onSort={onSort} align="right" className={t.thRight} style={{ width: 110 }}>Debit</SortTh>
                  <SortTh field="credit" state={sortState} onSort={onSort} align="right" className={t.thRight} style={{ width: 110 }}>Credit</SortTh>
                  <SortTh field="balance" state={sortState} onSort={onSort} align="right" className={t.thRight} style={{ width: 110 }}>Balance</SortTh>
                  <SortTh field="amount_residual" state={sortState} onSort={onSort} align="right" className={t.thRight} style={{ width: 110 }}>Open</SortTh>
                  <th className={t.thCenter} style={{ width: 90 }}>State</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  Array.from({ length: 10 }).map((_, i) => (
                    <tr key={i} className="animate-pulse border-b border-border">
                      {Array.from({ length: 12 }).map((__, j) => (
                        <td key={j} className="px-4 py-3"><div className="h-3 w-full rounded bg-muted" /></td>
                      ))}
                    </tr>
                  ))
                ) : items.length === 0 ? (
                  <tr>
                    <td colSpan={12} className="px-4 py-16 text-center">
                      <div className="flex flex-col items-center gap-2">
                        <FileX className="size-10 text-muted-foreground/30" />
                        <p className="text-sm text-muted-foreground">No journal items found</p>
                        {isFiltered && (
                          <p className="text-xs text-muted-foreground">Try a different search or clear the filters.</p>
                        )}
                      </div>
                    </td>
                  </tr>
                ) : (
                  items.map((item) => {
                    const account = accountMap.get(item.account_id);
                    return (
                      <tr key={item.id} className={t.row}>
                        <td className={cn(t.cell, "font-mono text-xs", t.muted)}>{formatDate(item.date)}</td>
                        <td className={cn(t.cell, "max-w-32 truncate")} title={item.journal_name}>{item.journal_name}</td>
                        <td className={cn(t.cell, "max-w-45 truncate")} title={`${item.account_code} — ${item.account_name}`}>
                          <span className="font-mono text-xs text-muted-foreground mr-1.5">
                            {account?.code ?? item.account_code}
                          </span>
                          {account?.name ?? item.account_name}
                        </td>
                        <td className={cn(t.cell, "max-w-40 truncate")} title={item.partner_name ?? undefined}>
                          {item.partner_name ?? <span className="text-muted-foreground/50">—</span>}
                        </td>
                        <td className={cn(t.cell, t.muted, "max-w-56 truncate")} title={item.ref ?? item.name}>
                          {item.name !== "/" ? item.name : (item.ref ?? "—")}
                        </td>
                        <td className={t.cell}>
                          <MatchingBadge
                            item={item}
                            onOpen={() => {
                              setGroupLineId(item.id);
                              setGroupCode(item.matching_number);
                            }}
                          />
                        </td>
                        <td className={cn(t.cell, "font-mono text-xs", t.muted)}>
                          {item.due_date ? formatDate(item.due_date) : "—"}
                        </td>
                        <td className={cn(t.cell, "text-right")}><Money value={item.debit} dashZero /></td>
                        <td className={cn(t.cell, "text-right")}><Money value={item.credit} dashZero /></td>
                        <td className={cn(t.cell, "text-right")}><Money value={item.balance} sign /></td>
                        <td className={cn(t.cell, "text-right")}>
                          <Money value={item.amount_residual} sign={parseFloat(item.amount_residual) !== 0} />
                        </td>
                        <td className={cn(t.cell, "text-center")}><StatePill state={item.move_state} /></td>
                      </tr>
                    );
                  })
                )}
              </tbody>
              {!loading && items.length > 0 && (
                <tfoot>
                  <tr className={t.subtotalRow}>
                    <td colSpan={7} className="px-4 py-2.5 text-right text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Page total
                    </td>
                    <td className="px-4 py-2.5 text-right"><Money value={pageTotals.debit} strong /></td>
                    <td className="px-4 py-2.5 text-right"><Money value={pageTotals.credit} strong /></td>
                    <td className="px-4 py-2.5 text-right"><Money value={pageTotals.balance} strong sign /></td>
                    <td className="px-4 py-2.5 text-right"><Money value={pageTotals.open} strong sign /></td>
                    <td />
                  </tr>
                </tfoot>
              )}
            </table>
          </div>
        </div>

        {!loading && totalPages > 1 && (
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>
              Showing {(filters.page - 1) * PAGE_SIZE + 1}–{Math.min(filters.page * PAGE_SIZE, totalItems)} of {totalItems}
            </span>
            <div className="flex items-center gap-1">
              <button
                disabled={filters.page <= 1}
                onClick={() => setFilters({ page: filters.page - 1 })}
                aria-label="Previous page"
                title="Previous page"
                className="flex size-7 items-center justify-center rounded-md border border-border transition-colors hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <ChevronLeft className="size-3.5" />
              </button>
              <span className="px-2">{filters.page} / {totalPages}</span>
              <button
                disabled={filters.page >= totalPages}
                onClick={() => setFilters({ page: filters.page + 1 })}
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

      {groupLineId && (
        <MatchingGroupDrawer
          key={groupLineId}
          lineId={groupLineId}
          matchingCode={groupCode}
          canUnreconcile={perms.has("unreconcile")}
          onClose={() => setGroupLineId(null)}
          onChanged={() => {
            // Invalidation happens inside the drawer; closing refreshes the list.
          }}
        />
      )}
    </div>
  );
}

export default function JournalItemsPage() {
  return (
    <PermissionGate appId="accounting" action="read" fallback={<AccessDenied />}>
      <JournalItemsPageContent />
    </PermissionGate>
  );
}
