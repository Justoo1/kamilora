"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Columns3,
  Download,
  FileWarning,
  List,
  Plus,
  Search,
  X,
} from "lucide-react";

import {
  getDeviations,
  fetchDeviationExport,
  downloadBlob,
  DEVIATION_STATE_LABELS,
  DEVIATION_STATE_ORDER,
  DEVIATION_SEVERITY_LABELS,
  DEVIATION_FUNCTIONAL_AREA_LABELS,
  DEVIATION_DEPARTMENT_LABELS,
  DEVIATION_TERMINAL_STATES,
  DEVIATION_PAGER_SCOPE,
  type DeviationListItem,
  type DeviationState,
  type DeviationSeverity,
  type DeviationFunctionalArea,
  type DeviationDepartment,
} from "@/lib/deviation-tracker";
import { queryKeys } from "@/lib/query-keys";
import { rememberRecordIds, rememberRecordList } from "@/lib/record-pager";
import { ariaSort, nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { useDebouncedValue } from "@/lib/use-list-state";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useSettings } from "@/context/settings-context";
import { cn } from "@/lib/utils";

import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SortHeader } from "@/components/shared/SortHeader";
import { KanbanColumns, fetchAllPages, kanbanOrder } from "./KanbanColumns";

/** Every filter, the search text, the sort and the page live in the URL
 *  (CB-16), so a filtered/sorted view is a shareable link — including the
 *  ones a dashboard stat card deep-links to. */
const FILTER_DEFAULTS = {
  q: "",
  state: "",
  severity: "",
  functional_area: "",
  department_impacted: "",
  category_id: "",
  include_inactive: false,
  active_only: false,
  overdue_only: false,
  date_from: "",
  date_to: "",
  sort: "",
  dir: "asc" as SortDir,
  page: 1,
  view: "table",
};

const TH_CLASS =
  "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";

const PAGE_SIZE = 24;

const STATE_TABS: { label: string; value: DeviationState | "" }[] = [
  { label: "All", value: "" },
  { label: "Draft", value: "draft" },
  { label: "In Progress", value: "in_progress" },
  { label: "Reviewed", value: "reviewed" },
  { label: "Author Signed", value: "author_signed" },
  { label: "Completed", value: "completed" },
  { label: "Cancelled", value: "cancelled" },
];

const STATUS_CLASSES: Record<string, string> = {
  draft: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  in_progress: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  reviewed: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  author_signed: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  completed: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  cancelled: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
};

function StatusBadge({ status, label }: { status: string; label: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium",
        STATUS_CLASSES[status] ?? "bg-muted text-muted-foreground",
      )}
    >
      {label}
    </span>
  );
}

const SEVERITY_CLASSES: Record<DeviationSeverity, string> = {
  critical: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
  major: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  minor: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  none: "bg-muted text-muted-foreground",
};

function SeverityBadge({ severity }: { severity: DeviationSeverity }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium",
        SEVERITY_CLASSES[severity],
      )}
    >
      {DEVIATION_SEVERITY_LABELS[severity]}
    </span>
  );
}

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-20" />
      </td>
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-16" />
      </td>
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-24" />
      </td>
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-24" />
      </td>
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-20" />
      </td>
    </tr>
  );
}

export function DeviationListContent() {
  const router = useRouter();
  const { formatDate } = useSettings();
  const { filters, setFilters, reset } = useUrlFilters(FILTER_DEFAULTS);
  // Sort, page and view don't narrow the rows, so they don't count as "filtered".
  const isFiltered = (
    [
      "q",
      "state",
      "severity",
      "functional_area",
      "department_impacted",
      "category_id",
      "include_inactive",
      "active_only",
      "overdue_only",
      "date_from",
      "date_to",
    ] as const
  ).some((key) => filters[key] !== FILTER_DEFAULTS[key]);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const view = filters.view === "kanban" ? "kanban" : "table";
  const page = filters.page;
  const q = useDebouncedValue(filters.q);
  const sort = sortParam(filters.sort, filters.dir);

  const apiFilters = {
    state: (filters.state || undefined) as DeviationState | undefined,
    severity: (filters.severity || undefined) as DeviationSeverity | undefined,
    functional_area: (filters.functional_area || undefined) as DeviationFunctionalArea | undefined,
    department_impacted: (filters.department_impacted || undefined) as
      | DeviationDepartment
      | undefined,
    include_inactive: filters.include_inactive || undefined,
    category_id: filters.category_id || undefined,
    active_only: filters.active_only || undefined,
    overdue_only: filters.overdue_only || undefined,
    date_from: filters.date_from || undefined,
    date_to: filters.date_to || undefined,
    q: q.trim() || undefined,
    sort,
  };

  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.deviationTracker.deviations.list({ page, ...apiFilters }),
    queryFn: () => getDeviations({ page, size: PAGE_SIZE, ...apiFilters }),
    enabled: view === "table",
  });

  const { data: allItems = [], isLoading: kanbanLoading } = useQuery({
    queryKey: queryKeys.deviationTracker.deviations.list({ kanban: true, ...apiFilters }),
    queryFn: () => fetchAllPages((p) => getDeviations({ page: p, size: 100, ...apiFilters })),
    enabled: view === "kanban",
  });

  const items = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;

  // Opening a deviation saves the order on screen, so its page's ‹ › step
  // through this register: the table saves this page plus its query (further
  // pages load as needed), the board every card column by column.
  function openDeviation(id: string) {
    if (view === "kanban") {
      rememberRecordIds(
        DEVIATION_PAGER_SCOPE,
        kanbanOrder(allItems, (d) => d.state, DEVIATION_STATE_ORDER).map((d) => d.id),
        id,
      );
    } else {
      rememberRecordList(
        DEVIATION_PAGER_SCOPE,
        {
          total: totalItems,
          pageSize: PAGE_SIZE,
          pages: { [data?.page ?? page]: items.map((d) => d.id) },
          query: apiFilters,
        },
        id,
      );
    }
    router.push(`/deviation_tracker/deviations/${id}`);
  }

  function update(patch: Partial<typeof FILTER_DEFAULTS>) {
    setFilters({ ...patch, page: 1 });
  }
  const onSort = (field: string) => update(nextSort(filters, field));
  const sortState = { sort: filters.sort, dir: filters.dir };
  const isOpen = (d: DeviationListItem) => !DEVIATION_TERMINAL_STATES.includes(d.state);

  async function handleExport(fmt: "csv" | "xlsx") {
    setExporting(true);
    setExportError(null);
    try {
      const blob = await fetchDeviationExport({ fmt, ...apiFilters });
      downloadBlob(blob, `deviations.${fmt}`);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "Failed to export.");
    } finally {
      setExporting(false);
    }
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">Deviation Tracker</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Deviations</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1">
            <button
              onClick={() => setFilters({ view: "table" })}
              className={cn(
                "flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                view === "table"
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <List className="size-3.5" />
              Table
            </button>
            <button
              onClick={() => setFilters({ view: "kanban" })}
              className={cn(
                "flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                view === "kanban"
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <Columns3 className="size-3.5" />
              Kanban
            </button>
          </div>
          <div className="flex items-center gap-1">
            <button
              onClick={() => handleExport("csv")}
              disabled={exporting}
              className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
            >
              <Download className="size-3.5" />
              CSV
            </button>
            <button
              onClick={() => handleExport("xlsx")}
              disabled={exporting}
              className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
            >
              <Download className="size-3.5" />
              XLSX
            </button>
          </div>
          <PermissionGate appId="deviation_tracker" action="deviation_report">
            <button
              onClick={() => router.push("/deviation_tracker/deviations/new")}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
            >
              <Plus className="size-3.5" />
              New Deviation
            </button>
          </PermissionGate>
        </div>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="search"
            aria-label="Search deviations"
            placeholder="Search number, description…"
            maxLength={200}
            value={filters.q}
            onChange={(e) => update({ q: e.target.value })}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>

        <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 overflow-x-auto">
          {STATE_TABS.map((tab) => (
            <button
              key={tab.value}
              onClick={() => update({ state: tab.value })}
              className={cn(
                "rounded-md px-3 py-1 text-xs font-medium whitespace-nowrap transition-colors",
                filters.state === tab.value
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <select
          aria-label="Severity"
          value={filters.severity}
          onChange={(e) => update({ severity: e.target.value })}
          className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        >
          <option value="">All Severities</option>
          {Object.entries(DEVIATION_SEVERITY_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>

        <select
          aria-label="Functional area"
          value={filters.functional_area}
          onChange={(e) => update({ functional_area: e.target.value })}
          className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        >
          <option value="">All Functional Areas</option>
          {Object.entries(DEVIATION_FUNCTIONAL_AREA_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>

        <select
          aria-label="Department"
          value={filters.department_impacted}
          onChange={(e) => update({ department_impacted: e.target.value })}
          className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        >
          <option value="">All Departments</option>
          {Object.entries(DEVIATION_DEPARTMENT_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>

        <label className="flex items-center gap-1.5 text-xs text-foreground shrink-0">
          <input
            type="checkbox"
            checked={filters.include_inactive}
            onChange={(e) => update({ include_inactive: e.target.checked })}
            className="size-3.5 rounded border-input accent-primary"
          />
          Include archived
        </label>

        {(filters.active_only ||
          filters.overdue_only ||
          filters.category_id ||
          filters.date_from ||
          filters.date_to) && (
          <span className="text-xs text-muted-foreground">
            {[
              filters.active_only && "Active only",
              filters.overdue_only && "Overdue only",
              filters.category_id && "One category",
              (filters.date_from || filters.date_to) &&
                `Created ${filters.date_from ? formatDate(filters.date_from) : "…"} – ${
                  filters.date_to ? formatDate(filters.date_to) : "…"
                }`,
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
        )}
        {isFiltered && (
          <button
            type="button"
            onClick={reset}
            className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
          >
            <X className="size-3.5" />
            Clear filters
          </button>
        )}
      </div>

      {(error ?? exportError) && (
        <div className="mx-4 mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {error?.message ?? exportError}
        </div>
      )}

      {view === "kanban" ? (
        <KanbanColumns<DeviationListItem, DeviationState>
          items={allItems}
          loading={kanbanLoading}
          stateOf={(d) => d.state}
          order={DEVIATION_STATE_ORDER}
          labels={DEVIATION_STATE_LABELS}
          onCardClick={(d) => openDeviation(d.id)}
          renderCard={(d) => (
            <div className="flex flex-col gap-1.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-xs text-foreground">{d.deviation_number}</span>
                <SeverityBadge severity={d.severity} />
              </div>
              <p className="text-xs text-muted-foreground">
                {d.functional_area ? DEVIATION_FUNCTIONAL_AREA_LABELS[d.functional_area] : "—"}
              </p>
              {d.due_date && (
                <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  Due {formatDate(d.due_date)}
                  <OverdueBadge due={d.due_date} open={isOpen(d)} />
                </p>
              )}
            </div>
          )}
        />
      ) : (
        <div className="flex-1 overflow-auto p-4">
          {!loading && items.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
              <FileWarning className="size-12 text-primary/20" />
              <p className="text-sm font-semibold text-foreground">No deviations found</p>
              <p className="text-xs text-muted-foreground">
                {isFiltered
                  ? "Nothing matches the current search and filters."
                  : "Report your first deviation to see it here."}
              </p>
            </div>
          ) : (
            <div className="rounded-xl border border-border bg-card overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border bg-muted/30">
                      {(
                        [
                          ["deviation_number", "Deviation #"],
                          ["severity", "Severity"],
                          ["functional_area", "Functional Area"],
                          ["state", "State"],
                          ["due_date", "Due Date"],
                        ] as const
                      ).map(([field, title]) => (
                        <th key={field} aria-sort={ariaSort(field, sortState)} className={TH_CLASS}>
                          <SortHeader field={field} state={sortState} onSort={onSort}>
                            {title}
                          </SortHeader>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {loading
                      ? Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
                      : items.map((d) => (
                          <tr
                            key={d.id}
                            onClick={() => openDeviation(d.id)}
                            className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors cursor-pointer"
                          >
                            <td className="px-4 py-3 font-mono text-sm text-foreground">
                              {d.deviation_number}
                            </td>
                            <td className="px-4 py-3">
                              <SeverityBadge severity={d.severity} />
                            </td>
                            <td className="px-4 py-3 text-sm text-foreground">
                              {d.functional_area
                                ? DEVIATION_FUNCTIONAL_AREA_LABELS[d.functional_area]
                                : "—"}
                            </td>
                            <td className="px-4 py-3">
                              <StatusBadge status={d.state} label={DEVIATION_STATE_LABELS[d.state]} />
                            </td>
                            <td className="px-4 py-3 text-xs text-muted-foreground">
                              <span className="flex items-center gap-1.5">
                                {d.due_date ? formatDate(d.due_date) : "—"}
                                <OverdueBadge due={d.due_date} open={isOpen(d)} />
                              </span>
                            </td>
                          </tr>
                        ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {!loading && totalPages > 1 && (
            <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
              <span>
                Showing {(page - 1) * PAGE_SIZE + 1}–
                {Math.min(page * PAGE_SIZE, totalItems)} of {totalItems}
              </span>
              <div className="flex items-center gap-1">
                <button
                  disabled={page <= 1}
                  aria-label="Previous page"
                  title="Previous page"
                  onClick={() => setFilters({ page: page - 1 })}
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  <ChevronLeft className="size-3.5" />
                </button>
                <span className="px-2">
                  {page} / {totalPages}
                </span>
                <button
                  disabled={page >= totalPages}
                  aria-label="Next page"
                  title="Next page"
                  onClick={() => setFilters({ page: page + 1 })}
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  <ChevronRight className="size-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
