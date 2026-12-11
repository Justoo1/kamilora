"use client";

import { Fragment, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AlertCircle,
  BarChart3,
  ChevronDown,
  ChevronRight,
  Clock,
  Grid3x3,
  ListChecks,
  Loader2,
  Rows3,
} from "lucide-react";
import { format, parseISO, startOfMonth, startOfWeek } from "date-fns";

import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import {
  getActivityAnalytics,
  getActivityAnalyticsDetail,
  type ActivityDetailRow,
  type ActivityGroupBy,
} from "@/lib/facility";
import { cn } from "@/lib/utils";

const GROUP_TABS: { label: string; value: ActivityGroupBy }[] = [
  { label: "Study", value: "study" },
  { label: "Sponsor", value: "sponsor" },
  { label: "Study Type", value: "study_type" },
  { label: "Room", value: "room" },
  { label: "Week", value: "week" },
  { label: "Month", value: "month" },
];

const GROUP_COLUMN: Record<ActivityGroupBy, string> = {
  study: "Study",
  sponsor: "Sponsor",
  study_type: "Study Type",
  room: "Room",
  week: "Week Starting",
  month: "Month",
};

/** Chart bars are drawn with the primary token resolved at render time —
 * recharts' `fill` takes a paint value, not a Tailwind class. */
const BAR_FILL = "var(--primary)";

const MAX_CHART_ROWS = 12;

const inputClass =
  "h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary";

function hours(value: string) {
  return Number(value).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

/** Week/month buckets come back as an ISO period start; every other mode's
 * label is already display-ready. */
function bucketLabel(label: string, groupBy: ActivityGroupBy) {
  if (groupBy !== "week" && groupBy !== "month") return label;
  const parsed = parseISO(label);
  if (Number.isNaN(parsed.getTime())) return label;
  return format(parsed, groupBy === "week" ? "d MMM yyyy" : "MMMM yyyy");
}

function StatCard({
  icon: Icon,
  label,
  value,
}: {
  icon: typeof ListChecks;
  label: string;
  value: string;
}) {
  return (
    <div className="rounded-xl border border-border bg-card px-5 py-4 shadow-sm">
      <div className="flex items-center gap-2.5">
        <span className="flex size-7 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Icon className="size-4" />
        </span>
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
      </div>
      <p className="mt-3 font-mono text-2xl font-bold tabular-nums tracking-tight text-foreground">
        {value}
      </p>
    </div>
  );
}

function SkeletonRow() {
  return (
    <tr className="animate-pulse border-b border-border">
      <td className="px-4 py-3">
        <div className="h-3 w-40 rounded bg-muted" />
      </td>
      <td className="px-4 py-3 text-right">
        <div className="ml-auto h-3 w-16 rounded bg-muted" />
      </td>
      <td className="px-4 py-3 text-right">
        <div className="ml-auto h-3 w-20 rounded bg-muted" />
      </td>
    </tr>
  );
}

const UNSPECIFIED = "unspecified";

/** Which raw key a detail row falls under for the active tab — mirrors the
 * backend's own grouping exactly (`reports.py::_group_expression`), right
 * down to bucketing week/month off the *reservation's* check-in date rather
 * than the activity's own date, so a row never lands under a different
 * bucket than the aggregate put it in. */
function detailGroupKey(row: ActivityDetailRow, groupBy: ActivityGroupBy): string | null {
  switch (groupBy) {
    case "study":
      return row.study_number;
    case "sponsor":
      return row.sponsor_id;
    case "study_type":
      return row.study_type;
    case "room":
      return row.room_id;
    case "week":
      return format(startOfWeek(parseISO(row.reservation_checkin), { weekStartsOn: 1 }), "yyyy-MM-dd");
    case "month":
      return format(startOfMonth(parseISO(row.reservation_checkin)), "yyyy-MM-dd");
  }
}

/** The row-level activities under one expanded bucket — legacy parity: the
 * tree view beneath `reservation.activity.analytics`' pivot. */
function DetailTable({ rows, loading }: { rows: ActivityDetailRow[]; loading: boolean }) {
  const { formatDate, formatTime } = useSettings();
  if (loading) {
    return (
      <div className="flex items-center gap-2 px-4 py-3 text-xs text-muted-foreground">
        <Loader2 className="size-3.5 animate-spin" /> Loading activities…
      </div>
    );
  }
  if (rows.length === 0) {
    return (
      <p className="px-4 py-3 text-xs text-muted-foreground">No individual activities to show.</p>
    );
  }
  return (
    <table className="w-full text-xs">
      <thead>
        <tr className="border-b border-border/60 bg-muted/10">
          <th className="whitespace-nowrap px-3 py-2 text-left font-medium uppercase tracking-wide text-muted-foreground">Reservation</th>
          <th className="whitespace-nowrap px-3 py-2 text-left font-medium uppercase tracking-wide text-muted-foreground">Sponsor</th>
          <th className="whitespace-nowrap px-3 py-2 text-left font-medium uppercase tracking-wide text-muted-foreground">Activity</th>
          <th className="whitespace-nowrap px-3 py-2 text-left font-medium uppercase tracking-wide text-muted-foreground">Room</th>
          <th className="whitespace-nowrap px-3 py-2 text-left font-medium uppercase tracking-wide text-muted-foreground">Date</th>
          <th className="whitespace-nowrap px-3 py-2 text-left font-medium uppercase tracking-wide text-muted-foreground">Day</th>
          <th className="whitespace-nowrap px-3 py-2 text-left font-medium uppercase tracking-wide text-muted-foreground">Start</th>
          <th className="whitespace-nowrap px-3 py-2 text-left font-medium uppercase tracking-wide text-muted-foreground">End</th>
          <th className="whitespace-nowrap px-3 py-2 text-right font-medium uppercase tracking-wide text-muted-foreground">Duration (h)</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.id} className="border-b border-border/40 last:border-0">
            <td className="px-3 py-2 font-mono text-foreground">{row.reservation_no}</td>
            <td className="px-3 py-2 text-muted-foreground">{row.sponsor_name ?? "—"}</td>
            <td className="px-3 py-2 text-foreground">{row.activity_name}</td>
            <td className="px-3 py-2 text-muted-foreground">{row.room_name ?? "—"}</td>
            <td className="px-3 py-2 text-muted-foreground">{formatDate(row.activity_date)}</td>
            <td className="px-3 py-2 text-muted-foreground">{row.day_of_week}</td>
            <td className="px-3 py-2 font-mono tabular-nums text-muted-foreground">{formatTime(new Date(row.start_time))}</td>
            <td className="px-3 py-2 font-mono tabular-nums text-muted-foreground">{formatTime(new Date(row.end_time))}</td>
            <td className="px-3 py-2 text-right font-mono tabular-nums">{hours(row.duration_hours)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// ── Pivot view — legacy parity: reservation.activity.analytics' pivot table
// (rows = a dimension, columns = a time period, cells = count + duration).
// Computed entirely client-side from the same detail rows the drill-down
// uses, so switching List ↔ Pivot never triggers a new request. ─────────────

type PivotRowDim = "study" | "sponsor" | "study_type" | "room";
type PivotColDim = "week" | "month";

const PIVOT_ROW_TABS: { label: string; value: PivotRowDim }[] = [
  { label: "Study", value: "study" },
  { label: "Sponsor", value: "sponsor" },
  { label: "Study Type", value: "study_type" },
  { label: "Room", value: "room" },
];

const PIVOT_COL_TABS: { label: string; value: PivotColDim }[] = [
  { label: "Week", value: "week" },
  { label: "Month", value: "month" },
];

function titleCaseEnum(value: string) {
  return value.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function pivotRowKeyLabel(row: ActivityDetailRow, dim: PivotRowDim): { key: string; label: string } {
  switch (dim) {
    case "study":
      return { key: row.study_number ?? UNSPECIFIED, label: row.study_number ?? "Unspecified" };
    case "sponsor":
      return { key: row.sponsor_id ?? UNSPECIFIED, label: row.sponsor_name ?? "Unspecified" };
    case "study_type":
      return {
        key: row.study_type ?? UNSPECIFIED,
        label: row.study_type ? titleCaseEnum(row.study_type) : "Unspecified",
      };
    case "room":
      return { key: row.room_id, label: row.room_name ?? row.room_id };
  }
}

function pivotColKeyLabel(row: ActivityDetailRow, dim: PivotColDim): { key: string; label: string } {
  const bucketStart =
    dim === "week"
      ? startOfWeek(parseISO(row.reservation_checkin), { weekStartsOn: 1 })
      : startOfMonth(parseISO(row.reservation_checkin));
  return {
    key: format(bucketStart, "yyyy-MM-dd"),
    label: format(bucketStart, dim === "week" ? "d MMM yyyy" : "MMM yyyy"),
  };
}

interface PivotCell {
  count: number;
  hours: number;
}

interface PivotRow {
  key: string;
  label: string;
  cells: Map<string, PivotCell>;
  totalCount: number;
  totalHours: number;
}

function buildPivot(rows: ActivityDetailRow[], rowDim: PivotRowDim, colDim: PivotColDim) {
  const rowsByKey = new Map<string, PivotRow>();
  const columnLabels = new Map<string, string>();

  for (const row of rows) {
    const { key: rKey, label: rLabel } = pivotRowKeyLabel(row, rowDim);
    const { key: cKey, label: cLabel } = pivotColKeyLabel(row, colDim);
    columnLabels.set(cKey, cLabel);

    let pivotRow = rowsByKey.get(rKey);
    if (!pivotRow) {
      pivotRow = { key: rKey, label: rLabel, cells: new Map(), totalCount: 0, totalHours: 0 };
      rowsByKey.set(rKey, pivotRow);
    }
    let cell = pivotRow.cells.get(cKey);
    if (!cell) {
      cell = { count: 0, hours: 0 };
      pivotRow.cells.set(cKey, cell);
    }
    const durationHours = Number(row.duration_hours);
    cell.count += 1;
    cell.hours += durationHours;
    pivotRow.totalCount += 1;
    pivotRow.totalHours += durationHours;
  }

  const columns = [...columnLabels.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([key, label]) => ({ key, label }));
  const pivotRows = [...rowsByKey.values()].sort((a, b) => a.label.localeCompare(b.label));
  const columnTotals = columns.map((col) => {
    let count = 0;
    let hoursSum = 0;
    for (const row of pivotRows) {
      const cell = row.cells.get(col.key);
      if (cell) {
        count += cell.count;
        hoursSum += cell.hours;
      }
    }
    return { count, hours: hoursSum };
  });
  const grandTotalCount = pivotRows.reduce((sum, row) => sum + row.totalCount, 0);
  const grandTotalHours = pivotRows.reduce((sum, row) => sum + row.totalHours, 0);

  return { columns, rows: pivotRows, columnTotals, grandTotalCount, grandTotalHours };
}

function PivotCellValue({ cell }: { cell: PivotCell | undefined }) {
  if (!cell) return <span className="text-muted-foreground">—</span>;
  return (
    <div className="flex flex-col items-end">
      <span className="font-mono tabular-nums text-foreground">{cell.count}</span>
      <span className="font-mono text-[10px] tabular-nums text-muted-foreground">
        {cell.hours.toFixed(2)}h
      </span>
    </div>
  );
}

function PivotTable({
  rowDim,
  colDim,
  rows,
  loading,
}: {
  rowDim: PivotRowDim;
  colDim: PivotColDim;
  rows: ActivityDetailRow[];
  loading: boolean;
}) {
  const pivot = useMemo(() => buildPivot(rows, rowDim, colDim), [rows, rowDim, colDim]);
  const rowLabel = GROUP_COLUMN[rowDim];

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 py-16 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" /> Building pivot…
      </div>
    );
  }
  if (pivot.rows.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-3 py-24 text-center">
        <Grid3x3 className="size-12 text-primary/20" />
        <p className="text-sm font-semibold text-foreground">No activity in this range</p>
        <p className="text-xs text-muted-foreground">
          Widen the date range, or check that reservations in it have scheduled tasks.
        </p>
      </div>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border bg-muted/30">
            <th className="whitespace-nowrap px-4 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
              {rowLabel}
            </th>
            {pivot.columns.map((col) => (
              <th
                key={col.key}
                className="whitespace-nowrap px-4 py-2.5 text-right text-xs font-medium uppercase tracking-wide text-muted-foreground"
              >
                {col.label}
              </th>
            ))}
            <th className="whitespace-nowrap px-4 py-2.5 text-right text-xs font-semibold uppercase tracking-wide text-foreground">
              Total
            </th>
          </tr>
        </thead>
        <tbody>
          {pivot.rows.map((row) => (
            <tr key={row.key} className="border-b border-border last:border-0 hover:bg-muted/20">
              <td className="px-4 py-3 text-foreground">{row.label}</td>
              {pivot.columns.map((col) => (
                <td key={col.key} className="px-4 py-3 text-right">
                  <PivotCellValue cell={row.cells.get(col.key)} />
                </td>
              ))}
              <td className="px-4 py-3 text-right">
                <PivotCellValue cell={{ count: row.totalCount, hours: row.totalHours }} />
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t border-border bg-muted/20">
            <td className="px-4 py-2.5 text-right text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              Total
            </td>
            {pivot.columnTotals.map((total, i) => (
              <td key={pivot.columns[i].key} className="px-4 py-2.5 text-right">
                <PivotCellValue cell={total} />
              </td>
            ))}
            <td className="px-4 py-2.5 text-right">
              <PivotCellValue cell={{ count: pivot.grandTotalCount, hours: pivot.grandTotalHours }} />
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

/** ERP-532 — activity analytics over a check-in date range, with two
 * switchable views: a single-dimension list (bucketed six ways, with a
 * per-bucket activity drill-down) and a two-dimensional pivot (legacy
 * parity: reservation.activity.analytics' pivot table). */
export function ActivityAnalyticsContent() {
  const [dateFrom, setDateFrom] = useState(() => format(startOfMonth(new Date()), "yyyy-MM-dd"));
  const [dateTo, setDateTo] = useState(() => format(new Date(), "yyyy-MM-dd"));
  const [view, setView] = useState<"list" | "pivot">("list");
  const [groupBy, setGroupBy] = useState<ActivityGroupBy>("study");
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [pivotRowDim, setPivotRowDim] = useState<PivotRowDim>("study");
  const [pivotColDim, setPivotColDim] = useState<PivotColDim>("month");

  // ISO yyyy-MM-dd strings compare correctly as plain strings. A reversed
  // range would silently return nothing, so no query runs until it's fixed.
  const rangeInvalid = !!dateFrom && !!dateTo && dateTo < dateFrom;

  const params = useMemo(
    () => ({ date_from: dateFrom, date_to: dateTo, group_by: groupBy }),
    [dateFrom, dateTo, groupBy],
  );
  // Independent of groupBy/view: the same flat row set is re-bucketed
  // client-side for whichever tab (or the pivot) is active, so switching
  // between them never re-fetches this.
  const detailParams = useMemo(
    () => ({ date_from: dateFrom, date_to: dateTo }),
    [dateFrom, dateTo],
  );

  // Only the List view needs the server-side single-dimension aggregate (for
  // its chart) — the Pivot view builds everything from detailData below.
  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.facility.activityAnalytics(params),
    queryFn: () => getActivityAnalytics(params),
    enabled: view === "list" && !rangeInvalid,
  });

  const { data: detailData, isLoading: detailLoading } = useQuery({
    queryKey: queryKeys.facility.activityAnalyticsDetail(detailParams),
    queryFn: () => getActivityAnalyticsDetail(detailParams),
    enabled: !rangeInvalid,
  });

  // Stat cards read from detailData rather than the list-only aggregate so
  // they stay populated (and don't require an extra fetch) in Pivot view;
  // the two totals are proven to always agree (see the backend's own test
  // "detail row count matches the aggregate's activity_count").
  const totalActivityCount = detailData?.total_activity_count ?? 0;
  const totalDurationHours = useMemo(
    () => (detailData?.rows ?? []).reduce((sum, row) => sum + Number(row.duration_hours), 0),
    [detailData],
  );

  const rows = useMemo(() => data?.rows ?? [], [data]);

  const detailByGroupKey = useMemo(() => {
    const map = new Map<string, ActivityDetailRow[]>();
    for (const row of detailData?.rows ?? []) {
      const key = detailGroupKey(row, groupBy) ?? UNSPECIFIED;
      const bucket = map.get(key);
      if (bucket) bucket.push(row);
      else map.set(key, [row]);
    }
    return map;
  }, [detailData, groupBy]);

  // A stale expansion from a previous tab/date range would otherwise show
  // whatever (wrong) bucket now happens to share that key.
  function toggleExpanded(key: string) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  // Only the busiest buckets are charted — the table remains the complete
  // answer, and 40 study numbers on one axis is unreadable.
  const chartData = useMemo(
    () =>
      [...rows]
        .sort((a, b) => Number(b.duration_hours) - Number(a.duration_hours))
        .slice(0, MAX_CHART_ROWS)
        .map((r) => ({
          label: bucketLabel(r.group_label, groupBy),
          hours: Number(r.duration_hours),
        })),
    [rows, groupBy],
  );

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility / Reports</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">
            Activity Analytics
          </h1>
        </div>
      </div>

      <div className="flex shrink-0 flex-col gap-3 border-b border-border bg-card/30 px-4 py-3 sm:flex-row sm:flex-wrap sm:items-center">
        <div className="flex shrink-0 items-center gap-2">
          <input
            type="date"
            value={dateFrom}
            max={dateTo || undefined}
            onChange={(e) => setDateFrom(e.target.value)}
            className={inputClass}
          />
          <span className="text-xs text-muted-foreground">–</span>
          <input
            type="date"
            value={dateTo}
            min={dateFrom || undefined}
            onChange={(e) => setDateTo(e.target.value)}
            aria-invalid={rangeInvalid}
            className={cn(inputClass, rangeInvalid && "border-destructive")}
          />
          {rangeInvalid && (
            <span className="text-xs text-destructive">
              End date must be on or after the start date.
            </span>
          )}
        </div>

        {view === "list" && (
          <div className="flex shrink-0 items-center gap-1 rounded-lg border border-border bg-muted/40 p-1">
            {GROUP_TABS.map((tab) => (
              <button
                key={tab.value}
                onClick={() => setGroupBy(tab.value)}
                className={cn(
                  "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                  groupBy === tab.value
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>
        )}

        {view === "pivot" && (
          <>
            <div className="flex shrink-0 items-center gap-1 rounded-lg border border-border bg-muted/40 p-1">
              {PIVOT_ROW_TABS.map((tab) => (
                <button
                  key={tab.value}
                  onClick={() => setPivotRowDim(tab.value)}
                  className={cn(
                    "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                    pivotRowDim === tab.value
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {tab.label}
                </button>
              ))}
            </div>
            <span className="text-xs text-muted-foreground">by</span>
            <div className="flex shrink-0 items-center gap-1 rounded-lg border border-border bg-muted/40 p-1">
              {PIVOT_COL_TABS.map((tab) => (
                <button
                  key={tab.value}
                  onClick={() => setPivotColDim(tab.value)}
                  className={cn(
                    "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                    pivotColDim === tab.value
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </>
        )}

        <div className="flex shrink-0 items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 sm:ml-auto">
          <button
            onClick={() => setView("list")}
            title="List view"
            className={cn(
              "flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium transition-colors",
              view === "list"
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            <Rows3 className="size-3.5" />
            List
          </button>
          <button
            onClick={() => setView("pivot")}
            title="Pivot view"
            className={cn(
              "flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium transition-colors",
              view === "pivot"
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            <Grid3x3 className="size-3.5" />
            Pivot
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-auto p-4">
        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {error.message}
          </div>
        )}

        <div className="grid grid-cols-2 gap-3">
          <StatCard
            icon={ListChecks}
            label="Total Activities"
            value={detailLoading ? "—" : String(totalActivityCount)}
          />
          <StatCard
            icon={Clock}
            label="Total Hours"
            value={detailLoading ? "—" : totalDurationHours.toFixed(2)}
          />
        </div>

        {view === "list" && !loading && chartData.length > 0 && (
          <div className="mt-4 rounded-xl border border-border bg-card">
            <div className="rounded-t-xl border-b border-border bg-muted/20 px-4 py-3">
              <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Duration Hours{rows.length > MAX_CHART_ROWS ? ` · Top ${MAX_CHART_ROWS}` : ""}
              </h2>
            </div>
            <div className="h-64 px-2 py-4">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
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
                    width={44}
                  />
                  <Tooltip
                    formatter={(v: number) => [`${v.toFixed(2)} h`, "Duration"]}
                    contentStyle={{ fontSize: 12, borderRadius: 8 }}
                  />
                  <Bar dataKey="hours" fill={BAR_FILL} radius={[4, 4, 0, 0]} maxBarSize={40} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {view === "list" && (
          <div className="mt-4 rounded-xl border border-border bg-card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/30">
                    <th className="w-8 px-4 py-2.5" />
                    <th className="whitespace-nowrap px-4 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      {GROUP_COLUMN[groupBy]}
                    </th>
                    <th className="whitespace-nowrap px-4 py-2.5 text-right text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Activities
                    </th>
                    <th className="whitespace-nowrap px-4 py-2.5 text-right text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Duration (h)
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {loading
                    ? Array.from({ length: 6 }).map((_, i) => <SkeletonRow key={i} />)
                    : rows.map((row) => {
                        const key = row.group_key ?? UNSPECIFIED;
                        const isOpen = expanded.has(key);
                        return (
                          <Fragment key={key}>
                            <tr
                              onClick={() => toggleExpanded(key)}
                              className="cursor-pointer border-b border-border last:border-0 hover:bg-muted/20"
                            >
                              <td className="px-4 py-3 text-muted-foreground">
                                {isOpen ? (
                                  <ChevronDown className="size-3.5" />
                                ) : (
                                  <ChevronRight className="size-3.5" />
                                )}
                              </td>
                              <td className="px-4 py-3 text-foreground">
                                {bucketLabel(row.group_label, groupBy)}
                              </td>
                              <td className="px-4 py-3 text-right font-mono tabular-nums">
                                {row.activity_count}
                              </td>
                              <td className="px-4 py-3 text-right font-mono tabular-nums">
                                {hours(row.duration_hours)}
                              </td>
                            </tr>
                            {isOpen && (
                              <tr className="border-b border-border last:border-0 bg-muted/5">
                                <td colSpan={4} className="p-0">
                                  <div className="overflow-x-auto border-t border-border/60">
                                    <DetailTable
                                      rows={detailByGroupKey.get(key) ?? []}
                                      loading={detailLoading}
                                    />
                                  </div>
                                </td>
                              </tr>
                            )}
                          </Fragment>
                        );
                      })}
                </tbody>
                {!loading && rows.length > 0 && data && (
                  <tfoot>
                    <tr className="border-t border-border bg-muted/20">
                      <td colSpan={2} className="px-4 py-2.5 text-right text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                        Total
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono text-sm font-semibold tabular-nums">
                        {data.total_activity_count}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono text-sm font-semibold tabular-nums">
                        {hours(data.total_duration_hours)}
                      </td>
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>

            {!loading && rows.length === 0 && (
              <div className="flex flex-col items-center justify-center gap-3 py-24 text-center">
                <BarChart3 className="size-12 text-primary/20" />
                <p className="text-sm font-semibold text-foreground">No activity in this range</p>
                <p className="text-xs text-muted-foreground">
                  Widen the date range, or check that reservations in it have scheduled tasks.
                </p>
              </div>
            )}
          </div>
        )}

        {view === "pivot" && (
          <div className="mt-4 rounded-xl border border-border bg-card overflow-hidden">
            <PivotTable
              rowDim={pivotRowDim}
              colDim={pivotColDim}
              rows={detailData?.rows ?? []}
              loading={detailLoading}
            />
          </div>
        )}
      </div>
    </div>
  );
}
