"use client";

/**
 * Data quality (spec 9.10).
 *
 * Five questions whose answer should always be "none". They exist because most
 * of the defects this module was rewritten to fix were invisible until a number
 * came out wrong — a study with no milestones recognises nothing however much
 * work has been done, and a billing ladder that sums to 95% under-bills every
 * study by the difference.
 *
 * Errors are shown first and expanded; warnings are collapsed. A screen that
 * shouts equally about "every study is mis-billed" and "some dates are untidy"
 * is a screen nobody acts on.
 */

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight } from "lucide-react";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { queryKeys } from "@/lib/query-keys";
import { fetchDataQuality, type DataQualityCheck } from "@/lib/study-radar";
import { cn } from "@/lib/utils";

/** The columns worth showing, in the order a reader wants them. */
const COLUMN_ORDER = [
  "study_number",
  "title",
  "state",
  "study_value",
  "sequence",
  "total_percentage",
  "difference",
];

function columnsFor(rows: Record<string, unknown>[]): string[] {
  if (rows.length === 0) return [];
  const present = new Set<string>();
  for (const row of rows) {
    for (const key of Object.keys(row)) {
      // Ids are for links, not for reading.
      if (!key.endsWith("_id")) present.add(key);
    }
  }
  const ordered = COLUMN_ORDER.filter((c) => present.has(c));
  const rest = [...present].filter((c) => !ordered.includes(c)).sort();
  return [...ordered, ...rest];
}

function humanise(column: string): string {
  return column
    .replace(/_/g, " ")
    .replace(/^./, (c) => c.toUpperCase())
    .replace(/\bid\b/i, "ID");
}

function CheckCard({ check }: { check: DataQualityCheck }) {
  const clean = check.count === 0;
  const isError = check.severity === "error";
  // Errors open, warnings closed: the point is what needs doing now.
  const [open, setOpen] = useState(!clean && isError);

  const columns = columnsFor(check.rows);

  return (
    <div
      className={cn(
        "rounded-md border",
        clean
          ? "border-border"
          : isError
            ? "border-destructive/40"
            : "border-amber-500/40",
      )}
    >
      <button
        type="button"
        onClick={() => !clean && setOpen((o) => !o)}
        className={cn(
          "flex w-full items-start gap-3 px-4 py-3 text-left",
          !clean && "cursor-pointer",
        )}
        aria-expanded={open}
      >
        {clean ? (
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
        ) : (
          <AlertTriangle
            className={cn(
              "mt-0.5 h-4 w-4 shrink-0",
              isError
                ? "text-destructive"
                : "text-amber-600 dark:text-amber-400",
            )}
          />
        )}

        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-foreground">
            {check.title}
            <span
              className={cn(
                "ml-2 rounded-full border px-2 py-0.5 text-xs font-medium",
                clean
                  ? "border-border bg-muted text-muted-foreground"
                  : isError
                    ? "border-destructive/30 bg-destructive/10 text-destructive"
                    : "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-400",
              )}
            >
              {clean ? "none" : check.count}
            </span>
          </p>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {check.explanation}
          </p>
        </div>

        {!clean &&
          (open ? (
            <ChevronDown className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
          ) : (
            <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
          ))}
      </button>

      {open && check.rows.length > 0 && (
        <div className="overflow-x-auto border-t border-border">
          <table className="w-full">
            <thead className="bg-muted/40">
              <tr className="border-b border-border">
                {columns.map((column) => (
                  <th
                    key={column}
                    scope="col"
                    className="px-3 py-2 text-left text-xs font-semibold text-muted-foreground"
                  >
                    {humanise(column)}
                  </th>
                ))}
                <th scope="col" className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {check.rows.slice(0, 200).map((row, index) => (
                <tr
                  key={String(row.study_id ?? row.milestone_id ?? index)}
                  className="border-b border-border last:border-0"
                >
                  {columns.map((column) => (
                    <td
                      key={column}
                      className="px-3 py-2 text-sm text-foreground"
                    >
                      {row[column] === null || row[column] === undefined
                        ? "—"
                        : String(row[column])}
                    </td>
                  ))}
                  <td className="px-3 py-2 text-right">
                    {typeof row.study_id === "string" && (
                      // A finding you cannot act on is a finding nobody acts on.
                      <Link
                        href={`/study-radar/studies/${row.study_id}`}
                        className="text-xs text-primary hover:underline"
                      >
                        Open study
                      </Link>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {check.rows.length > 200 && (
            <p className="px-3 py-2 text-xs text-muted-foreground">
              Showing the first 200 of {check.count}.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

export default function DataQualityPage() {
  const { data: checks = [], isLoading } = useQuery({
    queryKey: queryKeys.studyRadar.dataQuality(),
    queryFn: fetchDataQuality,
  });

  const problems = checks.filter((c) => c.count > 0);
  const errors = problems.filter((c) => c.severity === "error").length;

  return (
    <PermissionGate
      appId="study_radar"
      action="read"
      fallback={
        <div className="p-8 text-center text-sm text-muted-foreground">
          Projects is restricted.
        </div>
      }
    >
      <div className="flex flex-1 flex-col gap-4 p-6">
        <div>
          <h1 className="text-lg font-semibold text-foreground">Data quality</h1>
          <p className="mt-0.5 text-sm text-muted-foreground">
            Checks whose answer should always be none. Most of what these catch
            is invisible until a number comes out wrong.
          </p>
        </div>

        {isLoading ? (
          <p className="text-sm text-muted-foreground">Running checks…</p>
        ) : problems.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-1 py-20 text-center">
            <CheckCircle2 className="mb-1 h-6 w-6 text-emerald-600 dark:text-emerald-400" />
            <p className="text-sm text-foreground">Everything checks out</p>
            <p className="text-xs text-muted-foreground">
              All {checks.length} checks came back clean.
            </p>
          </div>
        ) : (
          <>
            <div
              className={cn(
                "rounded-md border px-3 py-2 text-sm",
                errors > 0
                  ? "border-destructive/40 bg-destructive/10 text-destructive"
                  : "border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300",
              )}
            >
              {errors > 0
                ? `${errors} check(s) found something that will make a number wrong.`
                : "Nothing is wrong, but some things are untidy."}
            </div>
            <div className="space-y-3">
              {checks.map((check) => (
                <CheckCard key={check.code} check={check} />
              ))}
            </div>
          </>
        )}
      </div>
    </PermissionGate>
  );
}
