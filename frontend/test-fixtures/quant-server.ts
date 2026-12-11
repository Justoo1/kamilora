/**
 * A stand-in for the three Physical Inventory endpoints, for screen tests.
 *
 * The screen no longer filters, totals or groups anything itself — it asks the
 * server. Rather than rewrite every screen test as "was this parameter sent",
 * the tests hand their rows to this, which answers the way the backend does:
 * search across product, reference, location and batch; totals over every
 * match; whole groups ordered by label. The backend's own behaviour is pinned
 * in `tests/api/v1/inventory/test_list_pagination.py`; this only has to agree
 * with it closely enough for a screen to be exercised end to end.
 *
 * Call it after `jest.mock("@/lib/inventory", …)` has replaced the three
 * fetchers with `jest.fn()`.
 */
import {
  fetchStockQuantGroups,
  fetchStockQuantPage,
  fetchStockQuantSummary,
  type StockQuant,
} from "@/lib/inventory";

type Filter = { q?: string; productId?: string; locationId?: string };

function matches(rows: StockQuant[], filter: Filter): StockQuant[] {
  const q = filter.q?.trim().toLowerCase();
  return rows.filter((r) => {
    if (filter.productId && r.product_id !== filter.productId) return false;
    if (filter.locationId && r.location_id !== filter.locationId) return false;
    if (!q) return true;
    return [r.product_name, r.product_default_code, r.location_name, r.lot_name]
      .filter(Boolean)
      .some((text) => String(text).toLowerCase().includes(q));
  });
}

function sum(rows: StockQuant[], field: keyof StockQuant): string {
  return String(rows.reduce((s, r) => s + Number(r[field] ?? 0), 0));
}

function paged<T>(items: T[], page = 1, size = 50) {
  return {
    items: items.slice((page - 1) * size, page * size),
    total: items.length,
    page,
    size,
    pages: Math.max(1, Math.ceil(items.length / size)),
  };
}

/** Answer every Physical Inventory request from `rows` — or fail them all. */
export function serveQuants(rows: Partial<StockQuant>[] | Error) {
  const fail = rows instanceof Error ? rows : null;
  const data = (fail ? [] : rows) as StockQuant[];
  const answer = <T,>(value: () => T) =>
    fail ? Promise.reject(fail) : Promise.resolve(value());

  (fetchStockQuantPage as jest.Mock).mockImplementation(
    (p: Filter & { page: number; size: number }) =>
      answer(() => paged(matches(data, p), p.page, p.size)),
  );
  (fetchStockQuantSummary as jest.Mock).mockImplementation((p: Filter) =>
    answer(() => {
      const hit = matches(data, p);
      return {
        rows: hit.length,
        quantity: sum(hit, "quantity"),
        reserved_quantity: sum(hit, "reserved_quantity"),
        available_quantity: sum(hit, "available_quantity"),
      };
    }),
  );
  (fetchStockQuantGroups as jest.Mock).mockImplementation(
    (p: Filter & { by: "product" | "location"; page: number; size: number }) =>
      answer(() => {
        const byKey = new Map<string, { label: string; rows: StockQuant[] }>();
        for (const r of matches(data, p)) {
          const key = p.by === "product" ? r.product_id : r.location_id;
          const label =
            (p.by === "product" ? r.product_name : r.location_name) ?? "—";
          const group = byKey.get(key) ?? { label, rows: [] };
          group.rows.push(r);
          byKey.set(key, group);
        }
        const groups = [...byKey.entries()]
          .map(([key, g]) => ({
            key,
            label: g.label,
            quantity: sum(g.rows, "quantity"),
            reserved_quantity: sum(g.rows, "reserved_quantity"),
            available_quantity: sum(g.rows, "available_quantity"),
            rows: g.rows,
          }))
          .sort((a, b) => a.label.localeCompare(b.label));
        return paged(groups, p.page, p.size);
      }),
  );
}
