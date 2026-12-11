"use client";

/**
 * Local stat tiles, as every dashboard in this app defines its own — there is
 * no shared KPI component (`accounting/components/ui/KpiCard.tsx` exists and
 * nothing imports it). Shape copied from
 * `deviation_tracker/components/DashboardContent.tsx`.
 *
 * Loading shows a number-sized placeholder bar, never `—`: a dash reads as
 * "no data", which is a different answer from "not loaded yet" (QA
 * ENV-BUG-05 / CB-30). The bar is the same height as the number, so the row
 * does not jump when it arrives.
 */

import Link from "next/link";
import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/** Tone is chosen by what the number MEANS, not by its direction. More offline
 *  loggers is bad; more readings is good; both are "went up". */
type Tone = "neutral" | "good" | "warn" | "bad";

const TONE_CLASSES: Record<Tone, { icon: string; value: string }> = {
  neutral: { icon: "bg-primary/10 text-primary", value: "text-foreground" },
  good: { icon: "bg-emerald-500/10 text-emerald-600", value: "text-foreground" },
  warn: { icon: "bg-amber-500/10 text-amber-600", value: "text-amber-600" },
  bad: { icon: "bg-rose-500/10 text-rose-600", value: "text-rose-600" },
};

export function StatCard({
  label,
  value,
  icon: Icon,
  tone = "neutral",
  hint,
  href,
  loading,
}: {
  label: string;
  value: React.ReactNode;
  icon: LucideIcon;
  tone?: Tone;
  hint?: string;
  /** When given, the whole tile links through to a pre-filtered list. */
  href?: string;
  loading?: boolean;
}) {
  const tones = TONE_CLASSES[tone];

  const body = (
    <div
      className={cn(
        "rounded-xl border border-border bg-card px-5 py-4 shadow-sm",
        href && "cursor-pointer hover:border-primary/40 hover:bg-muted/30",
      )}
    >
      <div className="flex items-center gap-2.5">
        <span
          className={cn(
            "flex size-7 items-center justify-center rounded-lg",
            tones.icon,
          )}
        >
          <Icon className="size-4" />
        </span>
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
      </div>
      <p
        className={cn(
          "mt-3 font-mono text-2xl font-bold tabular-nums tracking-tight",
          tones.value,
        )}
      >
        {loading ? (
          <span
            aria-label="Loading"
            className="inline-block h-7 w-12 animate-pulse rounded bg-muted/50 align-middle"
          />
        ) : (
          value
        )}
      </p>
      {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
    </div>
  );

  return href ? <Link href={href}>{body}</Link> : body;
}

export function SectionCard({
  title,
  action,
  children,
}: {
  title: string;
  action?: React.ReactNode;
  children: React.ReactNode;
}) {
  // No `overflow-hidden` on the outer div — it clips grids and dropdowns.
  // The header carries `rounded-t-xl` instead.
  return (
    <div className="rounded-xl border border-border bg-card shadow-sm">
      <div className="flex items-center justify-between rounded-t-xl border-b border-border px-5 py-3">
        <h2 className="text-sm font-semibold text-foreground">{title}</h2>
        {action}
      </div>
      {children}
    </div>
  );
}
