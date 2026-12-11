"use client";

import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Search, X } from "lucide-react";

import { SortHeader } from "@/components/shared/SortHeader";
import { useSettings } from "@/context/settings-context";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";
import { ariaSort, nextSort, type SortDir, type SortState } from "@/lib/list-sort";
import { useDebouncedValue } from "@/lib/use-list-state";
import { useUrlFilters, type FilterShape } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

/** Shared list plumbing for Facility's config lists and alert inbox — the
 *  lists the API returns whole. Search text, sort and page live in the URL
 *  (CB-16); the search box types freely and the URL follows the debounced
 *  value, so each keystroke isn't a request. */
export const LIST_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir, page: 1 };

export function useListFilters<T extends FilterShape & typeof LIST_DEFAULTS>(defaults: T) {
  const { filters, setFilters } = useUrlFilters(defaults);
  const [search, setSearch] = useState(String(filters.q ?? ""));
  const debounced = useDebouncedValue(search.trim());
  useEffect(() => {
    if (debounced !== filters.q) setFilters({ q: debounced, page: 1 } as Partial<T>);
  }, [debounced, filters.q, setFilters]);

  const sortState: SortState = { sort: String(filters.sort), dir: filters.dir as SortDir };
  const onSort = (field: string) =>
    setFilters({ ...nextSort(sortState, field), page: 1 } as Partial<T>);

  return { filters, setFilters, search, setSearch, sortState, onSort };
}

export const TH_CLASS =
  "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";

export function SortTh({
  field,
  state,
  onSort,
  align = "left",
  children,
}: {
  field: string;
  state: SortState;
  onSort: (field: string) => void;
  align?: "left" | "right";
  children: React.ReactNode;
}) {
  return (
    <th aria-sort={ariaSort(field, state)} className={cn(TH_CLASS, align === "right" && "text-right")}>
      <SortHeader field={field} state={state} onSort={onSort} align={align}>
        {children}
      </SortHeader>
    </th>
  );
}

export function SearchBox({
  value,
  onChange,
  placeholder,
  label,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  label: string;
}) {
  return (
    <div className="relative w-full sm:w-72">
      <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
      <input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={label}
        maxLength={255}
        className="h-8 w-full rounded-lg border border-border bg-card pl-8 pr-8 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear search"
          title="Clear search"
          className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
        >
          <X className="size-3.5" />
        </button>
      )}
    </div>
  );
}

/** Prev/next pager for a list paged on the client. Renders nothing for one page. */
export function ClientPager({
  page,
  pageSize,
  total,
  onPage,
}: {
  page: number;
  pageSize: number;
  total: number;
  onPage: (page: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (pages <= 1) return null;
  return (
    <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
      <span>
        Showing {(page - 1) * pageSize + 1}–{Math.min(page * pageSize, total)} of {total}
      </span>
      <div className="flex items-center gap-1">
        <button
          type="button"
          disabled={page <= 1}
          onClick={() => onPage(page - 1)}
          aria-label="Previous page"
          title="Previous page"
          className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
        >
          <ChevronLeft className="size-3.5" />
        </button>
        <span className="px-2">
          {page} / {pages}
        </span>
        <button
          type="button"
          disabled={page >= pages}
          onClick={() => onPage(page + 1)}
          aria-label="Next page"
          title="Next page"
          className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
        >
          <ChevronRight className="size-3.5" />
        </button>
      </div>
    </div>
  );
}

/** The current page's slice, clamped so a shrinking list never shows an empty page. */
export function pageSlice<T>(rows: readonly T[], page: number, pageSize: number): { rows: T[]; page: number } {
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const current = Math.min(Math.max(1, page), pages);
  return { rows: rows.slice((current - 1) * pageSize, current * pageSize), page: current };
}

/** Money in the company currency with exactly two decimals (CB-09) —
 *  never the raw Numeric string ("200.00") behind a hard-coded "$". */
export function useMoney(): (value: string | number | null | undefined) => string {
  const { formatNumber, defaultCurrency } = useSettings();
  return (value) => {
    if (value === null || value === undefined || value === "") return "—";
    const n = Number(value);
    if (!Number.isFinite(n)) return "—";
    return formatNumber(n, {
      style: "currency",
      currency: defaultCurrency || "USD",
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
  };
}

/** Ask a mounted reservation Chatter panel to reload, so the tracked field
 *  and state changes a save just made show without a page reload (CB-25). */
export function refreshReservationChatter(reservationId: string) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent(SYNAPSE_CHATTER_EVENT, {
      detail: { res_model: "facility.reservation", res_id: reservationId },
    }),
  );
}
