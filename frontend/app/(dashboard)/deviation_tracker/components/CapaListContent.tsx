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
  List,
  Search,
  Wrench,
  X,
} from "lucide-react";

import {
  getCapas,
  fetchCapaExport,
  downloadBlob,
  CAPA_STATE_LABELS,
  CAPA_STATE_ORDER,
  CAPA_PRIORITY_LABELS,
  CAPA_TYPE_LABELS,
  CAPA_TERMINAL_STATES,
  CAPA_PAGER_SCOPE,
  type CapaListItem,
  type CapaState,
} from "@/lib/deviation-tracker";
import { queryKeys } from "@/lib/query-keys";
import { rememberRecordIds, rememberRecordList } from "@/lib/record-pager";
import { ariaSort, nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { useDebouncedValue } from "@/lib/use-list-state";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useSettings } from "@/context/settings-context";
import { cn } from "@/lib/utils";

import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { SortHeader } from "@/components/shared/SortHeader";
import { KanbanColumns, fetchAllPages, kanbanOrder } from "./KanbanColumns";

/** Search, state tab, sort, page and view live in the URL (CB-16). */
const FILTER_DEFAULTS = {
  q: "",
  state: "",
  sort: "",
  dir: "asc" as SortDir,
  page: 1,
  view: "table",
};

const TH_CLASS =
  "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";

const PAGE_SIZE = 24;

const STATE_TABS: { label: string; value: CapaState | "" }[] = [
  { label: "All", value: "" },
  { label: "Draft", value: "draft" },
  { label: "Approved", value: "approved" },
  { label: "In Progress", value: "in_progress" },
  { label: "Completed", value: "completed" },
  { label: "Verified", value: "verified" },
  { label: "Closed", value: "closed" },
  { label: "Cancelled", value: "cancelled" },
];

const STATUS_CLASSES: Record<string, string> = {
  draft: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  approved: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  in_progress: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  completed: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  verified: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  closed: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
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

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-20" />
      </td>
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
        <div className="h-3 bg-muted rounded w-20" />
      </td>
    </tr>
  );
}

export function CapaListContent() {
  const router = useRouter();
  const { formatDate } = useSettings();
  const { filters: url, setFilters, reset } = useUrlFilters(FILTER_DEFAULTS);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const view = url.view === "kanban" ? "kanban" : "table";
  const page = url.page;
  const q = useDebouncedValue(url.q);
  const isFiltered = !!url.q || !!url.state;
  const sortState = { sort: url.sort, dir: url.dir };
  const onSort = (field: string) => setFilters({ ...nextSort(url, field), page: 1 });
  const isOpen = (c: CapaListItem) => !CAPA_TERMINAL_STATES.includes(c.state);

  const filters = {
    state: (url.state || undefined) as CapaState | undefined,
    q: q.trim() || undefined,
    sort: sortParam(url.sort, url.dir),
  };

  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.deviationTracker.capas.list({ page, ...filters }),
    queryFn: () => getCapas({ page, size: PAGE_SIZE, ...filters }),
    enabled: view === "table",
  });

  const { data: allItems = [], isLoading: kanbanLoading } = useQuery({
    queryKey: queryKeys.deviationTracker.capas.list({ kanban: true, ...filters }),
    queryFn: () => fetchAllPages((p) => getCapas({ page: p, size: 100, ...filters })),
    enabled: view === "kanban",
  });

  const items = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;

  // Opening a CAPA saves the order on screen, so its page's ‹ › step through
  // this register: the table saves this page plus its query (further pages
  // load as needed), the board every card column by column.
  function openCapa(id: string) {
    if (view === "kanban") {
      rememberRecordIds(
        CAPA_PAGER_SCOPE,
        kanbanOrder(allItems, (c) => c.state, CAPA_STATE_ORDER).map((c) => c.id),
        id,
      );
    } else {
      rememberRecordList(
        CAPA_PAGER_SCOPE,
        {
          total: totalItems,
          pageSize: PAGE_SIZE,
          pages: { [data?.page ?? page]: items.map((c) => c.id) },
          query: filters,
        },
        id,
      );
    }
    router.push(`/deviation_tracker/capas/${id}`);
  }

  async function handleExport(fmt: "csv" | "xlsx") {
    setExporting(true);
    setExportError(null);
    try {
      const blob = await fetchCapaExport({ fmt, ...filters });
      downloadBlob(blob, `capas.${fmt}`);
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
          <h1 className="text-base font-semibold text-foreground leading-tight">CAPAs</h1>
        </div>
        <div className="flex items-center gap-2">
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
        </div>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="search"
            aria-label="Search CAPAs"
            placeholder="Search number, problem description…"
            maxLength={200}
            value={url.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 overflow-x-auto">
          {STATE_TABS.map((tab) => (
            <button
              key={tab.value}
              onClick={() => setFilters({ state: tab.value, page: 1 })}
              className={cn(
                "rounded-md px-3 py-1 text-xs font-medium whitespace-nowrap transition-colors",
                url.state === tab.value
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>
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
        <KanbanColumns<CapaListItem, CapaState>
          items={allItems}
          loading={kanbanLoading}
          stateOf={(c) => c.state}
          order={CAPA_STATE_ORDER}
          labels={CAPA_STATE_LABELS}
          onCardClick={(c) => openCapa(c.id)}
          renderCard={(c) => (
            <div className="flex flex-col gap-1.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-xs text-foreground">{c.capa_number}</span>
                <span className="text-xs text-muted-foreground">{CAPA_PRIORITY_LABELS[c.priority]}</span>
              </div>
              <p className="text-xs text-muted-foreground">{CAPA_TYPE_LABELS[c.capa_type]}</p>
              {c.target_completion_date && (
                <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  Due {formatDate(c.target_completion_date)}
                  <OverdueBadge due={c.target_completion_date} open={isOpen(c)} />
                </p>
              )}
            </div>
          )}
        />
      ) : (
        <div className="flex-1 overflow-auto p-4">
          {!loading && items.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
              <Wrench className="size-12 text-primary/20" />
              <p className="text-sm font-semibold text-foreground">No CAPAs found</p>
              <p className="text-xs text-muted-foreground">
                {isFiltered
                  ? "Nothing matches the current search and filters."
                  : "CAPAs are created from a Deviation's Convert-to-CAPA action."}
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
                          ["capa_number", "CAPA #"],
                          ["capa_type", "Type"],
                          ["priority", "Priority"],
                          ["state", "State"],
                          ["target_completion_date", "Target Completion"],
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
                      : items.map((c) => (
                          <tr
                            key={c.id}
                            onClick={() => openCapa(c.id)}
                            className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors cursor-pointer"
                          >
                            <td className="px-4 py-3 font-mono text-sm text-foreground">
                              {c.capa_number}
                            </td>
                            <td className="px-4 py-3 text-sm text-foreground">
                              {CAPA_TYPE_LABELS[c.capa_type]}
                            </td>
                            <td className="px-4 py-3 text-xs text-muted-foreground">
                              {CAPA_PRIORITY_LABELS[c.priority]}
                            </td>
                            <td className="px-4 py-3">
                              <StatusBadge status={c.state} label={CAPA_STATE_LABELS[c.state]} />
                            </td>
                            <td className="px-4 py-3 text-xs text-muted-foreground">
                              <span className="flex items-center gap-1.5">
                                {c.target_completion_date
                                  ? formatDate(c.target_completion_date)
                                  : "—"}
                                <OverdueBadge due={c.target_completion_date} open={isOpen(c)} />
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
