"use client";

import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, BookMarked, Plus, Search } from "lucide-react";

import { getGlpSubsections, DVT_GLP_SUBSECTION_PAGER_SCOPE } from "@/lib/deviation-tracker";
import { queryKeys } from "@/lib/query-keys";
import { rememberRecordIds } from "@/lib/record-pager";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { useDebouncedValue } from "@/lib/use-list-state";
import { useUrlFilters } from "@/lib/use-url-filters";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { SortHeader } from "@/components/shared/SortHeader";
import { cn } from "@/lib/utils";

const FILTER_DEFAULTS = { q: "", include_inactive: false, sort: "", dir: "asc" as SortDir };

const TH_CLASS =
  "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";

const COLUMNS = [
  ["name", "Name"],
  ["code", "Code"],
  ["sequence", "Sequence"],
  ["is_active", "Status"],
] as const;

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-40" />
      </td>
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-20" />
      </td>
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-12" />
      </td>
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-16" />
      </td>
    </tr>
  );
}

export function GlpSubsectionListContent() {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const includeInactive = filters.include_inactive;
  const q = useDebouncedValue(filters.q).trim();
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data: rows = [], isLoading: loading, error } = useQuery({
    queryKey: [...queryKeys.deviationTracker.glpSubsections.list(includeInactive), q],
    queryFn: () => getGlpSubsections(includeInactive, q || undefined),
  });
  // The API returns the whole (small) catalog; sort it here (lib/list-sort).
  const subsections = filters.sort
    ? sortRows(rows, sortState, {
        name: (c) => c.name,
        code: (c) => c.code,
        sequence: (c) => c.sequence,
        is_active: (c) => (c.is_active ? "Active" : "Inactive"),
      })
    : [...rows].sort((a, b) => a.sequence - b.sequence);

  // Opening a subsection saves the whole list in the order shown, for its page's ‹ ›.
  function openSubsection(id: string) {
    rememberRecordIds(DVT_GLP_SUBSECTION_PAGER_SCOPE, subsections.map((c) => c.id), id);
    router.push(`/deviation_tracker/configuration/glp-subsections/${id}`);
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">
            Deviation Tracker / Configuration
          </p>
          <h1 className="text-base font-semibold text-foreground leading-tight">
            GLP Subsections
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <PermissionGate appId="deviation_tracker" action="configure">
            <button
              onClick={() => router.push("/deviation_tracker/configuration/glp-subsections/new")}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
            >
              <Plus className="size-3.5" />
              New GLP Subsection
            </button>
          </PermissionGate>
        </div>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="search"
            aria-label="Search"
            placeholder="Search code, name, description…"
            maxLength={200}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value })}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <input
            type="checkbox"
            checked={includeInactive}
            onChange={(e) => setFilters({ include_inactive: e.target.checked })}
          />
          Include inactive
        </label>
      </div>

      {error && (
        <div className="mx-4 mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {error.message}
        </div>
      )}

      <div className="flex-1 overflow-auto p-4">
        {!loading && subsections.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
            <BookMarked className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">No GLP subsections found</p>
            <p className="text-xs text-muted-foreground">
              {filters.q
                ? "Nothing matches this search."
                : "Create a GLP subsection to make it selectable when recording a deviation."}
            </p>
          </div>
        ) : (
          <div className="rounded-xl border border-border bg-card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/30">
                    {COLUMNS.map(([field, title]) => (
                      <th key={field} aria-sort={ariaSort(field, sortState)} className={TH_CLASS}>
                        <SortHeader
                          field={field}
                          state={sortState}
                          onSort={(f) => setFilters(nextSort(filters, f))}
                        >
                          {title}
                        </SortHeader>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {loading
                    ? Array.from({ length: 6 }).map((_, i) => <SkeletonRow key={i} />)
                    : subsections.map((c) => (
                          <tr
                            key={c.id}
                            onClick={() => openSubsection(c.id)}
                            className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors cursor-pointer"
                          >
                            <td className="px-4 py-3 text-sm text-foreground max-w-xs truncate" title={c.name}>
                              {c.name}
                            </td>
                            <td className="px-4 py-3 text-xs text-muted-foreground font-mono">
                              {c.code}
                            </td>
                            <td className="px-4 py-3 text-xs text-muted-foreground font-mono">
                              {c.sequence}
                            </td>
                            <td className="px-4 py-3">
                              <span
                                className={cn(
                                  "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium",
                                  c.is_active
                                    ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                                    : "bg-muted text-muted-foreground",
                                )}
                              >
                                {c.is_active ? "Active" : "Inactive"}
                              </span>
                            </td>
                          </tr>
                        ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
