"use client";

/**
 * One class as downloaded to this device (`/offline/classes/view?id=`),
 * read-only: who teaches it and where, the students in it today, a way to
 * take today's register, and the week's timetable for the term that
 * contains today.
 */

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { FormSection, ListTable, PageHeader, StatusPill, Td, Th, Tr } from "@/components/erp";
import { WeekGrid, gridDays } from "@/components/school/WeekGrid";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { useSettings } from "@/context/settings-context";
import { dayProblem, registerWindow, rosterOn, termOn, todayIn, windowProblem } from "@/lib/offline/roster";
import type { AttendanceBundle, OfflineClass, SchoolBundle } from "@/lib/offline/types";
import { useOfflineBundle } from "@/lib/offline/use-bundle";
import type { Period } from "@/lib/school";

import { DeviceLoading, DeviceReadError, NothingDownloaded, listName, studentHref, takeHref } from "./common";
import { genderLabel, statusLabel, statusTone } from "./OfflineStudents";

const NONE = <span className="text-muted-foreground">—</span>;

function Item({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[13px] text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 truncate text-sm text-foreground">{children}</dd>
    </div>
  );
}

function Timetable({ school, cls, today }: { school: SchoolBundle; cls: OfflineClass; today: string }) {
  const term = termOn(school, today);
  if (!term) {
    return <p className="text-sm text-muted-foreground">Today isn&apos;t in a term, so there is no timetable to show.</p>;
  }
  const lessons = school.timetable.filter((l) => l.class_id === cls.id && l.term_id === term.id);
  const periods: Period[] = [...school.periods]
    .sort((a, b) => a.sequence - b.sequence)
    .map((p) => ({ ...p, is_active: true, lesson_count: 0 }));
  if (periods.length === 0) {
    return <p className="text-sm text-muted-foreground">No periods were downloaded to this device.</p>;
  }
  const days = gridDays(school.school_days, lessons);
  return (
    <div className="space-y-2">
      <p className="text-sm text-muted-foreground">
        {term.name}
        {lessons.length === 0 && " · No lessons are timetabled for this class in this term."}
      </p>
      <WeekGrid
        periods={periods}
        days={days}
        schoolDays={school.school_days}
        renderCell={(weekday, period) =>
          lessons
            .filter((l) => l.weekday === weekday && l.period_id === period.id)
            .map((l) => (
              <div
                key={`${l.subject}-${l.teacher ?? ""}`}
                data-testid={`lesson-${weekday}-${period.id}`}
                className="min-w-0 rounded-md border border-primary/20 bg-primary/5 px-2 py-1.5 text-xs"
              >
                <p className="truncate text-[13px] font-medium text-foreground" title={l.subject}>
                  {l.subject}
                </p>
                <p className="truncate text-muted-foreground" title={l.teacher ?? "No teacher"}>
                  {l.teacher ?? "No teacher"}
                </p>
                {l.room && (
                  <p className="truncate text-muted-foreground" title={l.room}>
                    {l.room}
                  </p>
                )}
              </div>
            ))
        }
      />
    </div>
  );
}

function ClassDetail({
  school,
  attendance,
  attendanceError,
  cls,
}: {
  school: SchoolBundle;
  attendance: AttendanceBundle | null;
  attendanceError: string | null;
  cls: OfflineClass;
}) {
  const { formatDate } = useSettings();
  const today = todayIn(school.time_zone);
  const students = rosterOn(school, cls.id, today);
  const canRegister = attendance !== null && attendance.class_ids.includes(cls.id);
  const whyNoRegister = attendanceError
    ? attendanceError
    : !attendance
      ? "Registers weren't downloaded to this device: your account has no access to Attendance."
      : !canRegister
        ? `Registers for ${cls.name} weren't downloaded to this device.`
        : (dayProblem(school, today, today, formatDate) ??
          windowProblem(registerWindow(school, attendance, today), today, formatDate));

  return (
    <div className="flex min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Offline", href: "/offline" },
          { label: "Students", href: "/offline/students" },
        ]}
        title={cls.name}
        status={cls.mine ? <StatusPill tone="info">Mine</StatusPill> : undefined}
        actions={
          canRegister ? (
            <Link
              href={takeHref(cls.id, today)}
              className="flex h-8 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90"
            >
              Take register
            </Link>
          ) : undefined
        }
      />
      {whyNoRegister && (
        <p className="mx-6 mt-4 text-sm text-muted-foreground" data-testid="register-note">
          {whyNoRegister}
        </p>
      )}
      <FormSection heading="Class" columns={3} gutter={false}>
        <dl className="contents">
          <Item label="Grade level">{cls.grade_level ?? NONE}</Item>
          <Item label="Class teacher">{cls.class_teacher ?? NONE}</Item>
          <Item label="Room">{cls.room ?? NONE}</Item>
        </dl>
      </FormSection>
      <FormSection heading={`Students today (${students.length})`} columns={1} gutter={false}>
        <p className="text-sm text-muted-foreground">In {cls.name} on {formatDate(today)}.</p>
        <div className="overflow-x-auto">
          <ListTable
            minWidth="min-w-[640px]"
            head={
              <>
                <Th>Student no.</Th>
                <Th>Name</Th>
                <Th>Gender</Th>
                <Th>Status</Th>
              </>
            }
          >
            {students.map((s) => (
              <Tr key={s.id}>
                <Td>
                  <Link href={studentHref(s.id)} className="font-mono text-primary underline-offset-2 hover:underline">
                    {s.student_number}
                  </Link>
                </Td>
                <Td className="max-w-[16rem] truncate" title={listName(s)}>
                  <Link href={studentHref(s.id)} className="hover:underline">
                    {listName(s)}
                  </Link>
                </Td>
                <Td>{genderLabel(s.gender) ?? NONE}</Td>
                <Td>
                  <StatusPill tone={statusTone(s.status)}>{statusLabel(s.status)}</StatusPill>
                </Td>
              </Tr>
            ))}
            {students.length === 0 && (
              <Tr>
                <Td colSpan={4} align="center">
                  <span className="text-muted-foreground">There are no students in {cls.name} today.</span>
                </Td>
              </Tr>
            )}
          </ListTable>
        </div>
      </FormSection>
      <FormSection heading="Timetable" columns={1} gutter={false}>
        <Timetable school={school} cls={cls} today={today} />
      </FormSection>
    </div>
  );
}

export function OfflineClassView() {
  const id = useSearchParams().get("id") ?? "";
  const school = useOfflineBundle("school");
  const attendance = useOfflineBundle("attendance");
  const frame = (body: React.ReactNode) => (
    <div className="flex min-h-0 flex-col">
      <PageHeader crumbs={[{ label: "Offline", href: "/offline" }]} title="Class" />
      {body}
    </div>
  );
  if (school.loading || attendance.loading) return frame(<DeviceLoading />);
  if (school.error) return frame(<DeviceReadError message={school.error} />);
  if (!school.data) return frame(<NothingDownloaded />);
  const cls = school.data.classes.find((c) => c.id === id);
  if (!cls) return frame(<RecordNotFound listHref="/offline/students" listLabel="Students" what="class" />);
  return <ClassDetail
      school={school.data}
      attendance={attendance.data}
      attendanceError={attendance.error}
      cls={cls}
    />;
}
