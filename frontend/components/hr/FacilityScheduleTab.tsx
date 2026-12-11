"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CalendarClock, Loader2, MapPin, UserPlus } from "lucide-react";
import { addDays, format, parseISO } from "date-fns";

import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  assignChildTaskPersonnel,
  assignTaskPersonnel,
  getPersonnelSchedule,
  type OpenTaskItem,
} from "@/lib/facility";
import { Modal } from "@/components/shared/Modal";
import { cn } from "@/lib/utils";

import { ConflictDialog } from "@/app/(dashboard)/calendar/components/ConflictDialog";
import { HourCapBanner } from "@/app/(dashboard)/facility/components/HourCapBanner";
import { ReservationTaskPicker } from "@/app/(dashboard)/facility/components/ReservationTaskPicker";
import { SkillMismatchNotice } from "@/app/(dashboard)/facility/components/SkillMismatchNotice";
import { useAssignmentConflict } from "@/app/(dashboard)/facility/components/useAssignmentConflict";

const RANGES = [
  { label: "Next 7 days", value: 7 },
  { label: "Next 30 days", value: 30 },
];

/** One assignment, kept whole so a 409 can be replayed with `force`. `userId`
 * rides along because `ReservationTaskPicker`'s assignee select is editable —
 * it is seeded with this employee but does not have to stay there. */
interface AssignInput {
  item: OpenTaskItem;
  userId: string;
}

function SkeletonRow() {
  return (
    <div className="flex animate-pulse items-center gap-3 border-b border-border px-4 py-3 last:border-0">
      <div className="h-3 w-32 rounded bg-muted" />
      <div className="h-3 w-40 rounded bg-muted" />
      <div className="ml-auto h-3 w-20 rounded bg-muted" />
    </div>
  );
}

/** ERP-536 — the employee's own upcoming facility work, plus (for anyone with
 * `facility.create`/`update`) an "Assign to Task" action over the open-tasks
 * queue. Visible to everyone: an employee should be able to see their own
 * schedule. The assign action is gated on the Facility permission alone —
 * viewing your own profile does not let you staff yourself. */
export function FacilityScheduleTab({
  employeeUserId,
  canAssign,
}: {
  employeeUserId: string;
  canAssign: boolean;
}) {
  const qc = useQueryClient();
  const conflict = useAssignmentConflict();

  const [days, setDays] = useState(7);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [assignError, setAssignError] = useState<string | null>(null);
  /** The assignment a 409 rejected, replayed with `force` on override. */
  const [pendingAssign, setPendingAssign] = useState<AssignInput | null>(null);

  const params = useMemo(
    () => ({
      date_from: format(new Date(), "yyyy-MM-dd"),
      date_to: format(addDays(new Date(), days - 1), "yyyy-MM-dd"),
    }),
    [days],
  );

  const {
    data: items = [],
    isLoading: loading,
    error,
  } = useQuery({
    queryKey: queryKeys.facility.personnelSchedule.list(employeeUserId, params),
    queryFn: () => getPersonnelSchedule(employeeUserId, params),
  });

  const rows = useMemo(
    () => [...items].sort((a, b) => a.scheduled_start.localeCompare(b.scheduled_start)),
    [items],
  );

  const { mutate: assign, isPending: assigning } = useMutation({
    // Returns void rather than the two endpoints' different response shapes —
    // nothing here reads the body, the invalidations below refetch instead.
    mutationFn: async ({ item, userId, force }: AssignInput & { force: boolean }) => {
      // Same branch as `SchedulerGrid`: a child task's personnel are facility
      // link rows, not the task event's calendar attendees.
      if (item.kind === "child_task") {
        await assignChildTaskPersonnel(item.id, userId, force);
      } else {
        await assignTaskPersonnel(item.id, userId, force);
      }
    },
    onSuccess: () => {
      setPendingAssign(null);
      qc.invalidateQueries({ queryKey: queryKeys.facility.personnelSchedule.all() });
      qc.invalidateQueries({ queryKey: queryKeys.facility.openTasks.all() });
    },
    onError: (err, { item, userId }) => {
      setPendingAssign({ item, userId });
      if (!conflict.handleError(err)) {
        setAssignError(
          err instanceof ApiError ? err.message : "Failed to assign this task.",
        );
      }
    },
  });

  function handleAssign(item: OpenTaskItem, userId: string) {
    setAssignError(null);
    conflict.clear();
    assign({ item, userId, force: false });
  }

  function handleOverride() {
    const pending = pendingAssign;
    conflict.clear();
    if (pending) assign({ ...pending, force: true });
  }

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-border bg-card">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <div className="flex items-center gap-2">
            <CalendarClock className="size-4 text-primary" />
            <h3 className="text-sm font-semibold text-foreground">Upcoming Facility Work</h3>
          </div>
          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1">
              {RANGES.map((r) => (
                <button
                  key={r.value}
                  type="button"
                  onClick={() => setDays(r.value)}
                  className={cn(
                    "cursor-pointer rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                    days === r.value
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {r.label}
                </button>
              ))}
            </div>
            {canAssign && (
              <button
                type="button"
                onClick={() => {
                  setAssignError(null);
                  conflict.clear();
                  setPickerOpen(true);
                }}
                className="flex cursor-pointer items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground transition-colors hover:bg-primary/90"
              >
                <UserPlus className="size-3.5" />
                Assign to Task
              </button>
            )}
          </div>
        </div>

        {error && (
          <div className="m-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {error.message}
          </div>
        )}
        {assignError && (
          <div className="m-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {assignError}
          </div>
        )}
        {conflict.conflict?.kind === "hour_cap" && (
          <div className="m-4">
            <HourCapBanner
              caps={conflict.hourCaps}
              message={conflict.conflict.message}
              onOverride={pendingAssign ? handleOverride : undefined}
              overriding={assigning}
              overrideLabel="Assign anyway"
            />
          </div>
        )}
        {/* Non-overridable: this employee holds no approved competency for the
            task, so there is no "assign anyway" to offer. */}
        {conflict.conflict?.kind === "skill_mismatch" && (
          <div className="m-4">
            <SkillMismatchNotice
              mismatches={conflict.skillMismatches}
              message={conflict.conflict.message}
            />
          </div>
        )}

        {loading ? (
          <div>
            {Array.from({ length: 4 }).map((_, i) => (
              <SkeletonRow key={i} />
            ))}
          </div>
        ) : rows.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-2 py-12 text-center">
            <CalendarClock className="size-10 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">Nothing scheduled</p>
            <p className="text-xs text-muted-foreground">
              No facility tasks are assigned in the next {days} days.
            </p>
          </div>
        ) : (
          <ul>
            {rows.map((item) => (
              <li
                key={`${item.kind}-${item.id}`}
                className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border px-4 py-3 last:border-0"
              >
                <span className="w-44 shrink-0 font-mono text-xs tabular-nums text-foreground">
                  {format(parseISO(item.scheduled_start), "EEE MMM d, h:mm a")}
                </span>
                <span className="text-sm text-foreground">{item.task_type_name}</span>
                {/* A child task hangs off a schedule detail and has no room. */}
                {item.kind === "child_task" ? (
                  <span className="rounded-full bg-muted px-2 py-0.5 text-[10px] uppercase tracking-wide text-muted-foreground">
                    Child task
                  </span>
                ) : (
                  <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    <MapPin className="size-3 shrink-0" />
                    {item.room_name ?? "—"}
                  </span>
                )}
                <span className="ml-auto text-xs text-muted-foreground">
                  {item.reservation_no}
                </span>
              </li>
            ))}
          </ul>
        )}

        {assigning && (
          <p className="flex items-center gap-1.5 px-4 pb-3 text-xs text-muted-foreground">
            <Loader2 className="size-3.5 animate-spin" /> Assigning…
          </p>
        )}
      </div>

      <Modal
        open={pickerOpen}
        onClose={() => setPickerOpen(false)}
        title="Assign to Task"
        maxWidth="max-w-3xl"
      >
        <ReservationTaskPicker
          onAssign={handleAssign}
          defaultUserId={employeeUserId}
          assigning={assigning}
        />
      </Modal>

      {/* No `onSuggestSlots` here: this screen can only assign an occurrence as
          it stands, so a suggested slot would have nowhere to be applied.
          Moving an occurrence to a different time is the Scheduler's job. */}
      <ConflictDialog
        open={conflict.dialogOpen}
        conflicts={conflict.dialogConflicts}
        message={conflict.conflict?.message}
        kind={conflict.conflict?.kind === "leave" ? "leave" : "calendar"}
        timeZone="UTC"
        onClose={conflict.clear}
        onOverride={handleOverride}
        overriding={assigning}
      />
    </div>
  );
}
