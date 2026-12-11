"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";

import { AlertCircle, ChevronLeft, ChevronRight, Search } from "lucide-react";

import { getWorkload } from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { SortHeader } from "@/components/shared/SortHeader";
import { useSettings } from "@/context/settings-context";

import { formErrorFrom } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

// Workload by week (phase 5, from Alf Botchway's load view): each person's
// booked hours of Facility work per week - every task and child task they are
// on, planned or added by hand - against the hours they have (HR weekly hours
// less approved leave). Over is shown red.

const WEEK_CHOICES = [4, 8, 12, 26];
const PAGE_SIZE = 25;
const FILTER_DEFAULTS = { q: "", start: "", weeks: "8", sort: "", dir: "desc" as SortDir, page: "1" };

function mondayOf(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  dt.setUTCDate(dt.getUTCDate() - ((dt.getUTCDay() + 6) % 7));
  return dt.toISOString().slice(0, 10);
}

function addDays(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + n));
  return dt.toISOString().slice(0, 10);
}

export function WorkloadContent() {
  const { formatDate, settings } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const start = filters.start || mondayOf(todayIsoInZone(settings.timezone));
  const weeks = WEEK_CHOICES.includes(Number(filters.weeks)) ? Number(filters.weeks) : 8;
  const sortState = { sort: filters.sort, dir: filters.dir };
  const page = Math.max(1, Number(filters.page) || 1);
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.workload({ start, weeks }),
    queryFn: () => getWorkload(start, weeks),
  });

  const rows = useMemo(() => {
    const t = filters.q.trim().toLowerCase();
    const filtered = (data?.people ?? []).filter((p) => !t || p.name.toLowerCase().includes(t));
    if (!filters.sort) return filtered;
    return sortRows(filtered, sortState, {
      name: (p) => p.name,
      total: (p) => p.booked.reduce((a, b) => a + b, 0),
      over: (p) => p.over.reduce((a, b) => a + b, 0),
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, filters.q, filters.sort, filters.dir]);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const shown = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const onSort = (field: string) => {
    const next = nextSort(sortState, field);
    setFilters({ sort: next.sort, dir: next.dir, page: "1" });
  };

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Workload</h1>
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <button
            type="button"
            aria-label="Earlier weeks"
            title="Earlier weeks"
            onClick={() => setFilters({ start: addDays(start, -7 * weeks), page: "1" })}
            className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50"
          >
            <ChevronLeft className="size-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setFilters({ start: "", page: "1" })}
            className="rounded-md border border-border px-2.5 py-1 text-xs font-medium hover:bg-muted/50"
          >
            This week
          </button>
          <button
            type="button"
            aria-label="Later weeks"
            title="Later weeks"
            onClick={() => setFilters({ start: addDays(start, 7 * weeks), page: "1" })}
            className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50"
          >
            <ChevronRight className="size-3.5" />
          </button>
        </div>
      </div>
      {/* Everything under the header scrolls; the header stays put. */}
      <div className="flex-1 min-h-0 overflow-auto">

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            aria-label="Search people"
            placeholder="Search people"
            maxLength={100}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: "1" })}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
          {WEEK_CHOICES.map((w) => (
            <button
              key={w}
              type="button"
              onClick={() => setFilters({ weeks: String(w), page: "1" })}
              className={cn(
                "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                weeks === w ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {w} weeks
            </button>
          ))}
        </div>
      </div>

      <p className="px-4 py-3 text-xs text-muted-foreground">
        Booked hours of Facility work (tasks and child tasks a person is on) against the hours they have: HR weekly
        hours less approved leave. Each cell reads booked / available.
      </p>

      {error ? (
        <div className="mx-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formErrorFrom(error, "Couldn't load the workload.")}
        </div>
      ) : null}

      <div className="mx-4 mb-4 rounded-xl border border-border bg-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th aria-sort={ariaSort("name", sortState)} className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                  <SortHeader field="name" state={sortState} onSort={onSort}>
                    Person
                  </SortHeader>
                </th>
                {(data?.weeks ?? []).map((w) => (
                  <th key={w} className="px-3 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                    {formatDate(w)}
                  </th>
                ))}
                <th aria-sort={ariaSort("total", sortState)} className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                  <SortHeader field="total" state={sortState} onSort={onSort} align="right">
                    Total h
                  </SortHeader>
                </th>
                <th aria-sort={ariaSort("over", sortState)} className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                  <SortHeader field="over" state={sortState} onSort={onSort} align="right">
                    Over h
                  </SortHeader>
                </th>
              </tr>
            </thead>
            <tbody>
              {isLoading
                ? Array.from({ length: 6 }).map((_, i) => (
                    <tr key={i} className="border-b border-border animate-pulse">
                      <td className="px-4 py-3" colSpan={weeks + 3}>
                        <div className="h-3 w-64 rounded bg-muted" />
                      </td>
                    </tr>
                  ))
                : shown.map((p) => {
                    const total = p.booked.reduce((a, b) => a + b, 0);
                    const over = p.over.reduce((a, b) => a + b, 0);
                    return (
                      <tr key={p.user_id} className="border-b border-border last:border-0">
                        <td className="px-4 py-2.5 max-w-[220px] truncate" title={p.name}>
                          {p.name}
                        </td>
                        {p.booked.map((h, i) => (
                          <td
                            key={i}
                            className={cn(
                              "px-3 py-2.5 text-right font-mono tabular-nums whitespace-nowrap",
                              p.over[i] > 0 ? "text-destructive font-semibold" : h === 0 ? "text-muted-foreground" : "",
                            )}
                            title={`${p.tasks[i]} task${p.tasks[i] === 1 ? "" : "s"}`}
                          >
                            {h} / {p.available[i]}
                          </td>
                        ))}
                        <td className="px-4 py-2.5 text-right font-mono tabular-nums">{Math.round(total * 10) / 10}</td>
                        <td className={cn("px-4 py-2.5 text-right font-mono tabular-nums", over > 0 ? "text-destructive" : "text-muted-foreground")}>
                          {Math.round(over * 10) / 10}
                        </td>
                      </tr>
                    );
                  })}
              {!isLoading && shown.length === 0 ? (
                <tr>
                  <td className="px-4 py-10 text-center text-sm text-muted-foreground" colSpan={weeks + 3}>
                    Nobody is booked on Facility work in these weeks.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        {!isLoading && rows.length > PAGE_SIZE ? (
          <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
            <span>
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, rows.length)} of {rows.length}
              {filters.q ? " (filtered)" : ""}
            </span>
            <div className="flex items-center gap-1">
              <button type="button" aria-label="Previous page" title="Previous page" disabled={page <= 1} onClick={() => setFilters({ page: String(page - 1) })} className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40">
                <ChevronLeft className="size-3.5" />
              </button>
              <span className="px-2">
                {page} / {pages}
              </span>
              <button type="button" aria-label="Next page" title="Next page" disabled={page >= pages} onClick={() => setFilters({ page: String(page + 1) })} className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40">
                <ChevronRight className="size-3.5" />
              </button>
            </div>
          </div>
        ) : null}
      </div>
      </div>
    </div>
  );
}
