"use client";

/**
 * The item requests behind one purchase order, shown on the PO page.
 *
 * Odoo's PO form listed, on every line, the item request it came from, who
 * raised it and the study. The purchase module is another team's and knows
 * nothing of supply ordering, so this panel is owned here and the PO page only
 * renders it: one import and one element. It asks supply ordering's own list
 * endpoint for the order's requests and renders nothing at all when the
 * reader has no Supply Ordering rights or the order has no requests (a PO
 * typed by hand), so a purchase-only user sees the page exactly as before.
 */

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  fetchItemRequests,
  formatQuantity,
  type ItemRequestListParams,
} from "@/lib/supply-ordering";

export function PurchaseOrderRequests({ orderId }: { orderId: string }) {
  const { canRead } = useAppPermissions("supply_ordering");
  const { formatDate } = useSettings();
  // `all`: an archived request is still the reason the line exists.
  const params: ItemRequestListParams = { purchase_order_id: orderId, all: true, size: 100 };
  const { data } = useQuery({
    queryKey: queryKeys.supplyOrdering.list(params),
    queryFn: () => fetchItemRequests(params),
    enabled: canRead,
  });
  const rows = data?.items ?? [];
  if (!canRead || rows.length === 0) return null;

  return (
    <section
      aria-label="Item requests on this order"
      className="shrink-0 rounded-xl border border-border bg-card"
    >
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
          Item Requests ({rows.length})
        </h2>
      </div>
      <div className="overflow-x-auto px-4 py-2">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-muted-foreground">
              <th className="py-1.5 pr-3 font-medium">Request</th>
              <th className="py-1.5 pr-3 font-medium">Product</th>
              <th className="py-1.5 pr-3 text-right font-medium">Qty</th>
              <th className="py-1.5 pr-3 font-medium">Requested by</th>
              <th className="py-1.5 pr-3 font-medium">Study</th>
              <th className="py-1.5 font-medium">Needed</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="py-1.5 pr-3">
                  <Link href={`/supply/requests/${r.id}`} className="font-mono text-primary hover:underline">
                    {r.name}
                  </Link>
                </td>
                <td className="py-1.5 pr-3">{r.product_name}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{formatQuantity(r.quantity)}</td>
                <td className="py-1.5 pr-3">{r.requester_name ?? "—"}</td>
                <td className="py-1.5 pr-3">{r.study_number ?? r.study_title ?? "—"}</td>
                <td className="py-1.5">{formatDate(r.date_needed)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
