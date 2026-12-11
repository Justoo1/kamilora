"use client";

/**
 * The codebase's first time-series chart.
 *
 * Everything else using recharts here draws bars or a pie, so this extends
 * `deviation_tracker/components/TrendChart.tsx`'s idiom rather than inventing
 * one: `var(--primary)` for paint, a custom tooltip in the same shell, and all
 * three states (loading / empty / data) owned by the component.
 *
 * Four choices are load-bearing rather than cosmetic:
 *
 * 1. **A time-scaled X axis**, not a category axis. The legacy fed Chart.js raw
 *    timestamp strings as categories, so a logger offline for an hour rendered
 *    as a continuous line with evenly-spaced ticks — the gap was invisible.
 *    Here the axis is numeric time and a gap draws as a gap.
 * 2. **A min/max band behind the average line.** The server downsamples into
 *    buckets, so a point is an average over minutes or hours. Drawing only the
 *    average would hide exactly the spike the chart exists to show; the band
 *    makes the downsampling visible instead of pretending it away.
 * 3. **`dot={false}` and no animation.** 500 points × a `<circle>` each is 500
 *    DOM nodes per chart, three charts on screen, re-animated on every refetch.
 * 4. **One chart per metric.** °C, %RH, lux and m/s share no axis. This also
 *    matches the legacy dashboard's three stacked canvases.
 */

import { useMemo } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { LineChart as LineChartIcon } from "lucide-react";

import {
  METRIC_LABELS,
  METRIC_UNITS,
  describeBucket,
  type Metric,
  type MetricSeries,
} from "@/lib/environmental";

/** recharts `stroke`/`fill` take paint values, not Tailwind classes. */
const LINE_STROKE = "var(--primary)";
const BAND_FILL = "var(--primary)";
const LIMIT_STROKE = "var(--destructive)";

interface ChartPoint {
  /** Epoch ms — a numeric time axis needs a number, not an ISO string. */
  t: number;
  avg: number | null;
  /** Recharts draws an Area from a [low, high] tuple. */
  band: [number, number] | null;
  n: number;
}

function formatTick(
  value: number,
  bucketSeconds: number,
  timeZone?: string,
): string {
  const d = new Date(value);
  // Below a day, the date is noise on every tick; above it, the time is.
  if (bucketSeconds < 86_400) {
    return d.toLocaleTimeString(undefined, {
      hour: "2-digit",
      minute: "2-digit",
      timeZone,
    });
  }
  return d.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    timeZone,
  });
}

function ChartTooltip({
  active,
  payload,
  metric,
  bucketSeconds,
  formatInstant,
}: {
  active?: boolean;
  payload?: { payload: ChartPoint }[];
  metric: Metric;
  bucketSeconds: number;
  formatInstant: (value: number) => string;
}) {
  if (!active || !payload || payload.length === 0) return null;
  const datum = payload[0].payload;
  if (datum.avg === null) return null;

  const unit = METRIC_UNITS[metric];
  const decimals = metric === "light_intensity" ? 0 : 2;
  const [low, high] = datum.band ?? [datum.avg, datum.avg];

  return (
    <div className="rounded-lg border border-border bg-card px-3 py-2 text-xs shadow-sm">
      <p className="mb-1 font-medium text-foreground">
        {formatInstant(datum.t)}
      </p>
      <p className="text-muted-foreground">
        Average:{" "}
        <span className="font-mono text-foreground">
          {datum.avg.toFixed(decimals)} {unit}
        </span>
      </p>
      {datum.n > 1 && (
        <>
          <p className="text-muted-foreground">
            Range:{" "}
            <span className="font-mono text-foreground">
              {low.toFixed(decimals)} – {high.toFixed(decimals)} {unit}
            </span>
          </p>
          <p className="mt-1 text-[11px] text-muted-foreground">
            {datum.n} readings in this {describeBucket(bucketSeconds)} bucket
          </p>
        </>
      )}
    </div>
  );
}

export function ReadingsChart({
  series,
  bucketSeconds,
  loading,
  limits,
  timeZone,
  formatInstant,
}: {
  series: MetricSeries;
  bucketSeconds: number;
  loading: boolean;
  /** Threshold limits to overlay, if this metric has an active one. */
  limits?: { min: number | null; max: number | null };
  /** IANA zone for the axis ticks — the page passes company time unless the
   *  reader picked another zone (QA ENV-BUG-06). */
  timeZone?: string;
  /** Tooltip timestamps, in the page's one format (company date format, in
   *  `timeZone`). Falls back to the browser's formatting if not given. */
  formatInstant?: (value: number) => string;
}) {
  const metric = series.metric;

  const data = useMemo<ChartPoint[]>(
    () =>
      series.points.map((p) => ({
        t: new Date(p.t).getTime(),
        avg: p.avg,
        band:
          p.min !== null && p.max !== null ? ([p.min, p.max] as [number, number]) : null,
        n: p.n,
      })),
    [series.points],
  );

  if (loading) {
    return (
      <div className="h-64 px-2 py-4">
        <div className="h-full w-full animate-pulse rounded-lg bg-muted/40" />
      </div>
    );
  }

  if (data.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-3 py-16 text-center">
        <LineChartIcon className="size-12 text-primary/20" />
        <p className="text-sm font-semibold text-foreground">
          No {METRIC_LABELS[metric].toLowerCase()} readings in this range
        </p>
        <p className="text-xs text-muted-foreground">
          Widen the date range, or check whether the logger is reporting.
        </p>
      </div>
    );
  }

  return (
    <div className="h-64 px-2 py-4">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} className="stroke-border" />
          <XAxis
            dataKey="t"
            type="number"
            scale="time"
            domain={["dataMin", "dataMax"]}
            tickFormatter={(v: number) => formatTick(v, bucketSeconds, timeZone)}
            tickLine={false}
            axisLine={false}
            tick={{ fontSize: 11 }}
            className="fill-muted-foreground"
            height={32}
            minTickGap={48}
          />
          <YAxis
            tickLine={false}
            axisLine={false}
            tick={{ fontSize: 11 }}
            className="fill-muted-foreground"
            width={48}
            // Not [0, max]: a room held at 21 °C would otherwise draw as a flat
            // line pinned to the top of the frame, hiding the variation that is
            // the entire reason to look at it.
            domain={["auto", "auto"]}
            unit={` ${METRIC_UNITS[metric]}`}
          />
          <Tooltip
            content={
              <ChartTooltip
                metric={metric}
                bucketSeconds={bucketSeconds}
                formatInstant={
                  formatInstant ??
                  ((v: number) => new Date(v).toLocaleString(undefined, { timeZone }))
                }
              />
            }
          />
          {limits?.min != null && (
            <ReferenceLine
              y={limits.min}
              stroke={LIMIT_STROKE}
              strokeDasharray="4 4"
              strokeWidth={1}
            />
          )}
          {limits?.max != null && (
            <ReferenceLine
              y={limits.max}
              stroke={LIMIT_STROKE}
              strokeDasharray="4 4"
              strokeWidth={1}
            />
          )}
          <Area
            dataKey="band"
            stroke="none"
            fill={BAND_FILL}
            fillOpacity={0.15}
            isAnimationActive={false}
            connectNulls={false}
          />
          <Line
            dataKey="avg"
            type="monotone"
            stroke={LINE_STROKE}
            strokeWidth={1.5}
            dot={false}
            isAnimationActive={false}
            // A gap in the data must draw as a gap, not be bridged.
            connectNulls={false}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
