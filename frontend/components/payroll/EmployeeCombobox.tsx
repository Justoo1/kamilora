"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Search, X } from "lucide-react";
import { employeeOptions, type EmployeeOption } from "@/lib/payroll";

/** How many matches one search shows; typing narrows it. */
export const EMPLOYEE_SEARCH_LIMIT = 20;

export interface EmployeePick {
  id: string;
  name: string;
}

interface Props {
  value: EmployeePick | null;
  onChange: (employee: EmployeePick | null) => void;
  error?: string;
  disabled?: boolean;
  inputId?: string;
}

/** Picks an employee who has no pay profile yet, searching on the server
 *  (name or employee number), so a large staff list is never loaded whole. */
export function EmployeeCombobox({ value, onChange, error, disabled, inputId }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<EmployeeOption[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const listId = useId();

  useEffect(() => {
    if (!open) return;
    // An empty query lists the first matches straight away; typing waits
    // for a pause. A newer search makes an older answer irrelevant.
    const q = query.trim();
    let current = true;
    setLoading(true);
    const timer = setTimeout(
      async () => {
        try {
          const rows = await employeeOptions(q || undefined, EMPLOYEE_SEARCH_LIMIT);
          if (current) setResults(rows);
        } catch {
          if (current) setResults([]);
        } finally {
          if (current) setLoading(false);
        }
      },
      q ? 300 : 0,
    );
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [query, open]);

  useEffect(() => {
    if (activeIndex >= 0 && listRef.current) {
      const item = listRef.current.children[activeIndex] as HTMLElement | undefined;
      item?.scrollIntoView({ block: "nearest" });
    }
  }, [activeIndex]);

  useEffect(() => {
    function handle(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", handle);
    return () => document.removeEventListener("mousedown", handle);
  }, []);

  function select(e: EmployeeOption) {
    onChange({ id: e.id, name: e.name });
    setQuery("");
    setResults([]);
    setOpen(false);
    setActiveIndex(-1);
  }

  function clear(ev: React.MouseEvent) {
    ev.stopPropagation();
    onChange(null);
    setQuery("");
    setOpen(false);
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((i) => Math.min(i + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (activeIndex >= 0 && results[activeIndex]) select(results[activeIndex]);
    } else if (e.key === "Escape") {
      setOpen(false);
      setActiveIndex(-1);
    }
  }

  return (
    <div ref={containerRef} className="relative">
      <div
        className={`flex h-9 items-center gap-2 rounded-md border bg-background px-3 text-sm transition-colors ${
          error ? "border-destructive" : "border-input"
        } ${disabled ? "cursor-not-allowed opacity-50" : "cursor-text"}`}
        onClick={() => {
          if (!disabled) {
            setOpen(true);
            inputRef.current?.focus();
          }
        }}
      >
        {value ? (
          <>
            <span className="flex-1 truncate text-foreground" data-testid="employee-picked">
              {value.name}
            </span>
            {!disabled && (
              <button
                type="button"
                onClick={clear}
                aria-label="Clear employee"
                className="text-muted-foreground transition-colors hover:text-foreground"
              >
                <X className="size-3.5" />
              </button>
            )}
          </>
        ) : (
          <>
            <Search className="size-3.5 shrink-0 text-muted-foreground" />
            <input
              ref={inputRef}
              id={inputId}
              type="text"
              role="combobox"
              aria-expanded={open}
              aria-controls={listId}
              aria-autocomplete="list"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setOpen(true);
                setActiveIndex(-1);
              }}
              onFocus={() => setOpen(true)}
              onKeyDown={onKeyDown}
              placeholder="Search by name or employee number…"
              disabled={disabled}
              className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground"
            />
          </>
        )}
      </div>

      {open && !value && (
        <div className="absolute z-50 mt-1 w-full rounded-md border border-border bg-popover shadow-md">
          {loading ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">Searching…</div>
          ) : results.length === 0 ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">
              {query.trim() ? "No employee without a pay profile matches." : "Every employee already has a pay profile."}
            </div>
          ) : (
            <>
              <ul ref={listRef} id={listId} role="listbox" className="max-h-56 overflow-auto py-1">
                {results.map((e, i) => (
                  <li
                    key={e.id}
                    role="option"
                    aria-selected={i === activeIndex}
                    onMouseDown={(ev) => {
                      ev.preventDefault();
                      select(e);
                    }}
                    className={`flex cursor-pointer items-center gap-2 px-3 py-2 text-sm ${
                      i === activeIndex ? "bg-accent text-accent-foreground" : "hover:bg-accent/50"
                    }`}
                  >
                    <span className="truncate">{e.name}</span>
                    {(e.employee_number || e.department) && (
                      <span className="ml-auto shrink-0 text-xs text-muted-foreground">
                        {[e.employee_number, e.department].filter(Boolean).join(" · ")}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
              {results.length >= EMPLOYEE_SEARCH_LIMIT && (
                <div className="border-t border-border px-3 py-1.5 text-xs text-muted-foreground">
                  Showing the first {EMPLOYEE_SEARCH_LIMIT}. Type to narrow the list.
                </div>
              )}
            </>
          )}
        </div>
      )}

      {error && <p className="mt-1 text-xs text-destructive">{error}</p>}
    </div>
  );
}
