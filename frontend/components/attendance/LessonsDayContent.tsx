"use client";

/**
 * The lessons of a day (Phase 13): every class's lessons on the timetable,
 * taken or not, with a row per lesson that opens its register.
 *
 * Date, "Mine"/"All", class, taken or not, search and the sorted column are
 * in the URL. "Mine" (the lessons the signed-in user teaches) is the default
 * for anyone who teaches; everyone else sees all. The server filters, sorts
 * and pages the day (a day is a few hundred lessons at most).
 */

import { useMemo } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  EmptyState,
  FilterInput,
  FilterSelect,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  ATT_LIMITS,
  fetchDayLessons,
  lessonHref,
  periodTimes,
  type DayLesson,
} from "@/lib/attendance";
import { todayIsoInZone } from "@/lib/format";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, fetchClassOptions } from "@/lib/school";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

/** `scope`: "" = the default ("mine" for a teacher, else all), "mine", "all".
 *  `taken`: "" = both, "yes", "no". */
const FILTER_DEFAULTS = {
  date: "",
  scope: "",
  class_id: "",
  taken: "",
  q: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 50;

/** "24 present · 2 absent · 1 late" for a taken lesson. */
export function marksText(l: DayLesson): string {
  const c = l.counts;
  const parts = [`${c.present} present`];
  if (c.absent) parts.push(`${c.absent} absent`);
  if (c.late) parts.push(`${c.late} late`);
  if (c.excused) parts.push(`${c.excused} excused`);
  return parts.join(" · ");
}

function LessonsDayInner() {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { settings, formatDate, formatDateTime } = useSettings();
  const perms = useAppPermissions("attendance");
  const today = todayIsoInZone(settings.timezone);
  const day = filters.date || today;

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const currentYear = years?.find((y) => y.is_current) ?? null;
  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({ academic_year_id: currentYear?.id ?? "" }),
    queryFn: () => fetchClassOptions({ academic_year_id: currentYear?.id, limit: 200 }),
    enabled: Boolean(currentYear),
  });
  const classOptions = useMemo(
    () => [
      { value: "", label: "All classes" },
      ...(classes ?? []).map((c) => ({ value: c.id, label: c.name })),
    ],
    [classes],
  );

  // The first answer says whether the user teaches; until then ask for all.
  const { data: probe } = useQuery({
    queryKey: queryKeys.attendance.lessons({ date: day, probe: true }),
    queryFn: () => fetchDayLessons({ date: day, size: 1 }),
    enabled: filters.scope === "",
  });
  const mine =
    filters.scope === "mine" || (filters.scope === "" && Boolean(probe?.has_mine));
  const ready = filters.scope !== "" || probe !== undefined;

  const params = {
    date: filters.date || undefined,
    mine: mine || undefined,
    class_id: filters.class_id || undefined,
    taken: filters.taken === "" ? undefined : filters.taken === "yes",
    q: filters.q.trim() || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };
  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.attendance.lessons(params),
    queryFn: () => fetchDayLessons(params),
    enabled: ready,
  });
  const rows = data?.items ?? [];
  const filtered =
    mine || Boolean(filters.class_id) || filters.taken !== "" || Boolean(filters.q.trim());

  const change = (patch: Partial<typeof FILTER_DEFAULTS>) =>
    setFilters({ page: 1, ...patch });
  const onSort = (field: string) => change(nextSort(sortState, field));

  if (data && data.mode === "daily") {
    return (
      <ListPage title="Lessons" crumbs={[{ label: "Attendance", href: "/attendance" }]}>
        <EmptyState
          title="This school takes the register once a day."
          hint={
            perms.has("configure") ? (
              <>
                Lesson registers are switched on in{" "}
                <Link
                  href="/attendance/config/settings"
                  className="font-medium text-primary underline-offset-2 hover:underline"
                >
                  Attendance settings
                </Link>
                .
              </>
            ) : (
              "An Attendance Manager can switch on lesson registers."
            )
          }
        />
      </ListPage>
    );
  }

  return (
    <ListPage
      title="Lessons"
      crumbs={[{ label: "Attendance", href: "/attendance" }]}
      status={
        data && data.is_school_day ? (
          <StatusPill tone={data.lessons_taken === data.lessons_total ? "good" : "neutral"}>
            {data.lessons_taken} of {data.lessons_total} taken
          </StatusPill>
        ) : undefined
      }
      filters={
        <>
          <label className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
            Date
            <FilterInput
              type="date"
              aria-label="Date"
              className="sm:w-40"
              max={today}
              value={day}
              onChange={(e) =>
                change({ date: e.target.value && e.target.value !== today ? e.target.value : "" })
              }
            />
          </label>
          <FilterSelect
            aria-label="Whose lessons"
            className="sm:w-36"
            value={mine ? "mine" : "all"}
            onChange={(e) => change({ scope: e.target.value })}
          >
            {(probe?.has_mine || data?.has_mine || filters.scope === "mine") && (
              <option value="mine">My lessons</option>
            )}
            <option value="all">All lessons</option>
          </FilterSelect>
          <SearchableSelect
            className="sm:w-52"
            value={filters.class_id}
            onChange={(id) => change({ class_id: id })}
            options={classOptions}
            placeholder="All classes"
            searchPlaceholder="Search classes…"
          />
          <FilterSelect
            aria-label="Taken or not"
            className="sm:w-36"
            value={filters.taken}
            onChange={(e) => change({ taken: e.target.value })}
          >
            <option value="">Taken or not</option>
            <option value="no">Not taken</option>
            <option value="yes">Taken</option>
          </FilterSelect>
          <FilterInput
            type="search"
            placeholder="Search class, subject or teacher…"
            aria-label="Search lessons by class, subject or teacher"
            maxLength={ATT_LIMITS.search}
            value={filters.q}
            onChange={(e) => change({ q: e.target.value })}
          />
        </>
      }
      footer={
        data && data.total > 0 ? (
          <Pager
            page={data.page}
            pages={data.pages}
            size={data.size}
            total={data.total}
            onPage={(page) => setFilters({ page })}
            busy={isFetching}
            noun="lessons"
          />
        ) : undefined
      }
      scrollKey={filters.page}
    >
      {error && (
        <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the lessons.")}
        </div>
      )}
      {data && !data.is_school_day && (
        <div
          role="status"
          className="border-b border-amber-500/30 bg-amber-500/5 px-6 py-3 text-sm text-amber-800 dark:text-amber-300"
        >
          {data.weekday}, {formatDate(data.date)}: {data.why_not ?? "No registers can be taken."}
        </div>
      )}
      <ListTable
        minWidth="min-w-[1050px]"
        head={
          <>
            <SortableTh field="period" state={sortState} onSort={onSort}>
              Period
            </SortableTh>
            <SortableTh field="class" state={sortState} onSort={onSort}>
              Class
            </SortableTh>
            <SortableTh field="subject" state={sortState} onSort={onSort}>
              Subject
            </SortableTh>
            <SortableTh field="teacher" state={sortState} onSort={onSort}>
              Teacher
            </SortableTh>
            <Th>Room</Th>
            <SortableTh field="taken" state={sortState} onSort={onSort}>
              Register
            </SortableTh>
            <Th>Taken by</Th>
          </>
        }
      >
        {rows.map((l) => (
          <Tr
            key={`${l.class_id}-${l.period.id}`}
            onClick={() => router.push(lessonHref(l.class_id, l.period.id, day))}
          >
            <Td className="whitespace-nowrap">
              <span className="font-medium text-foreground">{l.period.name}</span>{" "}
              <span className="text-xs text-muted-foreground">{periodTimes(l.period)}</span>
            </Td>
            <Td className="max-w-[12rem] truncate" title={l.class_name}>
              {l.class_name}
            </Td>
            <Td className="max-w-[12rem] truncate" title={l.subject}>
              {l.subject}
            </Td>
            <Td className="max-w-[12rem] truncate" title={l.teacher?.name}>
              {l.teacher?.name ?? <span className="text-muted-foreground">—</span>}
              {l.mine && <span className="ml-1.5 text-xs text-muted-foreground">· you</span>}
            </Td>
            <Td className="max-w-[8rem] truncate" title={l.room ?? undefined}>
              {l.room ?? <span className="text-muted-foreground">—</span>}
            </Td>
            <Td className="whitespace-nowrap">
              {l.taken ? (
                <span className="flex items-center gap-2">
                  <StatusPill tone="good">Taken</StatusPill>
                  <span className="text-xs text-muted-foreground">{marksText(l)}</span>
                </span>
              ) : (
                <StatusPill tone="neutral">Not taken</StatusPill>
              )}
            </Td>
            <Td className="max-w-[14rem] truncate" title={l.taken_by?.name}>
              {l.taken && l.taken_at ? (
                `${l.taken_by?.name ?? "Someone"}, ${formatDateTime(l.taken_at)}`
              ) : (
                <span className="text-muted-foreground">—</span>
              )}
            </Td>
          </Tr>
        ))}
        {rows.length === 0 && (
          <Tr>
            <Td colSpan={7} align="center">
              <span className="text-muted-foreground">
                {data === undefined
                  ? "Loading lessons…"
                  : !data.is_school_day
                    ? "No lessons: registers can't be taken on this day."
                    : filtered
                      ? "No lessons match these filters."
                      : "There are no lessons on the timetable on this day."}
              </span>
            </Td>
          </Tr>
        )}
      </ListTable>
    </ListPage>
  );
}

export function LessonsDayContent() {
  return (
    <PermissionGate appId="attendance" action="read" fallback={<AccessDenied />}>
      <LessonsDayInner />
    </PermissionGate>
  );
}
