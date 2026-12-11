"use client";

import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ClipboardList,
  FileText,
  FlaskConical,
  ShieldCheck,
  Wrench,
} from "lucide-react";

import { getQadmDashboard, type QadmDashboardKpi } from "@/lib/qadm";
import { queryKeys } from "@/lib/query-keys";
import { useSettings } from "@/context/settings-context";

import { OverdueBadge } from "@/components/shared/OverdueBadge";

function KpiPanel({
  icon: Icon,
  label,
  kpi,
  loading,
  emptyText,
}: {
  icon: React.ElementType;
  label: string;
  kpi: QadmDashboardKpi | undefined;
  loading: boolean;
  emptyText: string;
}) {
  const router = useRouter();
  const { formatDate } = useSettings();

  return (
    <div className="rounded-xl border border-border bg-card px-5 py-4 shadow-sm flex flex-col gap-3">
      <div className="flex items-center gap-2.5">
        <span className="flex size-7 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Icon className="size-4" />
        </span>
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
      </div>
      <p className="font-mono text-2xl font-bold tabular-nums tracking-tight text-foreground">
        {loading ? (
          <span className="inline-block h-7 w-10 animate-pulse rounded bg-muted align-middle" />
        ) : (
          (kpi?.count ?? 0)
        )}
      </p>
      <div className="flex flex-col gap-1.5 border-t border-border pt-2.5">
        {loading ? (
          <div className="h-3 bg-muted rounded w-3/4 animate-pulse" />
        ) : !kpi || kpi.items.length === 0 ? (
          <p className="text-xs text-muted-foreground">{emptyText}</p>
        ) : (
          kpi.items.map((item) => (
            <button
              key={item.id}
              onClick={() => router.push(item.href)}
              className="flex items-center justify-between gap-2 text-left text-xs hover:underline"
            >
              <span className="truncate text-foreground" title={item.label}>
                {item.label}
              </span>
              {item.due_date && (
                <span className="flex shrink-0 items-center gap-1.5 text-muted-foreground">
                  {formatDate(item.due_date)}
                  <OverdueBadge due={item.due_date} open />
                </span>
              )}
            </button>
          ))
        )}
      </div>
    </div>
  );
}

export function QualityDashboardContent() {
  const { data, isLoading: loading } = useQuery({
    queryKey: queryKeys.qadm.dashboard(),
    queryFn: getQadmDashboard,
    staleTime: 60 * 1000,
  });

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">QADM</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">
            Quality Dashboard
          </h1>
        </div>
      </div>

      <div className="flex-1 overflow-auto p-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          <KpiPanel
            icon={ClipboardList}
            label="Audits Overdue"
            kpi={data?.audits_overdue}
            loading={loading}
            emptyText="No overdue audits."
          />
          <KpiPanel
            icon={AlertTriangle}
            label="Open Findings"
            kpi={data?.open_findings}
            loading={loading}
            emptyText="No open findings."
          />
          <KpiPanel
            icon={FileText}
            label="Document Formats Due Soon"
            kpi={data?.document_formats_due_soon}
            loading={loading}
            emptyText="Nothing due soon."
          />
          <KpiPanel
            icon={Wrench}
            label="Open CAPAs"
            kpi={data?.open_capas}
            loading={loading}
            emptyText="No open CAPAs."
          />
          <KpiPanel
            icon={ShieldCheck}
            label="CAPAs — Effectiveness Check Overdue"
            kpi={data?.capas_overdue_effectiveness}
            loading={loading}
            emptyText="None overdue."
          />
          <KpiPanel
            icon={FlaskConical}
            label="Open Deviations / NCRs"
            kpi={data?.open_deviations}
            loading={loading}
            emptyText="No open deviations."
          />
        </div>
      </div>
    </div>
  );
}
