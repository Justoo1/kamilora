/**
 * Click-a-column-heading sorting for list pages.
 *
 * The rule (CLAUDE.md, "List pages must support sorting"): clicking a column
 * heading sorts by that column ascending; clicking the same heading again flips
 * to descending, and again back to ascending. Clicking a different heading
 * starts that column at ascending. The state lives in the page's
 * `useUrlFilters` defaults as `sort` + `dir`, so a sorted view is a shareable
 * link, and goes to the API as `sort=<key>` / `sort=-<key>`.
 *
 *   const FILTER_DEFAULTS = { q: "", page: 1, sort: "", dir: "asc" as SortDir };
 *   const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
 *   const onSort = (field: string) => setFilters({ ...nextSort(filters, field), page: 1 });
 *   getThings({ ..., sort: sortParam(filters.sort, filters.dir) });
 */

export type SortDir = "asc" | "desc";

export interface SortState {
  sort: string;
  dir: SortDir;
}

/** The state after clicking `field`'s heading. */
export function nextSort(current: SortState, field: string): SortState {
  if (current.sort === field) {
    return { sort: field, dir: current.dir === "asc" ? "desc" : "asc" };
  }
  return { sort: field, dir: "asc" };
}

/** `"name"` / `"-name"` for the API, or undefined when nothing is chosen so the
 *  request is unchanged from a page with no sort at all. */
export function sortParam(sort: string, dir: SortDir): string | undefined {
  if (!sort) return undefined;
  return dir === "desc" ? `-${sort}` : sort;
}

/** Value for the `<th aria-sort>` attribute. */
export function ariaSort(
  field: string,
  state: SortState,
): "ascending" | "descending" | "none" {
  if (state.sort !== field) return "none";
  return state.dir === "asc" ? "ascending" : "descending";
}

type Sortable = string | number | boolean | Date | null | undefined;

/**
 * Client-side sort for a list the API returns whole (a small config list).
 * Text compares case-insensitively and numerically ("Item 10" after "Item 9");
 * empty values always sort last. Returns a new array.
 */
export function sortRows<T>(
  rows: readonly T[],
  state: SortState,
  accessors: Record<string, (row: T) => Sortable>,
): T[] {
  const get = accessors[state.sort];
  if (!get) return [...rows];
  const factor = state.dir === "desc" ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = get(a);
    const y = get(b);
    const xEmpty = x === null || x === undefined || x === "";
    const yEmpty = y === null || y === undefined || y === "";
    if (xEmpty || yEmpty) return xEmpty === yEmpty ? 0 : xEmpty ? 1 : -1;
    if (typeof x === "string" && typeof y === "string") {
      return factor * x.localeCompare(y, undefined, { sensitivity: "base", numeric: true });
    }
    const nx = x instanceof Date ? x.getTime() : Number(x);
    const ny = y instanceof Date ? y.getTime() : Number(y);
    return factor * (nx - ny);
  });
}
