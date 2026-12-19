"use client";

/** What every offline page shows while it reads the device, when there is
 *  nothing downloaded, and when the device's data can't be read. */

import Link from "next/link";

import type { OfflineClass, OfflineStudent, SchoolBundle } from "@/lib/offline/types";

export function DeviceLoading() {
  return (
    <div className="flex justify-center py-16">
      <span
        className="size-6 animate-spin rounded-full border-2 border-primary/30 border-t-primary"
        aria-label="Loading"
      />
    </div>
  );
}

export function DeviceNotice({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="mx-auto max-w-lg px-4 py-12 text-center">
      <p className="text-sm font-semibold text-foreground">{title}</p>
      {children && <div className="mt-2 text-sm text-muted-foreground">{children}</div>}
    </div>
  );
}

export function NothingDownloaded() {
  return (
    <DeviceNotice title="Nothing has been downloaded to this device yet">
      Download your classes on the{" "}
      <Link href="/offline" className="font-medium text-primary underline-offset-2 hover:underline">
        Offline home
      </Link>{" "}
      while you&apos;re connected.
    </DeviceNotice>
  );
}

export function DeviceReadError({ message }: { message: string }) {
  return (
    <div
      role="alert"
      className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
    >
      {message}
    </div>
  );
}

/** The class each student is in on `day` (the first enrollment that covers it). */
export function classesOn(school: SchoolBundle, day: string): Map<string, OfflineClass> {
  const byId = new Map(school.classes.map((c) => [c.id, c]));
  const result = new Map<string, OfflineClass>();
  for (const e of school.enrollments) {
    if (e.enrolled_on > day || (e.ended_on !== null && day >= e.ended_on)) continue;
    const cls = byId.get(e.class_id);
    if (cls && !result.has(e.student_id)) result.set(e.student_id, cls);
  }
  return result;
}

/** Mine first, then by name ("Primary 10" after "Primary 9"). */
export function byMineThenName(a: OfflineClass, b: OfflineClass): number {
  if (a.mine !== b.mine) return a.mine ? -1 : 1;
  return a.name.localeCompare(b.name, undefined, { sensitivity: "base", numeric: true });
}

/** "Mensah, Kofi": how the School lists name a student. */
export const listName = (s: OfflineStudent) => `${s.last_name}, ${s.first_name}`;

export const studentHref = (id: string) => `/offline/students/view?id=${encodeURIComponent(id)}`;
export const classHref = (id: string) => `/offline/classes/view?id=${encodeURIComponent(id)}`;
export const takeHref = (classId: string, date: string) =>
  `/offline/registers/take?class=${encodeURIComponent(classId)}&date=${date}`;
/** Take or correct one lesson's register on this device. */
export const lessonTakeHref = (classId: string, periodId: string, date: string) =>
  `/offline/registers/lesson?class=${encodeURIComponent(classId)}&period=${encodeURIComponent(periodId)}&date=${date}`;
