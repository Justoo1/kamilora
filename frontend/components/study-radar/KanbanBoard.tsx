"use client";

/**
 * The studies board: kanban grouped by lifecycle state, or a list.
 *
 * Read-only grouping — a card shows where a study is, not a control for
 * moving it there. State changes go through the study's own detail page
 * (Cancel/Archive, or the milestone completions that drive every other hop),
 * which is also where the transition table's reasons and signatures are
 * collected; a drag gesture had no room for either.
 */

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowDownAZ, ArrowUpAZ, LayoutGrid, List, Plus, Search, X } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  STATE_ORDER,
  STUDY_SORT_FIELDS,
  fetchStatuses,
  fetchStudies,
  type StudyListItem,
  type StudyState,
} from "@/lib/study-radar";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";
import { KanbanColumn } from "./KanbanColumn";
import { StudyListTable } from "./StudyListTable";

/** localStorage key for which columns are folded. Per-browser, not synced —
 *  a layout preference, not data. */
const COLLAPSED_STORAGE_KEY = "study-radar-kanban-collapsed-columns";

const FILTER_DEFAULTS = {
  q: "",
  view: "kanban" as "kanban" | "list",
  include_archived: false,
  is_glp: undefined as boolean | undefined,
  // Empty means "no explicit sort" — the backend's own default order
  // (newest created first) rather than this page forcing a field. Still
  // applies in kanban view: it orders the cards within each column, even
  // though it never decides which column a card lands in.
  sort: "",
  dir: "desc" as "asc" | "desc",
};

export function KanbanBoard() {
  const { filters, setFilters, isFiltered, reset } = useUrlFilters(FILTER_DEFAULTS);

  // Folded columns are a layout preference, not data — kept in the browser
  // rather than round-tripped through the API. Read lazily (not in an effect)
  // so the board doesn't render expanded and then jump to folded a tick later.
  const [collapsed, setCollapsed] = useState<Set<StudyState>>(() => {
    if (typeof window === "undefined") return new Set();
    try {
      const raw = window.localStorage.getItem(COLLAPSED_STORAGE_KEY);
      return raw ? new Set(JSON.parse(raw) as StudyState[]) : new Set();
    } catch {
      return new Set();
    }
  });

  function toggleCollapsed(state: StudyState) {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(state)) next.delete(state);
      else next.add(state);
      try {
        window.localStorage.setItem(
          COLLAPSED_STORAGE_KEY,
          JSON.stringify([...next]),
        );
      } catch {
        // Ignore — nothing to persist to.
      }
      return next;
    });
  }

  // The kanban shows every state at once, so it loads the unfiltered set and
  // groups client-side. Server-side state filtering belongs to the list view.
  const listParams = {
    q: filters.q || undefined,
    include_archived: filters.include_archived || undefined,
    is_glp: filters.is_glp,
    // Omitted entirely (not just blank) when no field is chosen, so the
    // backend's own default order applies rather than this page forcing one.
    sort: filters.sort ? (filters.dir === "desc" ? `-${filters.sort}` : filters.sort) : undefined,
  };

  const {
    data: studies = [],
    isLoading,
    isError,
    error: loadError,
  } = useQuery({
    queryKey: queryKeys.studyRadar.studies.list(listParams),
    queryFn: () => fetchStudies(listParams),
  });

  // The status ladder "drives revenue and the kanban" (study_status.py) — its
  // `sequence` orders the board's columns, and its `state_association` is the
  // only thing that puts a lifecycle state on the board at all. Cards still
  // group by `state`, unchanged: the status ladder only decides which state
  // columns exist and in what order, never which studies land in them.
  const { data: statuses = [], isLoading: statusesLoading } = useQuery({
    queryKey: queryKeys.studyRadar.config.statuses(),
    queryFn: () => fetchStatuses(),
  });

  const byState = useMemo(() => {
    const grouped = new Map<StudyState, StudyListItem[]>();
    for (const state of STATE_ORDER) grouped.set(state, []);
    for (const study of studies) grouped.get(study.state)?.push(study);
    return grouped;
  }, [studies]);

  // The earliest sequence among active statuses associated with each state —
  // several statuses can share a state (e.g. multiple percentage stages within
  // "experimental"), so the state's column takes the front-most one.
  const sequenceByState = useMemo(() => {
    const map = new Map<StudyState, number>();
    for (const s of statuses) {
      if (!s.state_association) continue;
      const state = s.state_association as StudyState;
      if (!STATE_ORDER.includes(state)) continue;
      const existing = map.get(state);
      if (existing === undefined || s.sequence < existing) {
        map.set(state, s.sequence);
      }
    }
    return map;
  }, [statuses]);

  const visibleStates = useMemo(
    () =>
      STATE_ORDER.filter(
        (state) =>
          // A state's column exists because some active status still claims
          // it. Deleting (or deactivating) that status takes the column off
          // the board — unless it still holds studies, in which case it stays
          // rather than silently hiding real data.
          sequenceByState.has(state) || (byState.get(state)?.length ?? 0) > 0,
      ).sort((a, b) => {
        const seqA = sequenceByState.get(a);
        const seqB = sequenceByState.get(b);
        if (seqA !== undefined && seqB !== undefined) return seqA - seqB;
        if (seqA !== undefined) return -1;
        if (seqB !== undefined) return 1;
        // Neither is claimed by a status (orphaned, but holds studies) — fall
        // back to the lifecycle's own order.
        return STATE_ORDER.indexOf(a) - STATE_ORDER.indexOf(b);
      }),
    [sequenceByState, byState],
  );

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <h1 className="text-lg font-semibold text-foreground">Studies</h1>
        <Button size="sm" asChild className="gap-1.5">
          <Link href="/study-radar/studies/new">
            <Plus className="h-3.5 w-3.5" />
            Create
          </Link>
        </Button>
      </div>

      <div className="flex items-center gap-2 px-6 py-2.5 border-b border-border bg-card/30 shrink-0 flex-wrap">
        <div className="relative flex-1 min-w-48 max-w-sm">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
          <Input
            placeholder="Search title or study number…"
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value })}
            className="pl-8 h-8 text-sm"
          />
        </div>

        <label className="flex items-center gap-1.5 text-sm text-foreground/70">
          <input
            type="checkbox"
            checked={filters.include_archived}
            onChange={(e) => setFilters({ include_archived: e.target.checked })}
            className="accent-primary"
          />
          Include archived
        </label>

        <label className="flex items-center gap-1.5 text-sm text-foreground/70">
          <input
            type="checkbox"
            checked={filters.is_glp === true}
            onChange={(e) => setFilters({ is_glp: e.target.checked || undefined })}
            className="accent-primary"
          />
          GLP only
        </label>

        <select
          aria-label="Sort by"
          value={filters.sort}
          onChange={(e) => setFilters({ sort: e.target.value })}
          className="h-8 rounded-md border border-border bg-background px-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-ring"
        >
          <option value="">Sort: Date Created</option>
          {STUDY_SORT_FIELDS.map((f) => (
            <option key={f.value} value={f.value}>
              Sort: {f.label}
            </option>
          ))}
        </select>
        {filters.sort !== "" && (
          <button
            type="button"
            onClick={() => setFilters({ dir: filters.dir === "asc" ? "desc" : "asc" })}
            aria-label={filters.dir === "asc" ? "Ascending" : "Descending"}
            title={filters.dir === "asc" ? "Ascending — click for descending" : "Descending — click for ascending"}
            className="flex h-8 w-8 items-center justify-center rounded-md border border-border bg-background text-muted-foreground hover:bg-muted"
          >
            {filters.dir === "asc" ? (
              <ArrowUpAZ className="h-3.5 w-3.5" />
            ) : (
              <ArrowDownAZ className="h-3.5 w-3.5" />
            )}
          </button>
        )}

        {isFiltered && (
          <button
            onClick={reset}
            className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
          >
            <X className="h-3 w-3" />
            Clear
          </button>
        )}

        <div className="flex items-center rounded-md border border-border overflow-hidden ml-auto">
          {(["kanban", "list"] as const).map((view) => {
            const Icon = view === "kanban" ? LayoutGrid : List;
            return (
              <button
                key={view}
                onClick={() => setFilters({ view })}
                title={`${view === "kanban" ? "Kanban" : "List"} view`}
                className={cn(
                  "flex items-center justify-center h-8 w-8 transition-colors",
                  view === "list" && "border-l border-border",
                  filters.view === view
                    ? "bg-primary text-white"
                    : "text-muted-foreground hover:text-foreground hover:bg-muted",
                )}
              >
                <Icon className="h-4 w-4" />
              </button>
            );
          })}
        </div>
      </div>

      {isLoading || statusesLoading ? (
        <div className="p-6 text-sm text-muted-foreground">Loading studies…</div>
      ) : isError ? (
        <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
          {messageFor(loadError)}
        </div>
      ) : filters.view === "list" ? (
        <div className="flex-1 overflow-auto">
          <StudyListTable studies={studies} />
        </div>
      ) : (
        <div className="flex-1 overflow-x-auto">
          <div className="flex gap-2 p-4 min-w-max h-full items-start">
            {visibleStates.map((state) => (
              <KanbanColumn
                key={state}
                state={state}
                studies={byState.get(state) ?? []}
                collapsed={collapsed.has(state)}
                onToggleCollapsed={() => toggleCollapsed(state)}
              />
            ))}
          </div>
        </div>
      )}

      <div className="shrink-0 px-6 py-2 border-t border-border text-xs text-muted-foreground bg-card/30">
        {studies.length} {studies.length === 1 ? "study" : "studies"}
        {isFiltered && " (filtered)"}
      </div>
    </div>
  );
}

/** Turn a load failure into something a person can act on. */
function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}
