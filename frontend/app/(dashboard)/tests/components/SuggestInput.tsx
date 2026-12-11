"use client";

import { useId, useState } from "react";

import { cn } from "@/lib/utils";

export type Suggestion = { value: string; label: string };

/**
 * A text box that offers matches under it as you type — no dropdown arrow,
 * nothing shown until there is something to offer — and still takes what was
 * typed. Used where a value usually exists elsewhere in Kamilora but sometimes
 * does not: a parent's chip ID (a dam bought in is not in the colony), a
 * study's name (a routine check is not a Projects study).
 *
 * Picking a suggestion fills in its `value`; the `label` is what the list
 * shows. Arrow keys move, Enter picks, Escape closes.
 */
export function SuggestInput({
  value,
  onChange,
  suggestions,
  minChars = 1,
  onQueryOpen,
  className,
  ...input
}: {
  value: string;
  onChange: (v: string) => void;
  /** Already narrowed to what was typed. */
  suggestions: Suggestion[];
  /** Nothing is offered before this many characters. */
  minChars?: number;
  /** Told when the list would open, for callers that fetch only then. */
  onQueryOpen?: (open: boolean) => void;
  className?: string;
} & Omit<React.InputHTMLAttributes<HTMLInputElement>, "value" | "onChange" | "className">) {
  const listId = useId();
  const [open, setOpenState] = useState(false);
  const [active, setActive] = useState(0);
  const setOpen = (next: boolean) => {
    setOpenState(next);
    onQueryOpen?.(next);
  };
  const shown = suggestions.filter((s) => s.value !== value).slice(0, 10);
  const showList = open && value.trim().length >= minChars && shown.length > 0;
  const pick = (s: Suggestion) => {
    onChange(s.value);
    setOpen(false);
  };

  return (
    <span className="relative flex flex-col">
      <input
        {...input}
        type="text"
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={showList}
        aria-controls={listId}
        autoComplete="off"
        value={value}
        onChange={(e) => {
          onChange(e.target.value);
          setOpen(true);
          setActive(0);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => {
          if (!showList) return;
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setActive((i) => Math.min(i + 1, shown.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((i) => Math.max(i - 1, 0));
          } else if (e.key === "Enter") {
            e.preventDefault();
            pick(shown[Math.min(active, shown.length - 1)]);
          } else if (e.key === "Escape") {
            setOpen(false);
          }
        }}
        className={className}
      />
      {showList ? (
        <ul
          id={listId}
          role="listbox"
          className="absolute top-full z-30 mt-1 max-h-60 w-full min-w-56 overflow-auto rounded-lg border border-border bg-popover py-1 text-sm text-popover-foreground shadow-lg"
        >
          {shown.map((s, i) => (
            <li
              key={`${s.value}-${i}`}
              role="option"
              aria-selected={i === active}
              // Before the input's blur closes the list.
              onMouseDown={(e) => {
                e.preventDefault();
                pick(s);
              }}
              className={cn("cursor-pointer px-3 py-1.5", i === active && "bg-muted")}
            >
              {s.label}
            </li>
          ))}
        </ul>
      ) : null}
    </span>
  );
}

/** Suggestions whose value or label contains what was typed, case-insensitive. */
export function matching(all: Suggestion[], typed: string): Suggestion[] {
  const needle = typed.trim().toLowerCase();
  if (!needle) return [];
  return all.filter(
    (s) => s.value.toLowerCase().includes(needle) || s.label.toLowerCase().includes(needle),
  );
}
