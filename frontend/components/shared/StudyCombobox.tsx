"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronDown, FlaskConical, X } from "lucide-react";
import { searchStudiesForReservation, type StudyLookupItem } from "@/lib/facility";

/** All this picker ever hands back. The reservation form denormalizes
 *  `study_number`/`title` onto its own snapshot fields at selection time, and
 *  uses the sponsor/client/director/coordinator/technician pairs to
 *  auto-populate its own fields (still freely editable afterward). */
export interface StudyRef {
  id: string;
  study_number: string | null;
  title: string;
  sponsor_id: string | null;
  sponsor_name: string | null;
  client_id: string | null;
  client_name: string | null;
  study_director_id: string | null;
  study_director_name: string | null;
  study_coordinator_id: string | null;
  study_coordinator_name: string | null;
  lead_technician_id: string | null;
  lead_technician_name: string | null;
  /** The study's own species name, and the matching HR species (null when
   * there is no match). Optional so existing StudyRef literals still type. */
  study_species_name?: string | null;
  species_id?: string | null;
  species_name?: string | null;
}

interface Props {
  value: StudyRef | null;
  onChange: (study: StudyRef | null) => void;
  error?: string;
  disabled?: boolean;
  inputId?: string;
  /** Only offer this partner's studies (as sponsor or client). When set, the
   * partner's studies are listed as soon as the picker opens — no search
   * term needed, since the list is already narrowed to one sponsor. */
  partnerId?: string;
  placeholder?: string;
}

export function StudyCombobox({
  value,
  onChange,
  error,
  disabled,
  inputId,
  partnerId,
  placeholder = "Search studies…",
}: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<StudyLookupItem[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!open) return;
    if (debounceRef.current) clearTimeout(debounceRef.current);

    if (!query.trim() && !partnerId) {
      setResults([]);
      setLoading(false);
      return;
    }

    setLoading(true);
    debounceRef.current = setTimeout(async () => {
      try {
        const items = await searchStudiesForReservation(query.trim(), partnerId);
        setResults(items);
      } catch {
        setResults([]);
      } finally {
        setLoading(false);
      }
    }, 300);

    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [query, open, partnerId]);

  function handleSelect(study: StudyLookupItem) {
    onChange({
      id: study.id,
      study_number: study.study_number,
      title: study.title,
      sponsor_id: study.sponsor_id,
      sponsor_name: study.sponsor_name,
      client_id: study.client_id,
      client_name: study.client_name,
      study_director_id: study.study_director_id,
      study_director_name: study.study_director_name,
      study_coordinator_id: study.study_coordinator_id,
      study_coordinator_name: study.study_coordinator_name,
      lead_technician_id: study.lead_technician_id,
      lead_technician_name: study.lead_technician_name,
      study_species_name: study.study_species_name,
      species_id: study.species_id,
      species_name: study.species_name,
    });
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

  const showDropdown =
    open && (loading || results.length > 0 || query.trim().length > 0 || !!partnerId);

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
            <span className="flex-1 truncate text-foreground">{value.title}</span>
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
              placeholder={placeholder}
              disabled={disabled}
              className="flex-1 bg-transparent outline-none placeholder:text-muted-foreground min-w-0"
            />
            <ChevronDown className="size-3.5 text-muted-foreground shrink-0" />
          </>
        )}
      </div>

      {showDropdown && (
        <div className="absolute z-50 mt-1 w-full rounded-md border border-border bg-popover shadow-md">
          {loading ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">Searching…</div>
          ) : results.length === 0 ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">
              {partnerId ? "No studies found for this sponsor" : "No studies found"}
            </div>
          ) : (
            <ul ref={listRef} className="max-h-56 overflow-auto py-1">
              {results.map((s, i) => (
                <li
                  key={s.id}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    handleSelect(s);
                  }}
                  className={`flex items-center gap-2 px-3 py-2 cursor-pointer text-sm ${
                    i === activeIndex
                      ? "bg-accent text-accent-foreground"
                      : "hover:bg-accent/50"
                  }`}
                >
                  <FlaskConical className="size-3.5 text-muted-foreground shrink-0" />
                  <span className="truncate">{s.title}</span>
                  {s.study_number && (
                    <span className="ml-auto text-xs text-muted-foreground shrink-0">
                      {s.study_number}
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
