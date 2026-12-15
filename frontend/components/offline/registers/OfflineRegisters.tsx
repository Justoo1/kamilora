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
 */

import Link from "next/link";

import { ListTable, PageHeader, StatusPill, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import {
  NEEDS_ATTENTION,
  OUTBOX_STATE_LABELS,
  registerEntryId,
  type OutboxSummary,
} from "@/lib/offline/outbox";
import {
  WEEKDAY_LABELS,
  dayProblem,
  registerWindow,
  rosterOn,
  termOn,
  todayIn,
  weekdayOf,
  windowProblem,
} from "@/lib/offline/roster";
import type { AttendanceBundle, OfflineClass, OfflineRegister, SchoolBundle } from "@/lib/offline/types";
import { useOfflineBundle } from "@/lib/offline/use-bundle";
import { useOfflineState } from "@/lib/offline/use-offline";
import { useUrlFilters } from "@/lib/use-url-filters";

import {
  DeviceLoading,
  DeviceNotice,
  DeviceReadError,
  NothingDownloaded,
  byMineThenName,
  takeHref,
} from "@/components/offline/school/common";

const FILTER_DEFAULTS = { date: "" };
const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** The downloaded classes registers can be taken for, mine first. */
export function registerClasses(school: SchoolBundle, attendance: AttendanceBundle): OfflineClass[] {
  const ids = new Set(attendance.class_ids);
  return school.classes.filter((c) => ids.has(c.id)).sort(byMineThenName);
}

function countsText(register: OfflineRegister): string {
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

  const classes = registerClasses(school, attendance);
  const queued = new Map(
    offline.outbox.filter((e) => e.kind === "register").map((e) => [e.id, e] as const),
  );
  const taken = new Map(
    attendance.registers.filter((r) => r.date === day).map((r) => [r.class_id, r] as const),
  );
  const classIds = new Set(classes.map((c) => c.id));
  const otherDays = offline.outbox
    .filter((e) => e.kind === "register" && e.date !== day && classIds.has(e.classId))
    .sort((a, b) => (b.date ?? "").localeCompare(a.date ?? "") || a.className.localeCompare(b.className));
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
                    (register ? attendance.can_update : attendance.can_create)
                  }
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
                  <Td className="max-w-[14rem] truncate font-medium" title={e.className}>
                    {e.className}
                  </Td>
                  <Td className="whitespace-nowrap">{e.date ? formatDate(e.date) : "—"}</Td>
                  <Td>
                    <StatusPill tone={NEEDS_ATTENTION.has(e.state) ? "warn" : "info"}>
                      {OUTBOX_STATE_LABELS[e.state]}
                    </StatusPill>
                  </Td>
                  <Td align="right">
                    <Link
                      href={takeHref(e.classId, e.date ?? day)}
                      className="font-medium text-primary underline-offset-2 hover:underline"
                      aria-label={`Open the register of ${e.className} for ${e.date ? formatDate(e.date) : ""}`}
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
  formatDateTime,
}: {
  cls: OfflineClass;
  students: number;
  entry: OutboxSummary | undefined;
  register: OfflineRegister | null;
  href: string;
  canAct: boolean;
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
        >
          {label}
        </Link>
      </Td>
    </Tr>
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
