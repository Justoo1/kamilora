"use client";

import { useState, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import {
  fetchAccountsFiltered,
  deleteAccount,
  updateAccount,
  ACCOUNT_PAGER_SCOPE,
  type AccountResponse,
} from "@/lib/accounting";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import { nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { toast } from "@/lib/toast";
import { rememberRecordIds } from "@/lib/record-pager";
import { AccountTypeSection } from "./components/AccountTypeSection";
import { AddAccountModal } from "./components/AddAccountModal";
import { EditAccountModal } from "./components/EditAccountModal";
import { AccountingPageHeader } from "../components/ui/AccountingPageHeader";
import { AccountJournalItemsDrawer } from "../components/ui/AccountJournalItemsDrawer";
import { ListSearch } from "../components/ListSearch";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useAppPermissions } from "@/lib/use-app-permissions";

const TYPE_ORDER = ["asset", "liability", "equity", "income", "expense"] as const;
const TYPE_LABELS: Record<string, string> = {
  asset: "Assets",
  liability: "Liabilities",
  equity: "Equity",
  income: "Revenue",
  expense: "Expenses",
};

const FILTER_DEFAULTS = { q: "", archived: false, sort: "", dir: "asc" as SortDir };

const SORT_ACCESSORS = {
  code: (a: AccountResponse) => a.code,
  name: (a: AccountResponse) => a.name,
  type: (a: AccountResponse) => a.type,
  reconcilable: (a: AccountResponse) => (a.is_reconcilable ? 1 : 0),
  balance: (a: AccountResponse) => parseFloat(a.balance ?? "0"),
  status: (a: AccountResponse) => (a.is_active ? 0 : 1),
};

function ChartOfAccountsContent() {
  const perms = useAppPermissions("accounts");

  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const showInactive = filters.archived;
  const search = filters.q;
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters(nextSort(sortState, field));

  const [addOpen, setAddOpen] = useState(false);
  const [editTarget, setEditTarget] = useState<AccountResponse | null>(null);
  const [archiveTarget, setArchiveTarget] = useState<AccountResponse | null>(null);
  const [archiveError, setArchiveError] = useState<unknown>(null);
  const [deleteTarget, setDeleteTarget] = useState<AccountResponse | null>(null);
  const [deleteError, setDeleteError] = useState<unknown>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [drawerAccount, setDrawerAccount] = useState<AccountResponse | null>(null);

  const qc = useQueryClient();
  const { data: accounts = [], isLoading: loading } = useQuery({
    queryKey: [...queryKeys.accounting.accounts(), { showInactive }],
    queryFn: () => fetchAccountsFiltered(showInactive ? undefined : true),
    staleTime: 30_000,
  });

  function openArchive(account: AccountResponse) {
    setArchiveError(null);
    setArchiveTarget(account);
  }

  function openDelete(account: AccountResponse) {
    setDeleteError(null);
    setDeleteTarget(account);
  }

  async function handleArchiveConfirm() {
    if (!archiveTarget) return;
    setArchiveError(null);
    setTogglingId(archiveTarget.id);
    try {
      await updateAccount(archiveTarget.id, { is_active: false });
      setArchiveTarget(null);
      toast("Account archived");
      qc.invalidateQueries({ queryKey: queryKeys.accounting.accounts() });
    } catch (err) {
      setArchiveError(err);
    } finally {
      setTogglingId(null);
    }
  }

  async function handleReactivate(id: string) {
    setTogglingId(id);
    try {
      await updateAccount(id, { is_active: true });
      toast("Account restored");
      qc.invalidateQueries({ queryKey: queryKeys.accounting.accounts() });
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't restore the account.", "error");
    } finally {
      setTogglingId(null);
    }
  }

  async function handleDeleteConfirm() {
    if (!deleteTarget) return;
    setDeleteError(null);
    setTogglingId(deleteTarget.id);
    try {
      await deleteAccount(deleteTarget.id);
      setDeleteTarget(null);
      toast("Account deleted");
      qc.invalidateQueries({ queryKey: queryKeys.accounting.accounts() });
    } catch (err) {
      setDeleteError(err);
    } finally {
      setTogglingId(null);
    }
  }

  const query = search.trim().toLowerCase();
  const filtered = useMemo(() => {
    const matched = query
      ? accounts.filter(
          (a) =>
            a.code.toLowerCase().includes(query) ||
            a.name.toLowerCase().includes(query),
        )
      : accounts;
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, SORT_ACCESSORS);
  }, [accounts, query, filters.sort, filters.dir]);

  // Class totals come from every fetched account of the type, never just the
  // rows the search left on screen.
  const grouped = useMemo(
    () =>
      TYPE_ORDER.map((type) => {
        const all = accounts.filter((a) => a.type === type);
        return {
          type,
          label: TYPE_LABELS[type],
          accounts: filtered.filter((a) => a.type === type),
          totalCount: all.length,
          subtotal: all.reduce((acc, a) => acc + parseFloat(a.balance ?? "0"), 0),
        };
      }),
    [accounts, filtered],
  );

  return (
    <div className="mx-auto flex w-full max-w-370 flex-col gap-6 p-6">
      {/* Header */}
      <AccountingPageHeader
        crumb={[{ label: "Accounting" }, { label: "Configuration" }, { label: "Chart of Accounts" }]}
        title="Chart of Accounts"
        subtitle="Manage your company's ledger accounts"
        actions={
          perms.canCreate ? (
            <button
              onClick={() => setAddOpen(true)}
              className="inline-flex h-9 items-center gap-1.5 rounded-md bg-primary px-3 text-sm font-medium text-primary-foreground hover:bg-primary/90"
            >
              <Plus className="size-4" />
              Add Account
            </button>
          ) : undefined
        }
      />

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex w-64 max-w-full">
          <ListSearch
            value={search}
            onChange={(q) => setFilters({ q })}
            placeholder="Search by code or name…"
          />
        </div>

        <label className="flex cursor-pointer items-center gap-2 text-sm text-foreground">
          <button
            type="button"
            role="switch"
            aria-checked={showInactive}
            aria-label="Show archived accounts"
            onClick={() => setFilters({ archived: !showInactive })}
            className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors focus:outline-none focus:ring-2 focus:ring-ring focus:ring-offset-2 ${
              showInactive ? "bg-primary" : "bg-input"
            }`}
          >
            <span
              className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow-lg ring-0 transition-transform ${
                showInactive ? "translate-x-4" : "translate-x-0"
              }`}
            />
          </button>
          Show archived accounts
        </label>

        <span className="ml-auto hidden text-xs text-muted-foreground sm:block">
          Click any account to view its journal items
        </span>
      </div>

      {/* Table */}
      {loading ? (
        <div className="space-y-6">
          {TYPE_ORDER.map((type) => (
            <div key={type} className="space-y-2">
              <div className="h-4 w-24 animate-pulse rounded bg-muted" />
              {[...Array(3)].map((_, i) => (
                <div key={i} className="h-10 w-full animate-pulse rounded bg-muted/50" />
              ))}
            </div>
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <p className="py-12 text-center text-sm text-muted-foreground">
          {query ? `No accounts match "${search.trim()}".` : "No accounts found."}
        </p>
      ) : (
        <div className="space-y-8 rounded-lg border border-border bg-card p-4">
          {grouped.map(({ type, label, accounts: typeAccounts, subtotal, totalCount }) => (
            <AccountTypeSection
              key={type}
              title={label}
              accounts={typeAccounts}
              subtotal={subtotal}
              totalCount={totalCount}
              sortState={sortState}
              onSort={onSort}
              onRowClick={setDrawerAccount}
              onArchive={openArchive}
              onReactivate={handleReactivate}
              onEdit={setEditTarget}
              onDelete={openDelete}
              canEdit={perms.canUpdate}
              canToggle={perms.canDelete}
              canDelete={perms.canDelete}
              togglingId={togglingId}
            />
          ))}
        </div>
      )}

      {/* Add Account Modal */}
      <AddAccountModal
        open={addOpen}
        onClose={() => setAddOpen(false)}
        onCreated={() => {
          setAddOpen(false);
          qc.invalidateQueries({ queryKey: queryKeys.accounting.accounts() });
        }}
      />

      {/* Edit Account Modal */}
      <EditAccountModal
        open={!!editTarget}
        account={editTarget}
        onClose={() => setEditTarget(null)}
        onUpdated={() => {
          setEditTarget(null);
          qc.invalidateQueries({ queryKey: queryKeys.accounting.accounts() });
        }}
      />

      {/* Archive confirmation */}
      <ConfirmDialog
        open={!!archiveTarget}
        title="Archive Account"
        destructive={false}
        confirmLabel="Archive"
        pending={!!archiveTarget && togglingId === archiveTarget.id}
        error={archiveError}
        onConfirm={handleArchiveConfirm}
        onCancel={() => { setArchiveTarget(null); setArchiveError(null); }}
        message={
          <>
            Archive{" "}
            <span className="font-medium text-foreground break-words">
              {archiveTarget?.code} — {archiveTarget?.name}
            </span>
            ? It will be hidden from new transactions but its history will be preserved. You can restore it at any time.
          </>
        }
      />

      {/* Delete confirmation */}
      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete Account"
        confirmLabel="Delete permanently"
        pending={!!deleteTarget && togglingId === deleteTarget.id}
        error={deleteError}
        onConfirm={handleDeleteConfirm}
        onCancel={() => { setDeleteTarget(null); setDeleteError(null); }}
        message={
          <div className="space-y-2">
            <p>
              Permanently delete{" "}
              <span className="font-medium text-foreground break-words">
                {deleteTarget?.code} — {deleteTarget?.name}
              </span>
              ? This cannot be undone.
            </p>
            <p className="text-xs">
              Accounts with journal entries or journal defaults cannot be deleted — archive them instead.
            </p>
          </div>
        }
      />

      {/* Journal-items drawer */}
      <AccountJournalItemsDrawer
        account={drawerAccount}
        onClose={() => setDrawerAccount(null)}
        // Every account on screen, class by class as shown, so the account page's ‹ › follow this list.
        onOpenFullPage={(a) =>
          rememberRecordIds(
            ACCOUNT_PAGER_SCOPE,
            grouped.flatMap((g) => g.accounts.map((acc) => acc.id)),
            a.id,
          )
        }
      />
    </div>
  );
}

export default function ChartOfAccountsPage() {
  return (
    <PermissionGate appId="accounts" action="read" fallback={<AccessDenied />}>
      <ChartOfAccountsContent />
    </PermissionGate>
  );
}
