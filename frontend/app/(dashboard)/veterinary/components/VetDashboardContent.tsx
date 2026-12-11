"use client";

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
  AlertCircle,
  CheckCircle2,
  ClipboardCheck,
  ClipboardList,
  Clock,
  HeartPulse,
  Inbox,
  Pill,
  Plus,
  ScanSearch,
  Siren,
  UserRound,
} from "lucide-react";

import { ROUND_STATUS_LABELS, fetchDashboard } from "@/lib/veterinary";
import { queryKeys } from "@/lib/query-keys";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";

import { cn } from "@/lib/utils";

import { CaseQueueRow, EmptyHint, SectionCard, StatTile, careColor, messageFor, useVetDates } from "./ui";

function DashboardInner() {
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.veterinary.dashboard(),
    queryFn: fetchDashboard,
    refetchInterval: 60_000,
  });

  const { today: todayIso, formatDate, formatDateTime } = useVetDates();
  const today = formatDate(todayIso);

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Veterinary Care</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">Today · {today}</h1>
        </div>
        <div className="flex items-center gap-2">
          <PermissionGate appId="veterinary" action="record">
            <Link
              href="/veterinary/observations/new"
              className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50"
            >
              <ScanSearch className="size-3.5" />
              Report sick animal
            </Link>
          </PermissionGate>
          <PermissionGate appId="veterinary" action="create">
            <Link
              href="/veterinary/cases/new"
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90"
            >
              <Plus className="size-3.5" />
              New care request
            </Link>
          </PermissionGate>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5">
        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {messageFor(error)}
          </div>
        )}

        {/* The addon's five widgets, same meaning — then what it never had. */}
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
          <StatTile icon={UserRound} label="My tasks" value={data?.my_tasks ?? 0} loading={isLoading}
            href="/veterinary/cases?assigned_to=me" />
          <StatTile icon={ClipboardList} label="Pending" value={data?.pending_count ?? 0} loading={isLoading}
            href="/veterinary/cases" tone="info" />
          <StatTile icon={Siren} label="Urgent" value={data?.urgent_tasks ?? 0} loading={isLoading}
            href="/veterinary/cases?priority=urgent" tone={data?.urgent_tasks ? "danger" : "neutral"} />
          <StatTile icon={Clock} label="Overdue" value={data?.overdue_tasks ?? 0} loading={isLoading}
            href="/veterinary/cases?overdue=true" tone={data?.overdue_tasks ? "danger" : "neutral"} />
          <StatTile icon={CheckCircle2} label="Completed today" value={data?.completed_today ?? 0} loading={isLoading}
            href="/veterinary/cases?state=completed" tone="good" />
        </div>
        <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
          <StatTile icon={Inbox} label="Awaiting triage" value={data?.unassigned_count ?? 0} loading={isLoading}
            href="/veterinary/cases?unassigned=true" tone={data?.unassigned_count ? "warn" : "neutral"}
            hint="Submitted, no assignee" />
          <StatTile icon={ScanSearch} label="Cage-side reports" value={data?.open_observations ?? 0} loading={isLoading}
            href="/veterinary/observations" tone={data?.open_observations ? "warn" : "neutral"} hint="Open, not triaged" />
          <StatTile icon={Pill} label="Doses due now" value={data?.doses_due_now ?? 0} loading={isLoading}
            href="/veterinary/treatments" tone="info"
            hint={data?.doses_missed_today ? `${data.doses_missed_today} missed today` : "Within the hour"} />
          <StatTile icon={HeartPulse} label="Endpoint watch" value={data?.endpoint_watch ?? 0} loading={isLoading}
            href="/veterinary/endpoints" tone={data?.endpoint_watch ? "danger" : "neutral"} hint="Last 14 days" />
          <StatTile icon={ClipboardCheck} label="Rounds remaining"
            value={data ? data.rounds.filter((r) => r.status === "open").length : 0} loading={isLoading}
            href="/veterinary/rounds" hint={data ? `${data.rounds.length} room(s) today` : undefined} />
        </div>

        <div className="mt-5 grid gap-4 lg:grid-cols-2">
          <SectionCard
            title="Needs attention"
            action={<Link href="/veterinary/cases?overdue=true" className="text-xs text-primary hover:underline">Overdue</Link>}
          >
            {isLoading ? (
              <div className="space-y-2 py-3">
                {Array.from({ length: 3 }).map((_, i) => <div key={i} className="h-10 animate-pulse rounded bg-muted/40" />)}
              </div>
            ) : data && data.attention.length > 0 ? (
              data.attention.map((c) => <CaseQueueRow key={c.id} item={c} />)
            ) : (
              <EmptyHint title="Nothing urgent or overdue" hint="Urgent and overdue cases appear here." />
            )}
          </SectionCard>

          <SectionCard
            title="My queue"
            action={<Link href="/veterinary/cases?assigned_to=me" className="text-xs text-primary hover:underline">All mine</Link>}
          >
            {isLoading ? (
              <div className="space-y-2 py-3">
                {Array.from({ length: 3 }).map((_, i) => <div key={i} className="h-10 animate-pulse rounded bg-muted/40" />)}
              </div>
            ) : data && data.my_queue.length > 0 ? (
              data.my_queue.map((c) => <CaseQueueRow key={c.id} item={c} />)
            ) : (
              <EmptyHint title="Your queue is clear" hint="Cases assigned to you show here, most urgent first." />
            )}
          </SectionCard>
        </div>

        <div className="mt-4 grid gap-4 lg:grid-cols-3">
          <SectionCard title="Health rounds today" className="lg:col-span-1" bodyClassName="py-2">
            {data && data.rounds.length > 0 ? (
              <ul className="divide-y divide-border">
                {data.rounds.map((r) => {
                  const pct = r.total ? Math.round((r.checked / r.total) * 100) : 0;
                  return (
                    <li key={r.round_id}>
                      <Link href={`/veterinary/rounds/${r.round_id}`} className="block py-2.5 hover:bg-muted/20">
                        <div className="flex items-center justify-between text-sm">
                          <span className="font-medium text-foreground">{r.room.name}</span>
                          <span
                            className={cn(
                              "text-[11px] font-medium",
                              r.status === "completed" && "text-emerald-600",
                              r.status === "missed" && "text-rose-600",
                              r.status === "open" && "text-muted-foreground",
                            )}
                          >
                            {r.status === "open" ? `due ${formatDateTime(r.due_at)}` : ROUND_STATUS_LABELS[r.status]}
                          </span>
                        </div>
                        <div className="mt-1.5 h-1.5 w-full rounded-full bg-muted">
                          <div
                            className={cn("h-1.5 rounded-full", r.status === "missed" ? "bg-rose-500" : "bg-primary")}
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <p className="mt-1 text-[11px] text-muted-foreground">
                          {r.checked}/{r.total} checked{r.abnormal ? ` · ${r.abnormal} abnormal` : ""}
                        </p>
                      </Link>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <EmptyHint icon={ClipboardCheck} title="No rounds configured" hint="Add rooms under Configuration → Health Round Rooms." />
            )}
          </SectionCard>

          <SectionCard title="Opened vs completed · 14 days" className="lg:col-span-2" bodyClassName="py-3">
            <div className="h-56">
              {data && (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.trend} margin={{ top: 4, right: 4, left: -20, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} className="stroke-border" />
                    <XAxis
                      dataKey="date"
                      tickFormatter={(d: string) => d.slice(5)}
                      tick={{ fontSize: 11 }}
                      className="fill-muted-foreground"
                    />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                    <Tooltip
                      cursor={{ fill: "var(--muted)", opacity: 0.4 }}
                      contentStyle={{ fontSize: 12, borderRadius: 8, background: "var(--card)", border: "1px solid var(--border)" }}
                    />
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                    <Bar dataKey="opened" name="Opened" fill="var(--primary)" radius={[3, 3, 0, 0]} />
                    <Bar dataKey="completed" name="Completed" fill="var(--chart-2)" radius={[3, 3, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </div>
            {data && data.by_care_type.length > 0 && (
              <div className="mt-3 flex flex-wrap gap-2 border-t border-border pt-3">
                {data.by_care_type.map((c) => (
                  <span key={c.key} className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
                    <span className={cn("size-2 rounded-full", careColor(null).dot)} />
                    {c.label} <span className="font-mono text-foreground">{c.count}</span>
                  </span>
                ))}
              </div>
            )}
          </SectionCard>
        </div>
      </div>
    </div>
  );
}

export function VetDashboardContent() {
  return (
    <PermissionGate appId="veterinary" action="read" fallback={<AccessDenied />}>
      <DashboardInner />
    </PermissionGate>
  );
}
