"use client";

import type { TaxResponse } from "@/lib/accounting";

interface TaxSelectProps {
  selected: string[];
  taxes: TaxResponse[];
  onChange: (ids: string[]) => void;
  emptyLabel?: string;
}

/** Checkbox multi-select for the taxes applied to a single document line. */
export function TaxSelect({
  selected,
  taxes,
  onChange,
  emptyLabel = "No taxes configured",
}: TaxSelectProps) {
  if (taxes.length === 0) {
    return <span className="text-xs text-muted-foreground">{emptyLabel}</span>;
  }

  const toggle = (id: string) =>
    onChange(
      selected.includes(id) ? selected.filter((t) => t !== id) : [...selected, id]
    );

  return (
    <div className="flex flex-col gap-1 max-h-24 overflow-y-auto">
      {taxes.map((tax) => (
        <label
          key={tax.id}
          className="flex items-center gap-1.5 text-xs text-foreground cursor-pointer"
        >
          <input
            type="checkbox"
            checked={selected.includes(tax.id)}
            onChange={() => toggle(tax.id)}
            className="rounded border-border"
          />
          <span className="truncate">{tax.name}</span>
        </label>
      ))}
    </div>
  );
}
