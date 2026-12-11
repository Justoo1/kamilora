"use client";

/**
 * Two-way sync between a filter object and the URL query string.
 *
 * The repo's existing pattern is one-way — seed local state from `?q=` once, on
 * mount, and never write back (see `inventory/lots/page.tsx`). That is fine for
 * a deep link from a scan or a nav badge, but Projects' spec asks for
 * "URL-addressable state for every filter (finance people share links)", which
 * needs the other direction too.
 *
 * Four things this handles that a naive `router.replace` on every keystroke
 * does not:
 *
 * - **Typing is never dropped.** React state is the source of truth and the
 *   URL is written with `history.replaceState`, which Next keeps in step with
 *   `useSearchParams` without a navigation. `router.replace` is a navigation —
 *   in production a server round trip — and a search box whose value only
 *   updates when it lands snaps back to the old text, losing the letters
 *   typed in the meantime.
 * - **Defaults stay out of the URL.** A filter at its default value is removed
 *   rather than serialised, so a shared link carries only what was actually
 *   chosen and the address bar does not fill with `&is_glp=false`.
 * - **History is not flooded.** The URL is replaced, not pushed, so Back
 *   leaves the page instead of stepping through every keystroke.
 * - **Scroll position is kept.** Nothing navigates, so nothing scrolls to the
 *   top; changing a filter is not navigation as far as the reader is
 *   concerned.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";

type Primitive = string | number | boolean | undefined;
export type FilterShape = Record<string, Primitive>;

function isDefaultValue(value: Primitive | null, fallback: Primitive): boolean {
  return value === fallback || value === undefined || value === null || value === "";
}

function readFilters<T extends FilterShape>(
  params: { get(key: string): string | null },
  defaults: T,
): T {
  const result = { ...defaults };
  for (const key of Object.keys(defaults) as (keyof T)[]) {
    const raw = params.get(String(key));
    if (raw === null) continue;

    // Coerce to the default's type. Without this every filter would arrive as
    // a string and `is_glp=false` would read as truthy.
    const fallback = defaults[key];
    if (typeof fallback === "boolean") {
      result[key] = (raw === "true") as T[keyof T];
    } else if (typeof fallback === "number") {
      const parsed = Number(raw);
      if (!Number.isNaN(parsed)) result[key] = parsed as T[keyof T];
    } else {
      result[key] = raw as T[keyof T];
    }
  }
  return result;
}

/** The filter part of a query string, in `defaults` order — two filter states
 *  are the same exactly when this is. */
function filterQuery<T extends FilterShape>(filters: T, defaults: T): string {
  const search = new URLSearchParams();
  for (const key of Object.keys(defaults)) {
    const value = filters[key];
    if (isDefaultValue(value, defaults[key])) continue;
    search.set(key, String(value));
  }
  return search.toString();
}

/**
 * @param defaults Every filter key with its default. Keys absent here are never
 *   read from or written to the URL, which keeps an unrelated query parameter
 *   (a tracking tag, say) from being mistaken for a filter and dropped.
 */
export function useUrlFilters<T extends FilterShape>(defaults: T) {
  const searchParams = useSearchParams();
  const [filters, setState] = useState<T>(() => readFilters(searchParams, defaults));
  // Read by setFilters so two updates before a re-render (fast typing) build
  // on each other instead of on the same stale render.
  const current = useRef(filters);
  // Queries this hook wrote that the URL has not caught up with yet. Next
  // reports a replaceState back through useSearchParams a beat later, so an
  // older one arriving mid-typing is our own echo, not someone else's change.
  const written = useRef<Set<string>>(new Set());

  // Follow the URL when something else changes it — a link to `?q=…` on the
  // same page, Back/Forward.
  useEffect(() => {
    const fromUrl = readFilters(searchParams, defaults);
    const query = filterQuery(fromUrl, defaults);
    if (query === filterQuery(current.current, defaults)) {
      written.current.clear();
      return;
    }
    if (written.current.has(query)) return;
    current.current = fromUrl;
    setState(fromUrl);
    // `defaults` is a literal at every call site, so depending on the params
    // alone keeps this from re-running on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const write = useCallback(
    (next: T) => {
      current.current = next;
      setState(next);
      if (typeof window === "undefined") return;
      written.current.add(filterQuery(next, defaults));
      const url = new URL(window.location.href);
      for (const key of Object.keys(defaults)) {
        const value = next[key];
        if (isDefaultValue(value, defaults[key])) {
          url.searchParams.delete(key);
        } else {
          url.searchParams.set(key, String(value));
        }
      }
      window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  const setFilters = useCallback(
    (patch: Partial<T>) => write({ ...current.current, ...patch }),
    [write],
  );

  const reset = useCallback(() => write({ ...defaults }), [write, defaults]);

  /** True when anything is filtered — drives the "clear filters" affordance. */
  const isFiltered = useMemo(
    () =>
      (Object.keys(defaults) as (keyof T)[]).some(
        (key) => filters[key] !== defaults[key],
      ),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [filters],
  );

  return { filters, setFilters, reset, isFiltered };
}
