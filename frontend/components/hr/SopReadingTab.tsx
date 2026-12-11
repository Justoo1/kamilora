"use client";

import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";

import { useAppPermissions } from "@/lib/use-app-permissions";
import { PrintMenu, SignOffPanel, useHrDate } from "@/components/hr/document-signoff";
import {
  SUB_LIST_PAGE_SIZE,
  SubListSearch,
  useClampPage,
  useSubListState,
} from "@/components/hr/sub-list";
import { Pager, SortableTh } from "@/components/erp";
import {
  type SopReadStatus,
  type SopReadingState,
  getEmployeeSopReadings,
} from "@/lib/hr";
import { type SortState, nextSort, sortParam } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";

const STATUS_PILL: Record<SopReadStatus, string> = {
  unread: "bg-amber-500/10 text-amber-700 dark:text-amber-400",
  updated: "bg-sky-500/10 text-sky-700 dark:text-sky-400",
  read: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
};

const STATUS_TEXT: Record<SopReadStatus, string> = {
  unread: "Unread",
  updated: "Updated — must be read",
  read: "Read",
};

const STATE_TABS: { value: SopReadingState; label: string }[] = [
  { value: "active", label: "Active" },
  { value: "archived", label: "Archived" },
  { value: "all", label: "Active and archived" },
];

export function SopReadingTab({
  employeeId,
  isOwnRecord = false,
}: {
  employeeId: string;
  isOwnRecord?: boolean;
}) {
  const formatDate = useHrDate();
  const perms = useAppPermissions("hr_training");
  const { search, setSearch, q, page, setPage } = useSubListState();
  const [sort, setSort] = useState<SortState>({ sort: "", dir: "asc" });
  const [state, setState] = useState<SopReadingState>("active");

  const params = {
    q: q || undefined,
    sort: sortParam(sort.sort, sort.dir),
    state,
    page,
    size: SUB_LIST_PAGE_SIZE,
  };
  const { data, error, isFetching } = useQuery({
    queryKey: queryKeys.hr.sopReadings(employeeId, params),
    queryFn: () => getEmployeeSopReadings(employeeId, params),
    placeholderData: keepPreviousData,
  });
  useClampPage(page, data?.pages, setPage);

  function onSort(field: string) {
    setSort((s) => nextSort(s, field));
    setPage(1);
  }

  if (error && !data) {
    return (
      <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-5 text-sm text-destructive">
        {error instanceof Error ? error.message : "Failed to load SOP readings"}
      </div>
    );
  }

  if (!data) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="size-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  const rows = data.items;
  const emptyText = q
    ? `No ${state === "archived" ? "archived " : ""}SOPs match “${q}”.`
    : state === "archived"
      ? "No archived SOP readings."
      : state === "all"
        ? "No SOP readings."
        : "No SOPs assigned yet. Add this employee to a reading group to assign SOPs.";

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-foreground">SOP Reading</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            SOPs assigned to this employee via their reading groups.
          </p>
        </div>
        <PrintMenu employeeId={employeeId} documentType="sop" />
      </div>

      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <SubListSearch
          value={search}
          onChange={setSearch}
          placeholder="Search by reference or title"
        />
        <div
          role="group"
          aria-label="Show readings"
          className="inline-flex shrink-0 self-start rounded-lg border border-border bg-muted/30 p-0.5 sm:self-auto"
        >
          {STATE_TABS.map((t) => (
            <button
              key={t.value}
              type="button"
              aria-pressed={state === t.value}
              onClick={() => {
                setState(t.value);
                setPage(1);
              }}
              className={cn(
                "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                state === t.value
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border border-border">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-muted/40 text-xs text-muted-foreground">
              <tr>
                <SortableTh field="reference" state={sort} onSort={onSort} className="px-3 py-2 text-xs font-medium">
                  Reference
                </SortableTh>
                <SortableTh field="title" state={sort} onSort={onSort} className="px-3 py-2 text-xs font-medium">
                  Title
                </SortableTh>
                <SortableTh field="status" state={sort} onSort={onSort} className="px-3 py-2 text-xs font-medium">
                  Status
                </SortableTh>
                <SortableTh field="date_read" state={sort} onSort={onSort} className="px-3 py-2 text-xs font-medium">
                  Date read
                </SortableTh>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-3 py-8 text-center text-sm text-muted-foreground">
                    {emptyText}
                  </td>
                </tr>
              ) : (
                rows.map((r) => (
                  <tr
                    key={r.id}
                    className={cn("border-t border-border", !r.active && "bg-muted/20")}
                  >
                    <td className="whitespace-nowrap px-3 py-2 font-medium text-foreground">
                      {r.sop_reference}
                      {!r.active && (
                        <span
                          className="ml-2 rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium uppercase text-muted-foreground"
                          title="No longer assigned: the SOP was archived or the employee left its reading group."
                        >
                          Archived
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-muted-foreground">
                      {r.sop_title ?? "—"}
                    </td>
                    <td className="px-3 py-2">
                      <span
                        className={cn(
                          "whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium",
                          STATUS_PILL[r.read_status],
                        )}
                      >
                        {STATUS_TEXT[r.read_status]}
                      </span>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-muted-foreground">
                      {formatDate(r.date_read)}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
      <Pager
        page={page}
        pages={data.pages}
        size={SUB_LIST_PAGE_SIZE}
        total={data.total}
        onPage={setPage}
        busy={isFetching}
        noun="SOPs"
      />

      <SignOffPanel
        documentType="sop"
        employeeId={employeeId}
        perms={perms}
        reloadKey={0}
        isOwnRecord={isOwnRecord}
      />
    </div>
  );
}
