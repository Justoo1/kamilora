"use client";

import Link from "next/link";
import { cn } from "@/lib/utils";
import { DEFAULT_SETTINGS, formatDate } from "@/lib/format";
import { useOptionalSettings } from "@/context/settings-context";

/** The page frame every screen in this module uses. */
export function PageHeader({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3 mb-5">
      <div>
        <h1 className="text-xl font-semibold text-foreground">{title}</h1>
        {subtitle ? (
          <p className="text-sm text-muted-foreground mt-0.5">{subtitle}</p>
        ) : null}
      </div>
      {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
    </div>
  );
}

/**
 * What to show when a list is empty.
 *
 * `detail` is not optional by accident: "Nothing to show" sends somebody
 * hunting through the system to find out why. A count, a window, or the filter
 * that excluded everything ends it.
 */
export function EmptyState({
  title,
  detail,
  action,
}: {
  title: string;
  detail: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="rounded-xl border border-dashed border-border bg-muted/30 px-6 py-10 text-center">
      <p className="text-sm font-medium text-foreground">{title}</p>
      <p className="text-sm text-muted-foreground mt-1">{detail}</p>
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

export function ErrorState({ message }: { message: string }) {
  return (
    <div className="rounded-xl border border-destructive/40 bg-destructive/5 px-4 py-3 text-sm text-destructive">
      {message}
    </div>
  );
}

export function TableSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div className="space-y-2">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="h-11 rounded-lg bg-muted animate-pulse" />
      ))}
    </div>
  );
}

/**
 * Availability, in words.
 *
 * An available animal gets a plain green pill and no explanation — a reason
 * line that is always filled in stops being read. An unavailable one carries
 * the reason the backend computed, figures included ("Resting 5 of 30 days ·
 * 25 to go"), because "Not available" alone sends a scheduler to the study
 * records to find out for how much longer.
 */
export function AvailabilityBadge({
  isAvailable,
  reason,
}: {
  isAvailable: boolean;
  reason: string | null;
}) {
  if (isAvailable) {
    return (
      <span className="inline-flex items-center rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-medium text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300">
        Available
      </span>
    );
  }
  const isDeceased = reason === "Deceased";
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium",
        isDeceased
          ? "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
          : "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300",
      )}
    >
      {reason ?? "Not available"}
    </span>
  );
}

export function TestSystemLink({ id, name }: { id: string; name: string }) {
  return (
    <Link
      href={`/tests/test-systems/${id}`}
      className="font-medium text-foreground hover:text-primary hover:underline"
    >
      {name}
    </Link>
  );
}

/** A dash rather than an empty cell, so a blank reads as "not recorded"
 *  instead of a rendering fault. */
export function Blank() {
  return <span className="text-muted-foreground">—</span>;
}

/**
 * Today on the user's own calendar, as YYYY-MM-DD.
 *
 * `toISOString()` gives the UTC date, which in the US turns over at 6–7 pm, so
 * an evening entry used to default to tomorrow.
 */
export function todayISO(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/**
 * A date, in the company's date format (Settings → General).
 *
 * Odoo printed 20/08/2026 and the staff read dates that way. Raw ISO
 * (2026-08-20) was the same value in a shape nobody here uses.
 */
export function DateText({ value }: { value: string | null | undefined }) {
  const settings = useOptionalSettings();
  if (!value) return <Blank />;
  return <>{settings ? settings.formatDate(value) : formatDate(value, DEFAULT_SETTINGS)}</>;
}

/** Writes an ISO date (2026-03-06) in the company's date format, for text
 *  that is not a <DateText> of its own: a form's message, for one. */
export function useFormatDate(): (value: string) => string {
  const settings = useOptionalSettings();
  return (value) => (settings ? settings.formatDate(value) : formatDate(value, DEFAULT_SETTINGS));
}
