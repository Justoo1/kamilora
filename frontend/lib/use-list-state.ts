"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";

/**
 * A list screen's page, search and filters — held in React and mirrored into
 * the URL.
 *
 * React is the source of truth, so changing a filter re-renders the screen and
 * nothing else: no navigation, no remount, no server round trip for the page
 * itself. The URL is written with `history.replaceState`, which Next keeps in
 * step with `useSearchParams` without treating it as a navigation, so the view
 * survives a refresh and the back button from a document returns to the same
 * page of the same filter.
 *
 * `defaults` must be a stable object (a module constant): a value equal to its
 * default is left out of the URL, so an untouched board keeps a clean address.
 */
export function useListState<T extends Record<string, string>>(
  defaults: T,
): [T, (patch: Partial<T>) => void] {
  const params = useSearchParams();
  const [state, setState] = useState<T>(() => {
    const initial = { ...defaults };
    for (const key of Object.keys(defaults) as (keyof T & string)[]) {
      const value = params.get(key);
      if (value !== null) initial[key] = value as T[keyof T & string];
    }
    return initial;
  });
  const current = useRef(state);

  const update = useCallback(
    (patch: Partial<T>) => {
      const next = { ...current.current, ...patch };
      current.current = next;
      setState(next);
      if (typeof window === "undefined") return;
      const url = new URL(window.location.href);
      for (const key of Object.keys(defaults)) {
        const value = next[key];
        if (value === undefined || value === "" || value === defaults[key]) {
          url.searchParams.delete(key);
        } else {
          url.searchParams.set(key, value);
        }
      }
      window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
    },
    [defaults],
  );

  return [state, update];
}

/** `value`, once it has stopped changing for `delay` ms.
 *
 *  For search boxes that query the server: a request per keystroke is a
 *  request for every prefix of the word, and the slowest one to answer — not
 *  the last one typed — would otherwise decide what the list shows. */
export function useDebouncedValue<T>(value: T, delay = 300): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return settled;
}

/** A page number read from list state: a whole number, 1 or more. */
export function pageNumber(value: string | undefined): number {
  const n = Number(value);
  return Number.isInteger(n) && n >= 1 ? n : 1;
}
