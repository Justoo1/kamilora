"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";

export interface SearchableSelectOption {
  value: string;
  label: string;
}

interface Props {
  value: string;
  onChange: (value: string) => void;
  options: SearchableSelectOption[];
  placeholder?: string;
  searchPlaceholder?: string;
  disabled?: boolean;
  className?: string;
  /** Goes on the trigger button, so a form's `<label htmlFor>` can name it. */
  id?: string;
  /** Draw the open list over the page instead of inside the field's box. For
   *  a field inside something that scrolls or clips, such as a table row: the
   *  list was cut off by the table and scrolled inside it (Test Management's
   *  strain editor, Nii, 2026-10-23). */
  floating?: boolean;
}

/** Where a floating list sits: under the field, or above it when the screen
 *  has no room below. */
type Place = { left: number; width: number; top?: number; bottom?: number };

/** About the height of the open list: search box plus `max-h-56`. */
const LIST_ROOM = 280;

/** A client-side searchable dropdown over an already-loaded options list — for
 *  long lists (e.g. every employee) where a plain <select> becomes unusable. */
export function SearchableSelect({
  value,
  onChange,
  options,
  placeholder = "Select…",
  searchPlaceholder = "Search…",
  disabled,
  className,
  id,
  floating = false,
}: Props) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(-1);
  const [place, setPlace] = useState<Place | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  const selected = options.find((o) => o.value === value) ?? null;
  const filtered =
    query.trim() === ""
      ? options
      : options.filter((o) => o.label.toLowerCase().includes(query.trim().toLowerCase()));

  function closeDropdown() {
    setOpen(false);
    setQuery("");
    setActiveIndex(-1);
  }

  useEffect(() => {
    function handleOutsideClick(e: MouseEvent) {
      const target = e.target as Node;
      // A floating list lives outside the field's box; a press on it is inside.
      if (panelRef.current?.contains(target)) return;
      if (containerRef.current && !containerRef.current.contains(target)) {
        closeDropdown();
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, []);

  /** Put a floating list under its field, or above it near the screen's foot. */
  const measure = useCallback(() => {
    const r = containerRef.current?.getBoundingClientRect();
    if (!r) return;
    const roomBelow = window.innerHeight - r.bottom;
    setPlace(
      roomBelow < LIST_ROOM && r.top > roomBelow
        ? { left: r.left, width: r.width, bottom: window.innerHeight - r.top + 4 }
        : { left: r.left, width: r.width, top: r.bottom + 4 },
    );
  }, []);

  // A floating list follows its field as the page, or the table around it,
  // scrolls.
  useEffect(() => {
    if (!floating || !open) return;
    window.addEventListener("scroll", measure, true);
    window.addEventListener("resize", measure);
    return () => {
      window.removeEventListener("scroll", measure, true);
      window.removeEventListener("resize", measure);
    };
  }, [floating, open, measure]);

  useEffect(() => {
    if (activeIndex >= 0 && listRef.current) {
      const item = listRef.current.children[activeIndex] as HTMLElement | undefined;
      item?.scrollIntoView({ block: "nearest" });
    }
  }, [activeIndex]);

  function handleSelect(opt: SearchableSelectOption) {
    onChange(opt.value);
    closeDropdown();
    // Back on the field, so Tab carries on to the next one (a grid of these
    // is filled from the keyboard) instead of starting again from the page.
    triggerRef.current?.focus();
  }

  function openDropdown() {
    if (disabled) return;
    // Measured now, so the list is there for the focus below.
    if (floating) measure();
    setOpen(true);
    requestAnimationFrame(() => inputRef.current?.focus());
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((i) => Math.min(i + 1, filtered.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (activeIndex >= 0 && filtered[activeIndex]) handleSelect(filtered[activeIndex]);
    } else if (e.key === "Escape") {
      // Mark it handled so a surrounding Modal/SlideOver closes the list, not
      // the whole form (QA CB-22 / CAL-BUG-06).
      e.preventDefault();
      closeDropdown();
      triggerRef.current?.focus();
    }
  }

  const panel = (
    <div className="rounded-md border border-border bg-popover shadow-md">
      <div className="border-b border-border p-1.5">
        <input
          ref={inputRef}
          type="text"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setActiveIndex(-1);
          }}
          onKeyDown={handleKeyDown}
          placeholder={searchPlaceholder}
          className="w-full rounded-md bg-transparent px-1.5 py-1 text-sm outline-none placeholder:text-muted-foreground"
        />
      </div>
      <ul ref={listRef} className="max-h-56 overflow-auto py-1">
        {filtered.length === 0 ? (
          <li className="px-3 py-2 text-xs text-muted-foreground">No matches</li>
        ) : (
          filtered.map((opt, i) => (
            <li
              key={opt.value}
              onMouseDown={(e) => {
                e.preventDefault();
                handleSelect(opt);
              }}
              className={cn(
                "flex items-center gap-2 px-3 py-2 text-sm cursor-pointer",
                i === activeIndex ? "bg-accent text-accent-foreground" : "hover:bg-accent/50",
              )}
            >
              <Check
                className={cn(
                  "size-3.5 shrink-0 text-primary",
                  opt.value === value ? "opacity-100" : "opacity-0",
                )}
              />
              <span className="truncate">{opt.label}</span>
            </li>
          ))
        )}
      </ul>
    </div>
  );

  return (
    <div ref={containerRef} className={cn("relative", className)}>
      <button
        ref={triggerRef}
        type="button"
        id={id}
        disabled={disabled}
        onClick={() => (open ? closeDropdown() : openDropdown())}
        className={cn(
          "flex h-9 w-full items-center justify-between gap-2 rounded-md border border-input bg-background px-3 text-sm transition-colors",
          disabled ? "opacity-50 cursor-not-allowed" : "cursor-pointer",
        )}
      >
        <span className={cn("truncate text-left", !selected && "text-muted-foreground")}>
          {selected ? selected.label : placeholder}
        </span>
        <ChevronDown className="size-3.5 text-muted-foreground shrink-0" />
      </button>

      {open && !floating && <div className="absolute z-50 mt-1 w-full">{panel}</div>}
      {open &&
        floating &&
        place &&
        createPortal(
          <div
            ref={panelRef}
            data-floating-list=""
            style={{ position: "fixed", left: place.left, width: place.width, top: place.top, bottom: place.bottom }}
            className="z-[70]"
          >
            {panel}
          </div>,
          document.body,
        )}
    </div>
  );
}
