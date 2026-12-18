"use client";

/**
 * Pieces every year-end step shares: the step's card, its tick column, the
 * result of a run, and the caches a run makes stale.
 */

import type { QueryClient } from "@tanstack/react-query";
import { CheckCircle2 } from "lucide-react";

import { queryKeys } from "@/lib/query-keys";
import type { YearEndYears } from "@/lib/school";
import { cn } from "@/lib/utils";

import { ClassFailureList } from "../ClassFailureList";

export const plural = (n: number, one: string, many?: string) =>
  `${n} ${n === 1 ? one : (many ?? `${one}s`)}`;

/** One step of the year end: number, title, what it does, its body. */
export function StepCard({
  step,
  title,
  description,
  actions,
  children,
}: {
  step: number;
  title: string;
  description: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section
      aria-labelledby={`year-end-step-${step}`}
      className="rounded-lg border border-border bg-card"
    >
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-border px-4 py-3 sm:px-5">
        <div className="flex min-w-0 items-start gap-3">
          <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary">
            {step}
          </span>
          <div className="min-w-0">
            <h2 id={`year-end-step-${step}`} className="text-sm font-semibold text-foreground">
              {title}
            </h2>
            <p className="mt-0.5 text-[13px] text-muted-foreground">{description}</p>
          </div>
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </header>
      <div className="space-y-3 px-4 py-4 sm:px-5">{children}</div>
    </section>
  );
}

/** A table that scrolls inside its card rather than widening the page. */
export function StepTable({ head, children }: { head: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="overflow-x-auto rounded-md border border-border">
      <table className="w-full min-w-[560px] text-sm">
        <thead className="border-b border-border bg-muted/40 text-left text-xs text-muted-foreground">
          <tr>{head}</tr>
        </thead>
        <tbody className="divide-y divide-border">{children}</tbody>
      </table>
    </div>
  );
}

export function Th({ children, className }: { children?: React.ReactNode; className?: string }) {
  return <th className={cn("px-3 py-2 font-medium", className)}>{children}</th>;
}

export function Td({
  children,
  className,
  title,
}: {
  children?: React.ReactNode;
  className?: string;
  title?: string;
}) {
  return (
    <td className={cn("px-3 py-2 align-top", className)} title={title}>
      {children}
    </td>
  );
}

export function TickBox({
  checked,
  onChange,
  label,
  disabled,
  title,
}: {
  checked: boolean;
  onChange: () => void;
  label: string;
  disabled?: boolean;
  title?: string;
}) {
  return (
    <input
      type="checkbox"
      checked={checked}
      onChange={onChange}
      disabled={disabled}
      aria-label={label}
      title={title}
      className="size-3.5 cursor-pointer disabled:cursor-not-allowed"
    />
  );
}

export function Muted({ children }: { children: React.ReactNode }) {
  return <p className="text-sm text-muted-foreground">{children}</p>;
}

/** What a run did: the rows done, then the rows skipped with the reason. */
export function RunResult({
  doneHeading,
  done,
  skipped,
  onDismiss,
}: {
  doneHeading: string;
  done: string[];
  skipped: { name: string; reason: string }[];
  onDismiss: () => void;
}) {
  return (
    <div className="space-y-2" role="status">
      {done.length > 0 && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 px-4 py-3 text-sm">
          <div className="flex items-start justify-between gap-3">
            <p className="flex items-center gap-1.5 font-medium text-emerald-700 dark:text-emerald-400">
              <CheckCircle2 className="size-4" aria-hidden />
              {doneHeading}
            </p>
            <button
              type="button"
              onClick={onDismiss}
              className="text-xs text-muted-foreground hover:text-foreground"
            >
              Dismiss
            </button>
          </div>
          <p className="mt-1 text-muted-foreground">{done.join(", ")}</p>
        </div>
      )}
      <ClassFailureList
        heading={`${plural(skipped.length, "skipped", "skipped")}`}
        failures={skipped.map((s, i) => ({ id: `${s.name}-${i}`, label: s.name, reason: s.reason }))}
        onDismiss={done.length === 0 ? onDismiss : undefined}
      />
    </div>
  );
}

/** After any step: every preview (later steps read what earlier ones made)
 *  and the School lists a step changes. */
export function invalidateAfterRun(
  queryClient: QueryClient,
  extra: readonly (readonly unknown[])[] = [],
) {
  const keys: readonly (readonly unknown[])[] = [
    queryKeys.school.yearEnd.all(),
    queryKeys.school.classes.all(),
    queryKeys.school.students.all(),
    queryKeys.school.timetable.all(),
    queryKeys.school.years(),
    queryKeys.school.dashboard(),
    ...extra,
  ];
  for (const key of keys) {
    void queryClient.invalidateQueries({ queryKey: key });
  }
}

export type StepProps = {
  years: YearEndYears;
  /** The names, for messages. */
  fromName: string;
  toName: string;
};
