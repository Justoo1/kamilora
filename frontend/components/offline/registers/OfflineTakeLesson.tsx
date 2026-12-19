"use client";

/**
 * Take or correct one lesson's register on this device
 * (`/offline/registers/lesson?class=<id>&period=<id>&date=<YYYY-MM-DD>`).
 *
 * The same as a day's register (`OfflineTakeRegister`): kept on the device
 * (encrypted), sent when connected, and settled here when the server sends
 * it back. The lesson and who is on its register come from the device's
 * download (`lessonsOn`, `lessonRoster`); only its teacher, or someone who
 * may take any lesson, can take it.
 */

import { useCallback, useState } from "react";
import { useSearchParams } from "next/navigation";

import { StatusPill } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { useSettings } from "@/context/settings-context";
import { periodTimes } from "@/lib/attendance";
import {
  NEEDS_ATTENTION,
  discardEntry,
  lessonEntryId,
  saveLessonRegister,
} from "@/lib/offline/outbox";
import {
  WEEKDAY_LABELS,
  dayProblem,
  findLesson,
  lessonNotMine,
  lessonProblem,
  lessonRoster,
  registerWindow,
  termOn,
  todayIn,
  weekdayOf,
  windowProblem,
  type DayLesson,
} from "@/lib/offline/roster";
import { keepLessonRegister } from "@/lib/offline/sync";
import type { AttendanceBundle, LessonChange, OfflineClass, SchoolBundle } from "@/lib/offline/types";
import { useOfflineBundle, useOutboxEntry } from "@/lib/offline/use-bundle";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { DeviceLoading, DeviceNotice, DeviceReadError, NothingDownloaded } from "@/components/offline/school/common";

import { ConflictResolver } from "./ConflictResolver";
import { DeviceBanner, Frame } from "./OfflineTakeRegister";
import { RegisterEditor } from "./RegisterEditor";
import { RosterResolver } from "./RosterResolver";

const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** A lesson known only from what this device queued for it (the download
 *  no longer has it): enough to show, settle or discard the entry. */
function lessonFromEntry(change: LessonChange, school: SchoolBundle): DayLesson {
  return {
    classId: change.classId,
    date: change.date,
    periodId: change.periodId,
    period: school.periods.find((p) => p.id === change.periodId) ?? null,
    classSubjectId: change.classSubjectId,
    subject: change.subject,
    teacherId: null,
    teacher: null,
    room: null,
    isElective: false,
    onTimetable: false,
    register: null,
  };
}

function TakeLesson({
  school,
  attendance,
  cls,
  date,
  periodId,
}: {
  school: SchoolBundle;
  attendance: AttendanceBundle;
  cls: OfflineClass;
  date: string;
  periodId: string;
}) {
  const { formatDate, formatDateTime } = useSettings();
  const entryId = lessonEntryId(cls.id, date, periodId);
  const entry = useOutboxEntry<LessonChange>(entryId);
  const [dirty, setDirty] = useState(false);
  const { dialog } = useUnsavedChanges(dirty);
  const [discardOpen, setDiscardOpen] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const [discardError, setDiscardError] = useState<string | null>(null);
  const onDirtyChange = useCallback((d: boolean) => setDirty(d), []);

  const queued = entry.data;
  const found = findLesson(school, attendance, cls.id, date, periodId);
  const lesson = found ?? (queued ? lessonFromEntry(queued.change, school) : null);
  const saved = lesson?.register ?? null;

  const stamp = `${queued?.summary.updatedAt ?? ""}|${queued?.summary.state ?? ""}|${saved?.updated_at ?? ""}|${saved ? "s" : ""}`;
  const [shown, setShown] = useState({ stamp, version: 0 });
  if (!dirty && shown.stamp !== stamp) setShown({ stamp, version: shown.version + 1 });

  if (entry.loading) {
    return (
      <Frame title={`Lesson register · ${cls.name}`} date={date}>
        <DeviceLoading />
      </Frame>
    );
  }
  if (entry.error) {
    return (
      <Frame title={`Lesson register · ${cls.name}`} date={date}>
        <DeviceReadError message={entry.error} />
      </Frame>
    );
  }
  if (!lesson) {
    const period = school.periods.find((p) => p.id === periodId);
    return (
      <Frame title={`Lesson register · ${cls.name}`} date={date}>
        <DeviceNotice title="This lesson isn't on this device">
          {cls.name} has no lesson {period ? `in ${period.name} ` : "in that period "}on{" "}
          {WEEKDAY_LABELS[weekdayOf(date)]} {formatDate(date)}.
        </DeviceNotice>
      </Frame>
    );
  }

  const students = lessonRoster(school, cls.id, date, lesson);
  const today = todayIn(school.time_zone);
  const problem =
    dayProblem(school, date, today, formatDate) ??
    windowProblem(registerWindow(school, attendance, today), date, formatDate) ??
    lessonProblem(attendance, lesson, cls.name, students.length, formatDate);
  const notAllowed = lessonNotMine(attendance, lesson.teacherId);
  const term = termOn(school, date);
  const state = queued?.summary.state ?? null;
  const periodName = lesson.period?.name ?? queued?.change.periodName ?? "A period no longer in use";
  const title = `${lesson.subject || "Lesson"} · ${cls.name}`;

  const discard = async () => {
    setDiscarding(true);
    setDiscardError(null);
    try {
      await discardEntry(entryId);
      setDirty(false);
      setDiscardOpen(false);
      toast("Discarded from this device");
    } catch (err) {
      setDiscardError(err instanceof Error ? err.message : "Couldn't discard the register.");
    } finally {
      setDiscarding(false);
    }
  };

  const pill = queued ? (
    NEEDS_ATTENTION.has(queued.summary.state) ? (
      <StatusPill tone="warn">Needs attention</StatusPill>
    ) : (
      <StatusPill tone="info">Saved on this device</StatusPill>
    )
  ) : saved ? (
    <StatusPill tone="good">Taken</StatusPill>
  ) : (
    <StatusPill tone="neutral">Not taken</StatusPill>
  );

  let body: React.ReactNode;
  if (queued && state === "conflict" && queued.change.server) {
    body = (
      <ConflictResolver
        key={shown.version}
        entryId={entryId}
        change={queued.change}
        server={queued.change.server}
        keepTheirs={keepLessonRegister}
        notAllowed={notAllowed}
        school={school}
        attendance={attendance}
        onDirtyChange={onDirtyChange}
        onDone={() => setDirty(false)}
      />
    );
  } else if (queued && state === "roster_changed") {
    body = (
      <RosterResolver
        key={shown.version}
        entryId={entryId}
        change={queued.change}
        notAllowed={notAllowed}
        school={school}
        attendance={attendance}
        onDirtyChange={onDirtyChange}
        onDone={() => setDirty(false)}
      />
    );
  } else {
    body = (
      <>
        {problem && (
          <div
            role="status"
            data-testid="day-problem"
            className="mx-6 mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
          >
            {problem}
          </div>
        )}
        <RegisterEditor
          key={shown.version}
          school={school}
          attendance={attendance}
          cls={cls}
          date={date}
          saved={saved}
          queued={queued ? { state: queued.summary.state, change: queued.change } : null}
          problem={problem}
          notAllowed={notAllowed}
          students={students}
          emptyText={
            lesson.isElective
              ? `Nobody in ${cls.name} takes ${lesson.subject} on this day.`
              : `There are no students in ${cls.name} on this day.`
          }
          keep={(input) =>
            saveLessonRegister({
              ...input,
              periodId: lesson.periodId,
              periodName,
              classSubjectId: lesson.classSubjectId,
              subject: lesson.subject,
            })
          }
          onDirtyChange={onDirtyChange}
        />
      </>
    );
  }

  return (
    <Frame title={title} date={date} status={pill}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-6 pt-4 text-sm">
        <span className="font-medium text-foreground">
          {WEEKDAY_LABELS[weekdayOf(date)]}, {formatDate(date)}
        </span>
        <span className="text-foreground">
          {periodName}
          {lesson.period && <span className="text-muted-foreground"> · {periodTimes(lesson.period)}</span>}
        </span>
        {lesson.isElective && <StatusPill tone="neutral">Elective</StatusPill>}
        {term && <span className="text-muted-foreground">{term.name}</span>}
        {lesson.teacher && <span className="text-muted-foreground">Teacher: {lesson.teacher}</span>}
        {lesson.room && <span className="text-muted-foreground">Room: {lesson.room}</span>}
        {saved?.taken_at && (
          <span className="text-muted-foreground">
            Taken by {saved.taken_by ?? "someone"} on {formatDateTime(saved.taken_at)}
          </span>
        )}
      </div>
      <DeviceBanner
        summary={queued?.summary ?? null}
        problem={queued?.change.problem}
        onDiscard={() => {
          setDiscardError(null);
          setDiscardOpen(true);
        }}
      />
      {body}
      <ConfirmDialog
        open={discardOpen}
        title="Discard this lesson register from the device?"
        message={
          <>
            The marks saved on this device for {cls.name}, {lesson.subject} in {periodName} on{" "}
            {formatDate(date)}{" "}haven&apos;t been sent and will be lost.{" "}
            {saved
              ? "The register stays as it was last downloaded."
              : "The register stays not taken."}
          </>
        }
        confirmLabel="Discard"
        destructive
        pending={discarding}
        error={discardError}
        onConfirm={discard}
        onCancel={() => setDiscardOpen(false)}
      />
      {dialog}
    </Frame>
  );
}

export function OfflineTakeLesson() {
  const params = useSearchParams();
  const classId = params.get("class") ?? "";
  const periodId = params.get("period") ?? "";
  const dateParam = params.get("date") ?? "";
  const school = useOfflineBundle("school");
  const attendance = useOfflineBundle("attendance");

  const title = "Lesson register";
  if (school.loading || attendance.loading) {
    return (
      <Frame title={title}>
        <DeviceLoading />
      </Frame>
    );
  }
  if (school.error || attendance.error) {
    return (
      <Frame title={title}>
        <DeviceReadError message={(school.error ?? attendance.error)!} />
      </Frame>
    );
  }
  if (!school.data) {
    return (
      <Frame title={title}>
        <NothingDownloaded />
      </Frame>
    );
  }
  if (!attendance.data) {
    return (
      <Frame title={title}>
        <DeviceNotice title="Registers weren't downloaded to this device">
          Your account has no access to Attendance, so this device can&apos;t take registers.
        </DeviceNotice>
      </Frame>
    );
  }
  const cls = school.data.classes.find((c) => c.id === classId);
  if (!cls || !periodId) {
    return (
      <Frame title={title}>
        <RecordNotFound listHref="/offline/registers" listLabel="Registers" what={cls ? "lesson" : "class"} />
      </Frame>
    );
  }
  if (!attendance.data.class_ids.includes(cls.id)) {
    return (
      <Frame title={`${title} · ${cls.name}`}>
        <DeviceNotice title={`Registers for ${cls.name} weren't downloaded to this device`}>
          Only the classes downloaded with their registers can be taken here.
        </DeviceNotice>
      </Frame>
    );
  }
  const date = DAY.test(dateParam) ? dateParam : todayIn(school.data.time_zone);
  return (
    <TakeLesson
      key={`${cls.id}-${date}-${periodId}`}
      school={school.data}
      attendance={attendance.data}
      cls={cls}
      date={date}
      periodId={periodId}
    />
  );
}
