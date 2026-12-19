"use client";

/**
 * Take (or correct) one class's register for one lesson.
 *
 * The lesson is in the URL (`?class_id=&period_id=&date=`); the day's lessons
 * page and the lesson register list link here. The register itself is the
 * day register's editor (`SheetEditor`): the same marks, the same per-row
 * errors, the same audit trail, with the lesson's own save and rights (its
 * teacher, or anyone with `any_lesson`: the server says which in `may_take`).
 */

import Link from "next/link";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { EmptyState, PageHeader, StatusPill } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  LESSON_REGISTER_RES_MODEL,
  fetchLessonSheet,
  periodTimes,
  saveLessonSheet,
  type LessonSheet,
} from "@/lib/attendance";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";

import { lessonTakeHref } from "@/components/offline/school/common";
import { OUTBOX_STATE_LABELS, lessonEntryId } from "@/lib/offline/outbox";
import { useOfflineState } from "@/lib/offline/use-offline";

import { SheetEditor } from "./TakeRegisterContent";

const FILTER_DEFAULTS = { class_id: "", period_id: "", date: "" };

/** The line about guardian emails for a lesson register, or null. */
export function lessonNoticeHint(sheet: LessonSheet, today: string): string | null {
  if (sheet.date !== today || !sheet.skip_notices_enabled) return null;
  return "Guardians of a student who was at school today but is marked absent from this lesson are emailed when you save.";
}

function TakeLessonInner() {
  const { filters } = useUrlFilters(FILTER_DEFAULTS);
  const { settings } = useSettings();
  const queryClient = useQueryClient();
  const today = todayIsoInZone(settings.timezone);
  const day = filters.date || today;
  const [version, setVersion] = useState(0);
  const [dirty, setDirty] = useState(false);
  const { dialog } = useUnsavedChanges(dirty);
  const ready = Boolean(filters.class_id && filters.period_id);
  const offline = useOfflineState();

  const key = queryKeys.attendance.lessonSheet(filters.class_id, filters.period_id, day);
  const { data: sheet, error, isLoading } = useQuery({
    queryKey: key,
    queryFn: () => fetchLessonSheet(filters.class_id, filters.period_id, day),
    enabled: ready,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const onSaved = (saved: LessonSheet) => {
    queryClient.setQueryData(key, saved);
    queryClient.invalidateQueries({
      queryKey: queryKeys.attendance.all(),
      predicate: (q) => q.queryKey[1] !== "lesson-sheet",
    });
    if (saved.id) refreshChatter(LESSON_REGISTER_RES_MODEL, saved.id);
    setDirty(false);
    setVersion((v) => v + 1);
  };

  // Marks for this lesson kept on this device (taken offline) and not sent.
  const queuedHere = sheet
    ? offline.outbox.find((e) => e.id === lessonEntryId(sheet.class_id, sheet.date, sheet.period.id))
    : undefined;

  const lessonsHref = `/attendance/lessons${day === today ? "" : `?date=${day}`}`;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Attendance", href: "/attendance" },
          { label: "Lessons", href: lessonsHref },
        ]}
        title={
          sheet ? `${sheet.class_name} · ${sheet.subject}, ${sheet.period.name}` : "Lesson register"
        }
        status={
          sheet ? (
            sheet.exists ? (
              <StatusPill tone="good">Taken</StatusPill>
            ) : (
              <StatusPill tone="neutral">Not taken</StatusPill>
            )
          ) : undefined
        }
      />
      {sheet && (
        <div className="flex shrink-0 flex-wrap gap-x-5 gap-y-1 border-b border-border bg-card px-6 py-3 text-sm">
          <span className="text-foreground">
            {sheet.period.name}, {periodTimes(sheet.period)}
          </span>
          <span className="text-muted-foreground">
            Teacher: {sheet.teacher?.name ?? "none on the timetable"}
          </span>
          {sheet.room && <span className="text-muted-foreground">Room: {sheet.room}</span>}
          {sheet.is_elective && (
            <span className="text-muted-foreground" data-testid="elective-note">
              Elective: only the students who take {sheet.subject} are listed.
            </span>
          )}
        </div>
      )}
      {queuedHere && sheet && (
        <div
          role="status"
          data-testid="offline-queued"
          className="mx-6 mt-4 shrink-0 rounded-lg border border-blue-500/30 bg-blue-500/5 px-4 py-3 text-sm text-foreground"
        >
          Changes to this lesson register are saved on this device and not sent yet (
          {OUTBOX_STATE_LABELS[queuedHere.state]}).{" "}
          <Link
            href={lessonTakeHref(sheet.class_id, sheet.period.id, sheet.date)}
            className="font-medium text-primary underline-offset-2 hover:underline"
          >
            Open them on this device
          </Link>
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {!ready ? (
          <EmptyState
            title="Pick a lesson to take its register."
            hint={
              <Link
                href="/attendance/lessons"
                className="font-medium text-primary underline-offset-2 hover:underline"
              >
                Go to today&apos;s lessons
              </Link>
            }
          />
        ) : isNotFound(error) ? (
          <RecordNotFound listHref={lessonsHref} listLabel="Lessons" what="lesson" />
        ) : error && !sheet ? (
          <div className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the lesson register.")}
          </div>
        ) : isLoading || !sheet ? (
          <div className="p-6">
            <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
          </div>
        ) : (
          <SheetEditor<LessonSheet>
            key={`${sheet.class_id}-${sheet.period.id}-${sheet.date}-${version}`}
            sheet={sheet}
            kind="lesson"
            resModel={LESSON_REGISTER_RES_MODEL}
            writeBlock={sheet.may_take ? undefined : (sheet.why_not_mine ?? undefined)}
            noticeHint={lessonNoticeHint(sheet, today)}
            save={(body) =>
              saveLessonSheet(sheet.class_id, sheet.period.id, sheet.date, {
                ...body,
                // Refused (409) if someone else saved it meanwhile.
                base_exists: sheet.exists,
                base_updated_at: sheet.updated_at,
              })
            }
            onDirtyChange={setDirty}
            onSaved={onSaved}
          />
        )}
      </div>
      {dialog}
    </div>
  );
}

export function TakeLessonContent() {
  return (
    <PermissionGate appId="attendance" action="read" fallback={<AccessDenied />}>
      <TakeLessonInner />
    </PermissionGate>
  );
}
