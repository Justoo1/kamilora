"use client";

/**
 * A milestone timeline, drawn with CSS grid.
 *
 * No charting dependency: the plan settled on this deliberately, and the shape
 * is simple enough that a library would mostly be configuration. One grid
 * column per day, one row per milestone, and a bar positioned by
 * `gridColumnStart`/`gridColumnEnd`.
 *
 * Two things it shows that a plain list cannot:
 *
 *  - **Plan against record.** The estimated window is the bar; the actual one is
 *    a second, narrower bar beneath it. The interesting question on a schedule
 *    is almost always the gap between them.
 *  - **Dependencies.** Drawn as SVG arrows over the grid, so "this is late
 *    because that is late" is visible rather than inferred.
 *
 * Read-only. Dragging a bar would be a date edit, and estimated dates move
 * through the date-change request flow so the change carries a reason — which
 * is the whole point of that flow existing.
 */

import { useMemo } from "react";
import { cn } from "@/lib/utils";
import type { Milestone, MilestoneDependency } from "@/lib/study-radar";

/** Pixels per day. Wide enough to read a month, narrow enough to see a year. */
const DAY_WIDTH = 28;
const ROW_HEIGHT = 44;
const LABEL_WIDTH = 220;

function toDate(value: string | null): Date | null {
  return value ? new Date(`${value}T00:00:00`) : null;
}

function daysBetween(from: Date, to: Date): number {
  return Math.round((to.getTime() - from.getTime()) / 86_400_000);
}

function addDays(date: Date, days: number): Date {
  const next = new Date(date);
  next.setDate(next.getDate() + days);
  return next;
}

interface Band {
  /** 1-based grid column of the first day. */
  start: number;
  /** Exclusive grid column of the day after the last. */
  end: number;
}

interface Row {
  milestone: Milestone;
  label: string;
  planned: Band | null;
  actual: Band | null;
  /** The actual finish is later than the plan. */
  late: boolean;
}

/**
 * The window the chart covers, and how each milestone sits inside it.
 *
 * Returns nulls rather than throwing when a milestone has no dates: those are
 * real and the data-quality screen reports them, but they must not blank the
 * whole chart.
 */
function useTimeline(milestones: Milestone[], labelFor: (m: Milestone) => string) {
  return useMemo(() => {
    const dates: Date[] = [];
    for (const milestone of milestones) {
      for (const value of [
        milestone.date_estimated_start,
        milestone.date_estimated_completion,
        milestone.date_actual_start,
        milestone.date_actual_completion,
      ]) {
        const parsed = toDate(value);
        if (parsed) dates.push(parsed);
      }
    }
    if (dates.length === 0) {
      return { origin: null, dayCount: 0, rows: [] as Row[], months: [] };
    }

    const earliest = new Date(Math.min(...dates.map((d) => d.getTime())));
    const latest = new Date(Math.max(...dates.map((d) => d.getTime())));
    // A few days of margin so a bar never touches the edge.
    const origin = addDays(earliest, -2);
    const dayCount = daysBetween(origin, latest) + 4;

    function band(from: string | null, to: string | null): Band | null {
      const start = toDate(from);
      const end = toDate(to) ?? start;
      if (!start || !end) return null;
      const startColumn = daysBetween(origin, start) + 1;
      // At least one day wide: a same-day milestone is still a thing that
      // happened, and a zero-width bar is invisible.
      const endColumn = Math.max(daysBetween(origin, end) + 2, startColumn + 1);
      return { start: startColumn, end: endColumn };
    }

    const rows: Row[] = milestones.map((milestone) => {
      const planned = band(
        milestone.date_estimated_start,
        milestone.date_estimated_completion,
      );
      const actual = band(
        milestone.date_actual_start,
        milestone.date_actual_completion,
      );
      const plannedEnd = toDate(milestone.date_estimated_completion);
      const actualEnd = toDate(milestone.date_actual_completion);
      return {
        milestone,
        label: labelFor(milestone),
        planned,
        actual,
        late: Boolean(plannedEnd && actualEnd && actualEnd > plannedEnd),
      };
    });

    // Month headers, so a year-long chart is navigable.
    const months: { label: string; start: number; span: number }[] = [];
    for (let day = 0; day < dayCount; day += 1) {
      const date = addDays(origin, day);
      const label = date.toLocaleDateString(undefined, {
        month: "short",
        year: "2-digit",
      });
      const last = months.at(-1);
      if (last && last.label === label) {
        last.span += 1;
      } else {
        months.push({ label, start: day + 1, span: 1 });
      }
    }

    return { origin, dayCount, rows, months };
  }, [milestones, labelFor]);
}

/**
 * Dependency arrows, as one SVG laid over the grid.
 *
 * Finish-to-start only for now: the other three relation types exist in the
 * data but drawing them differently would imply a precision the dates do not
 * have. They are still listed on the milestone itself.
 */
function DependencyArrows({
  rows,
  dependencies,
  dayCount,
}: {
  rows: Row[];
  dependencies: MilestoneDependency[];
  dayCount: number;
}) {
  const positions = useMemo(() => {
    const byId = new Map<string, { row: number; band: Band | null }>();
    rows.forEach((row, index) => {
      byId.set(row.milestone.id, { row: index, band: row.planned ?? row.actual });
    });
    return byId;
  }, [rows]);

  const paths = dependencies.flatMap((dependency) => {
    const from = positions.get(dependency.predecessor_id);
    const to = positions.get(dependency.successor_id);
    if (!from?.band || !to?.band) return [];

    const x1 = (from.band.end - 1) * DAY_WIDTH;
    const y1 = from.row * ROW_HEIGHT + ROW_HEIGHT / 2;
    const x2 = (to.band.start - 1) * DAY_WIDTH;
    const y2 = to.row * ROW_HEIGHT + ROW_HEIGHT / 2;
    // An elbow rather than a straight line: a diagonal across six rows is
    // impossible to follow.
    const midX = Math.max(x1 + 8, x2 - 8);
    return [
      {
        key: dependency.id,
        d: `M ${x1} ${y1} L ${midX} ${y1} L ${midX} ${y2} L ${x2} ${y2}`,
      },
    ];
  });

  if (paths.length === 0) return null;

  return (
    <svg
      className="pointer-events-none absolute inset-0"
      width={dayCount * DAY_WIDTH}
      height={rows.length * ROW_HEIGHT}
      aria-hidden="true"
    >
      <defs>
        <marker
          id="sr-gantt-arrow"
          markerWidth="6"
          markerHeight="6"
          refX="5"
          refY="3"
          orient="auto"
        >
          <path d="M0,0 L6,3 L0,6 Z" className="fill-muted-foreground" />
        </marker>
      </defs>
      {paths.map((path) => (
        <path
          key={path.key}
          d={path.d}
          fill="none"
          strokeWidth={1}
          markerEnd="url(#sr-gantt-arrow)"
          className="stroke-muted-foreground/60"
        />
      ))}
    </svg>
  );
}

export function StudyGantt({
  milestones,
  dependencies = [],
  labelFor,
  today = new Date(),
}: {
  milestones: Milestone[];
  dependencies?: MilestoneDependency[];
  labelFor: (milestone: Milestone) => string;
  /** Injectable so a test can pin the marker rather than chase the clock. */
  today?: Date;
}) {
  const { origin, dayCount, rows, months } = useTimeline(milestones, labelFor);

  if (!origin || rows.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-1 py-12 text-center">
        <p className="text-sm text-foreground">Nothing to draw yet</p>
        <p className="text-xs text-muted-foreground">
          Milestones appear here once they have dates. Recalculate the schedule
          from its template to give them some.
        </p>
      </div>
    );
  }

  const todayColumn = daysBetween(origin, today) + 1;
  const todayVisible = todayColumn >= 1 && todayColumn <= dayCount;
  const gridWidth = dayCount * DAY_WIDTH;

  return (
    <div className="overflow-x-auto rounded-md border border-border">
      <div className="flex min-w-max">
        {/* Labels, pinned so the names stay readable while the bars scroll. */}
        <div
          className="sticky left-0 z-20 shrink-0 border-r border-border bg-card"
          style={{ width: LABEL_WIDTH }}
        >
          <div
            className="border-b border-border bg-muted/40"
            style={{ height: ROW_HEIGHT }}
          />
          {rows.map((row) => (
            <div
              key={row.milestone.id}
              className="flex items-center gap-1.5 truncate border-b border-border px-3 text-sm text-foreground last:border-0"
              style={{ height: ROW_HEIGHT }}
              title={row.label}
            >
              <span className="truncate">{row.label}</span>
              {row.milestone.is_core_milestone && (
                <span className="shrink-0 rounded bg-primary/10 px-1 py-0.5 text-[10px] font-medium text-primary">
                  core
                </span>
              )}
            </div>
          ))}
        </div>

        <div style={{ width: gridWidth }}>
          {/* Month headers. */}
          <div
            className="grid border-b border-border bg-muted/40"
            style={{
              gridTemplateColumns: `repeat(${dayCount}, ${DAY_WIDTH}px)`,
              height: ROW_HEIGHT,
            }}
          >
            {months.map((month) => (
              <div
                key={`${month.label}-${month.start}`}
                className="flex items-center border-r border-border px-2 text-xs font-medium text-muted-foreground"
                style={{
                  gridColumnStart: month.start,
                  gridColumnEnd: month.start + month.span,
                }}
              >
                {month.label}
              </div>
            ))}
          </div>

          <div className="relative" style={{ height: rows.length * ROW_HEIGHT }}>
            {todayVisible && (
              <div
                className="pointer-events-none absolute top-0 z-10 w-px bg-primary/60"
                style={{
                  left: (todayColumn - 1) * DAY_WIDTH,
                  height: rows.length * ROW_HEIGHT,
                }}
                aria-hidden="true"
              />
            )}

            <DependencyArrows
              rows={rows}
              dependencies={dependencies}
              dayCount={dayCount}
            />

            {rows.map((row, index) => (
              <div
                key={row.milestone.id}
                className="grid border-b border-border last:border-0"
                style={{
                  gridTemplateColumns: `repeat(${dayCount}, ${DAY_WIDTH}px)`,
                  height: ROW_HEIGHT,
                }}
                data-testid={`gantt-row-${index}`}
              >
                {row.planned && (
                  <div
                    className="my-1.5 h-3 self-start rounded-full bg-muted-foreground/25"
                    style={{
                      gridColumnStart: row.planned.start,
                      gridColumnEnd: row.planned.end,
                    }}
                    title={`Planned: ${row.milestone.date_estimated_start ?? "—"} to ${
                      row.milestone.date_estimated_completion ?? "—"
                    }`}
                    data-testid={`gantt-planned-${index}`}
                  />
                )}
                {row.actual && (
                  <div
                    className={cn(
                      "mt-6 h-3 self-start rounded-full",
                      row.late
                        ? "bg-amber-500/70"
                        : row.milestone.date_actual_completion
                          ? "bg-emerald-500/70"
                          : "bg-sky-500/70",
                    )}
                    style={{
                      gridColumnStart: row.actual.start,
                      gridColumnEnd: row.actual.end,
                    }}
                    title={`Actual: ${row.milestone.date_actual_start ?? "—"} to ${
                      row.milestone.date_actual_completion ?? "in progress"
                    }`}
                    data-testid={`gantt-actual-${index}`}
                  />
                )}
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-4 border-t border-border px-3 py-2 text-xs text-muted-foreground">
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-5 rounded-full bg-muted-foreground/25" />
          Planned
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-5 rounded-full bg-sky-500/70" />
          In progress
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-5 rounded-full bg-emerald-500/70" />
          Complete
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-5 rounded-full bg-amber-500/70" />
          Finished late
        </span>
        <span className="ml-auto">
          Dates change through a request, so the bars are read-only here.
        </span>
      </div>
    </div>
  );
}
