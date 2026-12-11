"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { AlertCircle, CheckCircle2, ClipboardList, Download, Gauge, Loader2, Pill, ScanSearch, Timer } from "lucide-react";

import { fetchCasesCsv, fetchReportSummary, type CountByKey } from "@/lib/veterinary";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";

import { SectionCard, StatTile, messageFor, useVetDates } from "./ui";

/** `n` days before `today` (a company-zone date) — UTC date arithmetic so no
 *  zone shifts the result. */
function daysBefore(today: string, n: number) {
  const d = new Date(`${today}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - n);
  return d.toISOString().slice(0, 10);
}

function Ranked({ rows, empty }: { rows: CountByKey[]; empty: string }) {
  if (rows.length === 0) return <p className="py-4 text-xs text-muted-foreground">{empty}</p>;
  const max = Math.max(...rows.map((r) => r.count));
  return (
    <ul className="space-y-2 py-3">
      {rows.map((r) => (
        <li key={r.key}>
          <div className="flex items-center justify-between text-xs">
            <span className="truncate text-foreground">{r.label}</span>
            <span className="font-mono text-muted-foreground">{r.count}</span>
          </div>
          <div className="mt-1 h-1.5 w-full rounded-full bg-muted">
            <div className="h-1.5 rounded-full bg-primary" style={{ width: `${(r.count / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function ReportsInner() {
  const { filters, setFilters } = useUrlFilters({ date_from: "", date_to: "" });
  const { today } = useVetDates();
  const daysAgo = (n: number) => daysBefore(today, n);
  const params = { date_from: filters.date_from || daysAgo(89), date_to: filters.date_to || today };
  // "To" before "From" is refused here and by the API (CB-01) — never swapped.
  const rangeError = params.date_to < params.date_from ? "To date must be on or after From date." : null;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.veterinary.report(params),
    queryFn: () => fetchReportSummary(params),
    enabled: !rangeError,
  });
  const csv = useMutation({
    mutationFn: () => fetchCasesCsv(params),
    onSuccess: (blob) => {
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `veterinary-cases-${params.date_from}-to-${params.date_to}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    },
  });

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Veterinary Care</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">Reports</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {[30, 90, 365].map((n) => (
            <button
              type="button"
              key={n}
              onClick={() => setFilters({ date_from: daysAgo(n - 1), date_to: "" })}
              className="rounded-md border border-border px-2.5 py-1 text-xs hover:bg-muted/50"
            >
              {n === 365 ? "12 months" : `${n} days`}
            </button>
          ))}
          <input type="date" aria-label="From" value={params.date_from} max={params.date_to} onChange={(e) => setFilters({ date_from: e.target.value })} className="h-8 rounded-lg border border-border bg-card px-2 text-xs" />
          <span className="text-xs text-muted-foreground">–</span>
          <input
            type="date"
            aria-label="To"
            value={params.date_to}
            min={params.date_from}
            onChange={(e) => setFilters({ date_to: e.target.value })}
            aria-invalid={!!rangeError}
            className={`h-8 rounded-lg border bg-card px-2 text-xs ${rangeError ? "border-destructive" : "border-border"}`}
          />
          <button type="button" onClick={() => csv.mutate()} disabled={csv.isPending || !!rangeError} title={rangeError ?? undefined}
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-60">
            {csv.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Download className="size-3.5" />} Export cases CSV
          </button>
        </div>
      </div>
      <div className="flex-1 overflow-auto px-4 py-5">
        {(rangeError || error || csv.error) && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4" /> {rangeError ?? messageFor(error ?? csv.error)}
          </div>
        )}
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          <StatTile icon={ClipboardList} label="Cases" value={data?.total_cases ?? 0} loading={isLoading} hint={data ? `${data.open_cases} still open` : undefined} />
          <StatTile icon={CheckCircle2} label="Completed" value={data?.completed_cases ?? 0} loading={isLoading} tone="good" />
          <StatTile icon={Gauge} label="Completed on time" value={data?.sla_met_pct != null ? `${data.sla_met_pct}%` : "—"} loading={isLoading}
            tone={data?.sla_met_pct != null && data.sla_met_pct < 80 ? "warn" : "good"} />
          <StatTile icon={Timer} label="Median to start" value={data?.median_hours_to_start != null ? `${data.median_hours_to_start} h` : "—"} loading={isLoading} tone="info" />
          <StatTile icon={Timer} label="Median to complete" value={data?.median_hours_to_complete != null ? `${data.median_hours_to_complete} h` : "—"} loading={isLoading} tone="info" />
          <StatTile icon={Pill} label="Dose compliance" value={data?.dose_compliance_pct != null ? `${data.dose_compliance_pct}%` : "—"} loading={isLoading}
            tone={data?.dose_compliance_pct != null && data.dose_compliance_pct < 95 ? "warn" : "good"} hint="Given ÷ recorded" />
        </div>

        <div className="mt-5 grid gap-4 lg:grid-cols-3">
          <SectionCard title="Cases by month" className="lg:col-span-2" bodyClassName="py-3">
            <div className="h-64">
              {data && (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.by_month} margin={{ top: 4, right: 4, left: -20, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} className="stroke-border" />
                    <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                    <Tooltip contentStyle={{ fontSize: 12, borderRadius: 8, background: "var(--card)", border: "1px solid var(--border)" }} />
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                    <Bar dataKey="opened" name="Opened" fill="var(--primary)" radius={[3, 3, 0, 0]} />
                    <Bar dataKey="completed" name="Completed" fill="var(--chart-2)" radius={[3, 3, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </div>
          </SectionCard>
          <SectionCard title="Outcomes">
            <Ranked rows={data?.by_outcome ?? []} empty="No completed cases with an outcome." />
          </SectionCard>
          <SectionCard title="By care type">
            <Ranked rows={data?.by_care_type ?? []} empty="No cases in range." />
          </SectionCard>
          <SectionCard title="By assignee">
            <Ranked rows={data?.by_assignee ?? []} empty="No cases in range." />
          </SectionCard>
          <SectionCard title="By status">
            <Ranked rows={data?.by_state ?? []} empty="No cases in range." />
          </SectionCard>
          <SectionCard
            title="Most reported signs"
            action={data ? <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground"><ScanSearch className="size-3" />{data.observations} reports · {data.escalated_observations} escalated</span> : undefined}
          >
            <Ranked rows={data?.top_signs ?? []} empty="No cage-side reports in range." />
          </SectionCard>
          <SectionCard title="Most prescribed" className="lg:col-span-2">
            <Ranked rows={data?.top_drugs ?? []} empty="No treatments prescribed in range." />
          </SectionCard>
        </div>
      </div>
    </div>
  );
}

export function ReportsContent() {
  return (
    <PermissionGate appId="veterinary" action="run_reports" fallback={<AccessDenied />}>
      <ReportsInner />
    </PermissionGate>
  );
}
