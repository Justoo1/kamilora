"use client";

/**
 * Picks a product variant flagged `use_in_quotation` — what a Cost
 * Estimate's `quotation_product_id` actually is.
 *
 * No shared picker in this codebase resolves that flag: the shared
 * typeahead's own result shape (`ProductSearchResult`, `/products/search`)
 * has no `use_in_quotation` field to filter on. So this hits
 * `fetchProductTemplates` directly, filters client-side, and resolves the
 * chosen template's first active variant on selection — the task's own
 * documented fallback for when nothing existing fits cleanly.
 */

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Package, Search, X } from "lucide-react";
import { queryKeys } from "@/lib/query-keys";
import { fetchProductTemplates, fetchProductVariants, type ProductTemplate } from "@/lib/products";

export function QuotationProductPicker({
  value,
  onChange,
  disabled = false,
}: {
  value: { id: string; name: string } | null;
  onChange: (product: { id: string; name: string } | null) => void;
  disabled?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [open, setOpen] = useState(false);
  const [resolving, setResolving] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(query), 250);
    return () => clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  const { data: page, isFetching } = useQuery({
    queryKey: queryKeys.products.templates({ q: debounced, size: 20 }),
    queryFn: () => fetchProductTemplates({ q: debounced, size: 20 }),
    enabled: open,
  });
  const options = (page?.items ?? []).filter((t: ProductTemplate) => t.use_in_quotation);

  async function select(template: ProductTemplate) {
    setResolving(true);
    try {
      const variants = await fetchProductVariants(template.id, { size: 1 });
      const variant = variants.items[0];
      if (!variant) {
        onChange(null);
        return;
      }
      onChange({ id: variant.id, name: template.name });
      setQuery("");
      setOpen(false);
    } finally {
      setResolving(false);
    }
  }

  return (
    <div ref={rootRef} className="relative">
      <div className="flex items-center h-9 rounded-md border border-input bg-background px-3 gap-2 text-sm">
        {value ? (
          <>
            <Package className="size-3.5 text-muted-foreground shrink-0" />
            <span className="flex-1 truncate text-foreground">{value.name}</span>
            {!disabled && (
              <button
                type="button"
                onClick={() => onChange(null)}
                className="text-muted-foreground hover:text-foreground"
              >
                <X className="size-3.5" />
              </button>
            )}
          </>
        ) : (
          <>
            <Search className="size-3.5 text-muted-foreground shrink-0" />
            <input
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setOpen(true);
              }}
              onFocus={() => setOpen(true)}
              placeholder="Search quotation-enabled products…"
              disabled={disabled || resolving}
              className="flex-1 bg-transparent outline-none placeholder:text-muted-foreground min-w-0"
            />
          </>
        )}
      </div>
      {open && !value && !disabled && (
        <div className="absolute z-50 mt-1 w-full rounded-md border border-border bg-popover shadow-md">
          {isFetching || resolving ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">Searching…</div>
          ) : options.length === 0 ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">
              No quotation-enabled products match.
            </div>
          ) : (
            <ul className="max-h-56 overflow-auto py-1">
              {options.map((t: ProductTemplate) => (
                <li key={t.id}>
                  <button
                    type="button"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      select(t);
                    }}
                    className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-accent/50"
                  >
                    <Package className="size-3.5 text-muted-foreground shrink-0" />
                    <span className="truncate">{t.name}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
