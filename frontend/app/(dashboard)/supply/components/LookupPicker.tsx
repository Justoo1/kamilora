"use client";

/**
 * The request form's picker, backed by this module's own lookups.
 *
 * The shared ProductCombobox, PartnerCombobox and StudyCombobox call the
 * Products, Partners and Facility APIs directly, which a plain Supply Ordering User
 * has no right to — stage 9 testing found the New Request form unable to
 * find a product or a vendor for the very people who raise requests. This
 * picker asks `/supply_ordering/lookups/*` instead, under the module's own
 * `read` right, and hands back only an id and a label.
 */

import { useEffect, useRef, useState } from "react";
import { Search, X } from "lucide-react";
import { cn } from "@/lib/utils";

export interface LookupOption {
  id: string;
  label: string;
  /** A second line under the label — a product code, a study title. */
  detail?: string | null;
}

export function LookupPicker({
  value,
  onChange,
  search,
  placeholder,
  inputId,
  disabled,
  error,
  autoFocus,
  minChars = 1,
  inline = false,
}: {
  value: LookupOption | null;
  onChange: (option: LookupOption | null) => void;
  /** Runs the search; called after a 250 ms pause in typing. */
  search: (q: string) => Promise<LookupOption[]>;
  placeholder: string;
  inputId?: string;
  disabled?: boolean;
  error?: string;
  autoFocus?: boolean;
  /** Below this many characters nothing is fetched; 0 lists on focus. */
  minChars?: number;
  /** Open the list in place, pushing what is below down, rather than over
   *  it. Inside a dialog, whose body scrolls, a list laid over the fields was
   *  cut off at the dialog's edge (2026-10-22). */
  inline?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<LookupOption[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    if (query.trim().length < minChars) {
      setResults([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    const timer = setTimeout(async () => {
      try {
        setResults(await search(query.trim()));
      } catch {
        setResults([]);
      } finally {
        setLoading(false);
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [query, open, minChars, search]);

  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  if (value) {
    return (
      <div
        className={cn(
          "flex h-9 items-center gap-2 rounded-md border border-border bg-background px-3 text-sm",
          disabled && "text-muted-foreground",
        )}
      >
        <span className="flex-1 truncate" title={value.label}>
          {value.label}
          {value.detail && (
            <span className="ml-2 font-mono text-xs text-muted-foreground">{value.detail}</span>
          )}
        </span>
        {!disabled && (
          <button
            type="button"
            aria-label="Clear"
            onClick={() => onChange(null)}
            className="text-muted-foreground hover:text-foreground"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    );
  }

  return (
    <div ref={rootRef} className="relative">
      <div
        className={cn(
          "flex h-9 items-center gap-2 rounded-md border bg-background px-3 text-sm",
          error ? "border-destructive" : "border-input",
        )}
      >
        <Search className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        <input
          id={inputId}
          type="text"
          role="combobox"
          aria-expanded={open}
          aria-controls={inputId ? `${inputId}-options` : undefined}
          value={query}
          placeholder={placeholder}
          disabled={disabled}
          autoFocus={autoFocus}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground"
        />
      </div>
      {error && <p className="mt-1 text-xs text-destructive">{error}</p>}
      {open && query.trim().length >= minChars && (
        <ul
          id={inputId ? `${inputId}-options` : undefined}
          role="listbox"
          className={cn(
            "mt-1 max-h-64 w-full overflow-auto rounded-md border border-border bg-card py-1",
            inline ? "relative" : "absolute z-20 shadow-md",
          )}
        >
          {loading && <li className="px-3 py-2 text-xs text-muted-foreground">Searching…</li>}
          {!loading && results.length === 0 && (
            <li className="px-3 py-2 text-xs text-muted-foreground">No matches.</li>
          )}
          {results.map((option) => (
            <li key={option.id} role="option" aria-selected={false}>
              <button
                type="button"
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-muted"
                onClick={() => {
                  onChange(option);
                  setQuery("");
                  setOpen(false);
                }}
              >
                <span className="truncate">{option.label}</span>
                {option.detail && (
                  <span className="ml-auto shrink-0 font-mono text-xs text-muted-foreground">
                    {option.detail}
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
