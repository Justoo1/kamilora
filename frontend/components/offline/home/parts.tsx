"use client";

import type { ReactNode } from "react";
import { AlertCircle, AlertTriangle, CheckCircle2 } from "lucide-react";
import { cn } from "@/lib/utils";
import type { HomeReport } from "./format";

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex justify-center py-16">
      <span
        className="size-6 animate-spin rounded-full border-2 border-primary/30 border-t-primary"
        role="status"
        aria-label={label}
      />
    </div>
  );
}

/** A card with a heading, the shape every block of the Offline home uses. */
export function Section({
  title,
  id,
  actions,
  children,
}: {
  title: string;
  id: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="rounded-xl border border-border bg-card">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3 sm:px-5">
        <h2 id={id} className="min-w-0 truncate text-sm font-semibold text-foreground" title={title}>
          {title}
        </h2>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      <div className="px-4 py-4 sm:px-5">{children}</div>
    </section>
  );
}

const TONES: Record<HomeReport["tone"] | "info", { box: string; Icon: typeof AlertCircle }> = {
  success: {
    box: "border-emerald-300/60 bg-emerald-50 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200",
    Icon: CheckCircle2,
  },
  warning: {
    box: "border-amber-300/60 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200",
    Icon: AlertTriangle,
  },
  error: {
    box: "border-destructive/40 bg-destructive/10 text-destructive",
    Icon: AlertCircle,
  },
  info: {
    box: "border-border bg-muted/40 text-foreground",
    Icon: AlertCircle,
  },
};

export function Banner({
  tone,
  children,
  details,
  onDismiss,
}: {
  tone: HomeReport["tone"] | "info";
  children: ReactNode;
  details?: string[];
  onDismiss?: () => void;
}) {
  const { box, Icon } = TONES[tone];
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={cn("flex items-start gap-2 rounded-lg border px-3 py-2.5 text-sm", box)}
    >
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <div className="min-w-0 flex-1 break-words">
        <div>{children}</div>
        {details && details.length > 0 && (
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-xs">
            {details.map((d) => (
              <li key={d}>{d}</li>
            ))}
          </ul>
        )}
      </div>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          className="shrink-0 rounded px-1.5 text-xs font-medium underline-offset-2 hover:underline"
        >
          Dismiss
        </button>
      )}
    </div>
  );
}

/** A field's error under its input. */
export function FieldError({ id, children }: { id: string; children: ReactNode }) {
  return (
    <p id={id} role="alert" className="mt-1 text-sm text-destructive">
      {children}
    </p>
  );
}

export const INPUT_CLASS =
  "mt-1 w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground aria-[invalid=true]:border-destructive focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
