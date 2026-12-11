/**
 * useRecordPager: the Odoo "63 / 217 ‹ ›" on a detail page steps through the
 * list the record was opened from — across server pages, wrapping at the ends —
 * and shows nothing on a record that wasn't opened from that list.
 */

import type { ReactNode } from "react";
import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import {
  rememberRecordIds,
  rememberRecordList,
  useRecordPager,
  type FetchRecordPage,
} from "@/lib/record-pager";

const SCOPE = "test.records";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => sessionStorage.clear());

it("steps through a whole list and wraps at both ends", () => {
  rememberRecordIds(SCOPE, ["a", "b", "c"], "a");
  const { result } = renderHook(() => useRecordPager(SCOPE, "a"), { wrapper });
  expect(result.current).toEqual({ position: 1, total: 3, prevId: "c", nextId: "b" });
});

it("shows nothing on a record that wasn't opened from the list", () => {
  rememberRecordIds(SCOPE, ["a", "b", "c", "d", "e"], "a");
  // "d" is in the list but two steps from "a" — reached some other way.
  const { result } = renderHook(() => useRecordPager(SCOPE, "d"), { wrapper });
  expect(result.current).toBeNull();
});

it("follows a step, so the next step is allowed too", () => {
  rememberRecordIds(SCOPE, ["a", "b", "c", "d", "e"], "a");
  const { result, rerender } = renderHook(({ id }) => useRecordPager(SCOPE, id), {
    wrapper,
    initialProps: { id: "b" },
  });
  expect(result.current?.position).toBe(2);
  rerender({ id: "c" });
  expect(result.current?.position).toBe(3);
});

it("shows nothing for a one-record list or with nothing remembered", () => {
  const { result } = renderHook(() => useRecordPager(SCOPE, "a"), { wrapper });
  expect(result.current).toBeNull();
  act(() => rememberRecordIds(SCOPE, ["a"], "a"));
  expect(result.current).toBeNull();
});

it("loads the next server page when a step crosses the page edge", async () => {
  const fetchPage: FetchRecordPage = jest.fn(async (_query, page) => ({
    ids: page === 2 ? ["c", "d"] : ["e"],
    total: 5,
  }));
  rememberRecordList(
    SCOPE,
    { total: 5, pageSize: 2, pages: { 1: ["a", "b"] }, query: { q: "x" } },
    "b",
  );
  const { result } = renderHook(() => useRecordPager(SCOPE, "b", fetchPage), { wrapper });
  // Previous is on the loaded page; next is still loading.
  expect(result.current).toEqual({ position: 2, total: 5, prevId: "a", nextId: undefined });
  await waitFor(() => expect(result.current?.nextId).toBe("c"));
  expect(fetchPage).toHaveBeenCalledWith({ q: "x" }, 2, 2);
});

it("wraps from the first record to the last server page", async () => {
  const fetchPage: FetchRecordPage = jest.fn(async () => ({ ids: ["e"], total: 5 }));
  rememberRecordList(
    SCOPE,
    { total: 5, pageSize: 2, pages: { 1: ["a", "b"] }, query: {} },
    "a",
  );
  const { result } = renderHook(() => useRecordPager(SCOPE, "a", fetchPage), { wrapper });
  await waitFor(() => expect(result.current?.prevId).toBe("e"));
  expect(fetchPage).toHaveBeenCalledWith({}, 3, 2);
});
