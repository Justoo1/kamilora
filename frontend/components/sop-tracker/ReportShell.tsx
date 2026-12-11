"use client";

import type { ReactNode } from "react";
import { AlertCircle, Loader2 } from "lucide-react";

/** Shared chrome for SOP report pages: breadcrumb, header, toolbar, and the
 * loading / error / empty states around a table. */
export function ReportShell({
  title,
  description,
  toolbar,
  loading,
  error,
  isEmpty,
  emptyText = "Nothing to report.",
  children,
}: {
  title: string;
  description?: string;
  toolbar?: ReactNode;
  loading: boolean;
  error: string | null;
  isEmpty: boolean;
  emptyText?: string;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6 sm:py-3">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Procedures</span>
          <span>/</span>
          <span>Reports</span>
          <span>/</span>
          <span>{title}</span>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 sm:px-6">
        <div className="flex items-start justify-between gap-4 flex-wrap mb-5">
          <div>
            <h1 className="text-lg font-bold text-foreground">{title}</h1>
            {description && (
              <p className="text-xs text-muted-foreground mt-0.5 max-w-prose">
                {description}
              </p>
            )}
          </div>
          {toolbar && <div className="flex items-center gap-2 flex-wrap">{toolbar}</div>}
        </div>

        {error ? (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        ) : loading ? (
          <div className="flex items-center justify-center py-20">
            <Loader2 className="size-6 text-muted-foreground animate-spin" />
          </div>
        ) : isEmpty ? (
          <div className="rounded-xl border border-border bg-muted/30 p-10 text-center text-sm text-muted-foreground">
            {emptyText}
          </div>
        ) : (
          children
        )}
      </div>
    </div>
  );
}

/** A consistent table wrapper for report rows. */
export function ReportTable({
  headers,
  children,
}: {
  headers: string[];
  children: ReactNode;
}) {
  return (
    <div className="rounded-xl border border-border bg-card overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-border bg-muted/30 text-xs text-muted-foreground">
            {headers.map((h) => (
              <th key={h} className="px-4 py-2.5 font-semibold whitespace-nowrap">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export function formatReportDate(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}
