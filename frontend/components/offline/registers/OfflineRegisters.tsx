"use client";

/**
 * Registers on this device: the downloaded classes for one day, and where
 * each one's register stands — taken (downloaded with the register),
 * saved on this device and waiting to be sent, sent back for the person to
 * settle, or not taken. Everything is read from the device; nothing here
 * calls the server.
 *
 * The day is in the URL (`?date=`, empty = today in the school's time zone)
 * and can go back as far as the registers this device downloaded, and
 * forward to today (or to the last day the download covers).
 *
 * When the school takes registers by lesson (or both ways), the day's
 * lessons of those classes are listed too, each opening its own register
 * (`?class=` narrows them to one class; only the person's own lessons by
 * default when they may take no others). By lesson, the day's register is
 * worked out on the server and isn't taken here.
 */

import Link from "next/link";

import { FilterCheck, ListTable, PageHeader, StatusPill, Td, Th, Tr } from "@/components/erp";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useSettings } from "@/context/settings-context";
import { periodTimes } from "@/lib/attendance";
import {
  NEEDS_ATTENTION,
  OUTBOX_STATE_LABELS,
  lessonEntryId,
  registerEntryId,
  type OutboxSummary,
} from "@/lib/offline/outbox";
import {
  BY_LESSON,
  ONLY_OWN_LESSONS,
  WEEKDAY_LABELS,
  attendanceMode,
  dayProblem,
  isMyLesson,
  lessonNotMine,
  lessonProblem,
  lessonRoster,
  lessonsOn,
  registerWindow,
  rosterOn,
  termOn,
  todayIn,
  weekdayOf,
  windowProblem,
  type DayLesson,
} from "@/lib/offline/roster";
import type {
  AttendanceBundle,
  OfflineClass,
  OfflineLessonRegister,
  OfflineRegister,
  SchoolBundle,
} from "@/lib/offline/types";
import { useOfflineBundle } from "@/lib/offline/use-bundle";
import { useOfflineState } from "@/lib/offline/use-offline";
import { useUrlFilters } from "@/lib/use-url-filters";

import {
  DeviceLoading,
  DeviceNotice,
  DeviceReadError,
  NothingDownloaded,
  byMineThenName,
  lessonTakeHref,
  takeHref,
} from "@/components/offline/school/common";

/** `lessons`: "mine", "all", or empty for the person's usual view. */
const FILTER_DEFAULTS = { date: "", class: "", lessons: "" };
const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** The downloaded classes registers can be taken for, mine first. */
export function registerClasses(school: SchoolBundle, attendance: AttendanceBundle): OfflineClass[] {
  const ids = new Set(attendance.class_ids);
  return school.classes.filter((c) => ids.has(c.id)).sort(byMineThenName);
}

function countsText(register: OfflineRegister | OfflineLessonRegister): string {
  const n = { present: 0, absent: 0, late: 0, excused: 0 };
  for (const l of register.lines) n[l.status] += 1;
  return `${n.present} present, ${n.absent} absent, ${n.late} late, ${n.excused} excused`;
}

function permissionNote(attendance: AttendanceBundle): string | null {
  if (attendance.can_create && attendance.can_update) return null;
  if (attendance.can_create) return "You can take new registers here but not correct saved ones.";
  if (attendance.can_update) return "You can correct saved registers here but not take new ones.";
  return "You can view registers here but not take or correct them.";
}

function RegistersBoard({ school, attendance }: { school: SchoolBundle; attendance: AttendanceBundle }) {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { formatDate, formatDateTime } = useSettings();
  const offline = useOfflineState();

  const today = todayIn(school.time_zone);
  const range = registerWindow(school, attendance, today);
  const day = DAY.test(filters.date) ? filters.date : today;
  const problem = dayProblem(school, day, today, formatDate) ?? windowProblem(range, day, formatDate);
  const term = termOn(school, day);

  const mode = attendanceMode(attendance);
  const classes = registerClasses(school, attendance);
  const queued = new Map(
    offline.outbox
      .filter((e) => e.kind === "register" || e.kind === "lesson")
      .map((e) => [e.id, e] as const),
  );
  const taken = new Map(
    attendance.registers.filter((r) => r.date === day).map((r) => [r.class_id, r] as const),
  );
  const classIds = new Set(classes.map((c) => c.id));
  // By period through the day, then the classes as listed above.
  const dayLessons =
    mode === "daily"
      ? []
      : classes
          .flatMap((c, index) => lessonsOn(school, attendance, c.id, day, today).map((l) => ({ l, index })))
          .sort(
            (x, y) =>
              (x.l.period?.sequence ?? Number.MAX_SAFE_INTEGER) -
                (y.l.period?.sequence ?? Number.MAX_SAFE_INTEGER) || x.index - y.index,
          )
          .map(({ l }) => l);
  const listedLessons = new Set(dayLessons.map((l) => lessonEntryId(l.classId, day, l.periodId)));
  const otherDays = offline.outbox
    .filter(
      (e) =>
        (e.kind === "register" || e.kind === "lesson") &&
        classIds.has(e.classId) &&
        (e.date !== day || (e.kind === "lesson" && !listedLessons.has(e.id))),
    )
    .sort(
      (a, b) =>
        (b.date ?? "").localeCompare(a.date ?? "") ||
        a.className.localeCompare(b.className) ||
        (a.periodName ?? "").localeCompare(b.periodName ?? ""),
    );
  const note = permissionNote(attendance);

  return (
    <div className="space-y-5 p-6">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <div className="flex flex-col gap-1">
          <label htmlFor="offline-register-day" className="text-[13px] text-foreground">
            Date
          </label>
          <input
            id="offline-register-day"
            type="date"
            min={range.from}
            max={range.to}
            value={day}
            onChange={(e) =>
              setFilters({ date: e.target.value && e.target.value !== today ? e.target.value : "" })
            }
            className="h-9 rounded-md border border-transparent bg-muted/70 px-3 text-sm focus:border-ring focus:outline-none"
          />
        </div>
        <p className="pb-2 text-sm">
          <span className="font-medium text-foreground">
            {WEEKDAY_LABELS[weekdayOf(day)]}, {formatDate(day)}
          </span>
          {term && <span className="text-muted-foreground"> · {term.name}</span>}
        </p>
      </div>

      <p className="text-sm text-muted-foreground">
        Registers taken here are saved on this device and sent automatically when you&apos;re
        connected. This device has registers from {formatDate(range.from)}; it last downloaded
        them on {formatDateTime(attendance.generated_at)}.
      </p>

      {problem && (
        <div
          role="status"
          data-testid="day-problem"
          className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
        >
          {problem}
        </div>
      )}
      {note && <p className="text-sm text-muted-foreground">{note}</p>}
      {mode === "lesson" && (
        <p data-testid="by-lesson" className="text-sm text-muted-foreground">
          {`${BY_LESSON} Take each lesson's register below.`}
        </p>
      )}

      <section className="rounded-xl border border-border bg-card">
        <h2 className="border-b border-border px-5 py-3 text-sm font-semibold text-foreground">
          Classes ({classes.length})
        </h2>
        <div className="overflow-x-auto">
          <ListTable
            minWidth="min-w-[760px]"
            head={
              <>
                <Th>Class</Th>
                <Th>Grade</Th>
                <Th align="right">Students</Th>
                <Th>Register</Th>
                <Th>
                  <span className="sr-only">Action</span>
                </Th>
              </>
            }
          >
            {classes.map((c) => {
              const entry = queued.get(registerEntryId(c.id, day));
              const register = taken.get(c.id) ?? null;
              return (
                <ClassRow
                  key={c.id}
                  cls={c}
                  students={rosterOn(school, c.id, day).length}
                  entry={entry}
                  register={register}
                  href={takeHref(c.id, day)}
                  canAct={
                    !problem &&
                    mode !== "lesson" &&
                    (register ? attendance.can_update : attendance.can_create)
                  }
                  why={mode === "lesson" ? BY_LESSON : undefined}
                  formatDateTime={formatDateTime}
                />
              );
            })}
            {classes.length === 0 && (
              <Tr>
                <Td colSpan={5} align="center">
                  <span className="text-muted-foreground">
                    No classes&apos; registers were downloaded to this device.
                  </span>
                </Td>
              </Tr>
            )}
          </ListTable>
        </div>
      </section>

      {mode !== "daily" && (
        <LessonsSection
          school={school}
          attendance={attendance}
          classes={classes}
          lessons={dayLessons}
          day={day}
          dayBlocked={problem !== null}
          queued={queued}
          classFilter={classIds.has(filters.class) ? filters.class : ""}
          who={filters.lessons}
          onFilter={(patch) => setFilters(patch)}
        />
      )}

      {otherDays.length > 0 && (
        <section className="rounded-xl border border-border bg-card">
          <h2 className="border-b border-border px-5 py-3 text-sm font-semibold text-foreground">
            Saved on this device for other days ({otherDays.length})
          </h2>
          <div className="overflow-x-auto">
            <ListTable
              minWidth="min-w-[560px]"
              head={
                <>
                  <Th>Class</Th>
                  <Th>Date</Th>
                  <Th>State</Th>
                  <Th>
                    <span className="sr-only">Action</span>
                  </Th>
                </>
              }
            >
              {otherDays.map((e) => (
                <Tr key={e.id}>
                  <Td className="max-w-[14rem]">
                    <span className="block truncate font-medium" title={e.className}>
                      {e.className}
                    </span>
                    {e.kind === "lesson" && (
                      <span
                        className="block truncate text-xs text-muted-foreground"
                        title={`${e.subject ?? ""}, ${e.periodName ?? ""}`}
                      >
                        {[e.subject, e.periodName].filter(Boolean).join(", ")}
                      </span>
                    )}
                  </Td>
                  <Td className="whitespace-nowrap">{e.date ? formatDate(e.date) : "—"}</Td>
                  <Td>
                    <StatusPill tone={NEEDS_ATTENTION.has(e.state) ? "warn" : "info"}>
                      {OUTBOX_STATE_LABELS[e.state]}
                    </StatusPill>
                  </Td>
                  <Td align="right">
                    <Link
                      href={
                        e.kind === "lesson" && e.periodId
                          ? lessonTakeHref(e.classId, e.periodId, e.date ?? day)
                          : takeHref(e.classId, e.date ?? day)
                      }
                      className="font-medium text-primary underline-offset-2 hover:underline"
                      aria-label={
                        e.kind === "lesson"
                          ? `Open the register of ${e.subject ?? "the lesson"}, ${e.periodName ?? ""} in ${e.className} for ${e.date ? formatDate(e.date) : ""}`
                          : `Open the register of ${e.className} for ${e.date ? formatDate(e.date) : ""}`
                      }
                    >
                      {NEEDS_ATTENTION.has(e.state) ? "Settle" : "Open"}
                    </Link>
                  </Td>
                </Tr>
              ))}
            </ListTable>
          </div>
        </section>
      )}
    </div>
  );
}

function ClassRow({
  cls,
  students,
  entry,
  register,
  href,
  canAct,
  why,
  formatDateTime,
}: {
  cls: OfflineClass;
  students: number;
  entry: OutboxSummary | undefined;
  register: OfflineRegister | null;
  href: string;
  canAct: boolean;
  /** Why it can only be viewed, when that isn't the day or the access. */
  why?: string;
  formatDateTime: (iso: string) => string;
}) {
  const attention = entry ? NEEDS_ATTENTION.has(entry.state) : false;
  let pill: React.ReactNode;
  let detail: React.ReactNode = null;
  if (entry && attention) {
    pill = <StatusPill tone="warn">Needs attention</StatusPill>;
    detail = OUTBOX_STATE_LABELS[entry.state];
  } else if (entry) {
    pill = <StatusPill tone="info">Saved on this device</StatusPill>;
    detail = `${OUTBOX_STATE_LABELS[entry.state]} · saved ${formatDateTime(entry.updatedAt)}`;
  } else if (register) {
    pill = <StatusPill tone="good">Taken</StatusPill>;
    detail = (
      <>
        {countsText(register)}
        {register.taken_at && (
          <>
            {" · "}
            {register.taken_by ?? "Someone"}, {formatDateTime(register.taken_at)}
          </>
        )}
      </>
    );
  } else {
    pill = <StatusPill tone="neutral">Not taken</StatusPill>;
  }
  const label = attention
    ? "Settle"
    : entry
      ? "Open"
      : canAct
        ? register
          ? "Correct"
          : "Take"
        : "View";

  return (
    <Tr data-testid={`class-${cls.id}`}>
      <Td className="max-w-[16rem]">
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate font-medium" title={cls.name}>
            {cls.name}
          </span>
          {cls.mine && <StatusPill tone="info">Mine</StatusPill>}
        </span>
      </Td>
      <Td className="max-w-[10rem] truncate" title={cls.grade_level ?? undefined}>
        {cls.grade_level ?? <span className="text-muted-foreground">—</span>}
      </Td>
      <Td align="right" className="tabular-nums">
        {students}
      </Td>
      <Td className="max-w-[24rem]">
        <span className="flex flex-col gap-0.5">
          <span>{pill}</span>
          {detail && (
            <span className="truncate text-xs text-muted-foreground" title={typeof detail === "string" ? detail : undefined}>
              {detail}
            </span>
          )}
        </span>
      </Td>
      <Td align="right">
        <Link
          href={href}
          className="font-medium text-primary underline-offset-2 hover:underline"
          aria-label={`${label} the register of ${cls.name}`}
          title={label === "View" ? why : undefined}
        >
          {label}
        </Link>
      </Td>
    </Tr>
  );
}

function registerState(
  entry: OutboxSummary | undefined,
  register: OfflineRegister | OfflineLessonRegister | null,
  formatDateTime: (iso: string) => string,
): { pill: React.ReactNode; detail: React.ReactNode; attention: boolean } {
  const attention = entry ? NEEDS_ATTENTION.has(entry.state) : false;
  if (entry && attention) {
    return {
      pill: <StatusPill tone="warn">Needs attention</StatusPill>,
      detail: OUTBOX_STATE_LABELS[entry.state],
      attention,
    };
  }
  if (entry) {
    return {
      pill: <StatusPill tone="info">Saved on this device</StatusPill>,
      detail: `${OUTBOX_STATE_LABELS[entry.state]} · saved ${formatDateTime(entry.updatedAt)}`,
      attention,
    };
  }
  if (register) {
    return {
      pill: <StatusPill tone="good">Taken</StatusPill>,
      detail: (
        <>
          {countsText(register)}
          {register.taken_at && (
            <>
              {" · "}
              {register.taken_by ?? "Someone"}, {formatDateTime(register.taken_at)}
            </>
          )}
        </>
      ),
      attention,
    };
  }
  return { pill: <StatusPill tone="neutral">Not taken</StatusPill>, detail: null, attention };
}

function LessonsSection({
  school,
  attendance,
  classes,
  lessons,
  day,
  dayBlocked,
  queued,
  classFilter,
  who,
  onFilter,
}: {
  school: SchoolBundle;
  attendance: AttendanceBundle;
  classes: OfflineClass[];
  lessons: DayLesson[];
  day: string;
  /** No register can be taken that day on this device (said above). */
  dayBlocked: boolean;
  queued: Map<string, OutboxSummary>;
  classFilter: string;
  who: string;
  onFilter: (patch: { class?: string; lessons?: string }) => void;
}) {
  const { formatDate, formatDateTime } = useSettings();
  const hasMine = (attendance.teacher_ids ?? []).length > 0;
  // Someone who may take only their own lessons sees those first.
  const usual = hasMine && !attendance.any_lesson ? "mine" : "all";
  const mineOnly = hasMine && (who === "mine" || who === "all" ? who : usual) === "mine";
  const names = new Map(classes.map((c) => [c.id, c.name]));
  const rows = lessons.filter(
    (l) =>
      (!classFilter || l.classId === classFilter) &&
      (!mineOnly || isMyLesson(attendance, l.teacherId)),
  );
  const takenCount = rows.filter(
    (l) => l.register || queued.has(lessonEntryId(l.classId, day, l.periodId)),
  ).length;

  return (
    <section className="rounded-xl border border-border bg-card" data-testid="lessons">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border px-5 py-3">
        <h2 className="text-sm font-semibold text-foreground">
          Lessons ({rows.length})
          {rows.length > 0 && (
            <span className="ml-2 font-normal text-muted-foreground">
              {takenCount} of {rows.length} taken or saved here
            </span>
          )}
        </h2>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <div className="w-full sm:w-52">
            <SearchableSelect
              id="offline-lessons-class"
              value={classFilter}
              onChange={(v) => onFilter({ class: v })}
              options={[
                { value: "", label: "All classes" },
                ...classes.map((c) => ({ value: c.id, label: c.name })),
              ]}
              placeholder="All classes"
              searchPlaceholder="Search classes…"
            />
          </div>
          {hasMine && (
            <FilterCheck
              label="Only my lessons"
              checked={mineOnly}
              onChange={(checked) => {
                const next = checked ? "mine" : "all";
                onFilter({ lessons: next === usual ? "" : next });
              }}
            />
          )}
        </div>
      </div>
      {!attendance.any_lesson && (
        <p className="border-b border-border px-5 py-2 text-sm text-muted-foreground">
          {ONLY_OWN_LESSONS} The others can be opened to look at.
        </p>
      )}
      <div className="overflow-x-auto">
        <ListTable
          minWidth="min-w-[860px]"
          head={
            <>
              <Th>Period</Th>
              <Th>Class</Th>
              <Th>Subject</Th>
              <Th>Teacher</Th>
              <Th>Register</Th>
              <Th>
                <span className="sr-only">Action</span>
              </Th>
            </>
          }
        >
          {rows.map((l) => {
            const className = names.get(l.classId) ?? "";
            const entry = queued.get(lessonEntryId(l.classId, day, l.periodId));
            const students = lessonRoster(school, l.classId, day, l).length;
            const notMine = lessonNotMine(attendance, l.teacherId);
            const blocked =
              dayBlocked || lessonProblem(attendance, l, className, students, formatDate) !== null;
            const verb = l.register ? attendance.can_update : attendance.can_create;
            const canAct = !blocked && verb && !notMine;
            const state = registerState(entry, l.register, formatDateTime);
            const label = state.attention
              ? "Settle"
              : entry
                ? "Open"
                : canAct
                  ? l.register
                    ? "Correct"
                    : "Take"
                  : "View";
            const periodName = l.period?.name ?? "A period no longer in use";
            const mine = isMyLesson(attendance, l.teacherId);
            return (
              <Tr key={`${l.classId}-${l.periodId}`} data-testid={`lesson-${l.classId}-${l.periodId}`}>
                <Td className="max-w-[10rem]">
                  <span className="block truncate font-medium" title={periodName}>
                    {periodName}
                  </span>
                  {l.period && (
                    <span className="block text-xs tabular-nums text-muted-foreground">
                      {periodTimes(l.period)}
                    </span>
                  )}
                </Td>
                <Td className="max-w-[12rem] truncate" title={className}>
                  {className}
                </Td>
                <Td className="max-w-[14rem]">
                  <span className="flex min-w-0 items-center gap-2">
                    <span className="truncate" title={l.subject}>
                      {l.subject || <span className="text-muted-foreground">—</span>}
                    </span>
                    {l.isElective && <StatusPill tone="neutral">Elective</StatusPill>}
                  </span>
                  {!l.onTimetable && (
                    <span className="block text-xs text-muted-foreground">No longer on the timetable</span>
                  )}
                </Td>
                <Td className="max-w-[12rem]">
                  <span className="flex min-w-0 items-center gap-2">
                    {l.teacher ? (
                      <span className="truncate" title={l.teacher}>
                        {l.teacher}
                      </span>
                    ) : (
                      !mine && <span className="text-muted-foreground">—</span>
                    )}
                    {mine && <StatusPill tone="info">Mine</StatusPill>}
                  </span>
                </Td>
                <Td className="max-w-[22rem]">
                  <span className="flex flex-col gap-0.5">
                    <span>{state.pill}</span>
                    {state.detail && (
                      <span
                        className="truncate text-xs text-muted-foreground"
                        title={typeof state.detail === "string" ? state.detail : undefined}
                      >
                        {state.detail}
                      </span>
                    )}
                  </span>
                </Td>
                <Td align="right">
                  <Link
                    href={lessonTakeHref(l.classId, l.periodId, day)}
                    className="font-medium text-primary underline-offset-2 hover:underline"
                    aria-label={`${label} the register of ${l.subject || "the lesson"}, ${periodName} in ${className}`}
                    title={label === "View" && !blocked && verb ? (notMine ?? undefined) : undefined}
                  >
                    {label}
                  </Link>
                </Td>
              </Tr>
            );
          })}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={6} align="center">
                <span className="text-muted-foreground">
                  {dayBlocked
                    ? "No lesson registers can be taken on this day."
                    : lessons.length > 0
                      ? "None of the lessons that day match these filters."
                      : "There are no lessons on the timetable that day for these classes."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </div>
    </section>
  );
}

export function OfflineRegisters() {
  const school = useOfflineBundle("school");
  const attendance = useOfflineBundle("attendance");

  let body: React.ReactNode;
  if (school.loading || attendance.loading) body = <DeviceLoading />;
  else if (school.error || attendance.error) {
    body = <DeviceReadError message={(school.error ?? attendance.error)!} />;
  } else if (!school.data) body = <NothingDownloaded />;
  else if (!attendance.data) {
    body = (
      <DeviceNotice title="Registers weren't downloaded to this device">
        Your account has no access to Attendance, so this device can&apos;t take registers. The{" "}
        <Link href="/offline/students" className="font-medium text-primary underline-offset-2 hover:underline">
          students
        </Link>{" "}
        and their classes are still here.
      </DeviceNotice>
    );
  } else {
    body = <RegistersBoard school={school.data} attendance={attendance.data} />;
  }

  return (
    <div className="flex min-h-0 flex-col">
      <PageHeader crumbs={[{ label: "Offline", href: "/offline" }]} title="Registers" />
      {body}
    </div>
  );
}
