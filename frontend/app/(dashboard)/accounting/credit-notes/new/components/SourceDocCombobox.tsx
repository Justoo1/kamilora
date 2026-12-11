"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronDown, FileText, X } from "lucide-react";
import {
  getBillsFiltered,
  getInvoicesFiltered,
  formatCurrency,
  type InvoiceListItem,
} from "@/lib/accounting";

interface Props {
  value: InvoiceListItem | null;
  onChange: (doc: InvoiceListItem | null) => void;
  /** When true, pick from posted vendor bills; otherwise posted customer invoices. */
  isVendor: boolean;
  disabled?: boolean;
  /** Field error from the API (e.g. the document is already reversed) — reddens the border. */
  error?: string;
}

/**
 * Optional picker for the source invoice/bill a credit note reverses. Posted
 * documents are loaded once per type (the list endpoints have no text search),
 * then filtered client-side by number/reference.
 */
export function SourceDocCombobox({ value, onChange, isVendor, disabled, error }: Props) {
  const [query, setQuery] = useState("");
  const [docs, setDocs] = useState<InvoiceListItem[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const inputRef = useRef<HTMLInputElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  // Load posted documents for the current type whenever it changes.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const fetcher = isVendor ? getBillsFiltered : getInvoicesFiltered;
        const page = await fetcher({ status: "posted", size: 100 });
        if (!cancelled) setDocs(page.items);
      } catch {
        if (!cancelled) setDocs([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [isVendor]);

  // Close on outside click.
  useEffect(() => {
    function handle(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handle);
    return () => document.removeEventListener("mousedown", handle);
  }, []);

  const q = query.trim().toLowerCase();
  const results = q
    ? docs.filter(
        (d) =>
          d.number.toLowerCase().includes(q) ||
          (d.ref ?? "").toLowerCase().includes(q),
      )
    : docs;

  function handleSelect(doc: InvoiceListItem) {
    onChange(doc);
    setQuery("");
    setOpen(false);
    setActiveIndex(-1);
  }

  function handleClear(e: React.MouseEvent) {
    e.stopPropagation();
    onChange(null);
    setQuery("");
    setOpen(false);
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((i) => Math.min(i + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (activeIndex >= 0 && results[activeIndex]) handleSelect(results[activeIndex]);
    } else if (e.key === "Escape") {
      // Escape closes the list, not the form around it (CB-22).
      if (open) e.stopPropagation();
      setOpen(false);
      setActiveIndex(-1);
    }
  }

  return (
    <div ref={containerRef} className="relative">
      <div
        className={`flex items-center h-9 rounded-md border bg-background px-3 gap-2 text-sm transition-colors ${
          error ? "border-destructive" : "border-input"
        } ${
          disabled ? "opacity-50 cursor-not-allowed" : "cursor-text"
        }`}
        onClick={() => {
          if (!disabled) {
            setOpen(true);
            inputRef.current?.focus();
          }
        }}
      >
        {value ? (
          <>
            <FileText className="size-3.5 text-muted-foreground shrink-0" />
            <span
              className="flex-1 truncate text-foreground"
              title={`${value.number}${value.ref ? ` · ${value.ref}` : ""}`}
            >
              {value.number}
              {value.ref ? ` · ${value.ref}` : ""}
            </span>
            {!disabled && (
              <button
                type="button"
                onClick={handleClear}
                aria-label="Unlink document"
                title="Unlink document"
                className="text-muted-foreground hover:text-foreground transition-colors"
              >
                <X className="size-3.5" />
              </button>
            )}
          </>
        ) : (
          <>
            <input
              ref={inputRef}
              type="text"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setOpen(true);
                setActiveIndex(-1);
              }}
              onFocus={() => setOpen(true)}
              onKeyDown={handleKeyDown}
              placeholder={isVendor ? "Search posted bills…" : "Search posted invoices…"}
              maxLength={255}
              aria-invalid={!!error}
              disabled={disabled}
              className="flex-1 bg-transparent outline-none placeholder:text-muted-foreground min-w-0"
            />
            <ChevronDown className="size-3.5 text-muted-foreground shrink-0" />
          </>
        )}
      </div>

      {open && !value && (
        <div className="absolute z-50 mt-1 w-full rounded-md border border-border bg-popover shadow-md">
          {loading ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">Loading…</div>
          ) : results.length === 0 ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">
              {isVendor ? "No posted bills found" : "No posted invoices found"}
            </div>
          ) : (
            <ul className="max-h-56 overflow-auto py-1">
              {results.map((d, i) => (
                <li
                  key={d.id}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    handleSelect(d);
                  }}
                  className={`flex items-center gap-2 px-3 py-2 cursor-pointer text-sm ${
                    i === activeIndex ? "bg-accent text-accent-foreground" : "hover:bg-accent/50"
                  }`}
                >
                  <span className="truncate" title={d.number}>{d.number}</span>
                  {d.ref && (
                    <span className="text-xs text-muted-foreground truncate" title={d.ref}>· {d.ref}</span>
                  )}
                  <span className="ml-auto text-xs text-muted-foreground shrink-0 tabular-nums">
                    {formatCurrency(parseFloat(d.amount_total || "0"), d.currency)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
