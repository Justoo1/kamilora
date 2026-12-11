"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { useState, useMemo } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import {
  ClipboardList, Loader2, AlertCircle, CheckCircle2,
  Clock, Users, TrendingUp, Search, ChevronRight,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  getOnboardingDashboard,
  PHASE_LABELS,
  type OnboardingDashboardItem,
  type OnboardingStatus,
  type OnboardingPhase,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";

// ── Helpers ────────────────────────────────────────────────────────────────────

const AVATAR_COLORS = [
  "bg-violet-500", "bg-sky-500", "bg-emerald-500", "bg-amber-500",
  "bg-pink-500", "bg-teal-500", "bg-indigo-500", "bg-rose-500",
];

function avatarBg(name: string): string {
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) % AVATAR_COLORS.length;
  return AVATAR_COLORS[Math.abs(h)];
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  if (parts.length === 1) return (parts[0][0] ?? "?").toUpperCase();
  return `${parts[0][0] ?? ""}${parts[parts.length - 1][0] ?? ""}`.toUpperCase();
}

function daysSince(iso: string): string {
  const diff = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000);
  if (diff === 0) return "today";
  if (diff === 1) return "1 day ago";
  return `${diff} days ago`;
}

function phaseSummary(
  tasks: OnboardingDashboardItem,
): { phase: OnboardingPhase; label: string; state: "done" | "active" | "pending" }[] {
  // We don't have per-phase breakdown in dashboard item — derive from progress %
  // The backend returns totals, so we show phase badges from PHASE_LABELS order
  const phases: OnboardingPhase[] = ["pre_arrival", "day_one", "first_week", "first_month"];
  const pct = tasks.total_tasks > 0 ? tasks.completed_tasks / tasks.total_tasks : 0;
  const doneCount = Math.round(pct * phases.length);
  return phases.map((phase, i) => ({
    phase,
    label: PHASE_LABELS[phase],
    state: i < doneCount ? "done" : i === doneCount ? "active" : "pending",
  }));
}

// ── Employee Card ──────────────────────────────────────────────────────────────

function OnboardingCard({ item }: { item: OnboardingDashboardItem }) {
  const bg = avatarBg(item.employee_name);
  const inits = initials(item.employee_name);
  const pct = item.total_tasks > 0 ? Math.round((item.completed_tasks / item.total_tasks) * 100) : 0;
  const phases = phaseSummary(item);
  const isCompleted = item.status === "completed";

  return (
    <Link href={`/hr/employees/${item.employee_id}`} className="block group">
      <div className={cn(
        "rounded-xl border border-border bg-card p-4 transition-all hover:shadow-md hover:border-primary/30",
        isCompleted && "opacity-70",
      )}>
        <div className="flex items-start gap-3">
          <div className={cn(
            "size-10 rounded-xl flex items-center justify-center text-white text-sm font-bold shrink-0",
            bg,
          )}>
            {inits}
          </div>

          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap mb-0.5">
              <p className="text-sm font-semibold text-foreground truncate group-hover:text-primary transition-colors">
                {item.employee_name}
              </p>
              {isCompleted && (
                <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-emerald-700 bg-emerald-500/10 border border-emerald-500/20 px-2 py-0.5 rounded-full">
                  <CheckCircle2 className="size-2.5" />
                  Complete
                </span>
              )}
            </div>
            {item.employee_job_title && (
              <p className="text-xs text-muted-foreground truncate">{item.employee_job_title}</p>
            )}
            {item.department_name && (
              <p className="text-xs text-primary/70 font-medium truncate">{item.department_name}</p>
            )}
          </div>

          <ChevronRight className="size-4 text-muted-foreground/40 shrink-0 group-hover:text-primary/60 transition-colors" />
        </div>

        {/* Progress bar */}
        <div className="mt-3 mb-2">
          <div className="flex items-center justify-between mb-1.5">
            <span className="text-xs text-muted-foreground">
              {item.completed_tasks} / {item.total_tasks} tasks
            </span>
            <span className={cn(
              "text-xs font-semibold tabular-nums",
              pct === 100 ? "text-emerald-600" : "text-primary",
            )}>
              {pct}%
            </span>
          </div>
          <div className="h-1.5 rounded-full bg-muted overflow-hidden">
            <div
              className={cn(
                "h-full rounded-full transition-all",
                pct === 100 ? "bg-emerald-500" : "bg-primary",
              )}
              style={{ width: `${pct}%` }}
            />
          </div>
        </div>

        {/* Phase pills */}
        <div className="flex items-center gap-1.5 flex-wrap mt-2.5">
          {phases.map(({ phase, label, state }) => (
            <span
              key={phase}
              className={cn(
                "text-[10px] font-medium px-2 py-0.5 rounded-full border",
                state === "done"
                  ? "bg-emerald-500/10 border-emerald-500/20 text-emerald-700"
                  : state === "active"
                    ? "bg-primary/10 border-primary/20 text-primary"
                    : "bg-muted/50 border-border text-muted-foreground",
              )}
            >
              {state === "done" ? "✓ " : state === "active" ? "→ " : "○ "}
              {label}
            </span>
          ))}
          <span className="ml-auto text-[10px] text-muted-foreground flex items-center gap-1">
            <Clock className="size-2.5" />
            {daysSince(item.started_at)}
          </span>
        </div>
      </div>
    </Link>
  );
}

// ── Page ───────────────────────────────────────────────────────────────────────

export default function OnboardingDashboardPage() {
  return (
    <PermissionGate appId="hr_employees" action="read" fallback={<AccessDenied />}>
      <OnboardingDashboardPageContent />
    </PermissionGate>
  );
}

function OnboardingDashboardPageContent() {
  const router = useRouter();
  const { canCreate } = useAppPermissions("hr_employees");

  const [filter, setFilter] = useState<OnboardingStatus | "all">("all");
  const [search, setSearch] = useState("");

  const { data, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.hr.onboardingDashboard(),
    queryFn: () => getOnboardingDashboard(),
    staleTime: 0,
  });

  const items = useMemo(() => data ?? [], [data]);
  const error = queryError instanceof Error ? queryError.message : null;

  const filtered = useMemo(() => {
    return items.filter((item) => {
      if (filter !== "all" && item.status !== filter) return false;
      if (search) {
        const q = search.toLowerCase();
        return (
          item.employee_name.toLowerCase().includes(q) ||
          (item.employee_job_title?.toLowerCase().includes(q) ?? false) ||
          (item.department_name?.toLowerCase().includes(q) ?? false)
        );
      }
      return true;
    });
  }, [items, filter, search]);

  const stats = useMemo(() => {
    const active = items.filter((i) => i.status === "in_progress").length;
    const completed = items.filter((i) => i.status === "completed").length;
    const completedItems = items.filter((i) => i.status === "completed" && i.completed_at);
    const avgDays =
      completedItems.length > 0
        ? Math.round(
            completedItems.reduce((acc, i) => {
              return (
                acc +
                (new Date(i.completed_at!).getTime() - new Date(i.started_at).getTime()) /
                  86400000
              );
            }, 0) / completedItems.length,
          )
        : null;
    return { active, completed, avgDays };
  }, [items]);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="size-6 text-muted-foreground animate-spin" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-3">
        <AlertCircle className="size-8 text-destructive/60" />
        <p className="text-sm text-muted-foreground">{error}</p>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Header */}
      <div className="px-6 py-4 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h1 className="text-lg font-bold text-foreground">New Hire Onboarding</h1>
            <p className="text-xs text-muted-foreground mt-0.5">
              Track and manage new employee setup checklists
            </p>
          </div>
          {canCreate && (
            <Button size="sm" onClick={() => router.push("/hr/employees/new")}>
              <ClipboardList className="size-3.5 mr-1.5" />
              New Employee
            </Button>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-auto">
        <div className="max-w-5xl mx-auto px-6 py-5 space-y-5">

          {/* Stats */}
          <div className="grid grid-cols-3 gap-3">
            <div className="rounded-xl border border-border bg-card p-4">
              <div className="flex items-center gap-2 mb-2">
                <div className="size-7 rounded-lg bg-primary/10 flex items-center justify-center">
                  <Users className="size-3.5 text-primary" />
                </div>
                <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
                  In Progress
                </p>
              </div>
              <p className="text-2xl font-bold text-foreground">{stats.active}</p>
            </div>

            <div className="rounded-xl border border-border bg-card p-4">
              <div className="flex items-center gap-2 mb-2">
                <div className="size-7 rounded-lg bg-emerald-500/10 flex items-center justify-center">
                  <CheckCircle2 className="size-3.5 text-emerald-600" />
                </div>
                <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
                  Completed
                </p>
              </div>
              <p className="text-2xl font-bold text-foreground">{stats.completed}</p>
            </div>

            <div className="rounded-xl border border-border bg-card p-4">
              <div className="flex items-center gap-2 mb-2">
                <div className="size-7 rounded-lg bg-amber-500/10 flex items-center justify-center">
                  <TrendingUp className="size-3.5 text-amber-600" />
                </div>
                <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
                  Avg Days
                </p>
              </div>
              <p className="text-2xl font-bold text-foreground">
                {stats.avgDays !== null ? stats.avgDays : "—"}
              </p>
            </div>
          </div>

          {/* Filters + Search */}
          <div className="flex items-center gap-3 flex-wrap">
            <div className="flex items-center gap-1 rounded-lg border border-border bg-card p-1 shrink-0">
              {(["all", "in_progress", "completed", "cancelled"] as const).map((f) => (
                <button
                  key={f}
                  onClick={() => setFilter(f)}
                  className={cn(
                    "px-3 py-1 rounded-md text-xs font-medium transition-colors",
                    filter === f
                      ? "bg-primary text-primary-foreground"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {f === "all" ? "All" : f === "in_progress" ? "In Progress" : f === "completed" ? "Completed" : "Cancelled"}
                </button>
              ))}
            </div>

            <div className="relative flex-1 min-w-48">
              <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
              <Input
                placeholder="Search employees, roles, departments…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="pl-8 h-8 text-sm"
              />
            </div>
          </div>

          {/* Cards grid */}
          {filtered.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-20 gap-4">
              <div className="size-16 rounded-full bg-muted flex items-center justify-center">
                <ClipboardList className="size-7 text-muted-foreground/30" />
              </div>
              <div className="text-center">
                <p className="text-sm font-medium text-foreground">
                  {items.length === 0
                    ? "No onboarding checklists yet"
                    : "No results match your filters"}
                </p>
                <p className="text-xs text-muted-foreground mt-1">
                  {items.length === 0
                    ? "Open an employee's profile and start an onboarding checklist from the Onboarding tab."
                    : "Try adjusting your search or filter."}
                </p>
              </div>
              {items.length === 0 && (
                <Button size="sm" variant="outline" onClick={() => router.push("/hr/employees")}>
                  Go to Employees
                </Button>
              )}
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
              {filtered.map((item) => (
                <OnboardingCard key={item.checklist_id} item={item} />
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
