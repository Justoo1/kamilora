"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  BarChart3,
  CircleDollarSign,
  Clock,
  Layers,
  Percent,
  Target,
  ThumbsDown,
  Trophy,
  UserX,
} from "lucide-react";

import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { fetchDashboard, money, type CrmDashboard, type FetchDashboardParams } from "@/lib/crm";
import { cn } from "@/lib/utils";
import { periodRange } from "./ReportView";
import { ErrorState, PageHeader, SectionCard, StatCard } from "./shared";

/**
 * The CRM dashboard — the eight period cards, the funnel, won vs lost by
 * month, lost by reason, top deals and revenue by salesperson (decision 9).
 * Every figure comes from one scoped server query, so a salesperson's cards
 * count their own deals and a manager's count everyone's; the Mine switch
 * shows only to someone who can see everything.
 *
 * The target card is absent, not zero, when no target is set: a tile that
 * reads "0 of 0" every day is a reassurance nobody reads.
 */

const PERIODS = [
  { key: "month", label: "This month" },
  { key: "quarter", label: "This quarter" },
  { key: "year", label: "This year" },
  { key: "365", label: "Last 12 months" },
  { key: "custom", label: "Custom dates" },
] as const;
type PeriodKey = (typeof PERIODS)[number]["key"];

const BAR = "var(--primary)";
const WON = "#10b981";
const LOST = "#9ca3af";

const inputClass = "rounded-lg border border-border bg-background px-3 py-1.5 text-sm";

function monthLabel(iso: string) {
  const d = new Date(`${iso}T00:00:00`);
  return d.toLocaleDateString("en-US", { month: "short", year: "2-digit" });
}

function ChartTooltip({
  active,
  payload,
  label,
  currency,
  decimals,
}: {
  active?: boolean;
  payload?: { name: string; value: number; dataKey: string }[];
  label?: string;
  currency: string;
  decimals: number;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-border bg-card px-3 py-2 text-xs shadow-sm">
      <p className="font-medium text-foreground">{label}</p>
      {payload.map((p) => (
        <p key={p.dataKey} className="text-muted-foreground">
          {p.name}: {String(p.dataKey).includes("revenue") ? money(p.value, currency, decimals) : p.value}
        </p>
      ))}
    </div>
  );
}

function ChartEmpty({ text }: { text: string }) {
  return (
    <div className="flex h-64 flex-col items-center justify-center gap-2 text-center">
      <BarChart3 className="size-8 text-primary/20" />
      <p className="text-xs text-muted-foreground">{text}</p>
    </div>
  );
}

export function DashboardContent() {
  const { decimalAccuracy, defaultCurrency } = useSettings();
  const currency = defaultCurrency || "USD";
  const [period, setPeriod] = useState<PeriodKey>("month");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [mine, setMine] = useState(false);

  const range = periodRange(period, { from: dateFrom, to: dateTo });
  const params: FetchDashboardParams = {
    ...(range.from ? { date_from: range.from } : {}),
    ...(range.to ? { date_to: range.to } : {}),
    ...(mine ? { mine: true } : {}),
  };
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.crm.dashboard(params),
    queryFn: () => fetchDashboard(params),
    placeholderData: (prev) => prev,
  });

  const fmt = (v: string | number | null | undefined) => money(v, currency, decimalAccuracy);
  const d: CrmDashboard | undefined = data;
  const target = d?.target_amount ? Number(d.target_amount) : null;
  const attainment = target && d ? Math.round((Number(d.won_revenue) / target) * 100) : null;

  const funnel = (d?.funnel ?? []).map((s) => ({ name: s.name, count: s.count, expected_revenue: Number(s.expected_revenue) }));
  const months = (d?.won_lost_by_month ?? []).map((m) => ({
    name: monthLabel(m.month),
    won: m.won_count,
    lost: m.lost_count,
    won_revenue: Number(m.won_revenue),
    lost_revenue: Number(m.lost_revenue),
  }));
  const reasons = (d?.lost_by_reason ?? []).map((r) => ({ name: r.reason, count: r.count, revenue: Number(r.revenue) }));

  return (
    <div className="flex flex-col gap-6 p-6">
      <PageHeader
        title={mine ? "My Dashboard" : "Dashboard"}
        subtitle={d ? `${d.date_from} to ${d.date_to}` : undefined}
        actions={
          <>
            {d?.read_all ? (
              <div className="flex overflow-hidden rounded-lg border border-border text-xs" role="group" aria-label="Scope">
                {([false, true] as const).map((v) => (
                  <button
                    key={String(v)}
                    type="button"
                    aria-pressed={mine === v}
                    onClick={() => setMine(v)}
                    className={cn("px-3 py-1.5", mine === v ? "bg-primary text-primary-foreground" : "bg-card text-muted-foreground hover:text-foreground")}
                  >
                    {v ? "Mine" : "Everyone"}
                  </button>
                ))}
              </div>
            ) : null}
            <select aria-label="Period" value={period} onChange={(e) => setPeriod(e.target.value as PeriodKey)} className={inputClass}>
              {PERIODS.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.label}
                </option>
              ))}
            </select>
            {period === "custom" ? (
              <>
                <input type="date" aria-label="From" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className={inputClass} />
                <input type="date" aria-label="To" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className={inputClass} />
              </>
            ) : null}
          </>
        }
      />

      {error ? <ErrorState message={error instanceof Error ? error.message : "The dashboard could not be loaded."} /> : null}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Open opportunities" value={d?.open_count ?? "—"} icon={Layers} loading={isLoading} hint={d ? `${fmt(d.open_expected_revenue)} expected` : undefined} href="/crm/opportunities" />
        <StatCard label="Weighted pipeline" value={d ? fmt(d.open_weighted_revenue) : "—"} icon={CircleDollarSign} loading={isLoading} hint="Expected revenue × probability" />
        <StatCard label="Won" value={d?.won_count ?? "—"} icon={Trophy} tone="good" loading={isLoading} hint={d ? `${fmt(d.won_revenue)} in the period` : undefined} />
        <StatCard label="Lost" value={d?.lost_count ?? "—"} icon={ThumbsDown} tone={d && d.lost_count > 0 ? "warn" : "neutral"} loading={isLoading} hint={d ? `${fmt(d.lost_revenue)} in the period` : undefined} />
        <StatCard label="Win ratio" value={d?.win_ratio != null ? `${Math.round(Number(d.win_ratio))}%` : "—"} icon={Percent} loading={isLoading} hint={d && d.win_ratio == null ? "Nothing closed in the period" : "Won ÷ closed"} />
        <StatCard label="Avg days to close" value={d?.avg_days_to_close != null ? Math.round(Number(d.avg_days_to_close)) : "—"} icon={Clock} loading={isLoading} hint={d && d.avg_days_to_close == null ? "No deal won in the period" : "Creation to won"} />
        <StatCard label="Unassigned" value={d?.unassigned_count ?? "—"} icon={UserX} tone={d && d.unassigned_count > 0 ? "warn" : "neutral"} loading={isLoading} hint="Open, with no salesperson" href="/crm/opportunities?view=list" />
        {target !== null && d ? (
          <StatCard
            label="Target"
            value={`${attainment}%`}
            icon={Target}
            tone={attainment !== null && attainment >= 100 ? "good" : "neutral"}
            loading={isLoading}
            hint={
              <>
                {fmt(d.won_revenue)} of {fmt(target)}
                <span className="mt-1 block h-1.5 w-full overflow-hidden rounded-full bg-muted">
                  <span className="block h-full rounded-full bg-primary" style={{ width: `${Math.min(100, attainment ?? 0)}%` }} />
                </span>
              </>
            }
          />
        ) : null}
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <SectionCard title="Pipeline by stage">
          {funnel.length === 0 ? (
            <ChartEmpty text="No open pipeline stages." />
          ) : (
            <div className="h-64 px-2 py-2">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={funnel} layout="vertical" margin={{ top: 8, right: 16, left: 8, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" horizontal={false} className="stroke-border" />
                  <XAxis type="number" tickLine={false} axisLine={false} tick={{ fontSize: 11 }} className="fill-muted-foreground" allowDecimals={false} />
                  <YAxis type="category" dataKey="name" tickLine={false} axisLine={false} tick={{ fontSize: 11 }} className="fill-muted-foreground" width={100} />
                  <Tooltip content={<ChartTooltip currency={currency} decimals={decimalAccuracy} />} />
                  <Bar dataKey="count" name="Opportunities" fill={BAR} radius={[0, 4, 4, 0]} maxBarSize={28} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>

        <SectionCard title="Won vs lost, last 12 months">
          {months.every((m) => m.won === 0 && m.lost === 0) ? (
            <ChartEmpty text="Nothing closed in the last twelve months." />
          ) : (
            <div className="h-64 px-2 py-2">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={months} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} className="stroke-border" />
                  <XAxis dataKey="name" tickLine={false} axisLine={false} tick={{ fontSize: 11 }} className="fill-muted-foreground" />
                  <YAxis tickLine={false} axisLine={false} tick={{ fontSize: 11 }} className="fill-muted-foreground" width={30} allowDecimals={false} />
                  <Tooltip content={<ChartTooltip currency={currency} decimals={decimalAccuracy} />} />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Bar dataKey="won" name="Won" fill={WON} radius={[4, 4, 0, 0]} maxBarSize={24} />
                  <Bar dataKey="lost" name="Lost" fill={LOST} radius={[4, 4, 0, 0]} maxBarSize={24} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>

        <SectionCard title="Lost by reason" action={<Link href="/crm/reports/lost-reasons" className="text-xs text-primary hover:underline">Report</Link>}>
          {reasons.length === 0 ? (
            <ChartEmpty text="Nothing lost in the period." />
          ) : (
            <div className="h-64 px-2 py-2">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={reasons} layout="vertical" margin={{ top: 8, right: 16, left: 8, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" horizontal={false} className="stroke-border" />
                  <XAxis type="number" tickLine={false} axisLine={false} tick={{ fontSize: 11 }} className="fill-muted-foreground" allowDecimals={false} />
                  <YAxis type="category" dataKey="name" tickLine={false} axisLine={false} tick={{ fontSize: 11 }} className="fill-muted-foreground" width={160} />
                  <Tooltip content={<ChartTooltip currency={currency} decimals={decimalAccuracy} />} />
                  <Bar dataKey="count" name="Lost" fill={LOST} radius={[0, 4, 4, 0]} maxBarSize={24} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>

        <SectionCard title="Top open deals" action={<Link href="/crm/opportunities?view=list" className="text-xs text-primary hover:underline">All</Link>}>
          {(d?.top_deals ?? []).length === 0 ? (
            <ChartEmpty text="No open opportunities." />
          ) : (
            <table className="w-full text-sm">
              <tbody>
                {d!.top_deals.map((deal) => (
                  <tr key={deal.id} className="border-b border-border last:border-0">
                    <td className="px-3 py-2">
                      <Link href={`/crm/opportunities/${deal.id}`} className="font-medium text-foreground hover:text-primary">
                        {deal.name}
                      </Link>
                      <p className="text-xs text-muted-foreground">
                        {[deal.partner_name, deal.stage_name, deal.salesperson_name].filter(Boolean).join(" · ")}
                      </p>
                    </td>
                    <td className="px-3 py-2 text-right font-mono tabular-nums">{fmt(deal.expected_revenue)}</td>
                    <td className="px-3 py-2 text-right text-xs text-muted-foreground">{Math.round(Number(deal.probability))}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </SectionCard>
      </div>

      <SectionCard title="By salesperson" action={<Link href="/crm/reports/pipeline-by-salesperson" className="text-xs text-primary hover:underline">Report</Link>}>
        {(d?.by_salesperson ?? []).length === 0 ? (
          <ChartEmpty text="No opportunities yet." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-foreground">
                  <th className="px-3 py-2 font-medium">Salesperson</th>
                  <th className="px-3 py-2 text-right font-medium">Open</th>
                  <th className="px-3 py-2 text-right font-medium">Expected</th>
                  <th className="px-3 py-2 text-right font-medium">Won</th>
                  <th className="px-3 py-2 text-right font-medium">Won revenue</th>
                  <th className="px-3 py-2 text-right font-medium">Lost</th>
                </tr>
              </thead>
              <tbody>
                {d!.by_salesperson.map((p) => (
                  <tr key={p.user?.id ?? "unassigned"} className="border-b border-border last:border-0">
                    <td className="px-3 py-2">{p.user ? p.user.full_name || p.user.email : "Unassigned"}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{p.open_count}</td>
                    <td className="px-3 py-2 text-right font-mono tabular-nums">{fmt(p.open_expected_revenue)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{p.won_count}</td>
                    <td className="px-3 py-2 text-right font-mono tabular-nums">{fmt(p.won_revenue)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{p.lost_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>
    </div>
  );
}
