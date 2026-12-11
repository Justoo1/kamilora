"use client";

import Link from "next/link";
import { cn } from "@/lib/utils";
import { STATE_LABELS, STATE_STYLES, type StudyListItem } from "@/lib/study-radar";

const COLUMNS = [
  { key: "study_number", label: "Study #" },
  { key: "title", label: "Title" },
  { key: "state", label: "State" },
  { key: "glp", label: "GLP" },
] as const;

export function StudyListTable({ studies }: { studies: StudyListItem[] }) {
  if (studies.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-16 text-center">
        <p className="text-sm text-muted-foreground">No studies match these filters.</p>
      </div>
    );
  }

  return (
    <table className="w-full text-sm">
      <thead className="sticky top-0 bg-card">
        <tr className="border-b border-border">
          {COLUMNS.map((column) => (
            <th
              key={column.key}
              scope="col"
              className="text-left px-4 py-2 text-xs font-semibold text-muted-foreground"
            >
              {column.label}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {studies.map((study) => {
          const style = STATE_STYLES[study.state];
          return (
            <tr
              key={study.id}
              className="border-b border-border last:border-0 hover:bg-primary/5"
            >
              <td className="px-4 py-2.5 font-mono text-xs text-primary font-semibold whitespace-nowrap">
                {study.study_number ?? (
                  <span className="text-muted-foreground font-sans font-normal">—</span>
                )}
              </td>
              <td className="px-4 py-2.5">
                {/* The link is on the title rather than the row: a row-level
                    onClick is invisible to the keyboard and to a middle-click. */}
                <Link
                  href={`/study-radar/studies/${study.id}`}
                  className="text-foreground hover:text-primary hover:underline"
                >
                  {study.title}
                </Link>
              </td>
              <td className="px-4 py-2.5">
                <span
                  className={cn(
                    "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
                    style.badge,
                  )}
                >
                  {STATE_LABELS[study.state]}
                </span>
              </td>
              <td className="px-4 py-2.5 text-muted-foreground text-xs">
                {study.is_glp ? "GLP" : "Non GLP"}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
