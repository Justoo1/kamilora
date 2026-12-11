"use client";

import Link from "next/link";
import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import { DEFAULT_SETTINGS, formatDate } from "@/lib/format";
import { useOptionalSettings } from "@/context/settings-context";

/** The page frame the reports and the dashboard use (same shape as Test
 *  Management's, copied so CRM's screens do not lean on another module's
 *  folder). */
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
    <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold text-foreground">{title}</h1>
        {subtitle ? <p className="mt-0.5 text-sm text-muted-foreground">{subtitle}</p> : null}
      </div>
      {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
    </div>
  );
}

/** `detail` is required on purpose: "Nothing to show" sends somebody hunting
 *  for why; the filter that excluded everything ends it. */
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
      <p className="mt-1 text-sm text-muted-foreground">{detail}</p>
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
        <div key={i} className="h-11 animate-pulse rounded-lg bg-muted" />
      ))}
    </div>
  );
}

export function Blank() {
  return <span className="text-muted-foreground">—</span>;
}

/** A date in the company's format (Settings → General), the way the staff
 *  read dates; raw ISO is the same value in a shape nobody here uses. */
export function DateText({ value }: { value: string | null | undefined }) {
  const settings = useOptionalSettings();
  if (!value) return <Blank />;
  return <>{settings ? settings.formatDate(value) : formatDate(value, DEFAULT_SETTINGS)}</>;
}

const TONES = {
  neutral: "text-foreground",
  good: "text-emerald-600 dark:text-emerald-400",
  warn: "text-amber-600 dark:text-amber-400",
  bad: "text-destructive",
} as const;

/** One dashboard tile. `value` is a node so a tile can carry a figure and a
 *  unit; `hint` is the line under it that says what the figure covers. */
export function StatCard({
  label,
  value,
  icon: Icon,
  tone = "neutral",
  hint,
  href,
  loading = false,
}: {
  label: string;
  value: React.ReactNode;
  icon: LucideIcon;
  tone?: keyof typeof TONES;
  hint?: React.ReactNode;
  href?: string;
  loading?: boolean;
}) {
  const body = (
    <>
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
        <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Icon className="size-3.5" />
        </span>
      </div>
      <p className={cn("mt-3 font-mono text-2xl font-bold tabular-nums tracking-tight", TONES[tone])}>
        {loading ? "—" : value}
      </p>
      {hint ? <p className="mt-1 text-xs text-muted-foreground">{hint}</p> : null}
    </>
  );
  const className = "block rounded-xl border border-border bg-card px-5 py-4 shadow-sm";
  return href ? (
    <Link href={href} className={cn(className, "transition-colors hover:border-primary/40")}>
      {body}
    </Link>
  ) : (
    <div className={className}>{body}</div>
  );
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
  return (
    <section className="rounded-xl border border-border bg-card shadow-sm">
      <div className="flex items-center justify-between border-b border-border px-5 py-3">
        <h2 className="text-sm font-semibold text-foreground">{title}</h2>
        {action}
      </div>
      <div className="px-2 py-2">{children}</div>
    </section>
  );
}
