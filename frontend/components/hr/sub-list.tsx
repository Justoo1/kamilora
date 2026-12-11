"use client";

import { useEffect, useState } from "react";
import { Search } from "lucide-react";

import { useDebouncedValue } from "@/lib/use-list-state";

/** Rows per page on an employee's Training / SOP Reading lists. */
export const SUB_LIST_PAGE_SIZE = 20;

/**
 * Search + page state for one of an employee's record lists (Hands-On,
 * Sessions, SOP Reading). Kept in component state rather than the URL: the
 * employee page's own tabs aren't in the URL either, so a link could not land
 * on the filtered list anyway.
 */
export function useSubListState() {
  const [search, setSearchRaw] = useState("");
  const [page, setPage] = useState(1);
  const q = useDebouncedValue(search.trim());

  function setSearch(value: string) {
    setSearchRaw(value);
    setPage(1);
  }

  return { search, setSearch, q, page, setPage };
}

/** Steps back to the last page when the current one empties (e.g. its only row
 *  was deleted), so the list doesn't show "no records" with records behind it. */
export function useClampPage(
  page: number,
  pages: number | undefined,
  setPage: (page: number) => void,
) {
  useEffect(() => {
    if (pages !== undefined && pages > 0 && page > pages) setPage(pages);
  }, [page, pages, setPage]);
}

export function SubListSearch({
  value,
  onChange,
  placeholder,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
}) {
  return (
    <div className="relative w-full sm:max-w-xs">
      <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
      <input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
        maxLength={255}
        className="h-8 w-full rounded-lg border border-border bg-card pl-8 pr-3 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
      />
    </div>
  );
}
