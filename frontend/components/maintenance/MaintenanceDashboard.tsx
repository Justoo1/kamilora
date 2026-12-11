"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { EmptyState, PageHeader } from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import { fetchDashboard, type TeamDashboardCard } from "@/lib/maintenance";

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function counterHref(teamId: string, filter: string): string {
  return `/maintenance/requests?team_id=${teamId}&${filter}=true`;
}

function Counter({
  label,
  value,
  href,
}: {
  label: string;
  value: number;
  href: string;
}) {
  return (
    <Link
      href={href}
      className="flex flex-col items-start rounded-lg border border-border bg-muted/20 px-3 py-2 hover:bg-muted/40 transition-colors"
    >
      <span className="text-lg font-semibold tabular-nums text-foreground">{value}</span>
      <span className="text-xs text-muted-foreground">{label}</span>
    </Link>
  );
}

function TeamCard({ card }: { card: TeamDashboardCard }) {
  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <h3 className="text-sm font-semibold text-foreground mb-3">{card.team.name}</h3>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        <Counter label="To Do" value={card.todo_request_count} href={counterHref(card.team.id, "to_do")} />
        <Counter
          label="Scheduled"
          value={card.scheduled_count}
          href={`/maintenance/requests?team_id=${card.team.id}`}
        />
        <Counter
          label="High Priority"
          value={card.high_priority_count}
          href={counterHref(card.team.id, "high_priority")}
        />
        <Counter
          label="Blocked"
          value={card.blocked_count}
          href={counterHref(card.team.id, "blocked")}
        />
        <Counter
          label="Unscheduled"
          value={card.unscheduled_count}
          href={counterHref(card.team.id, "unscheduled")}
        />
      </div>
    </div>
  );
}

function MaintenanceDashboardInner() {
  const { data: cards = [], isLoading, error } = useQuery({
    queryKey: queryKeys.maintenance.dashboard(),
    queryFn: fetchDashboard,
  });

  return (
    <div className="flex flex-col h-full">
      <PageHeader title="Maintenance Dashboard" />
      <div className="flex-1 overflow-auto px-6 py-6">
        {error && <p className="text-sm text-destructive mb-4">{messageFor(error)}</p>}
        {isLoading ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : cards.length === 0 ? (
          <EmptyState
            title="No maintenance teams yet"
            hint="Create a team under Maintenance / Configuration / Teams to see its workload here."
          />
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {cards.map((card) => (
              <TeamCard key={card.team.id} card={card} />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

export function MaintenanceDashboard() {
  return (
    <PermissionGate appId="maintenance" action="read" fallback={<AccessDenied />}>
      <MaintenanceDashboardInner />
    </PermissionGate>
  );
}
