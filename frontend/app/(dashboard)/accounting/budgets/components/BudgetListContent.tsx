"use client";

/**
 * Every budget of the company. Search (name, notes), the state filter and
 * the sorted column live in the URL (`useUrlFilters`). A row opens the
 * budget. Deleting (a row or a selection) is a Budget Admin's, always
 * confirmed, and only for drafts: approved and cancelled budgets can't be
 * ticked, and the server lists any it refused.
 */

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  FilterInput,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  SortableTh,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  BUDGET_LIMITS,
  BUDGET_STATE_LABELS,
  bulkDeleteBudgets,
  deleteBudget,
  listBudgets,
  type BudgetBulkDeleteResult,
  type BudgetListItem,
  type BudgetState,
} from "@/lib/budgets";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

import { Money } from "../../components/ui";
import { BudgetStateBadge } from "./BudgetStateBadge";

const FILTER_DEFAULTS = {
  q: "",
  state: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

function BudgetListInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { formatDate, defaultCurrency } = useSettings();
  const perms = useAppPermissions("budgets");

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [rowToDelete, setRowToDelete] = useState<BudgetListItem | null>(null);
  const [deleteResult, setDeleteResult] = useState<BudgetBulkDeleteResult | null>(null);

  const params = {
    q: filters.q.trim() || undefined,
    state: (filters.state || undefined) as BudgetState | undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.accounting.budgets.list(params),
    queryFn: () => listBudgets(params),
  });
  const rows = data?.items ?? [];
  const selectable = rows.filter((r) => r.state === "draft");
  const allOnPageSelected =
    selectable.length > 0 && selectable.every((r) => selected.has(r.id));

  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) selectable.forEach((r) => next.delete(r.id));
      else selectable.forEach((r) => next.add(r.id));
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  /** A selection that outlives a filter change would delete rows no longer
   *  on screen, so it is cleared with every change. */
  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };
  const onSort = (field: string) => changeFilters({ ...nextSort(sortState, field), page: 1 });

  const afterDelete = () =>
    queryClient.invalidateQueries({ queryKey: queryKeys.accounting.budgets.all() });

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteBudgets([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setDeleteResult(result);
      if (result.deleted > 0) toast(`${result.deleted} budget${result.deleted === 1 ? "" : "s"} deleted`);
      afterDelete();
    },
  });

  const rowMutation = useMutation({
    mutationFn: (id: string) => deleteBudget(id),
    onSuccess: () => {
      setRowToDelete(null);
      setDeleteResult(null);
      toast("Budget deleted");
      afterDelete();
    },
  });

  const filtered = Boolean(filters.q) || Boolean(filters.state);
  const colSpan = perms.canDelete ? 9 : 7;

  return (
    <>
      <ListPage
        title="Budgets"
        crumbs={[{ label: "Accounting", href: "/accounting" }]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selected.size > 0 && perms.canDelete && (
              <GhostButton
                onClick={() => {
                  bulkMutation.reset();
                  setConfirmOpen(true);
                }}
              >
                Delete ({selected.size})
              </GhostButton>
            )}
            {perms.canCreate && (
              <PrimaryButton onClick={() => router.push("/accounting/budgets/new")}>
                New Budget
              </PrimaryButton>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search budgets…"
              aria-label="Search budgets by name or notes"
              maxLength={BUDGET_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <FilterSelect
              aria-label="State"
              value={filters.state}
              onChange={(e) => changeFilters({ state: e.target.value, page: 1 })}
            >
              <option value="">All states</option>
              {(Object.keys(BUDGET_STATE_LABELS) as BudgetState[]).map((s) => (
                <option key={s} value={s}>
                  {BUDGET_STATE_LABELS[s]}
                </option>
              ))}
            </FilterSelect>
          </>
        }
        footer={
          data ? (
            <Pager
              page={data.page}
              pages={data.pages}
              size={data.size}
              total={data.total}
              onPage={(page) => changeFilters({ page })}
              busy={isFetching}
              noun="budgets"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the budgets.")}
          </div>
        )}
        {deleteResult && deleteResult.failed.length > 0 && (
          <div
            role="status"
            className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm"
          >
            <div>
              <p className="font-medium text-foreground">
                {deleteResult.deleted} budget{deleteResult.deleted === 1 ? "" : "s"} deleted.{" "}
                {deleteResult.failed.length} could not be deleted:
              </p>
              <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted-foreground">
                {deleteResult.failed.map((f) => (
                  <li key={f.id}>
                    <span className="font-medium text-foreground">{f.label}</span>: {f.reason}
                  </li>
                ))}
              </ul>
            </div>
            <button
              type="button"
              onClick={() => setDeleteResult(null)}
              className="shrink-0 text-xs text-muted-foreground hover:text-foreground"
            >
              Dismiss
            </button>
          </div>
        )}

        <ListTable
          minWidth="min-w-[960px]"
          head={
            <>
              {perms.canDelete && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    disabled={selectable.length === 0}
                    title={selectable.length === 0 ? "No draft budgets on this page" : undefined}
                    aria-label="Select all draft budgets on this page"
                    className="size-3.5 cursor-pointer disabled:cursor-not-allowed"
                  />
                </Th>
              )}
              <SortableTh field="name" state={sortState} onSort={onSort}>
                Name
              </SortableTh>
              <SortableTh field="date_from" state={sortState} onSort={onSort}>
                Start
              </SortableTh>
              <SortableTh field="date_to" state={sortState} onSort={onSort}>
                End
              </SortableTh>
              <SortableTh field="state" state={sortState} onSort={onSort}>
                State
              </SortableTh>
              <SortableTh field="line_count" state={sortState} onSort={onSort} align="right">
                Lines
              </SortableTh>
              <SortableTh field="total_income" state={sortState} onSort={onSort} align="right">
                Income
              </SortableTh>
              <SortableTh field="total_expense" state={sortState} onSort={onSort} align="right">
                Expense
              </SortableTh>
              {perms.canDelete && (
                <Th>
                  <span className="sr-only">Actions</span>
                </Th>
              )}
            </>
          }
        >
          {rows.map((r) => {
            const isDraft = r.state === "draft";
            return (
              <Tr
                key={r.id}
                highlight={selected.has(r.id)}
                onClick={() => router.push(`/accounting/budgets/${r.id}`)}
              >
                {perms.canDelete && (
                  <Td>
                    <input
                      type="checkbox"
                      checked={selected.has(r.id)}
                      disabled={!isDraft}
                      title={isDraft ? undefined : "Only draft budgets can be deleted."}
                      onChange={() => toggleOne(r.id)}
                      onClick={(e) => e.stopPropagation()}
                      aria-label={`Select ${r.name}`}
                      className="size-3.5 cursor-pointer disabled:cursor-not-allowed"
                    />
                  </Td>
                )}
                <Td className="max-w-[20rem]">
                  <span className="block truncate font-medium" title={r.name}>
                    {r.name}
                  </span>
                </Td>
                <Td className="whitespace-nowrap">{formatDate(r.date_from)}</Td>
                <Td className="whitespace-nowrap">{formatDate(r.date_to)}</Td>
                <Td>
                  <BudgetStateBadge state={r.state} />
                </Td>
                <Td align="right" className="tabular-nums">
                  {r.line_count}
                </Td>
                <Td align="right">
                  <Money value={r.total_income} currency={defaultCurrency} />
                </Td>
                <Td align="right">
                  <Money value={r.total_expense} currency={defaultCurrency} />
                </Td>
                {perms.canDelete && (
                  <Td align="right">
                    <button
                      type="button"
                      aria-label={`Delete ${r.name}`}
                      title={isDraft ? "Delete budget" : "Only draft budgets can be deleted."}
                      disabled={!isDraft}
                      onClick={(e) => {
                        e.stopPropagation();
                        rowMutation.reset();
                        setRowToDelete(r);
                      }}
                      className="rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <Trash2 className="size-4" aria-hidden="true" />
                    </button>
                  </Td>
                )}
              </Tr>
            );
          })}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colSpan} align="center">
                <span className="text-muted-foreground">
                  {data === undefined
                    ? error
                      ? "—"
                      : "Loading budgets…"
                    : filtered
                      ? "No budgets match these filters."
                      : "No budgets yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} budget${selected.size === 1 ? "" : "s"}?`}
        message={
          <>
            {selected.size === 1 ? "The draft budget is" : "These draft budgets are"} removed for good,
            with {selected.size === 1 ? "its" : "their"} lines. Their audit trail is kept.
          </>
        }
        confirmLabel="Delete permanently"
        destructive
        pending={bulkMutation.isPending}
        error={bulkMutation.error ?? undefined}
        onConfirm={() => bulkMutation.mutate()}
        onCancel={() => {
          bulkMutation.reset();
          setConfirmOpen(false);
        }}
      />
      <ConfirmDialog
        open={rowToDelete !== null}
        title="Delete this budget?"
        message={
          rowToDelete ? (
            <>
              <strong>{rowToDelete.name}</strong> ({formatDate(rowToDelete.date_from)} to{" "}
              {formatDate(rowToDelete.date_to)}) is removed for good with its {rowToDelete.line_count}{" "}
              line{rowToDelete.line_count === 1 ? "" : "s"}.
            </>
          ) : null
        }
        confirmLabel="Delete permanently"
        destructive
        pending={rowMutation.isPending}
        error={rowMutation.error ?? undefined}
        onConfirm={() => rowToDelete && rowMutation.mutate(rowToDelete.id)}
        onCancel={() => {
          rowMutation.reset();
          setRowToDelete(null);
        }}
      />
    </>
  );
}

export function BudgetListContent() {
  return (
    <PermissionGate appId="budgets" action="read" fallback={<AccessDenied />}>
      <BudgetListInner />
    </PermissionGate>
  );
}
