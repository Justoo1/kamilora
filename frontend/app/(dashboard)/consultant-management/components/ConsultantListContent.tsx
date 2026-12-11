"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Loader2,
  Plus,
  Search,
  Trash2,
  Users,
} from "lucide-react";

import {
  bulkDeleteConsultants,
  CONSULTANT_STATUS_LABELS,
  CONSULTANT_PAGER_SCOPE,
  CONSULTANT_STATUSES,
  getConsultants,
  type ConsultantListItem,
  type ConsultantStatus,
} from "@/lib/consultant-management";
import { ApiError } from "@/lib/api-client";
import { ariaSort, nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { rememberRecordList } from "@/lib/record-pager";
import { useDebouncedValue } from "@/lib/use-list-state";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SortHeader } from "@/components/shared/SortHeader";
import { ConsultantAvatar } from "./ConsultantAvatar";
import { ConsultantStatusBadge } from "./ConsultantStatusBadge";

const PAGE_SIZE = 24;

type StatusFilter = ConsultantStatus | "";

const STATUS_TABS: { value: StatusFilter; label: string }[] = [
  { value: "", label: "All" },
  ...CONSULTANT_STATUSES.map((value) => ({ value, label: CONSULTANT_STATUS_LABELS[value] })),
];

// Search, status tab, page and column sort all live in the URL, so a filtered
// or sorted view is a shareable link (CB-16).
const FILTER_DEFAULTS = {
  q: "",
  status: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

// Column headings → backend sort keys (services.CONSULTANT_SORT_COLUMNS).
const SORT_COLUMNS: { field: string; label: string }[] = [
  { field: "name", label: "Name" },
  { field: "job_title", label: "Job Title" },
  { field: "manager", label: "Manager" },
  { field: "status", label: "Status" },
  { field: "work_email", label: "Contact" },
];

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3"><div className="size-3.5 rounded bg-muted" /></td>
      <td className="px-4 py-3">
        <div className="flex items-center gap-3">
          <div className="size-8 rounded-full bg-muted shrink-0" />
          <div className="h-3 bg-muted rounded w-32" />
        </div>
      </td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-28" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-36" /></td>
      <td className="px-4 py-3"><div className="h-4 bg-muted rounded-full w-20" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-24" /></td>
    </tr>
  );
}

export function ConsultantListContent() {
  const router = useRouter();
  const qc = useQueryClient();

  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const statusFilter = (filters.status || "") as StatusFilter;
  const page = filters.page;
  const sortState = { sort: filters.sort, dir: filters.dir === "desc" ? "desc" : "asc" } as const;
  // The URL takes every keystroke; the request waits until typing pauses.
  const search = useDebouncedValue(filters.q.trim());
  // Selection is page-scoped, not dataset-wide — cleared whenever the page
  // or a filter changes rather than tracked across the full result set.
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [deleteTargets, setDeleteTargets] = useState<ConsultantListItem[] | null>(null);

  const sort = sortParam(sortState.sort, sortState.dir);
  const listQuery = {
    q: search || undefined,
    status: statusFilter || undefined,
    sort,
  };
  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.consultantManagement.consultants.list({
      q: search || null,
      status: statusFilter || null,
      sort: sort ?? null,
      page,
    }),
    queryFn: () => getConsultants({ ...listQuery, page, size: PAGE_SIZE }),
  });

  const items = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;

  // Opening a consultant saves this page and its query, so the consultant
  // page's ‹ › step through the list in this order, loading further pages as needed.
  function openConsultant(id: string) {
    rememberRecordList(
      CONSULTANT_PAGER_SCOPE,
      {
        total: totalItems,
        pageSize: PAGE_SIZE,
        pages: { [data?.page ?? page]: items.map((c) => c.id) },
        query: listQuery,
      },
      id,
    );
    router.push(`/consultant-management/${id}`);
  }
  const isFiltered = search !== "" || statusFilter !== "";

  function handleStatusTab(value: StatusFilter) {
    setFilters({ status: value, page: 1 });
    setSelectedIds(new Set());
  }

  function handleSearch(v: string) {
    setFilters({ q: v, page: 1 });
    setSelectedIds(new Set());
  }

  function handleSort(field: string) {
    setFilters({ ...nextSort(sortState, field), page: 1 });
    setSelectedIds(new Set());
  }

  function changePage(next: number) {
    setFilters({ page: next });
    setSelectedIds(new Set());
  }

  function toggleSelected(id: string) {
    setSelectedIds((ids) => {
      const next = new Set(ids);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const allOnPageSelected = items.length > 0 && items.every((c) => selectedIds.has(c.id));

  function toggleSelectAll() {
    setSelectedIds((ids) => {
      if (allOnPageSelected) return new Set();
      const next = new Set(ids);
      items.forEach((c) => next.add(c.id));
      return next;
    });
  }

  const {
    mutate: runBulkDelete,
    isPending: deleting,
    data: deleteResult,
    error: deleteError,
    reset: resetDeleteResult,
  } = useMutation({
    mutationFn: (ids: string[]) => bulkDeleteConsultants(ids),
    onSuccess: (result) => {
      qc.invalidateQueries({ queryKey: queryKeys.consultantManagement.consultants.all() });
      setSelectedIds(new Set());
      if (result.failed.length === 0) setDeleteTargets(null);
    },
  });

  function openDeleteModal(targets: ConsultantListItem[]) {
    resetDeleteResult();
    setDeleteTargets(targets);
  }

  function handleDeleteConfirm() {
    if (!deleteTargets) return;
    runBulkDelete(deleteTargets.map((c) => c.id));
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Consultant Management</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Consultants</h1>
        </div>
        <PermissionGate appId="consultant_management" action="create">
          <button
            onClick={() => router.push("/consultant-management/new")}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New Consultant
          </button>
        </PermissionGate>
      </div>

      {selectedIds.size > 0 && (
        <div className="flex items-center justify-between px-4 py-2 border-b border-border bg-muted/30 shrink-0">
          <span className="text-xs font-medium text-foreground">
            {selectedIds.size} selected
          </span>
          <div className="flex items-center gap-3">
            <button
              onClick={() => setSelectedIds(new Set())}
              className="text-xs font-medium text-muted-foreground hover:text-foreground transition-colors"
            >
              Clear
            </button>
            <PermissionGate appId="consultant_management" action="delete">
              <button
                onClick={() =>
                  openDeleteModal(items.filter((c) => selectedIds.has(c.id)))
                }
                className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
              >
                <Trash2 className="size-3.5" />
                Delete Selected
              </button>
            </PermissionGate>
          </div>
        </div>
      )}

      <div className="flex-1 overflow-auto px-4 py-4 flex flex-col gap-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error.message}
          </div>
        )}

        {/* Filter bar */}
        <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:flex-wrap">
          <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0 overflow-x-auto">
            {STATUS_TABS.map((tab) => (
              <button
                key={tab.value}
                onClick={() => handleStatusTab(tab.value)}
                className={cn(
                  "whitespace-nowrap rounded-md px-3 py-1 text-xs font-medium transition-colors",
                  statusFilter === tab.value
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="relative flex-1 min-w-[180px]">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
            <input
              type="search"
              aria-label="Search consultants"
              placeholder="Search name, email, job title…"
              maxLength={255}
              value={filters.q}
              onChange={(e) => handleSearch(e.target.value)}
              className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
        </div>

        {/* Table */}
        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th className="px-4 py-2.5 text-left w-8">
                    <input
                      type="checkbox"
                      aria-label="Select all consultants on this page"
                      checked={allOnPageSelected}
                      onChange={toggleSelectAll}
                      className="size-3.5 rounded border-border accent-primary"
                    />
                  </th>
                  {SORT_COLUMNS.map((col) => (
                    <th
                      key={col.field}
                      aria-sort={ariaSort(col.field, sortState)}
                      className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap"
                    >
                      <SortHeader field={col.field} state={sortState} onSort={handleSort}>
                        {col.label}
                      </SortHeader>
                    </th>
                  ))}
                  <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                    Actions
                  </th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
                ) : items.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-16 text-center">
                      <div className="flex flex-col items-center gap-2">
                        <Users className="size-10 text-muted-foreground/30" />
                        <p className="text-sm text-muted-foreground">
                          {isFiltered ? "No consultants match these filters" : "No consultants yet"}
                        </p>
                      </div>
                    </td>
                  </tr>
                ) : (
                  items.map((c) => (
                    <tr
                      key={c.id}
                      onClick={() => openConsultant(c.id)}
                      className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors cursor-pointer"
                    >
                      <td className="px-4 py-3" onClick={(e) => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          aria-label={`Select ${c.name}`}
                          checked={selectedIds.has(c.id)}
                          onChange={() => toggleSelected(c.id)}
                          className="size-3.5 rounded border-border accent-primary"
                        />
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-3">
                          <ConsultantAvatar name={c.name} photo={c.photo} size="sm" />
                          <div className="min-w-0">
                            <p
                              className="font-medium text-foreground text-sm truncate max-w-[200px]"
                              title={c.name}
                            >
                              {c.name}
                            </p>
                            {c.tags.length > 0 && (
                              <p className="text-[11px] text-muted-foreground truncate max-w-[200px]">
                                {c.tags.join(", ")}
                              </p>
                            )}
                          </div>
                        </div>
                      </td>
                      <td
                        className="px-4 py-3 text-sm text-foreground max-w-[220px] truncate"
                        title={c.job_title ?? undefined}
                      >
                        {c.job_title ?? <span className="text-muted-foreground opacity-40">—</span>}
                      </td>
                      <td className="px-4 py-3 text-sm text-foreground">
                        {(c.manager ?? c.consultant_manager)?.name ?? (
                          <span className="text-muted-foreground opacity-40">—</span>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <ConsultantStatusBadge status={c.status} />
                      </td>
                      <td
                        className="px-4 py-3 text-xs text-muted-foreground max-w-[220px] truncate"
                        title={c.work_email ?? undefined}
                      >
                        {c.work_email ?? <span className="opacity-40">—</span>}
                      </td>
                      <td className="px-4 py-3 text-right" onClick={(e) => e.stopPropagation()}>
                        <PermissionGate appId="consultant_management" action="delete">
                          <button
                            onClick={() => openDeleteModal([c])}
                            aria-label={`Delete ${c.name}`}
                            title="Delete"
                            className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-destructive hover:bg-destructive/5 transition-colors ml-auto"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </PermissionGate>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {!loading && totalPages > 1 && (
            <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
              <span>
                Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, totalItems)} of{" "}
                {totalItems}
              </span>
              <div className="flex items-center gap-1">
                <button
                  disabled={page <= 1}
                  onClick={() => changePage(page - 1)}
                  aria-label="Previous page"
                  title="Previous page"
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  <ChevronLeft className="size-3.5" />
                </button>
                <span className="px-2">
                  {page} / {totalPages}
                </span>
                <button
                  disabled={page >= totalPages}
                  onClick={() => changePage(page + 1)}
                  aria-label="Next page"
                  title="Next page"
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  <ChevronRight className="size-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      <Modal
        open={!!deleteTargets}
        onClose={() => setDeleteTargets(null)}
        title={
          deleteTargets && deleteTargets.length === 1
            ? "Delete Consultant"
            : `Delete ${deleteTargets?.length ?? 0} Consultants`
        }
      >
        <p className="text-sm text-muted-foreground">
          Are you sure you want to delete{" "}
          <strong>{deleteTargets?.map((c) => c.name).join(", ")}</strong>? This action cannot be
          undone.
        </p>

        {deleteError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {deleteError instanceof ApiError ? deleteError.message : "Failed to delete."}
          </div>
        )}

        {deleteResult && deleteResult.failed.length > 0 && (
          <div className="mt-3 flex flex-col gap-1.5 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2.5 text-xs text-destructive">
            <span className="font-medium">
              {deleteResult.deleted_ids.length} deleted, {deleteResult.failed.length} could not be
              deleted:
            </span>
            <ul className="flex flex-col gap-0.5 pl-4 list-disc">
              {deleteResult.failed.map((f) => {
                const target = deleteTargets?.find((c) => c.id === f.id);
                return (
                  <li key={f.id}>
                    {target?.name ?? f.id} — {f.reason}
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setDeleteTargets(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            {deleteResult ? "Close" : "Cancel"}
          </button>
          {!deleteResult && (
            <button
              onClick={handleDeleteConfirm}
              disabled={deleting}
              className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
            >
              {deleting && <Loader2 className="size-3.5 animate-spin" />}
              Delete
            </button>
          )}
        </div>
      </Modal>
    </div>
  );
}
