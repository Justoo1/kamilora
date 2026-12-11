"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle } from "lucide-react";
import { format, parseISO } from "date-fns";

import { queryKeys } from "@/lib/query-keys";
import {
  getDeviationTrend,
  getTopProblemAreas,
  getCategories,
  ANALYTICS_GROUP_BY_LABELS,
  DEVIATION_FUNCTIONAL_AREA_LABELS,
  DEVIATION_DEPARTMENT_LABELS,
  DEVIATION_SEVERITY_LABELS,
  type AnalyticsGroupBy,
  type ProblemAreaDimension,
} from "@/lib/deviation-tracker";
import { cn } from "@/lib/utils";

import { TrendChart, type TrendChartDatum } from "./TrendChart";
import { ProblemAreaCards, type ProblemAreaDatum } from "./ProblemAreaCards";

const GROUP_BY_OPTIONS: AnalyticsGroupBy[] = [
  "month",
  "quarter",
  "functional_area",
  "department_impacted",
  "severity",
  "category_id",
];

const DIMENSION_OPTIONS: ProblemAreaDimension[] = [
  "functional_area",
  "department_impacted",
  "severity",
  "category_id",
];

const LIMIT_OPTIONS = [5, 10, 15, 20] as const;

const inputClass =
  "h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary";

function SectionCard({
  title,
  action,
  children,
  className,
}: {
  title: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("rounded-xl border border-border bg-card", className)}>
      <div className="flex items-center justify-between rounded-t-xl border-b border-border bg-muted/20 px-4 py-3">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          {title}
        </h2>
        {action}
      </div>
      <div className="px-4">{children}</div>
    </div>
  );
}

/** Resolves a raw TrendBucket `bucket` value into a human-readable label for
 * whichever dimension produced it. `month`/`quarter` buckets are ISO date
 * strings from a backend `date_trunc`; the four categorical dimensions are
 * enum string values (or a raw category id, which needs the category lookup
 * to resolve to a name) — `null` means an unclassified row. */
function resolveBucketLabel(
  bucket: string | null,
  dimension: AnalyticsGroupBy | ProblemAreaDimension,
  categoryNames: Map<string, string>,
): string {
  if (bucket == null) return "Unspecified";

  if (dimension === "month" || dimension === "quarter") {
    const parsed = parseISO(bucket);
    if (Number.isNaN(parsed.getTime())) return bucket;
    return format(parsed, dimension === "month" ? "MMM yyyy" : "QQQ yyyy");
  }
  if (dimension === "functional_area") {
    return DEVIATION_FUNCTIONAL_AREA_LABELS[bucket as keyof typeof DEVIATION_FUNCTIONAL_AREA_LABELS] ?? bucket;
  }
  if (dimension === "department_impacted") {
    return DEVIATION_DEPARTMENT_LABELS[bucket as keyof typeof DEVIATION_DEPARTMENT_LABELS] ?? bucket;
  }
  if (dimension === "severity") {
    return DEVIATION_SEVERITY_LABELS[bucket as keyof typeof DEVIATION_SEVERITY_LABELS] ?? bucket;
  }
  // category_id — a raw UUID; resolve via the category lookup, falling back
  // to a shortened id if the category can't be found (e.g. deactivated).
  return categoryNames.get(bucket) ?? `${bucket.slice(0, 8)}…`;
}

/** Deviation Tracker / Analytics — one trend query (switchable group-by,
 * chart re-renders in place on a new query key) plus an independent
 * top-problem-areas query (Pareto-style ranked cards). */
export function AnalyticsContent() {
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [groupBy, setGroupBy] = useState<AnalyticsGroupBy>("month");
  const [dimension, setDimension] = useState<ProblemAreaDimension>("functional_area");
  const [limit, setLimit] = useState<number>(5);

  // A reversed range is refused here and by the API (CB-01); no query runs.
  const rangeError =
    dateFrom && dateTo && dateTo < dateFrom ? "To date must be on or after From date." : null;

  const trendParams = useMemo(
    () => ({
      group_by: groupBy,
      date_from: dateFrom || undefined,
      date_to: dateTo || undefined,
    }),
    [groupBy, dateFrom, dateTo],
  );

  const problemAreaParams = useMemo(
    () => ({
      dimension,
      date_from: dateFrom || undefined,
      date_to: dateTo || undefined,
      limit,
    }),
    [dimension, dateFrom, dateTo, limit],
  );

  const {
    data: trendData,
    isLoading: trendLoading,
    error: trendError,
  } = useQuery({
    queryKey: queryKeys.deviationTracker.analyticsTrend(trendParams),
    queryFn: () => getDeviationTrend(trendParams),
    enabled: !rangeError,
    retry: 1,
  });

  const {
    data: problemData,
    isLoading: problemLoading,
    error: problemError,
  } = useQuery({
    queryKey: queryKeys.deviationTracker.topProblemAreas(problemAreaParams),
    queryFn: () => getTopProblemAreas(problemAreaParams),
    enabled: !rangeError,
    retry: 1,
  });

  // Only needed to label category_id buckets — stale 5 min like any other
  // dropdown/lookup source.
  const { data: categories } = useQuery({
    queryKey: queryKeys.deviationTracker.categories.list(false),
    queryFn: () => getCategories(false),
    staleTime: 5 * 60 * 1000,
  });

  const categoryNames = useMemo(() => {
    const map = new Map<string, string>();
    for (const c of categories ?? []) map.set(c.id, c.name);
    return map;
  }, [categories]);

  const chartData: TrendChartDatum[] = useMemo(
    () =>
      (trendData ?? []).map((b) => ({
        key: b.bucket ?? "unspecified",
        label: resolveBucketLabel(b.bucket, groupBy, categoryNames),
        deviation_count: b.deviation_count,
        overdue_count: b.overdue_count,
        avg_resolution_days: b.avg_resolution_days,
      })),
    [trendData, groupBy, categoryNames],
  );

  const problemAreaData: ProblemAreaDatum[] = useMemo(
    () =>
      (problemData ?? []).map((b) => ({
        key: b.bucket ?? "unspecified",
        label: resolveBucketLabel(b.bucket, dimension, categoryNames),
        deviation_count: b.deviation_count,
        overdue_count: b.overdue_count,
        avg_resolution_days: b.avg_resolution_days,
      })),
    [problemData, dimension, categoryNames],
  );

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Deviation Tracker</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">Analytics</h1>
        </div>
      </div>

      <div className="flex shrink-0 flex-col gap-3 border-b border-border bg-card/30 px-4 py-3 sm:flex-row sm:flex-wrap sm:items-center">
        <div className="flex shrink-0 items-center gap-2">
          <input
            type="date"
            aria-label="From date"
            value={dateFrom}
            max={dateTo || undefined}
            onChange={(e) => setDateFrom(e.target.value)}
            className={inputClass}
          />
          <span className="text-xs text-muted-foreground">–</span>
          <input
            type="date"
            aria-label="To date"
            value={dateTo}
            min={dateFrom || undefined}
            onChange={(e) => setDateTo(e.target.value)}
            className={inputClass}
          />
          {rangeError && <span className="text-xs text-destructive">{rangeError}</span>}
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <span className="text-xs text-muted-foreground">Group by</span>
          <div className="flex flex-wrap items-center gap-1 rounded-lg border border-border bg-muted/40 p-1">
            {GROUP_BY_OPTIONS.map((option) => (
              <button
                key={option}
                onClick={() => setGroupBy(option)}
                className={cn(
                  "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                  groupBy === option
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {ANALYTICS_GROUP_BY_LABELS[option]}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="flex-1 overflow-auto p-4">
        {trendError && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {trendError.message}
          </div>
        )}

        <SectionCard title={`Deviation Trend by ${ANALYTICS_GROUP_BY_LABELS[groupBy]}`}>
          <TrendChart data={chartData} loading={trendLoading} />
        </SectionCard>

        <div className="mt-4">
          {problemError && (
            <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" /> {problemError.message}
            </div>
          )}

          <SectionCard
            title="Top Problem Areas"
            action={
              <div className="flex items-center gap-3">
                <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1">
                  {DIMENSION_OPTIONS.map((option) => (
                    <button
                      key={option}
                      onClick={() => setDimension(option)}
                      className={cn(
                        "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                        dimension === option
                          ? "bg-card text-foreground shadow-sm"
                          : "text-muted-foreground hover:text-foreground",
                      )}
                    >
                      {ANALYTICS_GROUP_BY_LABELS[option]}
                    </button>
                  ))}
                </div>
                <select
                  value={limit}
                  onChange={(e) => setLimit(Number(e.target.value))}
                  className="h-7 rounded-lg border border-border bg-card px-2 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                >
                  {LIMIT_OPTIONS.map((n) => (
                    <option key={n} value={n}>
                      Top {n}
                    </option>
                  ))}
                </select>
              </div>
            }
          >
            <ProblemAreaCards data={problemAreaData} loading={problemLoading} />
          </SectionCard>
        </div>
      </div>
    </div>
  );
}
