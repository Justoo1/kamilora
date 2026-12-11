"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { useState, useMemo } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import {
  Search,
  LayoutGrid,
  List,
  Mail,
  Phone,
  MessageSquare,
  Users,
  UserCheck,
  Building2,
  AlertCircle,
  ChevronRight,
  UserX,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  getMyEmployee,
  getEmployees,
  fetchAllPages,
  displayName,
  isNewThisMonth,
  type EmployeeListItem,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";
import { conversationHref, openDm } from "@/lib/synapse";
import { SortHeader } from "@/components/shared/SortHeader";
import { useUrlFilters } from "@/lib/use-url-filters";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";

// ── Types ─────────────────────────────────────────────────────────────────────

type EmployeeStatus = "active" | "inactive" | "on_leave";

type Employee = {
  id: string;
  name: string;
  title: string;
  email: string;
  phone: string;
  department: string;
  status: EmployeeStatus;
  userId: string | null;
  isNew?: boolean;
};

// ── Helpers ───────────────────────────────────────────────────────────────────

function toEmployee(item: EmployeeListItem): Employee {
  return {
    id: item.id,
    name: displayName(item.first_name, item.last_name, item.preferred_name),
    title: item.job_title ?? "",
    email: item.work_email ?? "",
    phone: item.work_phone ?? "",
    department: item.department?.name ?? "",
    status: item.status,
    userId: item.user_id,
    isNew: isNewThisMonth(item.created_at),
  };
}

function getInitials(name: string): string {
  return name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0].toUpperCase())
    .join("");
}

// ── Message button ────────────────────────────────────────────────────────────

/** Opens (or reuses) a DM with the employee's linked user and navigates to it.
 *  Disabled when the employee has no linked user account. Stops propagation so
 *  it doesn't trigger the surrounding card/row navigation. */
function MessageButton({
  userId,
  className,
}: {
  userId: string | null;
  className?: string;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const disabled = !userId || busy;

  async function handleClick(e: React.MouseEvent) {
    e.stopPropagation();
    if (!userId || busy) return;
    setBusy(true);
    try {
      const channel = await openDm(userId);
      router.push(conversationHref(channel.id, "dm"));
    } catch {
      setBusy(false);
    }
  }

  return (
    <button
      type="button"
      onClick={handleClick}
      disabled={disabled}
      title={userId ? "Send message" : "No linked user account"}
      className={cn(
        "flex items-center justify-center rounded-full transition-colors duration-150",
        userId
          ? "cursor-pointer text-muted-foreground hover:text-primary hover:bg-primary/10"
          : "cursor-not-allowed text-muted-foreground/30",
        busy && "opacity-60",
        className,
      )}
    >
      <MessageSquare className="size-3.5" />
    </button>
  );
}

const STATUS_COLORS: Record<EmployeeStatus, string> = {
  active: "bg-emerald-500",
  on_leave: "bg-amber-400",
  inactive: "bg-muted-foreground/40",
};

const STATUS_LABELS: Record<EmployeeStatus, string> = {
  active: "Active",
  on_leave: "On Leave",
  inactive: "Inactive",
};

// ── Skeleton ──────────────────────────────────────────────────────────────────

function SkeletonCard() {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-border bg-card px-4 pt-5 pb-4 animate-pulse">
      <div className="size-16 rounded-full bg-muted shrink-0" />
      <div className="w-full space-y-2 text-center">
        <div className="h-3 bg-muted rounded w-3/4 mx-auto" />
        <div className="h-2.5 bg-muted rounded w-1/2 mx-auto" />
        <div className="h-5 bg-muted rounded-full w-1/3 mx-auto mt-1" />
      </div>
      <div className="w-full space-y-1.5 border-t border-border pt-3 mt-1">
        <div className="h-2.5 bg-muted rounded w-full" />
        <div className="h-2.5 bg-muted rounded w-2/3" />
      </div>
    </div>
  );
}

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3">
        <div className="flex items-center gap-3">
          <div className="size-9 rounded-full bg-muted shrink-0" />
          <div className="h-3 bg-muted rounded w-28" />
        </div>
      </td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-36" /></td>
      <td className="px-4 py-3"><div className="h-5 bg-muted rounded-full w-24" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-40" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-24" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-14" /></td>
      <td className="px-4 py-3" />
    </tr>
  );
}

// ── Stat Card ─────────────────────────────────────────────────────────────────

function StatCard({
  icon: Icon,
  label,
  value,
}: {
  icon: React.ElementType;
  label: string;
  value: string | number;
}) {
  return (
    <div className="flex items-center gap-4 rounded-xl border border-border bg-card px-5 py-4">
      <div className="flex items-center justify-center size-11 rounded-xl shrink-0 bg-primary/10 dark:bg-primary/8">
        <Icon className="size-5 text-primary" />
      </div>
      <div>
        <p className="text-2xl font-bold text-foreground leading-none">{value}</p>
        <p className="text-xs text-muted-foreground mt-1">{label}</p>
      </div>
    </div>
  );
}

// ── Employee Card (Grid view) ─────────────────────────────────────────────────

function EmployeeCard({ emp }: { emp: Employee }) {
  const router = useRouter();
  return (
    <div
      onClick={() => router.push(`/hr/employees/${emp.id}`)}
      className={cn(
        "relative flex flex-col items-center gap-3 rounded-xl border border-border bg-card",
        "px-4 pt-5 pb-4 cursor-pointer transition-all duration-200",
        "hover:border-primary/40 hover:shadow-[0_0_20px_rgba(239,84,37,0.12)]",
        "hover:bg-primary/2 dark:hover:bg-primary/8",
      )}
    >
      <span
        className={cn(
          "absolute top-3 right-3 size-2.5 rounded-full ring-2 ring-card",
          STATUS_COLORS[emp.status],
        )}
        title={STATUS_LABELS[emp.status]}
      />
      {emp.isNew && (
        <span className="absolute top-2.5 left-3 text-[10px] font-semibold text-primary bg-primary/10 dark:bg-primary/8 px-1.5 py-0.5 rounded-md">
          New
        </span>
      )}
      <div className="size-16 rounded-full bg-primary flex items-center justify-center text-white text-lg font-bold shrink-0 shadow-md">
        {getInitials(emp.name)}
      </div>
      <div className="text-center w-full min-w-0">
        <p className="font-semibold text-sm text-foreground leading-tight truncate">{emp.name}</p>
        <p className="text-[11px] text-muted-foreground mt-0.5 leading-tight line-clamp-2 text-center">
          {emp.title}
        </p>
        <span className="inline-block mt-1.5 text-[10px] font-medium text-primary/80 bg-primary/8 dark:bg-primary/10 px-2 py-0.5 rounded-full">
          {emp.department}
        </span>
      </div>
      <div className="w-full space-y-1 border-t border-border pt-3 mt-1">
        {emp.email && (
          <div className="flex items-center gap-1.5 min-w-0">
            <Mail className="size-3 text-muted-foreground shrink-0" />
            <span className="text-[11px] text-muted-foreground truncate">{emp.email}</span>
          </div>
        )}
        {emp.phone && (
          <div className="flex items-center gap-1.5">
            <Phone className="size-3 text-muted-foreground shrink-0" />
            <span className="text-[11px] text-muted-foreground">{emp.phone}</span>
          </div>
        )}
      </div>
      <div className="w-full flex justify-end mt-1">
        <MessageButton userId={emp.userId} className="size-6" />
      </div>
    </div>
  );
}

// ── Employee Row (List view) ──────────────────────────────────────────────────

function EmployeeRow({ emp }: { emp: Employee }) {
  const router = useRouter();
  return (
    <tr
      onClick={() => router.push(`/hr/employees/${emp.id}`)}
      className={cn(
        "border-b border-border transition-colors duration-150",
        "hover:bg-primary/3 dark:hover:bg-primary/8 cursor-pointer",
      )}
    >
      <td className="px-4 py-3">
        <div className="flex items-center gap-3">
          <div className="size-9 rounded-full bg-primary flex items-center justify-center text-white text-xs font-bold shrink-0">
            {getInitials(emp.name)}
          </div>
          <div className="min-w-0">
            <p className="text-sm font-medium text-foreground truncate">{emp.name}</p>
            {emp.isNew && <span className="text-[10px] font-semibold text-primary">New</span>}
          </div>
        </div>
      </td>
      <td className="px-4 py-3 text-sm text-muted-foreground">{emp.title}</td>
      <td className="px-4 py-3">
        <span className="text-[11px] font-medium text-primary/80 bg-primary/8 dark:bg-primary/10 px-2 py-0.5 rounded-full whitespace-nowrap">
          {emp.department}
        </span>
      </td>
      <td className="px-4 py-3 text-[12px] text-muted-foreground">{emp.email}</td>
      <td className="px-4 py-3 text-[12px] text-muted-foreground whitespace-nowrap">{emp.phone}</td>
      <td className="px-4 py-3">
        <div className="flex items-center gap-1.5">
          <span className={cn("size-2 rounded-full shrink-0", STATUS_COLORS[emp.status])} />
          <span className="text-xs text-muted-foreground">{STATUS_LABELS[emp.status]}</span>
        </div>
      </td>
      <td className="px-4 py-3">
        <MessageButton userId={emp.userId} className="size-7" />
      </td>
    </tr>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────────

export default function MyTeamPage() {
  return (
    <PermissionGate appId="hr_employees" action="read" fallback={<AccessDenied />}>
      <MyTeamPageContent />
    </PermissionGate>
  );
}

const FILTER_DEFAULTS = { q: "", view: "grid", sort: "", dir: "asc" as SortDir };

const STATUS_SORT_LABELS: Record<EmployeeStatus, string> = {
  active: "Active",
  on_leave: "On Leave",
  inactive: "Inactive",
};

const TEAM_SORT_ACCESSORS = {
  name: (e: Employee) => e.name,
  title: (e: Employee) => e.title,
  department: (e: Employee) => e.department,
  email: (e: Employee) => e.email,
  phone: (e: Employee) => e.phone,
  status: (e: Employee) => STATUS_SORT_LABELS[e.status],
};

function MyTeamPageContent() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const view: "grid" | "list" = filters.view === "list" ? "list" : "grid";
  const setView = (v: "grid" | "list") => setFilters({ view: v });
  const search = filters.q;
  const setSearch = (q: string) => setFilters({ q });
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters(nextSort(sortState, field));

  const { data: me, isLoading: meLoading, error: meError } = useQuery({
    queryKey: queryKeys.hr.myEmployee(),
    queryFn: () => getMyEmployee(),
    staleTime: 5 * 60 * 1000,
    retry: (failureCount, err) => {
      if ((err as { status?: number })?.status === 404) return false;
      return failureCount < 3;
    },
  });

  const notLinked = (meError as { status?: number } | null)?.status === 404;

  const { data: rawTeam = [], isLoading: teamLoading, error: teamError } = useQuery({
    queryKey: me ? queryKeys.hr.myTeam(me.id) : ["hr", "my-team", "pending"],
    queryFn: () => fetchAllPages((page) => getEmployees({ manager_id: me!.id, page, size: 100 })),
    enabled: !!me,
    staleTime: 5 * 60 * 1000,
  });

  const team = rawTeam.map(toEmployee);
  const loading = meLoading || teamLoading;
  const error = !notLinked && (meError ?? teamError) instanceof Error
    ? ((meError ?? teamError) as Error).message
    : null;

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const matched = q
      ? team.filter(
          (e) =>
            e.name.toLowerCase().includes(q) ||
            e.title.toLowerCase().includes(q) ||
            e.email.toLowerCase().includes(q) ||
            e.department.toLowerCase().includes(q),
        )
      : team;
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, TEAM_SORT_ACCESSORS);
  }, [search, team, filters.sort, filters.dir]);

  const activeCount = team.filter((e) => e.status === "active").length;
  const deptCount = new Set(team.map((e) => e.department).filter(Boolean)).size;
  const newCount = team.filter((e) => e.isNew).length;

  return (
    <div className="flex flex-col h-full">
      {/* ── Header ── */}
      <div className="flex flex-col gap-2 px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:flex-row sm:items-center sm:gap-3 sm:px-6 sm:py-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <Link href="/hr/employees" className="hover:text-foreground transition-colors">
              Employees
            </Link>
            <ChevronRight className="size-3" />
            <span className="text-foreground font-medium">My Team</span>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <div className="relative flex items-center flex-1 sm:flex-none">
            <Search className="absolute left-2.5 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              type="search"
              placeholder="Search team…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-8 h-8 w-full sm:w-52 text-sm bg-muted/40"
            />
          </div>
          <span className="hidden sm:inline text-xs text-muted-foreground whitespace-nowrap">
            {filtered.length} / {team.length}
          </span>

          <div className="flex items-center rounded-md border border-border overflow-hidden">
            <button
              onClick={() => setView("grid")}
              className={cn(
                "flex items-center justify-center px-2 h-8 transition-colors",
                view === "grid" ? "bg-primary text-white" : "text-muted-foreground hover:bg-muted",
              )}
              title="Grid view"
            >
              <LayoutGrid className="size-3.5" />
            </button>
            <button
              onClick={() => setView("list")}
              className={cn(
                "flex items-center justify-center px-2 h-8 transition-colors",
                view === "list" ? "bg-primary text-white" : "text-muted-foreground hover:bg-muted",
              )}
              title="List view"
            >
              <List className="size-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* ── Scrollable content ── */}
      <div className="flex-1 overflow-auto px-3 py-4 space-y-4 sm:px-6 sm:py-5 sm:space-y-5">

        {/* Not linked banner */}
        {notLinked && (
          <div className="flex items-start gap-3 rounded-xl border border-amber-500/30 bg-amber-500/5 px-4 py-3">
            <UserX className="size-4 text-amber-500 shrink-0 mt-0.5" />
            <div>
              <p className="text-sm font-medium text-foreground">Your account is not linked to an employee record.</p>
              <p className="text-xs text-muted-foreground mt-0.5">
                Ask an HR admin to link your user account to an employee profile via the employee Settings tab.
              </p>
            </div>
          </div>
        )}

        {/* Error banner */}
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        {/* Manager context card */}
        {me && !loading && (
          <div className="flex items-center gap-3 rounded-xl border border-border bg-card px-4 py-3">
            <div className="size-9 rounded-full bg-primary flex items-center justify-center text-white text-sm font-bold shrink-0">
              {getInitials(displayName(me.first_name, me.last_name, null))}
            </div>
            <div className="min-w-0">
              <p className="text-sm font-semibold text-foreground">
                {displayName(me.first_name, me.last_name, null)}
              </p>
              <p className="text-xs text-muted-foreground">{me.job_title ?? "No title"}</p>
            </div>
            <div className="ml-auto shrink-0">
              <Link href={`/hr/employees/${me.id}`} className="text-xs text-primary hover:underline">
                View profile
              </Link>
            </div>
          </div>
        )}

        {/* Stats */}
        {!notLinked && (
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <StatCard icon={Users}     label="Team Size"     value={loading ? "—" : team.length} />
            <StatCard icon={UserCheck} label="Active"        value={loading ? "—" : activeCount} />
            <StatCard icon={Building2} label="Departments"   value={loading ? "—" : deptCount} />
            <StatCard icon={Users}     label="New This Month" value={loading ? "—" : newCount} />
          </div>
        )}

        {/* Grid view */}
        {!notLinked && view === "grid" && (
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 gap-2 sm:gap-3">
            {loading
              ? Array.from({ length: 6 }).map((_, i) => <SkeletonCard key={i} />)
              : filtered.map((emp) => <EmployeeCard key={emp.id} emp={emp} />)
            }
          </div>
        )}

        {/* List view */}
        {!notLinked && view === "list" && (
          <div className="rounded-xl border border-border overflow-hidden bg-card overflow-x-auto">
            <table className="w-full text-left min-w-160">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  {(
                    [
                      ["name", "Employee"],
                      ["title", "Job Title"],
                      ["department", "Department"],
                      ["email", "Email"],
                      ["phone", "Phone"],
                      ["status", "Status"],
                    ] as const
                  ).map(([field, label]) => (
                    <th
                      key={field}
                      aria-sort={ariaSort(field, sortState)}
                      className="px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide"
                    >
                      <SortHeader field={field} state={sortState} onSort={onSort}>
                        {label}
                      </SortHeader>
                    </th>
                  ))}
                  <th className="px-4 py-3" />
                </tr>
              </thead>
              <tbody>
                {loading
                  ? Array.from({ length: 6 }).map((_, i) => <SkeletonRow key={i} />)
                  : filtered.map((emp) => <EmployeeRow key={emp.id} emp={emp} />)
                }
              </tbody>
            </table>
          </div>
        )}

        {/* Empty state */}
        {!loading && !notLinked && filtered.length === 0 && !error && (
          <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
            <Users className="size-12 text-primary/20" />
            {search ? (
              <>
                <p className="text-sm font-semibold text-foreground">No results for &quot;{search}&quot;</p>
                <Button variant="ghost" size="sm" onClick={() => setSearch("")}>Clear search</Button>
              </>
            ) : (
              <>
                <p className="text-sm font-semibold text-foreground">You have no direct reports yet.</p>
                <p className="text-xs text-muted-foreground">
                  Employees assigned to you as a manager will appear here.
                </p>
                <Link href="/hr/employees">
                  <Button variant="outline" size="sm">View all employees</Button>
                </Link>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
