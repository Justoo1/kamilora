"use client";

import { useSettings } from "@/context/settings-context";
import { todayIsoInZone } from "@/lib/format";

/**
 * Date helpers for the accounting reports' from/to filters.
 *
 * - "Today" is the company's today (its time zone), not UTC's — the
 *   `new Date().toISOString().slice(0, 10)` these pages used rolls over a
 *   day early or late depending on where the server clock sits (CB-04/05).
 * - A backwards range is refused with a message under the "To" field and the
 *   report isn't requested (CB-01), instead of quietly showing an empty report
 *   that reads as "no activity".
 */

export function useCompanyToday(): string {
  const { settings } = useSettings();
  return todayIsoInZone(settings.timezone);
}

/** First day of the company's current year / month, as `YYYY-MM-DD`. */
export function yearStartOf(today: string): string {
  return `${today.slice(0, 4)}-01-01`;
}

export function monthStartOf(today: string): string {
  return `${today.slice(0, 7)}-01`;
}

export function rangeError(
  from: string | null | undefined,
  to: string | null | undefined,
  { fromLabel = "From date", toLabel = "To date" }: { fromLabel?: string; toLabel?: string } = {},
): string | null {
  if (!from || !to) return null;
  return to < from ? `${toLabel} must be on or after ${fromLabel}.` : null;
}

export function RangeError({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p role="alert" className="basis-full text-xs text-destructive">
      {message}
    </p>
  );
}
