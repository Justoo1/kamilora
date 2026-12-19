"use client";

/**
 * The day's board: which classes have had their register taken, the day's
 * counts, and who is absent or late.
 *
 * The date is in the URL (`?date=`, empty = today in the company's time
 * zone) and can't go past today. On a day no register can be taken
 * (weekend, holiday, outside term, no current year) the server's reason is
 * shown as it is; on a school closure a closure banner replaces it and no
 * class is shown as missing its register.
 */

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  BookOpen,
  CalendarCheck,
  CalendarOff,
  Clock,
  ClipboardCheck,
  UserCheck,
  UserX,
  FileCheck,
} from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { ListTable, PageHeader, StatusPill, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  ATTENDANCE_STATUS_LABELS,
  ATTENDANCE_STATUS_TONE,
  ZERO_COUNTS,
  fetchDayBoard,
  takeHref,
} from "@/lib/attendance";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { StatTile } from "./StatTile";

const FILTER_DEFAULTS = { date: "" };

function Section({
  title,
  aside,
  children,
}: {
  title: string;
  aside?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-xl border border-border bg-card shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-t-xl border-b border-border px-5 py-3">
        <h2 className="text-sm font-semibold text-foreground">{title}</h2>
        {aside}
      </div>
      <div className="overflow-x-auto">{children}</div>
    </section>
  );
}

function TodayInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { settings, formatDate, formatDateTime } = useSettings();
  const perms = useAppPermissions("attendance");
  const today = todayIsoInZone(settings.timezone);

  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.attendance.day(filters.date || "today"),
    queryFn: () => fetchDayBoard(filters.date || undefined),
  });
  const loading = isLoading || !data;
  const counts = data?.counts ?? ZERO_COUNTS;
  // Lesson registers are in use (Attendance settings isn't "Once a day").
  const lessonsOn = Boolean(data?.mode && data.mode !== "daily");
  const shownDate = data?.date ?? (filters.date || today);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[{ label: "Attendance", href: "/attendance" }]}
        title="Today"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="attendance-day" className="text-sm text-muted-foreground">
              Date
            </label>
            <input
              id="attendance-day"
              type="date"
              max={today}
              value={filters.date || today}
              onChange={(e) =>
                setFilters({ date: e.target.value && e.target.value !== today ? e.target.value : "" })
              }
              className="h-8 rounded-md border border-transparent bg-muted/70 px-2 text-sm focus:border-ring focus:outline-none"
            />
          </div>
        }
      />
      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto p-6">
        {error && (
          <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the day's registers.")}
          </div>
        )}

        <p className="text-sm text-muted-foreground">
          {loading ? (
            <span className="inline-block h-4 w-56 animate-pulse rounded bg-muted/50 align-middle" />
          ) : (
            <>
              <span className="font-medium text-foreground">
                {data.weekday}, {formatDate(shownDate)}
              </span>
              {data.term && data.academic_year && (
                <>
                  {" · "}
                  {data.term.name}, {data.academic_year.name}
                </>
              )}
            </>
          )}
        </p>

        {data?.closure ? (
          <div
            role="status"
            className="flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
          >
            <CalendarOff className="size-4 shrink-0" aria-hidden="true" />
            <span className="min-w-0">
              School closed: <span className="font-medium">{data.closure.name}</span>
              {data.closure.start_date === data.closure.end_date
                ? ` (${formatDate(data.closure.start_date)})`
                : ` (${formatDate(data.closure.start_date)} – ${formatDate(data.closure.end_date)})`}
              . No registers are taken.
            </span>
          </div>
        ) : (
          data &&
          !data.is_school_day && (
            <div
              role="status"
              className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
            >
              {data.why_not ?? "No registers are taken on this day."}
            </div>
          )
        )}

        <div
          className={cn(
            "grid grid-cols-1 gap-4 sm:grid-cols-2",
            lessonsOn ? "xl:grid-cols-6" : "xl:grid-cols-5",
          )}
        >
          <StatTile
            label="Classes taken"
            icon={ClipboardCheck}
            loading={loading}
            hint={data?.mode === "lesson" ? "Worked out from the first lessons" : undefined}
            tone={data && data.classes_taken < data.classes_total && data.is_school_day ? "warn" : "good"}
            value={
              <>
                {(data?.classes_taken ?? 0).toLocaleString()}
                <span className="text-base font-medium text-muted-foreground">
                  {" "}
                  of {(data?.classes_total ?? 0).toLocaleString()}
                </span>
              </>
            }
          />
          <StatTile label="Present" icon={UserCheck} tone="good" loading={loading} value={counts.present.toLocaleString()} />
          <StatTile label="Absent" icon={UserX} tone="warn" loading={loading} value={counts.absent.toLocaleString()} />
          <StatTile label="Late" icon={Clock} tone="info" loading={loading} value={counts.late.toLocaleString()} />
          <StatTile label="Excused" icon={FileCheck} loading={loading} value={counts.excused.toLocaleString()} />
          {lessonsOn && (
            <StatTile
              label="Lessons taken"
              icon={BookOpen}
              loading={loading}
              href={`/attendance/lessons${data?.date && data.date !== today ? `?date=${data.date}` : ""}`}
              tone={
                data && (data.lessons_taken ?? 0) < (data.lessons_total ?? 0) ? "warn" : "good"
              }
              value={
                <>
                  {(data?.lessons_taken ?? 0).toLocaleString()}
                  <span className="text-base font-medium text-muted-foreground">
                    {" "}
                    of {(data?.lessons_total ?? 0).toLocaleString()}
                  </span>
                </>
              }
            />
          )}
        </div>

        <Section title="Classes" aside={<CalendarCheck className="size-4 text-muted-foreground" aria-hidden="true" />}>
          <ListTable
            minWidth="min-w-[960px]"
            head={
              <>
                <Th>Grade</Th>
                <Th>Class</Th>
                <Th align="right">Students</Th>
                <Th align="center">Taken</Th>
                <Th align="right">Present</Th>
                <Th align="right">Absent</Th>
                <Th align="right">Late</Th>
                <Th align="right">Excused</Th>
                <Th>Taken by</Th>
                <Th>Taken at</Th>
                <Th>
                  <span className="sr-only">Action</span>
                </Th>
              </>
            }
          >
            {(data?.classes ?? []).map((c) => {
              const canAct = c.taken || data!.is_school_day;
              const label = c.taken ? "Open" : perms.canCreate ? "Take" : "View";
              return (
                <Tr key={c.class_id}>
                  <Td className="max-w-[10rem] truncate" title={c.grade_level}>
                    {c.grade_level}
                  </Td>
                  <Td className="max-w-[14rem] truncate font-medium" title={c.class_name}>
                    {c.class_name}
                  </Td>
                  <Td align="right" className="tabular-nums">
                    {c.student_count}
                  </Td>
                  <Td align="center">
                    {c.taken ? (
                      <span className="text-emerald-600" title="Register taken">
                        ✓<span className="sr-only">Taken</span>
                      </span>
                    ) : data?.closure ? (
                      <span className="text-muted-foreground" title="School closed: no register">
                        –<span className="sr-only">School closed</span>
                      </span>
                    ) : (
                      <span className="text-muted-foreground" title="Register not taken">
                        ✗<span className="sr-only">Not taken</span>
                      </span>
                    )}
                  </Td>
                  <Td align="right" className="tabular-nums">{c.counts.present}</Td>
                  <Td align="right" className="tabular-nums">{c.counts.absent}</Td>
                  <Td align="right" className="tabular-nums">{c.counts.late}</Td>
                  <Td align="right" className="tabular-nums">{c.counts.excused}</Td>
                  <Td className="max-w-[10rem] truncate" title={c.taken_by?.name}>
                    {c.taken_by?.name ?? <span className="text-muted-foreground">—</span>}
                  </Td>
                  <Td className="whitespace-nowrap">
                    {c.taken_at ? formatDateTime(c.taken_at) : <span className="text-muted-foreground">—</span>}
                  </Td>
                  <Td align="right">
                    {canAct ? (
                      <Link
                        href={takeHref(c.class_id, shownDate)}
                        className="font-medium text-primary underline-offset-2 hover:underline"
                        aria-label={`${label} the register of ${c.class_name}`}
                      >
                        {label}
                      </Link>
                    ) : null}
                  </Td>
                </Tr>
              );
            })}
            {(data?.classes.length ?? 0) === 0 && (
              <Tr>
                <Td colSpan={11} align="center">
                  <span className="text-muted-foreground">
                    {loading ? "Loading classes…" : "There are no classes in the current academic year."}
                  </span>
                </Td>
              </Tr>
            )}
          </ListTable>
        </Section>

        <Section title={`Absent and late (${data?.absences.length ?? 0})`}>
          <ListTable
            minWidth="min-w-[720px]"
            head={
              <>
                <Th>Student</Th>
                <Th>Class</Th>
                <Th>Status</Th>
                <Th align="right">Minutes late</Th>
                <Th>Reason</Th>
              </>
            }
          >
            {(data?.absences ?? []).map((a) => (
              <Tr key={`${a.register_id}-${a.student_id}`}>
                <Td className="max-w-[16rem] truncate" title={`${a.full_name} · ${a.student_number}`}>
                  <Link
                    href={`/school/students/${a.student_id}`}
                    className="text-primary underline-offset-2 hover:underline"
                  >
                    {a.full_name}
                  </Link>{" "}
                  <span className="font-mono text-xs text-muted-foreground">{a.student_number}</span>
                </Td>
                <Td className="max-w-[12rem] truncate" title={a.class_name}>
                  <Link
                    href={takeHref(a.class_id, shownDate)}
                    className="underline-offset-2 hover:underline"
                  >
                    {a.class_name}
                  </Link>
                </Td>
                <Td>
                  <StatusPill tone={ATTENDANCE_STATUS_TONE[a.status]}>
                    {ATTENDANCE_STATUS_LABELS[a.status]}
                  </StatusPill>
                </Td>
                <Td align="right" className="tabular-nums">
                  {a.minutes_late ?? <span className="text-muted-foreground">—</span>}
                </Td>
                <Td className="max-w-[20rem] truncate" title={a.reason ?? undefined}>
                  {a.reason ?? <span className="text-muted-foreground">—</span>}
                </Td>
              </Tr>
            ))}
            {(data?.absences.length ?? 0) === 0 && (
              <Tr>
                <Td colSpan={5} align="center">
                  <span className="text-muted-foreground">
                    {loading ? "Loading…" : "Nobody is marked absent or late on this day."}
                  </span>
                </Td>
              </Tr>
            )}
          </ListTable>
        </Section>
      </div>
    </div>
  );
}

export function AttendanceToday() {
  return (
    <PermissionGate appId="attendance" action="read" fallback={<AccessDenied />}>
      <TodayInner />
    </PermissionGate>
  );
}
