"use client";

import type { BulkDeleteFailure } from "@/lib/school";

/** The rows an action skipped, each with the reason the server gave. Shown in
 *  the page or dialog itself, never in a native alert. */
export function ClassFailureList({
  heading,
  failures,
  onDismiss,
}: {
  heading: string;
  failures: BulkDeleteFailure[];
  onDismiss?: () => void;
}) {
  if (failures.length === 0) return null;
  return (
    <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm">
      <div className="flex items-start justify-between gap-3">
        <p className="font-medium text-amber-700 dark:text-amber-400">{heading}</p>
        {onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            className="text-xs text-muted-foreground hover:text-foreground"
          >
            Dismiss
          </button>
        )}
      </div>
      <ul className="mt-2 space-y-1 text-muted-foreground">
        {failures.map((f) => (
          <li key={f.id}>
            <span className="font-medium text-foreground">{f.label}</span>: {f.reason}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ClassFieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}
