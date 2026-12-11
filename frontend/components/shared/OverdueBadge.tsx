"use client";

import { useSettings } from "@/context/settings-context";
import { isPastDue } from "@/lib/format";

/**
 * "Overdue" pill for an open record whose due date has passed, measured in the
 * company time zone (QA common bug CB-03). Renders nothing otherwise. Use it in
 * lists, detail headers and dashboards alike.
 */
export function OverdueBadge({ due, open }: { due: string | null | undefined; open: boolean }) {
  const { settings } = useSettings();
  if (!open || !isPastDue(due, settings.timezone)) return null;
  return (
    <span className="inline-flex items-center rounded-full bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700 dark:bg-rose-950 dark:text-rose-300">
      Overdue
    </span>
  );
}
