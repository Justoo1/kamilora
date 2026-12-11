"use client";

/** Equipment picker for the maintenance request form — same debounced
 * search-dropdown shape as `PartnerCombobox`, over `/equipment/options`. */

import { useEffect, useRef, useState } from "react";
import { Search, X } from "lucide-react";
import { fetchEquipmentOptions, type EquipmentOption } from "@/lib/maintenance";

export interface EquipmentRef {
  id: string;
  label: string;
}

interface Props {
  value: EquipmentRef | null;
  onChange: (equipment: EquipmentRef | null) => void;
  /** Restrict to equipment whose category's `usage_key` matches — e.g.
   *  `"weighing"` for a balance picker. Omit to search all equipment. */
  usage?: string;
  error?: string;
  disabled?: boolean;
}

function optionLabel(o: EquipmentOption): string {
  return o.asset_number ? `${o.asset_number} · ${o.name}` : o.name;
}

export function EquipmentCombobox({ value, onChange, usage, error, disabled }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<EquipmentOption[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    if (debounceRef.current) clearTimeout(debounceRef.current);
    setLoading(true);
    debounceRef.current = setTimeout(async () => {
      try {
        const options = await fetchEquipmentOptions({
          usage,
          q: query.trim() || undefined,
          limit: 20,
        });
        setResults(options);
      } catch {
        setResults([]);
      } finally {
        setLoading(false);
      }
    }, 300);
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [query, open, usage]);

  useEffect(() => {
    function handle(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handle);
    return () => document.removeEventListener("mousedown", handle);
  }, []);

  function handleSelect(option: EquipmentOption) {
    onChange({ id: option.id, label: optionLabel(option) });
    setQuery("");
    setResults([]);
    setOpen(false);
  }

  function handleClear(e: React.MouseEvent) {
    e.stopPropagation();
    onChange(null);
    setQuery("");
  }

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
            <span className="flex-1 truncate text-foreground">{value.label}</span>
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
              type="text"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setOpen(true);
              }}
              onFocus={() => setOpen(true)}
              placeholder="Search asset number or name…"
              disabled={disabled}
              className="flex-1 bg-transparent outline-none placeholder:text-muted-foreground min-w-0"
            />
          </>
        )}
      </div>

      {open && !value && (
        <div className="absolute z-50 mt-1 w-full rounded-md border border-border bg-popover shadow-md">
          {loading ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">Searching…</div>
          ) : results.length === 0 ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">No equipment found</div>
          ) : (
            <ul className="max-h-56 overflow-auto py-1">
              {results.map((o) => (
                <li
                  key={o.id}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    handleSelect(o);
                  }}
                  className="flex items-center gap-2 px-3 py-2 cursor-pointer text-sm hover:bg-accent/50"
                >
                  <span className="truncate">{optionLabel(o)}</span>
                  {o.category && (
                    <span className="ml-auto text-xs text-muted-foreground shrink-0">
                      {o.category}
                    </span>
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
