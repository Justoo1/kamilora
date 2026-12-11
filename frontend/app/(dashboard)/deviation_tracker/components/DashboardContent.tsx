"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  AlertCircle,
  AlertTriangle,
  CalendarClock,
  ClipboardList,
  Flame,
  TrendingDown,
  TrendingUp,
  Gauge,
} from "lucide-react";

import {
  getDashboard,
  getCategories,
  DEVIATION_FUNCTIONAL_AREA_LABELS,
  DEVIATION_DEPARTMENT_LABELS,
  type TrendBucket,
} from "@/lib/deviation-tracker";
import { formErrorFrom } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { useSettings } from "@/context/settings-context";
import { cn } from "@/lib/utils";

/** Wraps children in a Link when `href` is given, with a hover affordance;
 *  otherwise a plain div — same card either way. */
function ClickableCard({
  href,
  className,
  children,
}: {
  href?: string;
  className?: string;
  children: React.ReactNode;
}) {
  const classes = cn(
    "rounded-xl border border-border bg-card px-5 py-4 shadow-sm",
    href && "transition-colors hover:border-primary/40 hover:bg-muted/30 cursor-pointer",
    className,
  );
  if (href) {
    return (
      <Link href={href} className={classes}>
        {children}
      </Link>
    );
  }
  return <div className={classes}>{children}</div>;
}

function StatCard({
  icon: Icon,
  label,
  value,
  loading,
  iconClass,
  href,
}: {
  icon: React.ElementType;
  label: string;
  value: React.ReactNode;
  loading: boolean;
  iconClass?: string;
  href?: string;
}) {
  return (
    <ClickableCard href={href}>
      <div className="flex items-center gap-2.5">
        <span
          className={cn(
            "flex size-7 items-center justify-center rounded-lg bg-primary/10 text-primary",
            iconClass,
          )}
        >
          <Icon className="size-4" />
        </span>
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
      </div>
      {loading ? (
        <div className="mt-3 h-8 w-16 rounded bg-muted animate-pulse" aria-label="Loading" />
      ) : (
        <p className="mt-3 font-mono text-2xl font-bold tabular-nums tracking-tight text-foreground">
          {value}
        </p>
      )}
    </ClickableCard>
  );
}

function TrendCard({
  thisMonth,
  lastMonth,
  changePercent,
  loading,
  href,
}: {
  thisMonth: number | undefined;
  lastMonth: number | undefined;
  changePercent: number | null | undefined;
  loading: boolean;
  href?: string;
}) {
  const up = (changePercent ?? 0) >= 0;
  const TrendIcon = up ? TrendingUp : TrendingDown;

  return (
    <ClickableCard href={href}>
      <div className="flex items-center gap-2.5">
        <span className="flex size-7 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Gauge className="size-4" />
        </span>
        <span className="text-xs font-medium text-muted-foreground">This Month</span>
      </div>
      <div className="mt-3 flex items-baseline gap-2">
        {loading ? (
          <div className="h-8 w-16 rounded bg-muted animate-pulse" aria-label="Loading" />
        ) : (
          <p className="font-mono text-2xl font-bold tabular-nums tracking-tight text-foreground">
            {thisMonth ?? 0}
          </p>
        )}
        {!loading && changePercent != null && (
          <span
            className={cn(
              "flex items-center gap-0.5 text-xs font-medium",
              up ? "text-rose-600 dark:text-rose-400" : "text-emerald-600 dark:text-emerald-400",
            )}
          >
            <TrendIcon className="size-3.5" />
            {Math.abs(changePercent).toFixed(1)}%
          </span>
        )}
      </div>
      {!loading && (
        <p className="mt-1 text-xs text-muted-foreground">
          {lastMonth ?? 0} last month
        </p>
      )}
    </ClickableCard>
  );
}

function TopBucketCard({
  label,
  bucketLabel,
  bucket,
  loading,
  href,
}: {
  label: string;
  bucketLabel: string | null;
  bucket: TrendBucket | null | undefined;
  loading: boolean;
  href?: string;
}) {
  return (
    <ClickableCard
      href={!loading && bucket ? href : undefined}
      className="flex flex-col gap-3"
    >
      <span className="text-xs font-medium text-muted-foreground">{label} — Top (90d)</span>
      {loading ? (
        <div className="h-5 bg-muted rounded w-2/3 animate-pulse" />
      ) : !bucket ? (
        <p className="text-sm text-muted-foreground">No data yet.</p>
      ) : (
        <>
          <p className="text-sm font-semibold text-foreground truncate">
            {bucketLabel ?? "Unspecified"}
          </p>
          <div className="flex items-center gap-4 text-xs text-muted-foreground">
            <span>
              <span className="font-mono text-foreground">{bucket.deviation_count}</span>{" "}
              deviations
            </span>
            <span>
              <span className="font-mono text-foreground">{bucket.overdue_count}</span>{" "}
              overdue
            </span>
            {bucket.avg_resolution_days != null && (
              <span>
                <span className="font-mono text-foreground">
                  {bucket.avg_resolution_days.toFixed(1)}
                </span>{" "}
                avg days
              </span>
            )}
          </div>
        </>
      )}
    </ClickableCard>
  );
}

export function DashboardContent() {
  const { settings } = useSettings();
  // isPending only while the first request is in flight — a failed request
  // stops the skeletons and shows zeros plus the error, never endless
  // loading bars (CB-30, DEV-BUG-09).
  const { data, isPending, isError, error } = useQuery({
    queryKey: queryKeys.deviationTracker.dashboard(),
    queryFn: getDashboard,
    staleTime: 60 * 1000,
    retry: 1,
  });
  const loading = isPending && !isError;

  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.deviationTracker.categories.list(false),
    queryFn: () => getCategories(false),
    staleTime: 5 * 60 * 1000,
  });

  const categoryNameById = new Map(categories.map((c) => [c.id, c.name]));

  const functionalAreaLabel = data?.top_functional_area?.bucket
    ? (DEVIATION_FUNCTIONAL_AREA_LABELS[
        data.top_functional_area.bucket as keyof typeof DEVIATION_FUNCTIONAL_AREA_LABELS
      ] ?? data.top_functional_area.bucket)
    : null;

  const departmentLabel = data?.top_department?.bucket
    ? (DEVIATION_DEPARTMENT_LABELS[
        data.top_department.bucket as keyof typeof DEVIATION_DEPARTMENT_LABELS
      ] ?? data.top_department.bucket)
    : null;

  const categoryLabel = data?.top_category?.bucket
    ? (categoryNameById.get(data.top_category.bucket) ?? data.top_category.bucket)
    : null;

  const BASE = "/deviation_tracker/deviations";
  // Company-time-zone dates (CB-02/CB-05), not the browser's UTC slice.
  const todayIso = todayIsoInZone(settings.timezone);
  const thisMonthStart = `${todayIso.slice(0, 8)}01`;

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Deviation Tracker</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Dashboard</h1>
        </div>
      </div>

      <div className="flex-1 overflow-auto p-4 flex flex-col gap-4">
        {isError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formErrorFrom(error, "Couldn't load the dashboard.")}
          </div>
        )}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <StatCard
            icon={ClipboardList}
            label="Total Deviations"
            value={data?.total_deviations ?? 0}
            loading={loading}
            href={BASE}
          />
          <StatCard
            icon={AlertTriangle}
            label="Active"
            value={data?.active_deviations ?? 0}
            loading={loading}
            href={`${BASE}?active_only=true`}
          />
          <StatCard
            icon={CalendarClock}
            label="Overdue"
            value={data?.overdue_deviations ?? 0}
            loading={loading}
            iconClass="bg-amber-100 text-amber-600 dark:bg-amber-900/30 dark:text-amber-400"
            href={`${BASE}?overdue_only=true`}
          />
          <StatCard
            icon={Flame}
            label="Critical"
            value={data?.critical_deviations ?? 0}
            loading={loading}
            iconClass="bg-rose-100 text-rose-600 dark:bg-rose-900/30 dark:text-rose-400"
            href={`${BASE}?severity=critical&active_only=true`}
          />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <StatCard
            icon={Gauge}
            label="Avg Resolution (days)"
            value={(data?.avg_resolution_days ?? 0).toFixed(1)}
            loading={loading}
            href={`${BASE}?state=completed`}
          />
          <TrendCard
            thisMonth={data?.this_month_count}
            lastMonth={data?.last_month_count}
            changePercent={data?.month_change_percent}
            href={`${BASE}?date_from=${thisMonthStart}&date_to=${todayIso}`}
            loading={loading}
          />
        </div>

        <div>
          <h2 className="px-1 pb-2 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
            Top Problem Areas
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            <TopBucketCard
              label="Functional Area"
              bucketLabel={functionalAreaLabel}
              bucket={data?.top_functional_area}
              loading={loading}
              href={
                data?.top_functional_area?.bucket
                  ? `${BASE}?functional_area=${data.top_functional_area.bucket}`
                  : undefined
              }
            />
            <TopBucketCard
              label="Department"
              bucketLabel={departmentLabel}
              bucket={data?.top_department}
              loading={loading}
              href={
                data?.top_department?.bucket
                  ? `${BASE}?department_impacted=${data.top_department.bucket}`
                  : undefined
              }
            />
            <TopBucketCard
              label="Category"
              bucketLabel={categoryLabel}
              bucket={data?.top_category}
              loading={loading}
              href={
                data?.top_category?.bucket
                  ? `${BASE}?category_id=${data.top_category.bucket}`
                  : undefined
              }
            />
          </div>
        </div>
      </div>
    </div>
  );
}
