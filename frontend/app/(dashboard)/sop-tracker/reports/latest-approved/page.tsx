"use client";

import { useQuery } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import {
  ReportShell,
  ReportTable,
  formatReportDate,
} from "@/components/sop-tracker/ReportShell";
import { getLatestApprovedReport } from "@/lib/sop-tracker";

export default function LatestApprovedPage() {
  return (
    <PermissionGate appId="sop_tracker" action="read" fallback={<AccessDenied />}>
      <LatestApproved />
    </PermissionGate>
  );
}

function LatestApproved() {
  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.sopTracker.reports.latestApproved(),
    queryFn: () => getLatestApprovedReport(),
  });
  const rows = data?.items ?? [];

  return (
    <ReportShell
      title="Latest approved"
      description="The current approved version of every document."
      loading={loading}
      error={error?.message ?? null}
      isEmpty={rows.length === 0}
      emptyText="No approved versions yet."
    >
      <ReportTable headers={["Document", "Rev", "Owner", "Approved", "Effective", "Active"]}>
        {rows.map((r) => (
          <tr key={r.version_id} className="border-b border-border last:border-0">
            <td className="px-4 py-2.5">
              <span className="font-mono text-xs text-primary">{r.document_code ?? "—"}</span>
              <span className="block text-xs text-muted-foreground truncate max-w-xs">
                {r.document_name}
              </span>
            </td>
            <td className="px-4 py-2.5 font-mono text-xs">{r.rev_number}</td>
            <td className="px-4 py-2.5 text-muted-foreground">{r.owner_email}</td>
            <td className="px-4 py-2.5 text-muted-foreground">
              {formatReportDate(r.datetime_approved)}
            </td>
            <td className="px-4 py-2.5 text-muted-foreground">
              {formatReportDate(r.date_effective)}
            </td>
            <td className="px-4 py-2.5 text-muted-foreground">
              {r.is_effective ? "Yes" : "No"}
            </td>
          </tr>
        ))}
      </ReportTable>
    </ReportShell>
  );
}
