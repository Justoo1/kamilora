"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";

import { AlertCircle, ChevronLeft, ChevronRight, Search } from "lucide-react";

import { WORK_AUDIT_ACTION_LABELS, getWorkAudit } from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { SortHeader } from "@/components/shared/SortHeader";
import { useSettings } from "@/context/settings-context";

import { formErrorFrom } from "@/lib/api-errors";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { useUrlFilters } from "@/lib/use-url-filters";

// Facility work's audit trail: append-only (the database refuses changes and
// deletions), newest first. Keys are prefixed so they don't clash with the
// Tasks tab's filters in the URL.

const PAGE_SIZE = 50;
const AUDIT_DEFAULTS = { aq: "", asort: "", adir: "desc" as SortDir, apage: "1" };
const th = "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";

export function WorkAuditTab() {
  const { formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters(AUDIT_DEFAULTS);
  const sortState = { sort: filters.asort, dir: filters.adir };
  const page = Math.max(1, Number(filters.apage) || 1);
  const q = filters.aq.trim();
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.work.audit({ q }),
    queryFn: () => getWorkAudit({ q: q || undefined }),
  });
  const rows = useMemo(() => {
    const all = data ?? [];
    if (!filters.asort) return all;
    return sortRows(all, sortState, {
      when: (r) => r.occurred_at,
      user: (r) => r.user,
      action: (r) => WORK_AUDIT_ACTION_LABELS[r.action] ?? r.action,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, filters.asort, filters.adir]);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const shown = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const onSort = (field: string) => {
    const next = nextSort(sortState, field);
    setFilters({ asort: next.sort, adir: next.dir, apage: "1" });
  };

  return (
    <>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            aria-label="Search the audit trail"
            placeholder="Task, person or change"
            maxLength={100}
            value={filters.aq}
            onChange={(e) => setFilters({ aq: e.target.value, apage: "1" })}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
      </div>
      <p className="px-4 pt-3 text-xs text-muted-foreground">
        Every change to facility work, who made it and when. Entries can&apos;t be changed or deleted.
      </p>
      {error ? (
        <div className="mx-4 mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formErrorFrom(error, "Couldn't load the audit trail.")}
        </div>
      ) : null}
      <div className="m-4 rounded-xl border border-border bg-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                {(
                  [
                    ["when", "When"],
                    ["user", "Who"],
                    ["action", "What"],
                  ] as const
                ).map(([field, label]) => (
                  <th key={field} aria-sort={ariaSort(field, sortState)} className={th}>
                    <SortHeader field={field} state={sortState} onSort={onSort}>
                      {label}
                    </SortHeader>
                  </th>
                ))}
                <th className={th}>Details</th>
              </tr>
            </thead>
            <tbody>
              {isLoading
                ? Array.from({ length: 5 }).map((_, i) => (
                    <tr key={i} className="border-b border-border animate-pulse">
                      <td className="px-4 py-3" colSpan={4}>
                        <div className="h-3 bg-muted rounded w-64" />
                      </td>
                    </tr>
                  ))
                : shown.map((r) => (
                    <tr key={r.id} className="border-b border-border last:border-0 align-top">
                      <td className="px-4 py-3 whitespace-nowrap text-xs">{formatDateTime(r.occurred_at)}</td>
                      <td className="px-4 py-3 max-w-[180px] truncate" title={r.user}>
                        {r.user}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">{WORK_AUDIT_ACTION_LABELS[r.action] ?? r.action}</td>
                      <td className="px-4 py-3 text-xs text-muted-foreground break-words max-w-[560px]">{r.summary}</td>
                    </tr>
                  ))}
              {!isLoading && shown.length === 0 ? (
                <tr>
                  <td className="px-4 py-10 text-center text-sm text-muted-foreground" colSpan={4}>
                    {q ? "No entry matches." : "Nothing recorded yet."}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        {!isLoading && rows.length ? (
          <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
            <span>
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, rows.length)} of {rows.length}
              {q ? " (filtered)" : ""}
            </span>
            {pages > 1 ? (
              <div className="flex items-center gap-1">
                <button type="button" aria-label="Previous page" title="Previous page" disabled={page <= 1} onClick={() => setFilters({ apage: String(page - 1) })} className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40">
                  <ChevronLeft className="size-3.5" />
                </button>
                <span className="px-2">
                  {page} / {pages}
                </span>
                <button type="button" aria-label="Next page" title="Next page" disabled={page >= pages} onClick={() => setFilters({ apage: String(page + 1) })} className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40">
                  <ChevronRight className="size-3.5" />
                </button>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </>
  );
}
