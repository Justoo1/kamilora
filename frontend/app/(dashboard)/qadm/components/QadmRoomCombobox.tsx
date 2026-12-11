"use client";

/** Room picker for in-life audits — same pattern as QadmStudyCombobox, over
 * QADM's own `/qadm/rooms/lookup` endpoint (not Facility's), for the same
 * reason: a QA Auditor should not need a Facility permission just to pick a
 * room. */

import { useEffect, useRef, useState } from "react";
import { ChevronDown, DoorOpen, X } from "lucide-react";
import { searchQadmRooms, type RoomLookupItem } from "@/lib/qadm";

interface Props {
  value: RoomLookupItem | null;
  onChange: (room: RoomLookupItem | null) => void;
  error?: string;
  disabled?: boolean;
  inputId?: string;
}

export function QadmRoomCombobox({ value, onChange, error, disabled, inputId }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<RoomLookupItem[]>([]);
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
        const items = await searchQadmRooms(query.trim());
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
  }, [query, open]);

  useEffect(() => {
    function handle(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handle);
    return () => document.removeEventListener("mousedown", handle);
  }, []);

  function handleSelect(room: RoomLookupItem) {
    onChange(room);
    setQuery("");
    setResults([]);
    setOpen(false);
  }

  function handleClear(e: React.MouseEvent) {
    e.stopPropagation();
    onChange(null);
    setQuery("");
    setResults([]);
    setOpen(false);
  }

  const showDropdown = open && (loading || results.length > 0);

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
            <input
              ref={inputRef}
              id={inputId}
              type="text"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setOpen(true);
              }}
              onFocus={() => setOpen(true)}
              placeholder="Search rooms…"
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
            <div className="px-3 py-2 text-xs text-muted-foreground">No rooms found</div>
          ) : (
            <ul className="max-h-56 overflow-auto py-1">
              {results.map((r) => (
                <li
                  key={r.id}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    handleSelect(r);
                  }}
                  className="flex items-center gap-2 px-3 py-2 cursor-pointer text-sm hover:bg-accent/50"
                >
                  <DoorOpen className="size-3.5 text-muted-foreground shrink-0" />
                  <span className="truncate">{r.name}</span>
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
