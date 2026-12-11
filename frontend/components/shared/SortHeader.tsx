"use client";

import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";

import { ariaSort, type SortState } from "@/lib/list-sort";
import { cn } from "@/lib/utils";

/**
 * A clickable column heading. Put it inside the page's own `<th>` (give the
 * `<th>` `aria-sort={ariaSort(field, state)}`), or use `SortableTh` from
 * `components/erp` which does both. First click sorts ascending, the next
 * descending — see `lib/list-sort.ts`.
 */
export function SortHeader({
  field,
  state,
  onSort,
  align = "left",
  children,
}: {
  field: string;
  state: SortState;
  onSort: (field: string) => void;
  align?: "left" | "right" | "center";
  children: React.ReactNode;
}) {
  const active = state.sort === field;
  const Icon = !active ? ArrowUpDown : state.dir === "asc" ? ArrowUp : ArrowDown;
  const next = active && state.dir === "asc" ? "descending" : "ascending";
  return (
    <button
      type="button"
      onClick={() => onSort(field)}
      title={`Sort ${next}`}
      className={cn(
        "group inline-flex items-center gap-1 hover:text-foreground focus:outline-none focus-visible:ring-1 focus-visible:ring-primary rounded-sm",
        align === "right" && "flex-row-reverse",
        active && "text-foreground",
      )}
    >
      <span>{children}</span>
      <Icon
        aria-hidden="true"
        className={cn(
          "size-3 shrink-0",
          active ? "opacity-100" : "opacity-0 group-hover:opacity-60 group-focus-visible:opacity-60",
        )}
      />
      <span className="sr-only">{`, sort ${next}`}</span>
    </button>
  );
}

export { ariaSort };
