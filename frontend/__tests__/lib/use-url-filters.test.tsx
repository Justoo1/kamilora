/**
 * useUrlFilters: React state drives the inputs and the URL follows via
 * history.replaceState, so fast typing never loses letters to a pending
 * navigation, while a URL changed by something else (a link, Back/Forward)
 * still wins.
 */

import { act, renderHook } from "@testing-library/react";
import { useUrlFilters } from "@/lib/use-url-filters";

let mockSearchParams = new URLSearchParams();
const mockReplace = jest.fn();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/list"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: mockReplace })),
  useSearchParams: jest.fn(() => mockSearchParams),
}));

const DEFAULTS = { q: "", page: 1, archived: false };

beforeEach(() => {
  window.history.replaceState(null, "", "/list");
  mockSearchParams = new URLSearchParams();
  jest.clearAllMocks();
});

it("reads the initial filters from the URL, coerced to the defaults' types", () => {
  mockSearchParams = new URLSearchParams("q=abc&page=3&archived=true");
  const { result } = renderHook(() => useUrlFilters(DEFAULTS));
  expect(result.current.filters).toEqual({ q: "abc", page: 3, archived: true });
  expect(result.current.isFiltered).toBe(true);
});

it("keeps every keystroke, even when several land before a re-render", () => {
  const { result } = renderHook(() => useUrlFilters(DEFAULTS));
  act(() => {
    result.current.setFilters({ q: "a" });
    result.current.setFilters({ page: 2 });
    result.current.setFilters({ q: "ab" });
  });
  expect(result.current.filters).toEqual({ q: "ab", page: 2, archived: false });
  expect(window.location.search).toBe("?q=ab&page=2");
  // No navigation per keystroke — that round trip is what dropped letters.
  expect(mockReplace).not.toHaveBeenCalled();
});

it("leaves defaults and unrelated params alone in the URL", () => {
  window.history.replaceState(null, "", "/list?utm=mail");
  const { result } = renderHook(() => useUrlFilters(DEFAULTS));
  act(() => result.current.setFilters({ q: "x", page: 1 }));
  expect(window.location.search).toBe("?utm=mail&q=x");
});

it("ignores its own older URL arriving late, then follows a real outside change", () => {
  const { result, rerender } = renderHook(() => useUrlFilters(DEFAULTS));
  act(() => {
    result.current.setFilters({ q: "a" });
    result.current.setFilters({ q: "ab" });
  });

  // Next echoes the first write back mid-typing: not a reason to lose "b".
  mockSearchParams = new URLSearchParams("q=a");
  rerender();
  expect(result.current.filters.q).toBe("ab");

  // The URL catches up, then something else (Back, a link) changes it.
  mockSearchParams = new URLSearchParams("q=ab");
  rerender();
  mockSearchParams = new URLSearchParams("q=other");
  rerender();
  expect(result.current.filters.q).toBe("other");
});

it("reset returns every filter to its default and clears them from the URL", () => {
  mockSearchParams = new URLSearchParams("q=abc&page=2");
  window.history.replaceState(null, "", "/list?q=abc&page=2");
  const { result } = renderHook(() => useUrlFilters(DEFAULTS));
  act(() => result.current.reset());
  expect(result.current.filters).toEqual(DEFAULTS);
  expect(result.current.isFiltered).toBe(false);
  expect(window.location.search).toBe("");
});
