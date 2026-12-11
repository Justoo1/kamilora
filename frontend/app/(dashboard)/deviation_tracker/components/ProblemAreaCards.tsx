"use client";

import { AlertTriangle } from "lucide-react";

export interface ProblemAreaDatum {
  key: string;
  label: string;
  deviation_count: number;
  overdue_count: number;
  avg_resolution_days: number | null;
}

function CardSkeleton() {
  return (
    <div className="flex animate-pulse items-center gap-3 rounded-lg border border-border bg-card/50 px-3 py-2.5">
      <div className="size-6 shrink-0 rounded-full bg-muted" />
      <div className="flex-1 space-y-2">
        <div className="h-3 w-32 rounded bg-muted" />
        <div className="h-1.5 w-full rounded-full bg-muted" />
      </div>
    </div>
  );
}

/** Pareto-style ranked rows — a plain CSS width percentage against the max
 * count in the result set, no charting library needed for a simple ranked
 * bar list. */
export function ProblemAreaCards({
  data,
  loading,
}: {
  data: ProblemAreaDatum[];
  loading: boolean;
}) {
  if (loading) {
    return (
      <div className="flex flex-col gap-2 py-3">
        {Array.from({ length: 5 }).map((_, i) => (
          <CardSkeleton key={i} />
        ))}
      </div>
    );
  }

  if (data.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-3 py-16 text-center">
        <AlertTriangle className="size-12 text-primary/20" />
        <p className="text-sm font-semibold text-foreground">No problem areas found</p>
        <p className="text-xs text-muted-foreground">
          Widen the date range, or choose a different dimension.
        </p>
      </div>
    );
  }

  const max = Math.max(...data.map((d) => d.deviation_count), 1);

  return (
    <div className="flex flex-col gap-2 py-3">
      {data.map((row, i) => {
        const pct = Math.max(Math.round((row.deviation_count / max) * 100), 2);
        return (
          <div
            key={row.key}
            className="flex items-center gap-3 rounded-lg border border-border bg-card/50 px-3 py-2.5"
          >
            <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary">
              {i + 1}
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-sm font-medium text-foreground">{row.label}</span>
                <span className="font-mono text-sm font-semibold tabular-nums text-foreground">
                  {row.deviation_count}
                </span>
              </div>
              <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-muted">
                <div
                  className="h-full rounded-full bg-primary"
                  style={{ width: `${pct}%` }}
                />
              </div>
              {(row.overdue_count > 0 || row.avg_resolution_days != null) && (
                <div className="mt-1 flex items-center gap-3 text-[11px] text-muted-foreground">
                  {row.overdue_count > 0 && (
                    <span className="text-rose-600 dark:text-rose-400">
                      {row.overdue_count} overdue
                    </span>
                  )}
                  {row.avg_resolution_days != null && (
                    <span>Avg resolution {row.avg_resolution_days.toFixed(1)}d</span>
                  )}
                </div>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
