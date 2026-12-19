"use client";

/**
 * Lessons on the timetable that should have a register by now and have none:
 * past school days in term (and today's lessons that have ended), leaving out
 * closures and lessons with nobody to mark.
 *
 * The span (default the API's: Monday of this week to today), teacher, class,
 * search, sorted column and page are all in the URL (`useUrlFilters`). An
 * empty date in the URL means the API's default, which the inputs show. A
 * span longer than `MAX_UNMARKED_DAYS` or ending before it starts is refused
 * under the "To" field, here and by the server. Each row opens that lesson's
 * register to take it.
 *
 * No bulk delete here, unlike other lists: the rows are lessons that have no
 * register, so there is no record to delete. Taking the register (the row's
 * link) is what takes a lesson off this list.
 */

import { useMemo } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  FilterInput,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import {
  ATT_LIMITS,
  MAX_UNMARKED_DAYS,
  fetchUnmarkedLessons,
  lessonHref,
  periodTimes,
} from "@/lib/attendance";
import { todayIsoInZone } from "@/lib/format";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, fetchClassOptions, fetchTeacherOptions } from "@/lib/school";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = {
  q: "",
  date_from: "",
  date_to: "",
  teacher_id: "",
  class_id: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 50;

/** Days from `from` to `to`, both counted ("2026-12-14", "2026-12-14" → 1). */
export function spanDays(from: string, to: string): number {
  const ms = Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`);
  return Math.round(ms / 86_400_000) + 1;
}

/** The Monday of the week `iso` falls in, as the API works out its default. */
export function mondayOf(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`);
  const back = (d.getUTCDay() + 6) % 7; // Monday = 0
  d.setUTCDate(d.getUTCDate() - back);
  return d.toISOString().slice(0, 10);
}

/** What is wrong with a span, in the server's words, or null. */
export function spanProblem(from: string, to: string): string | null {
  if (!from || !to) return null;
  if (to < from) return "Date to must be on or after Date from.";
  if (spanDays(from, to) > MAX_UNMARKED_DAYS)
    return `Choose at most ${MAX_UNMARKED_DAYS} days at a time.`;
  return null;
}

function UnmarkedLessonsInner() {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { settings, formatDate } = useSettings();

  const today = todayIsoInZone(settings?.timezone || "UTC");
  // The API's default span, shown in the inputs while the URL has none.
  const fromValue = filters.date_from || mondayOf(today);
  const toValue = filters.date_to || today;
  const dateError = spanProblem(fromValue, toValue);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const currentYear = years?.find((y) => y.is_current) ?? null;
  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({
      academic_year_id: currentYear?.id ?? "",
      limit: 200,
    }),
    queryFn: () => fetchClassOptions({ academic_year_id: currentYear?.id, limit: 200 }),
    enabled: years !== undefined,
  });
  const { data: teachers } = useQuery({
    queryKey: queryKeys.school.teachers.options(),
    queryFn: fetchTeacherOptions,
  });

  const params = {
    q: filters.q.trim() || undefined,
    date_from: filters.date_from || undefined,
    date_to: filters.date_to || undefined,
    teacher_id: filters.teacher_id || undefined,
    class_id: filters.class_id || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.attendance.unmarkedLessons(params),
    queryFn: () => fetchUnmarkedLessons(params),
    enabled: !dateError,
  });
  const items = data?.items;
  const rows = items ?? [];
  const serverFields = fieldErrorsFrom(error);
  const toError = dateError ?? serverFields.date_to ?? null;
  const fromError = serverFields.date_from ?? null;
  // The dates' messages sit under their fields; anything else in the banner.
  const otherFields = Object.entries(serverFields)
    .filter(([field]) => field !== "date_to" && field !== "date_from")
    .map(([, message]) => message);
  const bannerError = error
    ? (formErrorFrom(error, "Couldn't load the unmarked lessons.") ?? (otherFields.join(" ") || null))
    : null;

  const classOptions = useMemo(() => {
    const opts = [
      { value: "", label: "All classes" },
      ...(classes ?? []).map((c) => ({ value: c.id, label: c.name })),
    ];
    // A link can name a class of another year: keep it pickable by name.
    if (filters.class_id && !opts.some((o) => o.value === filters.class_id)) {
      const name = items?.find((r) => r.class_id === filters.class_id)?.class_name;
      if (name) opts.push({ value: filters.class_id, label: name });
    }
    return opts;
  }, [classes, filters.class_id, items]);
  const teacherOptions = useMemo(
    () => [
      { value: "", label: "All teachers" },
      ...(teachers ?? []).map((t) => ({ value: t.id, label: t.name })),
    ],
    [teachers],
  );

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => setFilters(patch);
  const onSort = (field: string) => changeFilters({ ...nextSort(sortState, field), page: 1 });

  const filtered = Boolean(filters.q || filters.teacher_id || filters.class_id);
  const span = data
    ? `${formatDate(data.date_from)} – ${formatDate(data.date_to)}`
    : `${formatDate(fromValue)} – ${formatDate(toValue)}`;

  return (
    <ListPage
      title="Unmarked lessons"
      crumbs={[{ label: "Attendance", href: "/attendance" }]}
      filters={
        <>
          <FilterInput
            type="search"
            placeholder="Search class, subject, teacher…"
            aria-label="Search unmarked lessons"
            maxLength={ATT_LIMITS.search}
            value={filters.q}
            onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
          />
          <div className="flex flex-col gap-0.5">
            <label className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
              From
              <FilterInput
                type="date"
                aria-label="Date from"
                aria-invalid={fromError ? true : undefined}
                className="sm:w-40"
                max={today}
                value={fromValue}
                onChange={(e) => changeFilters({ date_from: e.target.value, page: 1 })}
              />
            </label>
            {fromError && <p className="text-xs text-destructive">{fromError}</p>}
          </div>
          <div className="flex flex-col gap-0.5">
            <label className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
              To
              <FilterInput
                type="date"
                aria-label="Date to"
                aria-invalid={toError ? true : undefined}
                aria-describedby={toError ? "unmarked-to-error" : undefined}
                className="sm:w-40"
                min={fromValue}
                max={today}
                value={toValue}
                onChange={(e) => changeFilters({ date_to: e.target.value, page: 1 })}
              />
            </label>
            {toError && (
              <p id="unmarked-to-error" className="text-xs text-destructive">
                {toError}
              </p>
            )}
          </div>
          <SearchableSelect
            className="sm:w-52"
            value={filters.teacher_id}
            onChange={(id) => changeFilters({ teacher_id: id, page: 1 })}
            options={teacherOptions}
            placeholder="All teachers"
            searchPlaceholder="Search teachers…"
          />
          <SearchableSelect
            className="sm:w-52"
            value={filters.class_id}
            onChange={(id) => changeFilters({ class_id: id, page: 1 })}
            options={classOptions}
            placeholder="All classes"
            searchPlaceholder="Search classes…"
          />
        </>
      }
      footer={
        data ? (
          <Pager
            page={data.page}
            pages={data.pages}
            size={data.size}
            total={data.total}
            onPage={(page) => changeFilters({ page })}
            busy={isFetching}
            noun="unmarked lessons"
          />
        ) : undefined
      }
      scrollKey={filters.page}
    >
      {bannerError && (
        <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
          {bannerError}
        </div>
      )}
      {data && !dateError && (
        <p role="status" className="border-b border-border px-6 py-2.5 text-sm text-muted-foreground">
          <span className="font-medium tabular-nums text-foreground">
            {data.unmarked_total} of {data.expected}
          </span>{" "}
          {data.expected === 1 ? "lesson" : "lessons"}
          {` ${data.unmarked_total === 1 ? "has" : "have"} no register, ${span}.`}
          {filtered && ` ${data.total} match these filters.`}
        </p>
      )}

      <ListTable
        minWidth="min-w-[900px]"
        head={
          <>
            <SortableTh field="date" state={sortState} onSort={onSort}>
              Date
            </SortableTh>
            <SortableTh field="class" state={sortState} onSort={onSort}>
              Class
            </SortableTh>
            <SortableTh field="period" state={sortState} onSort={onSort}>
              Period
            </SortableTh>
            <SortableTh field="subject" state={sortState} onSort={onSort}>
              Subject
            </SortableTh>
            <SortableTh field="teacher" state={sortState} onSort={onSort}>
              Teacher
            </SortableTh>
            <Th>
              <span className="sr-only">Actions</span>
            </Th>
          </>
        }
      >
        {rows.map((r) => {
          const href = lessonHref(r.class_id, r.period.id, r.date);
          return (
            <Tr key={`${r.date}-${r.class_id}-${r.period.id}`} onClick={() => router.push(href)}>
              <Td className="whitespace-nowrap">
                {formatDate(r.date)}
                <span className="ml-1.5 text-xs text-muted-foreground">{r.weekday}</span>
              </Td>
              <Td className="max-w-[14rem] truncate" title={r.class_name}>
                {r.class_name}
              </Td>
              <Td className="whitespace-nowrap">
                <span className="inline-block max-w-[10rem] truncate align-bottom" title={r.period.name}>
                  {r.period.name}
                </span>
                <span className="ml-1.5 text-xs tabular-nums text-muted-foreground">
                  {periodTimes(r.period)}
                </span>
              </Td>
              <Td className="max-w-[14rem] truncate" title={r.subject}>
                {r.subject}
              </Td>
              <Td className="max-w-[12rem] truncate" title={r.teacher?.name}>
                {r.teacher?.name ?? <span className="text-muted-foreground">No teacher</span>}
              </Td>
              <Td align="right" className="whitespace-nowrap">
                <Link
                  href={href}
                  onClick={(e) => e.stopPropagation()}
                  className="text-[13px] text-primary underline-offset-2 hover:underline"
                  aria-label={`Take the register of ${r.class_name}, ${r.subject}, ${r.period.name} on ${formatDate(r.date)}`}
                >
                  Take register
                </Link>
              </Td>
            </Tr>
          );
        })}
        {rows.length === 0 && (
          <Tr>
            <Td colSpan={6} align="center">
              <span className="text-muted-foreground">
                {toError
                  ? toError
                  : data === undefined
                    ? error
                      ? "Couldn't load the unmarked lessons."
                      : "Loading lessons…"
                    : filtered
                      ? "No unmarked lessons match these filters."
                      : data.expected === 0
                        ? `No lessons were due a register, ${span}.`
                        : `Every lesson has a register, ${span}.`}
              </span>
            </Td>
          </Tr>
        )}
      </ListTable>
    </ListPage>
  );
}

export function UnmarkedLessonsContent() {
  return (
    <PermissionGate appId="attendance" action="read" fallback={<AccessDenied />}>
      <UnmarkedLessonsInner />
    </PermissionGate>
  );
}
