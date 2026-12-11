"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { Loader2, Printer } from "lucide-react";

import { cn } from "@/lib/utils";
import { useSettings } from "@/context/settings-context";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ReportShell, ReportTable } from "@/components/sop-tracker/ReportShell";
import {
  fetchVersionExpirationPdf,
  getVersionExpirationReport,
  type ReviewStatus,
} from "@/lib/sop-tracker";

const REVIEW_PILL: Record<ReviewStatus, string> = {
  current: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
  due_soon: "bg-amber-500/10 text-amber-700 dark:text-amber-400",
  overdue: "bg-destructive/10 text-destructive",
};

const REVIEW_LABEL: Record<ReviewStatus, string> = {
  current: "Current",
  due_soon: "Due soon",
  overdue: "Overdue",
};

export default function VersionExpirationPage() {
  return (
    <PermissionGate appId="sop_tracker" action="read" fallback={<AccessDenied />}>
      <VersionExpiration />
    </PermissionGate>
  );
}

function dueInText(days: number): string {
  if (days === 0) return "Due today";
  return days < 0 ? `${Math.abs(days)}d overdue` : `${days}d`;
}

function VersionExpiration() {
  const { formatDate } = useSettings();
  const [monthInput, setMonthInput] = useState("6");
  const [month, setMonth] = useState(6);
  const [includeOverdue, setIncludeOverdue] = useState(true);

  function handleGenerate() {
    const n = parseInt(monthInput, 10);
    if (!Number.isFinite(n) || n <= 0) return;
    setMonth(n);
  }

  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.sopTracker.reports.versionExpiration({ month, includeOverdue }),
    queryFn: () => getVersionExpirationReport({ month, include_overdue: includeOverdue }),
  });
  const rows = data?.items ?? [];

  const [pdfLoading, setPdfLoading] = useState(false);
  async function handleViewPdf() {
    if (pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchVersionExpirationPdf({ month, include_overdue: includeOverdue });
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } finally {
      setPdfLoading(false);
    }
  }

  return (
    <ReportShell
      title="Due for Expiration"
      description="Approved versions whose biennial review (due 2 years after the effective date) falls within the window. Due soon from 3 months before the due date."
      loading={loading}
      error={error?.message ?? null}
      isEmpty={rows.length === 0}
      emptyText="No reviews due in this window."
      toolbar={
        <>
          <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
            Window
            <input
              type="number"
              min={1}
              value={monthInput}
              onChange={(e) => setMonthInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleGenerate()}
              className="w-16 rounded-md border border-input bg-background px-2 py-1 text-xs"
            />
            months
          </label>
          <button
            onClick={handleGenerate}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Generate
          </button>
          <label className="flex items-center gap-1.5 text-xs text-muted-foreground cursor-pointer">
            <input
              type="checkbox"
              checked={includeOverdue}
              onChange={(e) => setIncludeOverdue(e.target.checked)}
              className="size-3.5 rounded border-input"
            />
            Include overdue
          </label>
          <button
            onClick={handleViewPdf}
            disabled={pdfLoading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
          >
            {pdfLoading ? <Loader2 className="size-3.5 animate-spin" /> : <Printer className="size-3.5" />}
            {pdfLoading ? "Generating…" : "Print"}
          </button>
        </>
      }
    >
      <ReportTable
        headers={["Document", "Rev", "Effective", "Review due", "Due in", "Status"]}
      >
        {rows.map((r) => (
          <tr key={r.version_id} className="border-b border-border last:border-0">
            <td className="px-4 py-2.5">
              <span className="font-mono text-xs text-primary">{r.document_code ?? "—"}</span>
              <span className="block text-xs text-muted-foreground truncate max-w-xs">
                {r.document_name}
              </span>
            </td>
            <td className="px-4 py-2.5 font-mono text-xs">{r.rev_number}</td>
            <td className="px-4 py-2.5 text-muted-foreground">
              {formatDate(r.date_effective)}
            </td>
            <td className="px-4 py-2.5 text-muted-foreground">
              {formatDate(r.next_review_date)}
            </td>
            <td className="px-4 py-2.5">
              <span
                className={cn(
                  "font-medium",
                  r.days_until_due < 0 ? "text-destructive" : "text-muted-foreground",
                )}
              >
                {dueInText(r.days_until_due)}
              </span>
            </td>
            <td className="px-4 py-2.5">
              <span
                className={cn(
                  "inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded-full",
                  REVIEW_PILL[r.review_status],
                )}
              >
                {REVIEW_LABEL[r.review_status]}
              </span>
            </td>
          </tr>
        ))}
      </ReportTable>
    </ReportShell>
  );
}
