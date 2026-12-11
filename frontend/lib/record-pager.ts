"use client";

/**
 * Odoo-style record pager: the "63 / 217 ‹ ›" on a detail page that steps to
 * the previous / next record of the list it was opened from, without going
 * back to the list.
 *
 * The list page calls `rememberRecordList` (or `rememberRecordIds`) just before
 * it opens a record, saving the order it is showing; `<RecordPager>` on the
 * detail page reads it back. It lives in sessionStorage, so it is per tab —
 * two tabs on two differently filtered lists each step through their own.
 *
 * A server-paged list saves the page it has loaded plus its query; the pager
 * loads the neighbouring page through `fetchPage` when a step crosses a page
 * edge (and wraps from the last record to the first, as Odoo does).
 *
 * The pager only shows on the record that was opened from the list, or on one
 * reached from it by stepping — opening the same record later from somewhere
 * else (an org chart, a link on another record) shows no pager, as in Odoo.
 */

import { useEffect, useMemo, useSyncExternalStore } from "react";
import { useQueries } from "@tanstack/react-query";

import { queryKeys } from "@/lib/query-keys";

export type RecordListQuery = Record<string, unknown>;

export interface RecordList {
  /** Every record the list matches, not just the pages loaded. */
  total: number;
  pageSize: number;
  /**
   * 1-based page number → the ids on that page, in the order shown. Key it by
   * the page the server returned (`data.page`), not the one requested: with
   * keepPreviousData the old page's rows are still on screen while the new one loads.
   */
  pages: Record<number, string[]>;
  /** The list's own query, handed back to `fetchPage` to load another page. */
  query?: RecordListQuery;
  /** The record the pager last showed — see the note on stale lists above. */
  current?: string;
}

export type FetchRecordPage = (
  query: RecordListQuery,
  page: number,
  pageSize: number,
) => Promise<{ ids: string[]; total: number }>;

const storageKey = (scope: string) => `record-pager:${scope}`;
const listeners = new Set<() => void>();

function readRaw(scope: string): string | null {
  try {
    return sessionStorage.getItem(storageKey(scope));
  } catch {
    return null;
  }
}

function parse(raw: string | null): RecordList | null {
  if (!raw) return null;
  try {
    return JSON.parse(raw) as RecordList;
  } catch {
    return null;
  }
}

function write(scope: string, list: RecordList) {
  try {
    sessionStorage.setItem(storageKey(scope), JSON.stringify(list));
  } catch {
    // Storage full or blocked: the pager just doesn't show.
  }
  listeners.forEach((l) => l());
}

/** Save the order a list is showing, before opening `openedId` from it. */
export function rememberRecordList(scope: string, list: RecordList, openedId: string) {
  write(scope, { ...list, current: openedId });
}

/** Save a list that is loaded whole (every id is already in hand). */
export function rememberRecordIds(scope: string, ids: string[], openedId: string) {
  rememberRecordList(
    scope,
    { total: ids.length, pageSize: Math.max(ids.length, 1), pages: { 1: ids } },
    openedId,
  );
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function pageOf(list: RecordList, index: number) {
  return Math.floor(index / list.pageSize) + 1;
}

function idAt(list: RecordList, index: number): string | undefined {
  return list.pages[pageOf(list, index)]?.[index % list.pageSize];
}

function indexOf(list: RecordList, id: string): number | null {
  for (const [page, ids] of Object.entries(list.pages)) {
    const i = ids.indexOf(id);
    if (i !== -1) return (Number(page) - 1) * list.pageSize + i;
  }
  return null;
}

export interface RecordPagerState {
  /** 1-based position of this record in the list. */
  position: number;
  total: number;
  /** Undefined while the neighbouring page is still loading. */
  prevId?: string;
  nextId?: string;
}

export function useRecordPager(
  scope: string,
  id: string,
  fetchPage?: FetchRecordPage,
): RecordPagerState | null {
  const raw = useSyncExternalStore(subscribe, () => readRaw(scope), () => null);
  const list = useMemo(() => parse(raw), [raw]);

  const index = list ? indexOf(list, id) : null;
  // Only the record opened from the list, or one stepped to from it.
  const reachable =
    list !== null &&
    index !== null &&
    list.total > 1 &&
    (list.current === id ||
      (list.current !== undefined &&
        [index - 1, index + 1].some(
          (i) => idAt(list, (i + list.total) % list.total) === list.current,
        )));

  const prevIndex = reachable ? (index! - 1 + list!.total) % list!.total : null;
  const nextIndex = reachable ? (index! + 1) % list!.total : null;

  const missing =
    reachable && list!.query && fetchPage
      ? [...new Set([prevIndex!, nextIndex!].map((i) => pageOf(list!, i)))].filter(
          (p) => !list!.pages[p],
        )
      : [];

  const fetched = useQueries({
    queries: missing.map((page) => ({
      queryKey: queryKeys.recordPager.page(scope, list?.query ?? {}, page),
      queryFn: () => fetchPage!(list!.query!, page, list!.pageSize),
      staleTime: 30 * 1000,
    })),
  });

  // Fold each loaded page back into the saved list, so the next record finds
  // itself in it after the step.
  const loaded = fetched.map((r) => r.data);
  const loadedKey = loaded.map((d) => (d ? d.ids.join(",") : "")).join("|");
  useEffect(() => {
    const latest = parse(readRaw(scope));
    if (!latest) return;
    let changed = false;
    const next = { ...latest, pages: { ...latest.pages } };
    missing.forEach((page, i) => {
      const data = loaded[i];
      if (!data || next.pages[page]) return;
      next.pages[page] = data.ids;
      next.total = data.total;
      changed = true;
    });
    if (changed) write(scope, next);
    // `loadedKey` stands in for `loaded`/`missing`, which are new arrays every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scope, loadedKey]);

  // Remember where the pager now is, so the step after this one is allowed.
  useEffect(() => {
    if (reachable && list!.current !== id) write(scope, { ...list!, current: id });
  }, [reachable, list, id, scope]);

  if (!reachable) return null;
  return {
    position: index! + 1,
    total: list!.total,
    prevId: idAt(list!, prevIndex!),
    nextId: idAt(list!, nextIndex!),
  };
}
