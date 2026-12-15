"use client";

import type { OfflineScope } from "@/lib/offline/types";
import { cn } from "@/lib/utils";
import { SCOPE_HINTS, SCOPE_LABELS } from "./format";

const SCOPES: OfflineScope[] = ["mine", "all"];

/** "My classes" or "Whole school": what the device downloads. */
export function ScopeChoice({
  name,
  value,
  onChange,
  disabled,
}: {
  /** Radio group name, unique on the page. */
  name: string;
  value: OfflineScope;
  onChange: (scope: OfflineScope) => void;
  disabled?: boolean;
}) {
  return (
    <fieldset disabled={disabled} className="min-w-0 space-y-2">
      <legend className="mb-2 text-sm font-medium text-foreground">What to keep on this device</legend>
      {SCOPES.map((scope) => {
        const id = `${name}-${scope}`;
        const checked = value === scope;
        return (
          <label
            key={scope}
            htmlFor={id}
            className={cn(
              "flex cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 transition-colors",
              checked ? "border-primary bg-primary/5" : "border-border hover:bg-muted/50",
              disabled && "cursor-not-allowed opacity-60",
            )}
          >
            <input
              id={id}
              type="radio"
              name={name}
              value={scope}
              checked={checked}
              onChange={() => onChange(scope)}
              aria-describedby={`${id}-hint`}
              className="mt-0.5 size-4 shrink-0 accent-primary"
            />
            <span className="min-w-0">
              <span className="block text-sm font-medium text-foreground">{SCOPE_LABELS[scope]}</span>
              <span id={`${id}-hint`} className="block text-xs text-muted-foreground">
                {SCOPE_HINTS[scope]}
              </span>
            </span>
          </label>
        );
      })}
    </fieldset>
  );
}
