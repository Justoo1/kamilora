"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Package, Search } from "lucide-react";
import { queryKeys } from "@/lib/query-keys";
import { searchProducts, type ProductSearchResult } from "@/lib/products";

/** Shared product typeahead (§8.15, D-6a) backed by `/products/search` —
 * the full Odoo name_search cascade (exact code → barcode → code-ilike →
 * name-ilike → [CODE] extraction → supplier-code fallback via partnerId).
 * Reusable across apps (sales lines, packaging, supplier pickers…). */
export function ProductCombobox({
  onSelect,
  partnerId,
  includeArchived = false,
  placeholder = "Search products…",
  variantsOnly = false,
  autoFocus = false,
}: {
  onSelect: (result: ProductSearchResult) => void;
  partnerId?: string;
  includeArchived?: boolean;
  placeholder?: string;
  /** Only offer rows that resolve to a concrete variant. */
  variantsOnly?: boolean;
  autoFocus?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(query), 250);
    return () => clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  const { data: results = [], isFetching } = useQuery({
    queryKey: queryKeys.products.search(debounced, {
      partnerId,
      includeArchived,
    }),
    queryFn: () =>
      searchProducts(debounced, {
        partner_id: partnerId,
        include_archived: includeArchived,
        limit: 10,
      }),
    enabled: debounced.length >= 2,
  });

  const visible = variantsOnly ? results.filter((r) => r.variant_id) : results;

  return (
    <div ref={rootRef} className="relative">
      <div className="relative">
        <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
        <input
          autoFocus={autoFocus}
          className="w-full rounded-lg border border-input bg-background py-2 pl-9 pr-3 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring"
          placeholder={placeholder}
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
        />
      </div>
      {open && debounced.length >= 2 && (
        <ul className="absolute z-20 mt-1 max-h-72 w-full overflow-y-auto rounded-lg border border-border bg-popover text-popover-foreground shadow-lg">
          {isFetching && (
            <li className="px-3 py-2 text-sm text-muted-foreground">Searching…</li>
          )}
          {!isFetching && visible.length === 0 && (
            <li className="px-3 py-2 text-sm text-muted-foreground">No matches.</li>
          )}
          {visible.map((result) => (
            <li key={`${result.product_tmpl_id}-${result.variant_id ?? "t"}`}>
              <button
                type="button"
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-accent hover:text-accent-foreground"
                onClick={() => {
                  onSelect(result);
                  setQuery("");
                  setOpen(false);
                }}
              >
                <Package className="h-4 w-4 shrink-0 text-muted-foreground" />
                <span className="truncate">{result.display_name}</span>
                {!result.default_code && result.vendor_reference && (
                  <span className="shrink-0 text-xs italic text-muted-foreground" title="Vendor's code">
                    {result.vendor_reference}
                  </span>
                )}
                {result.barcode && (
                  <span className="ml-auto shrink-0 text-xs text-muted-foreground">
                    {result.barcode}
                  </span>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
