"use client";

/**
 * School home: today's numbers for the current academic year.
 *
 * Tiles copy `environmental/components/StatCard.tsx` (every dashboard here
 * keeps its own; there is no shared KPI component). Loading shows a
 * number-sized bar, never "—", and an empty school shows zeros (CB-30).
 */

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  CalendarDays,
  GraduationCap,
  School,
  UserCheck,
  UserX,
  type LucideIcon,
} from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { ListTable, PageHeader, Td, Th, Tr } from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { fetchSchoolDashboard } from "@/lib/school";
import { cn } from "@/lib/utils";

type Tone = "neutral" | "good" | "warn";

const TONES: Record<Tone, { icon: string; value: string }> = {
  neutral: { icon: "bg-primary/10 text-primary", value: "text-foreground" },
  good: { icon: "bg-emerald-500/10 text-emerald-600", value: "text-foreground" },
  warn: { icon: "bg-amber-500/10 text-amber-600", value: "text-amber-600" },
};

function StatTile({
  label,
  value,
  icon: Icon,
  tone = "neutral",
  hint,
  href,
  loading,
}: {
  label: string;
  value: number;
  icon: LucideIcon;
  tone?: Tone;
  hint?: string;
  href?: string;
  loading: boolean;
}) {
  const body = (
    <div
      className={cn(
        "h-full rounded-xl border border-border bg-card px-5 py-4 shadow-sm",
        href && "cursor-pointer hover:border-primary/40 hover:bg-muted/30",
      )}
    >
      <div className="flex items-center gap-2.5">
        <span className={cn("flex size-7 items-center justify-center rounded-lg", TONES[tone].icon)}>
          <Icon className="size-4" />
        </span>
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
      </div>
      <p className={cn("mt-3 font-mono text-2xl font-bold tabular-nums tracking-tight", TONES[tone].value)}>
        {loading ? (
          <span
            aria-label="Loading"
            className="inline-block h-7 w-12 animate-pulse rounded bg-muted/50 align-middle"
          />
        ) : (
          value.toLocaleString()
        )}
      </p>
      {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
  return href ? <Link href={href}>{body}</Link> : body;
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-border bg-card shadow-sm">
      <div className="rounded-t-xl border-b border-border px-5 py-3">
        <h2 className="text-sm font-semibold text-foreground">{title}</h2>
      </div>
      {children}
    </div>
  );
}

function DashboardInner() {
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.school.dashboard(),
    queryFn: fetchSchoolDashboard,
  });
  const loading = isLoading || !data;
  const zero = (n: number | undefined) => n ?? 0;
  const gender = data?.by_gender ?? { male: 0, female: 0, unspecified: 0 };
  const grades = data?.by_grade_level ?? [];

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader title="School" />
      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto p-6">
        {error && (
          <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the dashboard.")}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
          <CalendarDays className="size-4 text-muted-foreground" aria-hidden="true" />
          {loading ? (
            <span className="inline-block h-4 w-48 animate-pulse rounded bg-muted/50" />
          ) : data.current_year ? (
            <>
              <span className="text-muted-foreground">Academic year</span>
              <Link
                href={`/school/config/academic-years/${data.current_year.id}`}
                className="font-medium text-primary underline-offset-2 hover:underline"
              >
                {data.current_year.name}
              </Link>
              <span className="text-muted-foreground">·</span>
              {data.current_term ? (
                <span className="font-medium">{data.current_term.name}</span>
              ) : (
                <span className="text-muted-foreground">No current term set</span>
              )}
            </>
          ) : (
            <span className="text-muted-foreground">
              No academic year is current.{" "}
              <PermissionGate
                appId="school"
                action="configure"
                fallback={<>Ask a school manager to set one up.</>}
              >
                <Link
                  href="/school/config/academic-years/new"
                  className="font-medium text-primary underline-offset-2 hover:underline"
                >
                  Create an academic year
                </Link>{" "}
                to start organising classes.
              </PermissionGate>
            </span>
          )}
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
          <StatTile
            label="Active students"
            value={zero(data?.active_students)}
            icon={GraduationCap}
            href="/school/students?status=active"
            loading={loading}
          />
          <StatTile
            label="In a class"
            value={zero(data?.students_in_classes)}
            icon={UserCheck}
            tone="good"
            hint={data?.current_year ? `In ${data.current_year.name}` : undefined}
            loading={loading}
          />
          <StatTile
            label="Without a class"
            value={zero(data?.students_without_class)}
            icon={UserX}
            tone={data && data.students_without_class > 0 ? "warn" : "neutral"}
            href="/school/students?status=active&without_class=true"
            loading={loading}
          />
          <StatTile
            label="Classes"
            value={zero(data?.class_count)}
            icon={School}
            href="/school/classes"
            hint={data?.current_year ? `This year` : undefined}
            loading={loading}
          />
          <StatTile
            label="Active teachers"
            value={zero(data?.teacher_count)}
            icon={UserCheck}
            href="/school/teachers"
            loading={loading}
          />
        </div>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <Section title="Active students by gender">
            <dl className="divide-y divide-border text-sm">
              {(
                [
                  ["Female", gender.female],
                  ["Male", gender.male],
                  ["Not recorded", gender.unspecified],
                ] as const
              ).map(([label, n]) => (
                <div key={label} className="flex items-center justify-between px-5 py-2.5">
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd className="font-mono tabular-nums">{loading ? 0 : n.toLocaleString()}</dd>
                </div>
              ))}
            </dl>
          </Section>

          <div className="lg:col-span-2">
            <Section title="Grade levels this year">
              <ListTable
                head={
                  <>
                    <Th>Grade level</Th>
                    <Th align="right">Classes</Th>
                    <Th align="right">Students</Th>
                  </>
                }
              >
                {grades.map((g) => (
                  <Tr key={g.id}>
                    <Td className="max-w-[16rem] truncate" title={g.name}>
                      <Link
                        href={`/school/classes?grade_level_id=${g.id}`}
                        className="text-primary underline-offset-2 hover:underline"
                      >
                        {g.name}
                      </Link>
                    </Td>
                    <Td align="right" className="tabular-nums">{g.classes}</Td>
                    <Td align="right" className="tabular-nums">{g.students}</Td>
                  </Tr>
                ))}
                {grades.length === 0 && (
                  <Tr>
                    <Td colSpan={3} align="center">
                      <span className="text-muted-foreground">
                        {loading
                          ? "Loading…"
                          : data?.current_year
                            ? "No classes in the current year yet."
                            : "No current academic year."}
                      </span>
                    </Td>
                  </Tr>
                )}
              </ListTable>
            </Section>
          </div>
        </div>
      </div>
    </div>
  );
}

export function SchoolDashboard() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <DashboardInner />
    </PermissionGate>
  );
}
