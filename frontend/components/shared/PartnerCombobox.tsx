"use client";

import { useEffect, useRef, useState } from "react";
import { Building2, Search, User, X } from "lucide-react";
import { getPartners, type PartnerListItem } from "@/lib/partners";

/** All this picker ever hands back. Callers that need more (payment terms,
 *  addresses) fetch the full partner by id. */
export interface PartnerRef {
  id: string;
  name: string;
}

interface Props {
  value: PartnerRef | null;
  onChange: (partner: PartnerRef | null) => void;
  error?: string;
  disabled?: boolean;
  /** Which side of the trade this document is on: vendors when true,
   *  customers otherwise. Drives both the search filter and the copy. */
  isVendor?: boolean;
  /** List every partner, whatever its roles. An opportunity's customer is
   *  often nobody's customer yet — Odoo's `crm.lead.partner_id` has no role
   *  filter — and a partner set up as a vendor could not be found there
   *  (Nii, 2026-10-23). */
  anyPartner?: boolean;
  /** Put a caller's `<label htmlFor>` on the real input rather than a wrapper
   *  div, which labels nothing. */
  inputId?: string;
}

export function PartnerCombobox({
  value,
  onChange,
  error,
  disabled,
  isVendor,
  anyPartner,
  inputId,
}: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<PartnerListItem[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!open) return;
    if (debounceRef.current) clearTimeout(debounceRef.current);

    // An empty query lists the first page, so clicking the field (or its
    // magnifier) opens a pick-list straight away instead of waiting for typing.
    const q = query.trim();
    setLoading(true);
    debounceRef.current = setTimeout(async () => {
      try {
        const page = await getPartners({
          ...(q ? { q } : {}),
          ...(anyPartner ? {} : isVendor ? { is_vendor: true } : { is_customer: true }),
          size: 20,
        });
        setResults(page.items);
      } catch {
        setResults([]);
      } finally {
        setLoading(false);
      }
    }, q ? 300 : 0);

    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [query, open, isVendor, anyPartner]);

  function handleSelect(partner: PartnerListItem) {
    onChange({ id: partner.id, name: partner.name });
    setQuery("");
    setResults([]);
    setOpen(false);
    setActiveIndex(-1);
  }

  function handleClear(e: React.MouseEvent) {
    e.stopPropagation();
    onChange(null);
    setQuery("");
    setResults([]);
    setOpen(false);
  }

  function handleInputKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((i) => Math.min(i + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (activeIndex >= 0 && results[activeIndex]) {
        handleSelect(results[activeIndex]);
      }
    } else if (e.key === "Escape") {
      setOpen(false);
      setActiveIndex(-1);
    }
  }

  useEffect(() => {
    if (activeIndex >= 0 && listRef.current) {
      const item = listRef.current.children[activeIndex] as HTMLElement | undefined;
      item?.scrollIntoView({ block: "nearest" });
    }
  }, [activeIndex]);

  // Close on outside click
  const containerRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    function handle(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handle);
    return () => document.removeEventListener("mousedown", handle);
  }, []);

  const showDropdown = open;

  return (
    <div ref={containerRef} className="relative">
      <div
        className={`flex items-center h-9 rounded-md border bg-background px-3 gap-2 text-sm transition-colors ${
          error ? "border-destructive" : "border-input"
        } ${disabled ? "opacity-50 cursor-not-allowed" : "cursor-text"}`}
        onClick={() => {
          if (!disabled) {
            setOpen(true);
            inputRef.current?.focus();
          }
        }}
      >
        {value ? (
          <>
            <span className="flex-1 truncate text-foreground">{value.name}</span>
            {!disabled && (
              <button
                type="button"
                onClick={handleClear}
                className="text-muted-foreground hover:text-foreground transition-colors"
              >
                <X className="size-3.5" />
              </button>
            )}
          </>
        ) : (
          <>
            <Search className="size-3.5 text-muted-foreground shrink-0" />
            <input
              ref={inputRef}
              id={inputId}
              type="text"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setOpen(true);
                setActiveIndex(-1);
              }}
              onFocus={() => setOpen(true)}
              onKeyDown={handleInputKeyDown}
              placeholder={
                anyPartner
                  ? "Search or select a partner…"
                  : isVendor
                    ? "Search or select a vendor…"
                    : "Search or select a customer…"
              }
              disabled={disabled}
              className="flex-1 bg-transparent outline-none placeholder:text-muted-foreground min-w-0"
            />
          </>
        )}
      </div>

      {showDropdown && (
        <div className="absolute z-50 mt-1 w-full rounded-md border border-border bg-popover shadow-md">
          {loading ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">Searching…</div>
          ) : results.length === 0 ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">{anyPartner ? "No partners found" : isVendor ? "No vendors found" : "No customers found"}</div>
          ) : (
            <ul ref={listRef} className="max-h-56 overflow-auto py-1">
              {results.map((p, i) => (
                <li
                  key={p.id}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    handleSelect(p);
                  }}
                  className={`flex items-center gap-2 px-3 py-2 cursor-pointer text-sm ${
                    i === activeIndex
                      ? "bg-accent text-accent-foreground"
                      : "hover:bg-accent/50"
                  }`}
                >
                  {p.partner_type === "company" ? (
                    <Building2 className="size-3.5 text-muted-foreground shrink-0" />
                  ) : (
                    <User className="size-3.5 text-muted-foreground shrink-0" />
                  )}
                  <span className="truncate">{p.name}</span>
                  {p.ref && (
                    <span className="ml-auto text-xs text-muted-foreground shrink-0">{p.ref}</span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {error && <p className="mt-1 text-xs text-destructive">{error}</p>}
    </div>
  );
}
