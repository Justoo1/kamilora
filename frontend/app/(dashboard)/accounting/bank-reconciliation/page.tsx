"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import Link from "next/link";
import { Plus, RefreshCw, Trash2 } from "lucide-react";
import {
  listBankStatements,
  fetchJournals,
  deleteBankStatement,
  BANK_STATEMENT_PAGER_SCOPE,
  type BankStatementListItem,
  type BankStatementState,
} from "@/lib/accounting";
import { AccountingPageHeader } from "../components/ui/AccountingPageHeader";
import { StatePill } from "../components/ui/StatePill";
import { Money } from "../components/ui/Money";
import { ledger } from "../components/ui/table-styles";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useSettings } from "@/context/settings-context";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { useUrlFilters } from "@/lib/use-url-filters";
import { rememberRecordList } from "@/lib/record-pager";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { toast } from "@/lib/toast";
import { ListSearch } from "../components/ListSearch";
import { SortTh } from "../components/SortTh";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useRouter } from "next/navigation";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 20;
const STATE_OPTS: { value: BankStatementState | ""; label: string }[] = [
  { value: "", label: "All" },
  { value: "draft", label: "Draft" },
  { value: "open", label: "Open" },
  { value: "reconciled", label: "Reconciled" },
];

// Search, filters, sort and page live in the URL (CB-16).
const FILTER_DEFAULTS = {
  q: "",
  state: "",
  journal: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

function BankReconciliationList() {
  const router = useRouter();
  const qc = useQueryClient();
  const { formatDate } = useSettings();
  const perms = useAppPermissions("bank_reconciliation");
  const { filters, setFilters, isFiltered } = useUrlFilters(FILTER_DEFAULTS);
  const journalFilter = filters.journal;
  const stateFilter = filters.state as BankStatementState | "";
  const page = filters.page;
  const sortState = { sort: filters.sort, dir: filters.dir as SortDir };
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });
  // Ids awaiting delete confirmation: one row's Delete, or the bulk selection.
  const [deleteIds, setDeleteIds] = useState<string[] | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const { data: allJournals = [] } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    staleTime: 5 * 60 * 1000,
  });
  const journals = useMemo(
    () => allJournals.filter((j) => j.type === "bank" || j.type === "cash"),
    [allJournals],
  );

  // The list's query without its page — the record pager re-runs it for other pages.
  const listQuery = {
    journal_id: journalFilter || undefined,
    state: stateFilter || undefined,
    q: filters.q || undefined,
    sort: sortParam(filters.sort, filters.dir as SortDir),
  };
  const listParams = { ...listQuery, page, size: PAGE_SIZE };
  const { data: stmtPage, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.bankStatements.list(listParams),
    queryFn: () => listBankStatements(listParams),
  });

  const items = useMemo(() => stmtPage?.items ?? [], [stmtPage]);
  const totalPages = stmtPage?.pages ?? 1;
  const totalItems = stmtPage?.total ?? 0;
  const error = queryError?.message ?? null;

  // Opening a statement saves this page and the list's query, so the
  // reconciliation page's ‹ › step through the register in this order.
  function openStatement(stmtId: string) {
    rememberRecordList(
      BANK_STATEMENT_PAGER_SCOPE,
      { total: totalItems, pageSize: PAGE_SIZE, pages: { [stmtPage?.page ?? page]: items.map((i) => i.id) }, query: listQuery },
      stmtId,
    );
    router.push(`/accounting/bank-reconciliation/${stmtId}`);
  }

  const journalName = (id: string) =>
    journals.find((j) => j.id === id)?.name ?? id;

  const draftIds = useMemo(() => items.filter((i) => i.state === "draft").map((i) => i.id), [items]);
  const allDraftsSelected = draftIds.length > 0 && draftIds.every((id) => selected.has(id));
  const canDelete = perms.canDelete;

  const deleteMutation = useMutation({
    mutationFn: async (ids: string[]) => {
      const results = await Promise.allSettled(ids.map((id) => deleteBankStatement(id)));
      const failures = results.filter((r): r is PromiseRejectedResult => r.status === "rejected");
      if (failures.length) {
        const first = failures[0].reason;
        throw new Error(
          ids.length === 1 && first instanceof Error
            ? first.message
            : `${failures.length} of ${ids.length} statement(s) couldn't be deleted. Only draft statements can be deleted.`,
        );
      }
      return ids.length;
    },
    onSuccess: (count) => {
      toast(count === 1 ? "Statement deleted" : `Deleted ${count} statements`);
      setSelected(new Set());
      setDeleteIds(null);
    },
    onSettled: () => qc.invalidateQueries({ queryKey: queryKeys.accounting.bankStatements.all() }),
  });

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleAll() {
    setSelected((prev) => {
      const next = new Set(prev);
      if (allDraftsSelected) draftIds.forEach((id) => next.delete(id));
      else draftIds.forEach((id) => next.add(id));
      return next;
    });
  }

  const deleteNames = (deleteIds ?? [])
    .map((id) => items.find((i) => i.id === id)?.name)
    .filter(Boolean)
    .join(", ");

  function progressPct(item: BankStatementListItem) {
    if (!item.line_count) return 0;
    return Math.round((item.reconciled_count / item.line_count) * 100);
  }

  return (
    <div className="space-y-6 p-6">
      <AccountingPageHeader
        crumb={[{ label: "Accounting", href: "/accounting" }, { label: "Bank Reconciliation" }]}
        title="Bank Reconciliation"
        subtitle="Match bank statement transactions to your GL entries"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {canDelete && selected.size > 0 && (
              <button
                type="button"
                onClick={() => { deleteMutation.reset(); setDeleteIds([...selected]); }}
                className="inline-flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3.5 py-2 text-sm font-medium text-destructive hover:bg-destructive/5"
              >
                <Trash2 className="size-4" />
                Delete ({selected.size})
              </button>
            )}
            {perms.canCreate && (
              <Link
                href="/accounting/bank-reconciliation/new"
                className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3.5 py-2 text-sm font-semibold text-primary-foreground shadow-sm hover:bg-primary/90"
              >
                <Plus className="size-4" />
                New Statement
              </Link>
            )}
          </div>
        }
      />

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex rounded-lg border border-border overflow-hidden text-sm">
          {STATE_OPTS.map((opt) => (
            <button
              key={opt.value}
              onClick={() => setFilters({ state: opt.value, page: 1 })}
              className={cn(
                "px-3 py-1.5 transition-colors",
                stateFilter === opt.value
                  ? "bg-primary text-primary-foreground font-semibold"
                  : "bg-background text-muted-foreground hover:bg-muted",
                "border-r border-border last:border-0"
              )}
            >
              {opt.label}
            </button>
          ))}
        </div>
        <div className="w-52 shrink-0" aria-label="Filter by journal">
          <SearchableSelect
            value={journalFilter}
            onChange={(v) => setFilters({ journal: v, page: 1 })}
            options={[{ value: "", label: "All Journals" }, ...journals.map((j) => ({ value: j.id, label: j.name }))]}
            placeholder="All Journals"
          />
        </div>
        <ListSearch
          value={filters.q}
          onChange={(q) => setFilters({ q, page: 1 })}
          placeholder="Search statement or journal…"
        />
        <button
          onClick={() => qc.invalidateQueries({ queryKey: queryKeys.accounting.bankStatements.all() })}
          className="ml-auto inline-flex items-center gap-1.5 rounded-lg border border-border bg-background px-3 py-1.5 text-sm hover:bg-muted"
        >
          <RefreshCw className="size-3.5" />
          Refresh
        </button>
      </div>

      {/* Table */}
      {error ? (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">{error}</div>
      ) : (
        <div className={ledger.card}>
          <div className={ledger.scroll}>
            <table className={ledger.table}>
              <thead>
                <tr>
                  {canDelete && (
                    <th className={cn(ledger.th, "w-10")}>
                      <input
                        type="checkbox"
                        aria-label="Select all draft statements on this page"
                        title={draftIds.length ? "Select all draft statements" : "Only draft statements can be deleted"}
                        checked={allDraftsSelected}
                        disabled={draftIds.length === 0}
                        onChange={toggleAll}
                        className="size-3.5 accent-primary"
                      />
                    </th>
                  )}
                  <SortTh field="name" state={sortState} onSort={onSort} className={ledger.th}>Reference</SortTh>
                  <SortTh field="journal" state={sortState} onSort={onSort} className={ledger.th}>Journal</SortTh>
                  <SortTh field="date" state={sortState} onSort={onSort} className={ledger.th}>Date</SortTh>
                  <SortTh field="balance_start" state={sortState} onSort={onSort} align="right" className={ledger.thRight}>Opening Balance</SortTh>
                  <SortTh field="balance_end_statement" state={sortState} onSort={onSort} align="right" className={ledger.thRight}>Closing Balance</SortTh>
                  <th className={ledger.thCenter}>Progress</th>
                  <SortTh field="state" state={sortState} onSort={onSort} align="center" className={ledger.thCenter}>Status</SortTh>
                  <th className={ledger.th}><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  Array.from({ length: 5 }).map((_, i) => (
                    <tr key={i} className={ledger.row}>
                      {Array.from({ length: canDelete ? 9 : 8 }).map((_, j) => (
                        <td key={j} className={ledger.cell}>
                          <div className="h-4 rounded bg-muted animate-pulse" />
                        </td>
                      ))}
                    </tr>
                  ))
                ) : items.length === 0 ? (
                  <tr>
                    <td colSpan={canDelete ? 9 : 8} className="px-4 py-12 text-center text-sm text-muted-foreground">
                      {isFiltered
                        ? "No bank statements match these filters."
                        : "No bank statements found. Create one to get started."}
                    </td>
                  </tr>
                ) : (
                  items.map((item) => {
                    const pct = progressPct(item);
                    return (
                      <tr
                        key={item.id}
                        className={cn(ledger.row, ledger.rowClickable)}
                        onClick={() => openStatement(item.id)}
                      >
                        {canDelete && (
                          <td className={ledger.cell} onClick={(e) => e.stopPropagation()}>
                            <input
                              type="checkbox"
                              aria-label={`Select ${item.name}`}
                              title={item.state === "draft" ? "Select" : "Only draft statements can be deleted"}
                              disabled={item.state !== "draft"}
                              checked={selected.has(item.id)}
                              onChange={() => toggle(item.id)}
                              className="size-3.5 accent-primary"
                            />
                          </td>
                        )}
                        <td className={cn(ledger.cell, "max-w-48 truncate")} title={item.name}>
                          <span className={ledger.ref}>{item.name}</span>
                        </td>
                        <td className={cn(ledger.cell, ledger.muted)}>
                          {journalName(item.journal_id)}
                        </td>
                        <td className={cn(ledger.cell, ledger.muted, "whitespace-nowrap")}>{formatDate(item.date)}</td>
                        <td className={cn(ledger.cell, "text-right")}>
                          <Money value={item.balance_start} />
                        </td>
                        <td className={cn(ledger.cell, "text-right")}>
                          <Money value={item.balance_end_statement} />
                        </td>
                        <td className={cn(ledger.cell, "text-center min-w-[120px]")}>
                          <div className="flex items-center gap-2">
                            <div className="flex-1 overflow-hidden rounded-full bg-muted h-1.5">
                              <div
                                className={cn(
                                  "h-full rounded-full transition-all",
                                  pct === 100 ? "bg-emerald-500" : "bg-primary"
                                )}
                                style={{ width: `${pct}%` }}
                              />
                            </div>
                            <span className="text-xs text-muted-foreground whitespace-nowrap">
                              {item.reconciled_count}/{item.line_count}
                            </span>
                          </div>
                        </td>
                        <td className={cn(ledger.cell, "text-center")}>
                          <StatePill state={item.state} />
                        </td>
                        <td className={ledger.cell} onClick={(e) => e.stopPropagation()}>
                          {item.state === "draft" && canDelete && (
                            <button
                              onClick={() => { deleteMutation.reset(); setDeleteIds([item.id]); }}
                              className="rounded px-2 py-1 text-xs text-destructive hover:bg-destructive/10 disabled:opacity-50"
                            >
                              Delete
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>{totalItems} statement{totalItems !== 1 ? "s" : ""}</span>
          <div className="flex items-center gap-2">
            <button
              onClick={() => setFilters({ page: Math.max(1, page - 1) })}
              disabled={page === 1}
              className="rounded-lg border border-border px-3 py-1.5 hover:bg-muted disabled:opacity-40"
            >
              Previous
            </button>
            <span className="px-1">
              Page {page} of {totalPages}
            </span>
            <button
              onClick={() => setFilters({ page: Math.min(totalPages, page + 1) })}
              disabled={page === totalPages}
              className="rounded-lg border border-border px-3 py-1.5 hover:bg-muted disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      )}

      {/* Delete confirmation */}
      <ConfirmDialog
        open={deleteIds !== null}
        title={deleteIds && deleteIds.length > 1 ? `Delete ${deleteIds.length} statements?` : "Delete bank statement?"}
        message={`Delete draft statement${deleteIds && deleteIds.length > 1 ? "s" : ""} ${deleteNames}? This cannot be undone.`}
        pending={deleteMutation.isPending}
        error={deleteMutation.error}
        onConfirm={() => deleteIds && deleteMutation.mutate(deleteIds)}
        onCancel={() => setDeleteIds(null)}
      />
    </div>
  );
}

export default function BankReconciliationPage() {
  return (
    <PermissionGate appId="bank_reconciliation" action="read" fallback={<AccessDenied />}>
      <BankReconciliationList />
    </PermissionGate>
  );
}
