"use client";

/**
 * The timetable of one class, one teacher or one room for a term, as a week
 * grid. Term, view and pick live in the URL, so a teacher's week is a link.
 *
 * From here a class's grid opens in the editor (update), and a school
 * manager (configure) generates the term's timetable, copies a term's grids
 * from another term and publishes the term's lessons to the teachers'
 * Calendars.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { GhostButton, PageHeader, PrimaryButton, StatusPill } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  TIMETABLE_VIEW_LABELS,
  closureSpan,
  defaultTermId,
  fetchAcademicYears,
  fetchClassOptions,
  fetchPeriods,
  fetchRoomOptions,
  fetchTeacherOptions,
  fetchTimetable,
  publishTimetable,
  termOptions,
  type TimetableParams,
  type TimetablePublishResult,
  type TimetableView,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { TimetableCopyDialog } from "./TimetableCopyDialog";
import { LessonCard, WeekGrid, gridDays, gridPeriods } from "./WeekGrid";

const FILTER_DEFAULTS = {
  term_id: "",
  view: "class",
  class_id: "",
  teacher_id: "",
  room: "",
};

const VIEWS: TimetableView[] = ["class", "teacher", "room"];

/** A load or action error as one line: this page has no field to put a
 *  field's message under (a term of another year, say), so it is said here. */
const errorText = (err: unknown, fallback: string) =>
  Object.values(fieldErrorsFrom(err)).join(" ") || formErrorFrom(err, fallback);

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export const timetableHref = (p: { term_id?: string; view: TimetableView; id: string }) => {
  const key = p.view === "class" ? "class_id" : p.view === "teacher" ? "teacher_id" : "room";
  const search = new URLSearchParams();
  if (p.term_id) search.set("term_id", p.term_id);
  if (p.view !== "class") search.set("view", p.view);
  search.set(key, p.id);
  return `/school/timetable?${search.toString()}`;
};

function TimetableInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions("school");
  const canUpdate = perms.canUpdate;
  const canConfigure = perms.has("configure");
  const { formatDate } = useSettings();
  const queryClient = useQueryClient();

  const [copyOpen, setCopyOpen] = useState(false);
  const [publishOpen, setPublishOpen] = useState(false);
  const [published, setPublished] = useState<TimetablePublishResult | null>(null);

  const view: TimetableView = VIEWS.includes(filters.view as TimetableView)
    ? (filters.view as TimetableView)
    : "class";

  const { data: years = [], isLoading: yearsLoading } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const termId = filters.term_id || defaultTermId(years);
  const year = years.find((y) => y.terms.some((t) => t.id === termId));

  const { data: periods = [], isLoading: periodsLoading } = useQuery({
    queryKey: queryKeys.school.periods(),
    queryFn: fetchPeriods,
  });

  const classParams = { academic_year_id: year?.id, limit: 200 };
  const { data: classes = [] } = useQuery({
    queryKey: queryKeys.school.classes.options(classParams),
    queryFn: () => fetchClassOptions(classParams),
    enabled: Boolean(year) && view === "class",
  });
  const { data: teachers = [] } = useQuery({
    queryKey: queryKeys.school.teachers.options(),
    queryFn: fetchTeacherOptions,
    enabled: view === "teacher",
  });
  // The term's rooms: its classes' home rooms and the rooms of its lessons.
  const roomParams = { term_id: termId, limit: 500 };
  const { data: rooms = [] } = useQuery({
    queryKey: queryKeys.school.rooms.options(roomParams),
    queryFn: () => fetchRoomOptions(roomParams),
    enabled: Boolean(termId) && view === "room",
  });

  // A room in the link may differ in case from its stored spelling.
  const roomValue =
    rooms.find((r) => r.toLowerCase() === filters.room.trim().toLowerCase()) ?? filters.room;
  const pickValue =
    view === "class" ? filters.class_id : view === "teacher" ? filters.teacher_id : roomValue;

  const pickOptions = useMemo(() => {
    if (view === "class") return classes.map((c) => ({ value: c.id, label: c.name }));
    if (view === "teacher") {
      const opts = teachers.map((t) => ({ value: t.id, label: t.name }));
      if (filters.teacher_id && !opts.some((o) => o.value === filters.teacher_id))
        opts.push({ value: filters.teacher_id, label: "Teacher (inactive)" });
      return opts;
    }
    const opts = rooms.map((r) => ({ value: r, label: r }));
    // A link can name a room this term doesn't use: keep it pickable.
    if (filters.room && !rooms.includes(roomValue))
      opts.push({ value: filters.room, label: filters.room });
    return opts;
  }, [view, classes, teachers, rooms, roomValue, filters.room, filters.teacher_id]);

  const params: TimetableParams | null =
    termId && pickValue
      ? view === "class"
        ? { term_id: termId, class_id: pickValue }
        : view === "teacher"
          ? { term_id: termId, teacher_id: pickValue }
          : { term_id: termId, room: pickValue }
      : null;

  const { data: timetable, error, isLoading } = useQuery({
    queryKey: queryKeys.school.timetable.view(params ?? {}),
    queryFn: () => fetchTimetable(params!),
    enabled: params !== null,
  });

  const needsPublish = timetable?.calendar_needs_publish ?? false;

  const publishMutation = useMutation({
    mutationFn: () => publishTimetable(termId),
    onSuccess: (res) => {
      setPublishOpen(false);
      setPublished(res);
      queryClient.invalidateQueries({ queryKey: queryKeys.school.timetable.all() });
      toast("Published");
    },
  });

  const slots = timetable?.slots ?? [];
  const schoolDays = timetable?.school_days ?? [0, 1, 2, 3, 4];
  const rows = gridPeriods(periods, slots);
  const days = gridDays(schoolDays, slots);
  const term = year?.terms.find((t) => t.id === termId);

  const setView = (v: TimetableView) => setFilters({ view: v });
  const setPick = (value: string) =>
    setFilters(
      view === "class" ? { class_id: value } : view === "teacher" ? { teacher_id: value } : { room: value },
    );

  const pickNoun = view === "class" ? "class" : view === "teacher" ? "teacher" : "room";
  const editHref =
    view === "class" && filters.class_id
      ? `/school/classes/${filters.class_id}/timetable?term_id=${termId}`
      : null;

  const actions = (
    <div className="flex flex-wrap items-center gap-2">
      {canConfigure && (
        <>
          {termId ? (
            <Link
              href={`/school/timetable/generate?term_id=${termId}`}
              className="flex h-8 items-center rounded-md border border-border px-3 text-sm hover:bg-muted"
              title="Fill the term's timetable for every class automatically"
            >
              Generate…
            </Link>
          ) : (
            <GhostButton disabled title="Choose a term first">
              Generate…
            </GhostButton>
          )}
          <GhostButton
            onClick={() => setCopyOpen(true)}
            disabled={!year || !termId}
            title={!termId ? "Choose a term first" : undefined}
          >
            Copy from term…
          </GhostButton>
          <GhostButton
            onClick={() => {
              publishMutation.reset();
              setPublishOpen(true);
            }}
            disabled={!termId}
            title={!termId ? "Choose a term first" : undefined}
          >
            Publish to Calendar
          </GhostButton>
        </>
      )}
      {view === "class" && canUpdate && (
        editHref ? (
          <Link
            href={editHref}
            className="flex h-8 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90"
          >
            Edit
          </Link>
        ) : (
          <PrimaryButton disabled title="Choose a class to edit its timetable">
            Edit
          </PrimaryButton>
        )
      )}
    </div>
  );

  const noYears = !yearsLoading && years.length === 0;
  const noTerms = !yearsLoading && years.length > 0 && !termId;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[{ label: "School", href: "/school" }]}
        title={timetable?.title ? `Timetable · ${timetable.title}` : "Timetable"}
        actions={actions}
      />

      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-card px-4 py-2.5">
        <SearchableSelect
          value={termId}
          onChange={(v) => {
            // A class belongs to one year: a term of another year drops the pick.
            const nextYear = years.find((y) => y.terms.some((t) => t.id === v));
            setFilters(nextYear?.id === year?.id ? { term_id: v } : { term_id: v, class_id: "" });
          }}
          options={termOptions(years)}
          placeholder={yearsLoading ? "Loading terms…" : "Choose a term"}
          searchPlaceholder="Search terms…"
          className="w-full sm:w-64"
        />
        <div role="group" aria-label="Show the timetable of" className="flex items-center gap-0.5 rounded-md bg-muted p-0.5">
          {VIEWS.map((v) => (
            <button
              key={v}
              type="button"
              aria-pressed={view === v}
              onClick={() => setView(v)}
              className={cn(
                "rounded px-3 py-1 text-[13px]",
                view === v
                  ? "bg-card font-medium text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {TIMETABLE_VIEW_LABELS[v]}
            </button>
          ))}
        </div>
        <SearchableSelect
          value={pickValue}
          onChange={setPick}
          options={pickOptions}
          placeholder={`Choose a ${pickNoun}`}
          searchPlaceholder={`Search ${pickNoun === "class" ? "classes" : `${pickNoun}s`}…`}
          className="w-full sm:w-64"
        />
      </div>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-6">
        {term && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            <span className="text-muted-foreground">
              {term.name} · {year?.name} · {formatDate(term.start_date)} – {formatDate(term.end_date)}
            </span>
            {timetable &&
              (timetable.calendar_published ? (
                <StatusPill tone="good">On teachers&apos; Calendars</StatusPill>
              ) : (
                <StatusPill tone="neutral">Not published to Calendar</StatusPill>
              ))}
          </div>
        )}
        {term && timetable && timetable.closures.length > 0 && (
          <p className="-mt-2 text-sm text-muted-foreground">
            Closed:{" "}
            {timetable.closures.map((c, i) => (
              <span key={c.id}>
                {i > 0 && "; "}
                <span className="text-foreground">{c.name}</span> {closureSpan(c, formatDate)}
              </span>
            ))}
            . No lessons on these days.
          </p>
        )}

        {needsPublish && (
          <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
            Calendar needs publishing again: lessons of {term?.name ?? "this term"} changed after it
            was published.
            {canConfigure
              ? " Use Publish to Calendar to bring the teachers' Calendars up to date."
              : " Ask a school manager to publish it."}
          </div>
        )}

        {published && (
          <div className="rounded-lg border border-border bg-muted/30 px-4 py-3 text-sm">
            <div className="flex items-start justify-between gap-3">
              <p className="font-medium">
                {published.term.name} published: {plural(published.lessons_published, "lesson")} on{" "}
                {plural(published.teachers, "teacher")}&apos;s Calendars,{" "}
                {plural(published.events_created, "event")} written
                {published.events_removed > 0 && `, ${plural(published.events_removed, "old event")} replaced`}.
              </p>
              <button
                type="button"
                onClick={() => setPublished(null)}
                className="shrink-0 text-xs text-muted-foreground hover:text-foreground"
              >
                Dismiss
              </button>
            </div>
            {published.skipped.length > 0 && (
              <div className="mt-3">
                <p className="font-medium text-amber-700 dark:text-amber-400">
                  {plural(published.skipped.length, "lesson")} not put on a Calendar
                </p>
                <ul className="mt-1 space-y-1 text-muted-foreground">
                  {published.skipped.map((s) => (
                    <li key={s.slot_id}>
                      <span className="font-medium text-foreground">
                        {s.class_name}, {s.weekday_label} {s.period_name}
                      </span>{" "}
                      ({s.subject_name}
                      {s.teacher_name ? `, ${s.teacher_name}` : ""}): {s.reason}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {error && (
          <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {errorText(error, "Couldn't load the timetable.")}
          </div>
        )}

        {noYears ? (
          <Empty>
            No academic year yet.{" "}
            {canConfigure && (
              <Link href="/school/config/academic-years/new" className="text-primary hover:underline">
                Create one
              </Link>
            )}
          </Empty>
        ) : noTerms ? (
          <Empty>The academic years have no terms yet.</Empty>
        ) : !periodsLoading && rows.length === 0 ? (
          <Empty>
            No periods yet: the school day&apos;s periods are the rows of the timetable.{" "}
            {canConfigure && (
              <Link href="/school/config/periods" className="text-primary hover:underline">
                Set up periods
              </Link>
            )}
          </Empty>
        ) : !pickValue ? (
          <Empty>Choose a {pickNoun} to see its week.</Empty>
        ) : (
          <>
            {timetable && (
              <p className="text-[13px] text-muted-foreground">
                {slots.length === 0
                  ? "No lessons yet: 0 lessons this week."
                  : `${plural(slots.length, "lesson")} a week.`}
                {timetable.slots.length === 0 && editHref && canUpdate && (
                  <>
                    {" "}
                    <Link href={editHref} className="text-primary hover:underline">
                      Fill in the week
                    </Link>
                  </>
                )}
              </p>
            )}
            {error && !timetable ? null : isLoading && !timetable ? (
              <div className="h-40 animate-pulse rounded-lg bg-muted/40" aria-label="Loading" />
            ) : (
              <WeekGrid
                periods={rows}
                days={days}
                schoolDays={schoolDays}
                cellClassName="min-w-[9rem]"
                renderCell={(day, period) =>
                  slots
                    .filter((s) => s.weekday === day && s.period_id === period.id)
                    .map((s) => (
                      <LessonCard
                        key={s.id}
                        slot={s}
                        showClass={view !== "class"}
                        showTeacher={view !== "teacher"}
                        showRoom={view !== "room"}
                        classHref={(id) => timetableHref({ term_id: termId, view: "class", id })}
                        teacherHref={(id) => timetableHref({ term_id: termId, view: "teacher", id })}
                        roomHref={(room) => timetableHref({ term_id: termId, view: "room", id: room })}
                      />
                    ))
                }
              />
            )}
          </>
        )}
      </div>

      {copyOpen && year && (
        <TimetableCopyDialog year={year} termId={termId} onClose={() => setCopyOpen(false)} />
      )}
      <ConfirmDialog
        open={publishOpen}
        title={`Publish ${term?.name ?? "this term"} to Calendar?`}
        message={
          <div className="space-y-2">
            <p>
              Every lesson of {term?.name ?? "this term"}{" "}goes on its teacher&apos;s Calendar as a
              weekly event from {term ? formatDate(term.start_date) : "the term's start"} to{" "}
              {term ? formatDate(term.end_date) : "its end"}.
            </p>
            <p>
              The term&apos;s lesson events already on Calendars are replaced. No emails are sent.
              Lessons with no teacher, or whose teacher has no user account, are skipped and listed.
              No lesson is put on a school closure day.
            </p>
          </div>
        }
        confirmLabel="Publish"
        destructive={false}
        pending={publishMutation.isPending}
        error={publishMutation.error ? errorText(publishMutation.error, "Couldn't publish.") : undefined}
        onConfirm={() => publishMutation.mutate()}
        onCancel={() => setPublishOpen(false)}
      />
    </div>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-border px-6 py-12 text-center text-sm text-muted-foreground">
      {children}
    </div>
  );
}

export function TimetableContent() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <TimetableInner />
    </PermissionGate>
  );
}
