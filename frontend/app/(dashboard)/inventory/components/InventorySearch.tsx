"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Box,
  Layers,
  MapPin,
  Search,
  Truck,
  type LucideIcon,
} from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import {
  fetchStockQuants,
  formatQty,
  searchInventory,
  type InventorySearchHit,
  type StockQuant,
} from "@/lib/inventory";
import { cn } from "@/lib/utils";

/**
 * Find anything in Inventory from anywhere in it (NAP-215).
 *
 * Replaces GlobalScan, which could only resolve an exact code. Six list
 * screens already have a search box each, and not one of them can find
 * something that is not already on that screen — this is the one that can.
 *
 * **A typed code still resolves exactly like a scanned one.** The server's
 * first pass is `scan.match_code` verbatim, and the hit it returns is marked
 * `exact` and shown first. What follows are candidates a person clicks;
 * nothing here is written onto a document, which is why `/inventory/scan`
 * keeps its exact-or-404 contract untouched.
 *
 * **Inventory only, not the whole app.** It lives in the Inventory layout
 * rather than the shared shell, because a search button on Accounting would
 * promise something the accounting screens cannot do.
 */

/** The shortest gap between two keys a person can produce. 120 WPM is about
 *  100ms a character; a barcode gun runs at 5–20ms. Anything under this came
 *  from a machine — see the `/` handler for why that matters. */
const HUMAN_KEY_GAP_MS = 50;

/** Long enough that a typist is not firing a request per keystroke, short
 *  enough that the list feels like it is keeping up. */
const DEBOUNCE_MS = 200;

const ICON: Record<InventorySearchHit["kind"], LucideIcon> = {
  product: Box,
  lot: Layers,
  location: MapPin,
  picking: Truck,
};

const KIND_LABEL: Record<InventorySearchHit["kind"], string> = {
  product: "Product",
  lot: "Batch",
  location: "Shelf",
  picking: "Transfer",
};

/** Which board a transfer belongs to. */
const BOARD: Record<string, string> = {
  incoming: "receipts",
  outgoing: "deliveries",
  internal: "internal-transfers",
};

export function InventorySearch() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [term, setTerm] = useState("");
  const [hits, setHits] = useState<InventorySearchHit[]>([]);
  const [loading, setLoading] = useState(false);
  const [cursor, setCursor] = useState(0);
  /* Where the scanned product actually is (NAP-221).
     The whole point of scanning a box: not "what is this" — the label already
     says — but "where does it live". Opening the product page answered the
     question nobody asked. */
  const [whereProduct, setWhereProduct] = useState<InventorySearchHit | null>(
    null,
  );
  const [where, setWhere] = useState<StockQuant[] | null>(null);
  const [whereLoading, setWhereLoading] = useState(false);
  const lastKeyAt = useRef(0);

  // `/` is the usual "start searching" key, but only when nothing is being
  // typed into — otherwise it swallows the slash in a location path like
  // WH/Stock, which is exactly the text people type here.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const now = Date.now();
      const sincePrevious = now - lastKeyAt.current;
      // Every key, not just the slash — the gap that matters is the one
      // between whatever came before and this.
      lastKeyAt.current = now;

      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName;
      if (
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        target?.isContentEditable
      ) {
        return;
      }

      /* A scanner is a keyboard, and a shelf label encodes its full path —
         "WH/Stock/Shelf 1", slashes and all. Typed while focus is nowhere in
         particular, that first slash would open this sheet and the rest of the
         code would land in a box that did not exist when the scan began:
         "Stock/Shelf 1", a shelf nobody has.

         Nobody types two keys in 50ms. A gun does five to twenty times faster
         than that, so the gap is what separates a person reaching for search
         from a machine halfway through a code. */
      if (sincePrevious < HUMAN_KEY_GAP_MS) return;

      e.preventDefault();
      setOpen(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  /* Debounced, and every in-flight result checked against the term that is
     current when it lands — otherwise a slow request for "pe" can overwrite
     the results for "pencil" and the list shows answers to a question the
     operator has already moved past. */
  useEffect(() => {
    const query = term.trim();
    if (!query) {
      setHits([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    let cancelled = false;
    const timer = setTimeout(() => {
      void (async () => {
        try {
          const found = await searchInventory(query);
          if (!cancelled) {
            setHits(found);
            setCursor(0);
          }
        } catch {
          if (!cancelled) setHits([]);
        } finally {
          if (!cancelled) setLoading(false);
        }
      })();
    }, DEBOUNCE_MS);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [term]);

  /** Where each kind belongs.
   *
   *  Every destination is a screen that already exists and already filters, so
   *  this is routing rather than a new view. `q` is the search each of those
   *  pages reads on load. */
  const go = useCallback(
    (hit: InventorySearchHit) => {
      if (hit.kind !== "product") {
        setOpen(false);
        setTerm("");
      }

      if (hit.kind === "product") {
        /* Stay here and say where it is. Navigating to the product page told
           an operator holding the box what the box is, which they could read
           off the label — the question a scan asks is which shelf. */
        setOpen(true);
        setWhereProduct(hit);
        setWhere(null);
        setWhereLoading(true);
        void (async () => {
          try {
            const rows = await fetchStockQuants({ productId: hit.id });
            setWhere(rows.filter((q) => Number(q.quantity) > 0));
          } catch {
            setWhere([]);
          } finally {
            setWhereLoading(false);
          }
        })();
        return;
      }
      if (hit.kind === "lot") {
        router.push(`/inventory/lots?q=${encodeURIComponent(hit.label)}`);
        return;
      }
      if (hit.kind === "picking") {
        const board = BOARD[hit.picking_type_code ?? ""] ?? "receipts";
        router.push(`/inventory/${board}/${hit.id}`);
        return;
      }
      // A shelf goes to the stock on it, which is the only question anyone
      // asks after finding one from nowhere in particular.
      router.push(
        `/inventory/physical-inventory?q=${encodeURIComponent(hit.label)}`,
      );
    },
    [router],
  );

  function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (hits.length === 0) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setCursor((c) => (c + 1) % hits.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setCursor((c) => (c - 1 + hits.length) % hits.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      go(hits[cursor]);
    }
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        title="Search inventory (press /)"
        aria-label="Search inventory"
        className="fixed bottom-5 right-5 z-40 inline-flex items-center gap-2 rounded-full border border-border bg-card px-4 py-2.5 text-xs font-medium text-foreground shadow-lg hover:bg-muted"
      >
        <Search className="size-4" />
        Search
      </button>

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title="Search inventory"
        maxWidth="max-w-lg"
      >
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <input
            autoFocus
            value={term}
            onChange={(e) => setTerm(e.target.value)}
            onKeyDown={onKeyDown}
            aria-label="Search products, batches, shelves and transfers"
            placeholder="Product, batch, shelf, transfer or barcode…"
            className="h-10 w-full rounded-lg border border-border bg-card pl-9 pr-3 text-sm text-foreground placeholder:text-muted-foreground focus:border-ring focus:outline-none focus:ring-1 focus:ring-ring"
          />
        </div>

        {/* Where it is (NAP-221). Replaces the result list while a product is
            open, because at that moment the operator has stopped searching and
            started reading an answer. */}
        {whereProduct ? (
          <div className="mt-3 max-h-80 overflow-y-auto">
            <button
              type="button"
              onClick={() => {
                setWhereProduct(null);
                setWhere(null);
              }}
              className="mb-2 text-[11px] text-muted-foreground hover:text-foreground"
            >
              ← back to results
            </button>
            <p className="mb-2 text-sm font-medium text-foreground">
              {whereProduct.label}
            </p>

            {whereLoading ? (
              <p className="px-1 py-6 text-center text-xs text-muted-foreground">
                Looking…
              </p>
            ) : !where || where.length === 0 ? (
              /* A real answer, not an empty table. None on hand is the thing
                 somebody holding the box most needs told. */
              <p className="px-1 py-6 text-center text-xs text-muted-foreground">
                None on hand anywhere. It has to arrive on a receipt before it
                sits on a shelf.
              </p>
            ) : (
              <ul className="space-y-0.5">
                {where.map((q) => (
                  <li key={q.id}>
                    <button
                      type="button"
                      onClick={() => {
                        setOpen(false);
                        setTerm("");
                        setWhereProduct(null);
                        router.push(
                          `/inventory/physical-inventory?q=${encodeURIComponent(
                            q.location_name ?? "",
                          )}`,
                        );
                      }}
                      className="flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left hover:bg-muted/60"
                    >
                      <MapPin className="size-4 shrink-0 text-muted-foreground" />
                      <span className="min-w-0 flex-1 truncate text-sm text-foreground">
                        {q.location_name ?? "—"}
                      </span>
                      <span className="shrink-0 tabular-nums text-sm font-medium text-foreground">
                        {formatQty(q.quantity)}
                      </span>
                      {/* Held is the difference between what is there and what
                          can be taken — the number that decides whether a
                          trip to the shelf is worth making. */}
                      {Number(q.reserved_quantity) > 0 && (
                        <span className="shrink-0 text-[11px] text-amber-600">
                          {formatQty(q.reserved_quantity)} held
                        </span>
                      )}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : (
        <div className="mt-3 max-h-80 overflow-y-auto">
          {!term.trim() ? (
            <p className="px-1 py-6 text-center text-xs text-muted-foreground">
              Finds products, batches, shelves and transfers. A barcode resolves
              exactly, the same as scanning one.
            </p>
          ) : loading && hits.length === 0 ? (
            <p className="px-1 py-6 text-center text-xs text-muted-foreground">
              Searching…
            </p>
          ) : hits.length === 0 ? (
            <p className="px-1 py-6 text-center text-xs text-muted-foreground">
              Nothing matches “{term.trim()}”.
            </p>
          ) : (
            <ul className="space-y-0.5">
              {hits.map((hit, index) => {
                const Icon = ICON[hit.kind];
                return (
                  <li key={`${hit.kind}-${hit.id}`}>
                    <button
                      type="button"
                      onClick={() => go(hit)}
                      onMouseEnter={() => setCursor(index)}
                      className={cn(
                        "flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left transition-colors",
                        index === cursor ? "bg-muted" : "hover:bg-muted/60",
                      )}
                    >
                      <Icon className="size-4 shrink-0 text-muted-foreground" />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm text-foreground">
                          {hit.label}
                          {hit.archived && (
                            <span className="ml-1.5 text-[11px] text-amber-600">
                              archived
                            </span>
                          )}
                        </span>
                        {(hit.product_name || hit.default_code || hit.origin) && (
                          <span className="block truncate text-[11px] text-muted-foreground">
                            {hit.product_name ?? hit.default_code ?? hit.origin}
                          </span>
                        )}
                      </span>
                      {/* The one a scanner would have resolved to. Said out
                          loud because a code that IS a barcode should not look
                          like just another fuzzy guess. */}
                      {hit.exact && (
                        <span className="shrink-0 rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary">
                          exact
                        </span>
                      )}
                      <span className="shrink-0 text-[11px] text-muted-foreground">
                        {KIND_LABEL[hit.kind]}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        )}
      </Modal>
    </>
  );
}
