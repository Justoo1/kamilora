"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { BarChart3 } from "lucide-react";

/** Chart bars are drawn with the primary token resolved at render time —
 * recharts' `fill` takes a paint value, not a Tailwind class. */
const BAR_FILL = "var(--primary)";

export interface TrendChartDatum {
  key: string;
  label: string;
  deviation_count: number;
  overdue_count: number;
  avg_resolution_days: number | null;
}

function CustomTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: { payload: TrendChartDatum }[];
}) {
  if (!active || !payload || payload.length === 0) return null;
  const datum = payload[0].payload;
  return (
    <div className="rounded-lg border border-border bg-card px-3 py-2 text-xs shadow-sm">
      <p className="mb-1 font-medium text-foreground">{datum.label}</p>
      <p className="text-muted-foreground">
        Deviations: <span className="font-mono text-foreground">{datum.deviation_count}</span>
      </p>
      <p className="text-muted-foreground">
        Overdue: <span className="font-mono text-foreground">{datum.overdue_count}</span>
      </p>
      {datum.avg_resolution_days != null && (
        <p className="text-muted-foreground">
          Avg resolution:{" "}
          <span className="font-mono text-foreground">{datum.avg_resolution_days.toFixed(1)}d</span>
        </p>
      )}
    </div>
  );
}

export function TrendChart({ data, loading }: { data: TrendChartDatum[]; loading: boolean }) {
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
        <BarChart3 className="size-12 text-primary/20" />
        <p className="text-sm font-semibold text-foreground">No deviations in this range</p>
        <p className="text-xs text-muted-foreground">
          Widen the date range, or choose a different grouping.
        </p>
      </div>
    );
  }

  return (
    <div className="h-64 px-2 py-4">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} className="stroke-border" />
          <XAxis
            dataKey="label"
            tickLine={false}
            axisLine={false}
            tick={{ fontSize: 11 }}
            className="fill-muted-foreground"
            interval={0}
            height={48}
            angle={-25}
            textAnchor="end"
          />
          <YAxis
            tickLine={false}
            axisLine={false}
            tick={{ fontSize: 11 }}
            className="fill-muted-foreground"
            width={36}
            allowDecimals={false}
          />
          <Tooltip content={<CustomTooltip />} />
          <Bar dataKey="deviation_count" fill={BAR_FILL} radius={[4, 4, 0, 0]} maxBarSize={40} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
