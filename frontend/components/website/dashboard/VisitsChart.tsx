"use client";

/**
 * Visits for the last 30 days as bars, drawn in plain SVG. One series, so
 * one colour and no legend. Each bar has a title with its date and count
 * (shown on hover), and the same figures are in a table for screen readers.
 * A day with no visits keeps its place as a short stub, so thirty quiet days
 * read as thirty zeros and not as a missing chart.
 */

import { useSettings } from "@/context/settings-context";

const WIDTH = 600;
const HEIGHT = 140;
const GAP = 2;

export const visitsLabel = (n: number) => `${n.toLocaleString()} visit${n === 1 ? "" : "s"}`;

export function VisitsChart({ days }: { days: { day: string; views: number }[] }) {
  const { formatDate } = useSettings();
  const total = days.reduce((sum, d) => sum + d.views, 0);
  const max = Math.max(1, ...days.map((d) => d.views));
  const slot = days.length > 0 ? WIDTH / days.length : WIDTH;
  const barWidth = Math.max(1, slot - GAP);

  return (
    <figure className="m-0">
      <div className="flex items-end gap-2">
        <span className="w-8 shrink-0 self-start text-right text-[11px] tabular-nums text-muted-foreground" aria-hidden="true">
          {total === 0 ? 0 : max.toLocaleString()}
        </span>
        <svg
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          preserveAspectRatio="none"
          role="img"
          aria-label={`Visits each day for the last 30 days: ${visitsLabel(total)} in total.`}
          className="h-36 w-full text-primary"
        >
          <line x1="0" x2={WIDTH} y1={HEIGHT - 0.5} y2={HEIGHT - 0.5} className="stroke-border" strokeWidth="1" />
          {days.map((d, i) => {
            const height = d.views === 0 ? 2 : Math.max(4, (d.views / max) * (HEIGHT - 8));
            const x = i * slot + GAP / 2;
            return (
              <g key={d.day}>
                <title>{`${formatDate(d.day)}: ${visitsLabel(d.views)}`}</title>
                {/* The whole column answers the pointer, not only the bar. */}
                <rect x={i * slot} y="0" width={slot} height={HEIGHT} fill="transparent" />
                <rect
                  x={x}
                  y={HEIGHT - height}
                  width={barWidth}
                  height={height}
                  rx={d.views === 0 ? 0 : 2}
                  fill="currentColor"
                  opacity={d.views === 0 ? 0.25 : 1}
                />
              </g>
            );
          })}
        </svg>
      </div>
      {days.length > 0 && (
        <div className="mt-1 flex justify-between pl-10 text-[11px] text-muted-foreground" aria-hidden="true">
          <span>{formatDate(days[0].day)}</span>
          <span>{formatDate(days[days.length - 1].day)}</span>
        </div>
      )}
      <table className="sr-only">
        <caption>Visits each day for the last 30 days</caption>
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">Visits</th>
          </tr>
        </thead>
        <tbody>
          {days.map((d) => (
            <tr key={d.day}>
              <th scope="row">{formatDate(d.day)}</th>
              <td>{d.views}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}
