"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, ArrowRight, CalendarClock, Plus, Users } from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { useSettings } from "@/context/settings-context";
import { listCompanyUsers, type UserOption } from "@/lib/calendar";
import { queryKeys } from "@/lib/query-keys";
import {
  getOpenTasks,
  getReservationSummary,
  getTaskTypes,
  listScheduleDetails,
  type ReservationResponse,
  type SchedulePattern,
  type ScheduleDetailResponse,
} from "@/lib/facility";

import { BloodCollectionEditor } from "./BloodCollectionEditor";
import { ChildTaskEditor } from "./ChildTaskEditor";
import { ScheduleDetailFormModal } from "./ScheduleDetailFormModal";
import { ScheduleGroupEditor } from "./ScheduleGroupEditor";

const PATTERN_LABELS: Record<SchedulePattern, string> = {
  single: "Single occurrence",
  every_day: "Every day",
  weekdays_only: "Weekdays only",
  custom: "Custom dates",
};

function displayName(user: UserOption | undefined, userId: string): string {
  if (!user) return userId.slice(0, 8);
  return user.full_name?.trim() || user.email;
}

/** Trim the backend's `HH:MM:SS` time to `HH:MM` for display. */
function shortTime(time: string): string {
  return time.slice(0, 5);
}

/** One cell of the read-only "Facility Management Details" card. */
function ManagementInfo({ label, value }: { label: string; value: string | null }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-[11px] text-muted-foreground">{label}</span>
      <span className="text-xs text-foreground">{value || "—"}</span>
    </div>
  );
}

/** ERP-526 — setup-time personnel assignment for a reservation. The schedule
 * detail is the *template* (who normally does this task, on what pattern);
 * per-occurrence attendance lives on each generated task's calendar event and
 * is edited on the scheduler, which is why the occurrence view here is
 * read-only and links out. */
export function ScheduleDetailSection({
  reservation,
}: {
  reservation: ReservationResponse;
}) {
  const { formatDate } = useSettings();
  const [formOpen, setFormOpen] = useState(false);
  const reservationId = reservation.id;
  const checkinDate = reservation.checkin_date;
  const checkoutDate = reservation.checkout_date;

  const {
    data: details = [],
    isLoading: loading,
    error,
  } = useQuery({
    queryKey: queryKeys.facility.scheduleDetails.list(reservationId),
    queryFn: () => listScheduleDetails(reservationId),
  });

  const { data: taskTypes = [] } = useQuery({
    queryKey: queryKeys.facility.taskTypes(),
    queryFn: () => getTaskTypes(),
    staleTime: 5 * 60 * 1000,
  });

  const { data: users = [] } = useQuery({
    queryKey: queryKeys.users.directory(),
    queryFn: () => listCompanyUsers(),
    staleTime: 5 * 60 * 1000,
  });

  // The reservation detail response carries room *ids* on its lines; the summary
  // endpoint is the one read that already resolves them to names, so the
  // management card below reuses it rather than fetching the room catalog.
  const { data: summary } = useQuery({
    queryKey: queryKeys.facility.reservationSummary(reservationId),
    queryFn: () => getReservationSummary(reservationId),
    staleTime: 5 * 60 * 1000,
  });

  // Understaffed occurrences generated for this reservation, so a coordinator
  // can see at a glance that a saved schedule still needs people on the day.
  // Scoped to the reservation's own window and filtered client-side — the
  // open-tasks endpoint takes a date range but no reservation filter.
  const { data: openTasks = [] } = useQuery({
    queryKey: queryKeys.facility.openTasks.list({
      date_from: checkinDate,
      date_to: checkoutDate,
    }),
    queryFn: () => getOpenTasks({ date_from: checkinDate, date_to: checkoutDate }),
    enabled: details.length > 0,
  });

  const taskTypeById = useMemo(
    () => new Map(taskTypes.map((t) => [t.id, t])),
    [taskTypes],
  );
  const userById = useMemo(() => new Map(users.map((u) => [u.id, u])), [users]);

  const unstaffedByTaskType = useMemo(() => {
    const counts = new Map<string, number>();
    for (const t of openTasks) {
      if (t.reservation_id !== reservationId) continue;
      counts.set(t.task_type_id, (counts.get(t.task_type_id) ?? 0) + 1);
    }
    return counts;
  }, [openTasks, reservationId]);

  function occurrenceSummary(detail: ScheduleDetailResponse): string {
    if (detail.schedule_pattern === "custom") {
      const n = detail.selected_dates?.length ?? 0;
      return `${n} date${n === 1 ? "" : "s"}`;
    }
    // The detail's own `start_date` is the anchor. It is null only on rows
    // written before that column existed, which the backend still anchors on
    // the reservation's check-in — so the fallback matches what actually got
    // materialized for them.
    const anchor = formatDate(detail.start_date ?? checkinDate);
    if (detail.schedule_pattern === "single") return `1 occurrence on ${anchor}`;
    return `${PATTERN_LABELS[detail.schedule_pattern]} from ${anchor}`;
  }

  return (
    <>
      <div className="rounded-xl border border-border bg-card">
        <div className="flex items-center justify-between px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
          <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
            Personnel Schedules
          </h2>
          <PermissionGate appId="facility" action="update">
            <button
              onClick={() => setFormOpen(true)}
              className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              <Plus className="size-3.5" />
              Add Schedule
            </button>
          </PermissionGate>
        </div>

        <div className="px-4 py-4 flex flex-col gap-3">
          {/* Read-only "who's running this study" context, so a coordinator
              staffing tasks doesn't have to scroll back up (or open the
              reservation) to check the roles. */}
          <div className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-muted/20 px-3 py-2.5 sm:grid-cols-3">
            <ManagementInfo label="Study Number" value={reservation.study_number} />
            <ManagementInfo
              label={`Room${(summary?.room_names.length ?? 0) === 1 ? "" : "s"}`}
              value={summary?.room_names.join(", ") || null}
            />
            <ManagementInfo label="Study Director" value={reservation.study_director} />
            <ManagementInfo label="Coordinator" value={reservation.coordinator} />
            <ManagementInfo
              label="Lead Technician"
              value={reservation.lead_technician}
            />
          </div>

          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" /> {error.message}
            </div>
          )}

          {loading &&
            Array.from({ length: 2 }).map((_, i) => (
              <div
                key={i}
                className="animate-pulse rounded-lg border border-border px-3 py-3 flex flex-col gap-2"
              >
                <div className="h-3 w-40 rounded bg-muted" />
                <div className="h-2.5 w-64 rounded bg-muted" />
              </div>
            ))}

          {!loading && details.length === 0 && !error && (
            <div className="flex flex-col items-center justify-center py-10 gap-2 text-center">
              <CalendarClock className="size-8 text-primary/20" />
              <p className="text-sm font-semibold text-foreground">No schedules yet</p>
              <p className="text-xs text-muted-foreground">
                Add a schedule to assign personnel to this reservation&apos;s tasks.
              </p>
            </div>
          )}

          {!loading &&
            details.map((detail) => {
              const unstaffed = unstaffedByTaskType.get(detail.task_type_id) ?? 0;
              // Display-only anchor for the blood-collection preview — the
              // backend's _schedule_detail_base_date stays the real source
              // of truth (custom's earliest selected date, otherwise the
              // detail's own start_date).
              const baseDate =
                detail.schedule_pattern === "custom" && detail.selected_dates?.length
                  ? [...detail.selected_dates].sort()[0]
                  : (detail.start_date ?? checkinDate);
              return (
                <div
                  key={detail.id}
                  className="rounded-lg border border-border px-3 py-3 flex flex-col gap-2.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-col gap-0.5">
                      <span className="text-sm font-medium text-foreground">
                        {taskTypeById.get(detail.task_type_id)?.skill_name ?? "Task"}
                      </span>
                      <span className="text-xs text-muted-foreground">
                        {PATTERN_LABELS[detail.schedule_pattern]} ·{" "}
                        {shortTime(detail.start_time)} · {detail.no_of_test_systems} test
                        system{detail.no_of_test_systems === 1 ? "" : "s"}
                        {detail.dosing_interval_minutes != null
                          ? ` · ${detail.dosing_interval_minutes} min dosing interval`
                          : ""}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      {unstaffed > 0 && (
                        <span className="rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-700 dark:bg-amber-950 dark:text-amber-300">
                          {unstaffed} occurrence{unstaffed === 1 ? "" : "s"} need staffing
                        </span>
                      )}
                      <Link
                        href={`/facility/scheduler?reservation_id=${reservationId}`}
                        className="flex items-center gap-1 text-xs font-medium text-primary hover:underline"
                      >
                        View on Scheduled
                        <ArrowRight className="size-3" />
                      </Link>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    <Users className="size-3.5 text-muted-foreground" />
                    {detail.plan_id ? (
                      detail.occurrence_people?.length ? (
                        <>
                          {detail.occurrence_people.map((p) => (
                            <span
                              key={p.user_id}
                              className="rounded-full border border-border bg-muted/40 px-2 py-0.5 text-xs text-foreground"
                              title={`On ${p.occurrences} occurrence${p.occurrences === 1 ? "" : "s"}`}
                            >
                              {p.name}
                              <span className="ml-1 text-muted-foreground">×{p.occurrences}</span>
                            </span>
                          ))}
                          <span className="text-xs text-muted-foreground">staffed per date by the study planner</span>
                        </>
                      ) : (
                        <span className="text-xs text-muted-foreground">Nobody yet: the study planner staffs each date.</span>
                      )
                    ) : null}
                    {detail.personnel_links.map((link) => (
                      <span
                        key={link.id}
                        className="rounded-full border border-border bg-muted/40 px-2 py-0.5 text-xs text-foreground"
                      >
                        {displayName(userById.get(link.user_id), link.user_id)}
                        {link.is_primary && (
                          <span className="ml-1 text-[10px] uppercase tracking-wide text-primary">
                            primary
                          </span>
                        )}
                      </span>
                    ))}
                  </div>

                  <p className="text-xs text-muted-foreground">
                    {occurrenceSummary(detail)}
                    {detail.calendar_event_id ? " · on calendar" : ""}
                    {detail.allow_overtime ? " · overtime override" : ""}
                    {detail.is_non_skilled ? " · no certification required" : ""}
                  </p>

                  {detail.dosing_interval_minutes != null && (
                    <div className="pt-2 border-t border-border">
                      <ScheduleGroupEditor
                        scheduleDetailId={detail.id}
                        dosingIntervalMinutes={detail.dosing_interval_minutes}
                        noOfTestSystems={detail.no_of_test_systems}
                        schedulePattern={detail.schedule_pattern}
                      />
                    </div>
                  )}

                  <div className="pt-2 border-t border-border">
                    <BloodCollectionEditor
                      scheduleDetailId={detail.id}
                      baseDate={baseDate}
                      baseTime={detail.start_time}
                      speciesId={reservation.species_id}
                      isNonSkilled={detail.is_non_skilled}
                    />
                  </div>

                  <div className="pt-2 border-t border-border">
                    <ChildTaskEditor
                      scheduleDetailId={detail.id}
                      checkinDate={checkinDate}
                      checkoutDate={checkoutDate}
                      speciesId={reservation.species_id}
                      isNonSkilled={detail.is_non_skilled}
                    />
                  </div>
                </div>
              );
            })}
        </div>
      </div>

      <ScheduleDetailFormModal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        reservationId={reservationId}
        checkinDate={checkinDate}
        checkoutDate={checkoutDate}
        speciesId={reservation.species_id}
        maxTestSystems={reservation.no_of_test_systems}
      />
    </>
  );
}
