"use client";

/**
 * The week grid every timetable screen draws: one row per period (a break is
 * a shaded full-width row), one column per school day. What goes in a cell is
 * the caller's — a lesson card to read, or the controls to edit one.
 */

import Link from "next/link";
import { AlertTriangle, Pin } from "lucide-react";

import { WEEKDAY_LABELS, hm, type Period, type TimetableSlot } from "@/lib/school";
import { cn } from "@/lib/utils";

/** Active periods, plus any inactive one that still holds a lesson, in order. */
export function gridPeriods(periods: Period[], slots: { period_id: string }[]): Period[] {
  const used = new Set(slots.map((s) => s.period_id));
  return periods
    .filter((p) => p.is_active || used.has(p.id))
    .sort((a, b) => a.sequence - b.sequence);
}

/** The school days, plus any other day that still holds a lesson (school days
 *  changed since), so nothing saved is hidden. */
export function gridDays(schoolDays: number[], slots: { weekday: number }[]): number[] {
  return [...new Set([...schoolDays, ...slots.map((s) => s.weekday)])].sort((a, b) => a - b);
}

export const cellKey = (weekday: number, periodId: string) => `${weekday}:${periodId}`;

export function WeekGrid({
  periods,
  days,
  schoolDays,
  renderCell,
  cellClassName,
}: {
  periods: Period[];
  days: number[];
  schoolDays: number[];
  renderCell: (weekday: number, period: Period) => React.ReactNode;
  cellClassName?: string;
}) {
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <table className="w-full border-collapse text-sm">
        <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
          <tr>
            <th scope="col" className="w-32 px-3 py-2 font-medium">Period</th>
            {days.map((d) => (
              <th key={d} scope="col" className="px-3 py-2 font-medium">
                {WEEKDAY_LABELS[d]}
                {!schoolDays.includes(d) && (
                  <span className="ml-1 font-normal text-amber-700 dark:text-amber-400">
                    (not a school day)
                  </span>
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {periods.map((p) => (
            <tr
              key={p.id}
              className={cn("border-t border-border align-top", p.is_break && "bg-muted/40")}
            >
              <th scope="row" className="px-3 py-2 text-left font-normal">
                <span className="block max-w-[8rem] truncate font-medium" title={p.name}>
                  {p.name}
                </span>
                <span className="block text-xs tabular-nums text-muted-foreground">
                  {hm(p.start_time)}–{hm(p.end_time)}
                </span>
                {!p.is_active && <span className="block text-xs text-muted-foreground">Inactive</span>}
              </th>
              {p.is_break ? (
                <td
                  colSpan={Math.max(days.length, 1)}
                  className="px-3 py-2 text-center align-middle text-xs uppercase tracking-wide text-muted-foreground"
                >
                  {p.name}
                </td>
              ) : (
                days.map((d) => (
                  <td
                    key={d}
                    data-cell={cellKey(d, p.id)}
                    className={cn("border-l border-border px-2 py-2", cellClassName)}
                  >
                    {renderCell(d, p)}
                  </td>
                ))
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** A lesson to read: subject, then who teaches it and where. */
export function LessonCard({
  slot,
  showClass,
  showTeacher = true,
  showRoom = true,
  roomHref,
  teacherHref,
  classHref,
}: {
  slot: TimetableSlot;
  showClass?: boolean;
  showTeacher?: boolean;
  showRoom?: boolean;
  roomHref?: (room: string) => string;
  teacherHref?: (teacherId: string) => string;
  classHref?: (classId: string) => string;
}) {
  const link = "underline-offset-2 hover:text-primary hover:underline";
  return (
    <div className="min-w-0 rounded-md border border-primary/20 bg-primary/5 px-2 py-1.5 text-xs">
      <p className="flex min-w-0 items-center gap-1 text-[13px] font-medium text-foreground">
        <span className="truncate" title={`${slot.subject_name} (${slot.subject_code})`}>
          {slot.subject_name}{" "}
          <span className="font-normal text-muted-foreground">{slot.subject_code}</span>
        </span>
        {slot.pinned && (
          <Pin
            className="h-3 w-3 shrink-0 text-primary"
            aria-label="Pinned"
            role="img"
          >
            <title>Pinned: kept where it is when the timetable is generated</title>
          </Pin>
        )}
      </p>
      {showClass && (
        <p className="truncate text-muted-foreground" title={slot.class_name}>
          {classHref ? (
            <Link href={classHref(slot.class_id)} className={link}>
              {slot.class_name}
            </Link>
          ) : (
            slot.class_name
          )}
        </p>
      )}
      {showTeacher && (
        <p className="truncate text-muted-foreground" title={slot.teacher_name ?? "No teacher"}>
          {slot.teacher_id && slot.teacher_name ? (
            teacherHref ? (
              <Link href={teacherHref(slot.teacher_id)} className={link}>
                {slot.teacher_name}
              </Link>
            ) : (
              slot.teacher_name
            )
          ) : (
            <span className="italic">No teacher</span>
          )}
        </p>
      )}
      {slot.teacher_unavailable && (
        <p className="flex items-center gap-1 text-amber-700 dark:text-amber-400">
          <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden />
          <span className="truncate">Teacher can&apos;t teach then</span>
        </p>
      )}
      {showRoom && slot.room && (
        <p className="truncate text-muted-foreground" title={slot.room}>
          {roomHref ? (
            <Link href={roomHref(slot.room)} className={link}>
              {slot.room}
            </Link>
          ) : (
            slot.room
          )}
        </p>
      )}
    </div>
  );
}
