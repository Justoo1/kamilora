"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Search,
  Loader2,
  ReceiptText,
  FileMinus,
  FileText,
  Library,
  BookOpen,
  Users,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import {
  searchAccounting,
  type AccountingSearchResult,
  type AccountingSearchCategory,
} from "@/lib/accounting";

const CATEGORY_META: Record<
  AccountingSearchCategory,
  { icon: LucideIcon; href: (id: string) => string }
> = {
  invoice: { icon: FileText, href: (id) => `/accounting/invoices/${id}` },
  bill: { icon: ReceiptText, href: (id) => `/accounting/bills/${id}` },
  credit_note: { icon: FileMinus, href: (id) => `/accounting/credit-notes/${id}` },
  account: { icon: Library, href: (id) => `/accounting/chart-of-accounts/${id}` },
  journal: { icon: BookOpen, href: () => `/accounting/journals` },
  partner: { icon: Users, href: (id) => `/partners/${id}` },
};

export function AccountingSearch({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<AccountingSearchResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [active, setActive] = useState(0);

  // Reset state and focus the input each time the palette opens.
  useEffect(() => {
    if (open) {
      setQuery("");
      setResults([]);
      setActive(0);
      // Defer focus until after the element is mounted/painted.
      const id = window.setTimeout(() => inputRef.current?.focus(), 0);
      return () => window.clearTimeout(id);
    }
  }, [open]);

  // Debounced search.
  useEffect(() => {
    if (!open) return;
    const term = query.trim();
    if (!term) {
      setResults([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    let cancelled = false;
    const handle = window.setTimeout(async () => {
      try {
        const res = await searchAccounting(term);
        if (cancelled) return;
        setResults(res.results);
        setActive(0);
      } catch {
        if (!cancelled) setResults([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, 200);
    return () => {
      cancelled = true;
      window.clearTimeout(handle);
    };
  }, [query, open]);

  const go = useCallback(
    (r: AccountingSearchResult) => {
      onClose();
      router.push(CATEGORY_META[r.category].href(r.id));
    },
    [onClose, router],
  );

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => Math.min(i + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const r = results[active];
      if (r) go(r);
    } else if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    }
  }

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-[12vh]">
      <div className="absolute inset-0 bg-black/60" onClick={onClose} />
      <div className="relative z-10 w-full max-w-xl mx-4 overflow-hidden rounded-2xl border border-border bg-card shadow-2xl">
        {/* Search input */}
        <div className="flex items-center gap-3 border-b border-border px-4">
          <Search className="size-4 shrink-0 text-muted-foreground" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Search invoices, bills, accounts, partners…"
            aria-label="Search accounting"
            className="h-12 w-full bg-transparent text-sm text-foreground placeholder:text-muted-foreground/60 focus:outline-none"
          />
          {loading && <Loader2 className="size-4 shrink-0 animate-spin text-muted-foreground" />}
        </div>

        {/* Results */}
        <div className="max-h-[50vh] overflow-auto py-2">
          {!query.trim() ? (
            <p className="px-4 py-6 text-center text-xs text-muted-foreground">
              Type to search across accounting.
            </p>
          ) : !loading && results.length === 0 ? (
            <p className="px-4 py-6 text-center text-xs text-muted-foreground">
              No results for “{query.trim()}”.
            </p>
          ) : (
            results.map((r, i) => {
              const Icon = CATEGORY_META[r.category].icon;
              return (
                <button
                  key={`${r.category}-${r.id}`}
                  type="button"
                  onClick={() => go(r)}
                  onMouseEnter={() => setActive(i)}
                  className={`flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm transition-colors ${
                    i === active ? "bg-muted" : "hover:bg-muted/50"
                  }`}
                >
                  <Icon className="size-4 shrink-0 text-muted-foreground" />
                  <span className="min-w-0 flex-1 truncate text-foreground">{r.label}</span>
                  {r.sublabel && (
                    <span className="shrink-0 text-xs text-muted-foreground">{r.sublabel}</span>
                  )}
                </button>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
