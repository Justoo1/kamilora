"use client";

import { AlertTriangle, Loader2 } from "lucide-react";

import { formatHours, type HourCapConflictInfo } from "@/lib/facility";

/** Inline (never modal) warning for the `hour_cap_exceeded` 409 shape.
 *
 * Kept out of `ConflictDialog` on purpose: an hour-cap breach carries no event
 * and no dates, so it has nothing to render in that dialog's per-conflict rows
 * — it's a projected-vs-allowed hours comparison, not an overlap. */
export function HourCapBanner({
  caps,
  message,
  onOverride,
  overriding,
  overrideLabel = "Schedule anyway",
}: {
  caps: HourCapConflictInfo[];
  message?: string;
  /** Omit to render the banner as a pure warning with no override action. */
  onOverride?: () => void;
  overriding?: boolean;
  overrideLabel?: string;
}) {
  if (caps.length === 0) return null;

  return (
    <div className="flex flex-col gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2.5 dark:border-amber-900 dark:bg-amber-950/40">
      <div className="flex items-start gap-2 text-sm text-amber-800 dark:text-amber-300">
        <AlertTriangle className="size-4 shrink-0 mt-0.5" />
        <span>
          {message ??
            "This assignment would push one or more assignees over their scheduled-hours cap."}
        </span>
      </div>

      <ul className="flex flex-col gap-1 pl-6">
        {caps.map((c, i) => (
          <li
            key={`${c.user_id}-${c.cap}-${i}`}
            className="text-xs text-amber-800/90 dark:text-amber-300/90"
          >
            <span className="font-medium capitalize">{c.cap}</span> cap:{" "}
            <span className="font-semibold tabular-nums">{formatHours(c.projected_hours)}</span>{" "}
            scheduled vs{" "}
            <span className="font-semibold tabular-nums">{formatHours(c.max_hours)}</span> allowed
          </li>
        ))}
      </ul>

      {onOverride && (
        <div className="pl-6">
          <button
            type="button"
            onClick={onOverride}
            disabled={overriding}
            className="flex items-center gap-1.5 rounded-lg border border-amber-400 px-3 py-1.5 text-xs font-medium text-amber-900 hover:bg-amber-100 disabled:opacity-60 transition-colors dark:border-amber-800 dark:text-amber-200 dark:hover:bg-amber-900/40"
          >
            {overriding && <Loader2 className="size-3.5 animate-spin" />}
            {overrideLabel}
          </button>
        </div>
      )}
    </div>
  );
}
