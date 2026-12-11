"use client";

/**
 * A number tile, as `school/SchoolDashboard.tsx` draws them (every dashboard
 * keeps its own; there is no shared KPI component). Loading shows a
 * number-sized bar, never "—"; an empty day shows zeros (CB-30).
 */

import Link from "next/link";
import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

export type TileTone = "neutral" | "good" | "warn" | "info";

const TONES: Record<TileTone, string> = {
  neutral: "bg-primary/10 text-primary",
  good: "bg-emerald-500/10 text-emerald-600",
  warn: "bg-amber-500/10 text-amber-600",
  info: "bg-blue-500/10 text-blue-600",
};

export function StatTile({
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
  tone?: TileTone;
  hint?: string;
  href?: string;
  loading: boolean;
}) {
  const body = (
    <div
      className={cn(
        "h-full rounded-xl border border-border bg-card px-5 py-4 shadow-sm",
        href && "cursor-pointer hover:border-primary/40 hover:bg-muted/30",
      )}
    >
      <div className="flex items-center gap-2.5">
        <span className={cn("flex size-7 items-center justify-center rounded-lg", TONES[tone])}>
          <Icon className="size-4" aria-hidden="true" />
        </span>
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
      </div>
      <p className="mt-3 font-mono text-2xl font-bold tabular-nums tracking-tight text-foreground">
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
