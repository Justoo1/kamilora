"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Tag, X } from "lucide-react";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchPricelists,
  fetchPricelistItems,
  type PricelistAppliedOn,
} from "@/lib/products";
import { useAppPermissions } from "@/lib/use-app-permissions";

const APPLIED_ON_LABELS: Record<PricelistAppliedOn, string> = {
  "3_global": "All Products",
  "2_product_category": "Category",
  "1_product": "Product",
  "0_product_variant": "Variant",
};

/** §8.5 "Extra Prices" stat button — visible when `count > 0`; opens an
 * inline dialog listing the pricelist rules touching this template/variant.
 * `templateId`/`variantId` filter which rules are shown. */
export function ExtraPricesButton({
  count,
  templateId,
  variantId,
}: {
  count: number;
  templateId: string;
  variantId?: string;
}) {
  const perms = useAppPermissions("products");
  const [open, setOpen] = useState(false);

  // The rule set is small; fetch all pricelists' items and filter client-side
  // to the rules matching this template/variant (or template-wide rules).
  const { data: pricelists = [] } = useQuery({
    queryKey: queryKeys.products.pricelists({ forExtraPrices: true }),
    queryFn: async () => (await fetchPricelists({ size: 100 })).items,
    enabled: open,
  });
  const { data: allItems = [] } = useQuery({
    queryKey: ["products", "extra-prices", templateId, variantId ?? null],
    queryFn: async () => {
      const lists = (await fetchPricelists({ size: 100 })).items;
      const perList = await Promise.all(
        lists.map(async (pl) => {
          const items = await fetchPricelistItems(pl.id);
          return items.map((item) => ({ item, pricelist: pl }));
        }),
      );
      return perList.flat().filter(({ item }) => {
        if (variantId) {
          return (
            item.product_id === variantId ||
            (item.product_tmpl_id === templateId && item.product_id === null)
          );
        }
        return (
          item.product_tmpl_id === templateId || item.product_id !== null
        );
      });
    },
    enabled: open,
  });

  if (!perms.canRead || count <= 0) return null;

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm text-muted-foreground hover:bg-muted/50"
      >
        <Tag className="h-4 w-4" />
        Extra Prices
        <span className="rounded-full bg-violet-100 dark:bg-violet-900 px-2 py-0.5 text-xs font-medium text-violet-700 dark:text-violet-300">
          {count}
        </span>
      </button>

      {open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4"
          onClick={() => setOpen(false)}
        >
          <div
            className="max-h-[80vh] w-full max-w-2xl overflow-y-auto rounded-xl bg-card p-5 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-lg font-semibold text-foreground">
                Pricelist Rules
              </h2>
              <button
                onClick={() => setOpen(false)}
                className="rounded p-1 text-muted-foreground hover:bg-muted"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <table className="min-w-full divide-y divide-border text-sm">
              <thead className="text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                <tr>
                  <th className="py-2">Pricelist</th>
                  <th className="py-2">Applies To</th>
                  <th className="py-2 text-right">Min Qty</th>
                  <th className="py-2">Compute</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {allItems.length === 0 && (
                  <tr>
                    <td colSpan={4} className="py-6 text-center text-muted-foreground">
                      No matching pricelist rules.
                    </td>
                  </tr>
                )}
                {allItems.map(({ item, pricelist }) => (
                  <tr key={item.id}>
                    <td className="py-2 text-foreground">
                      {pricelist.name} ({pricelist.currency})
                    </td>
                    <td className="py-2 text-muted-foreground">
                      {APPLIED_ON_LABELS[item.applied_on]}
                    </td>
                    <td className="py-2 text-right text-muted-foreground">
                      {parseFloat(item.min_quantity)}
                    </td>
                    <td className="py-2 text-muted-foreground">{item.compute_price}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {pricelists.length === 0 && (
              <p className="mt-3 text-xs text-muted-foreground">Loading…</p>
            )}
          </div>
        </div>
      )}
    </>
  );
}
