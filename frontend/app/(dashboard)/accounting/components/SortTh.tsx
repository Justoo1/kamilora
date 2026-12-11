"use client";

import { SortHeader, ariaSort } from "@/components/shared/SortHeader";
import type { SortState } from "@/lib/list-sort";
import { cn } from "@/lib/utils";

/**
 * A clickable, sortable column heading for the accounting module's
 * hand-rolled tables — first click ascending, then descending
 * (`lib/list-sort.ts`). `className` carries the table's own `<th>` styling.
 */
export function SortTh({
  field,
  state,
  onSort,
  align = "left",
  className,
  style,
  children,
}: {
  field: string;
  state: SortState;
  onSort: (field: string) => void;
  align?: "left" | "right" | "center";
  className?: string;
  style?: React.CSSProperties;
  children: React.ReactNode;
}) {
  return (
    <th
      aria-sort={ariaSort(field, state)}
      style={style}
      className={cn(
        align === "right" && "text-right",
        align === "center" && "text-center",
        className,
      )}
    >
      <SortHeader field={field} state={state} onSort={onSort} align={align}>
        {children}
      </SortHeader>
    </th>
  );
}
