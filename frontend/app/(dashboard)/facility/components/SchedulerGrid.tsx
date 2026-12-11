"use client";

import { useCallback, useMemo, useState } from "react";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  DndContext,
  PointerSensor,
  pointerWithin,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import { AlertCircle, CalendarRange, Loader2, Users } from "lucide-react";
import {
  addDays,
  differenceInCalendarDays,
  format,
  getHours,
  getMinutes,
  getSeconds,
  parseISO,
  set,
} from "date-fns";

import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { fetchAllPages, getEmployees, type EmployeeListItem } from "@/lib/hr";
import {
  assignChildTaskPersonnel,
  assignTaskPersonnel,
  getOpenTasks,
  getPersonnelSchedule,
  rescheduleTask,
  unassignChildTaskPersonnel,
  unassignTaskPersonnel,
  type OpenTaskItem,
  type PersonnelScheduleItem,
} from "@/lib/facility";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { cn } from "@/lib/utils";

import { ConflictDialog } from "@/app/(dashboard)/calendar/components/ConflictDialog";

import { HourCapBanner } from "./HourCapBanner";
import { SchedulerTaskChip, type SchedulerBlock } from "./SchedulerTaskChip";
import { SkillMismatchNotice } from "./SkillMismatchNotice";
import { useAssignmentConflict } from "./useAssignmentConflict";

/** Hard ceiling on rendered columns — the filter bar allows any range, and a
 * multi-year one would otherwise build thousands of droppables. */
const MAX_DAYS = 31;

export interface SchedulerFilters {
  dateFrom: string;
  dateTo: string;
  /** Server-side for open tasks, client-side for personnel schedules. */
  taskTypeId: string;
  /** Matched by name: `PersonnelScheduleItem` carries `room_name` but no id. */
  roomName: string;
  reservationId: string;
  taskId: string;
}

/** What a `useDroppable` cell hands back on drop. `userId: null` is the
 * Unassigned row. */
interface DropTarget {
  userId: string | null;
  date: string;
}

type SchedulerOp =
  | { type: "assign"; block: SchedulerBlock; userId: string }
  | { type: "unassign"; block: SchedulerBlock; userId: string }
  | { type: "reschedule"; block: SchedulerBlock; date: string };

interface OpSnapshot {
  open: [readonly unknown[], OpenTaskItem[] | undefined][];
  sched: [readonly unknown[], PersonnelScheduleItem[] | undefined][];
}

function dayKey(iso: string): string {
  return format(parseISO(iso), "yyyy-MM-dd");
}

/** Move an occurrence to `targetDate`, preserving its time-of-day and duration
 * — a drag across columns changes the day, never the appointment length. */
function shiftToDate(block: SchedulerBlock, targetDate: string) {
  const oldStart = parseISO(block.scheduledStart);
  const durationMs = Math.max(0, parseISO(block.scheduledEnd).getTime() - oldStart.getTime());
  const newStart = set(parseISO(targetDate), {
    hours: getHours(oldStart),
    minutes: getMinutes(oldStart),
    seconds: getSeconds(oldStart),
    milliseconds: 0,
  });
  return {
    new_start_at: newStart.toISOString(),
    new_end_at: new Date(newStart.getTime() + durationMs).toISOString(),
  };
}

function byStart(a: { scheduled_start: string }, b: { scheduled_start: string }): number {
  return a.scheduled_start.localeCompare(b.scheduled_start);
}

function openTaskToBlock(t: OpenTaskItem): SchedulerBlock {
  return {
    id: t.id,
    kind: t.kind,
    taskTypeId: t.task_type_id,
    taskTypeName: t.task_type_name,
    roomName: t.room_name,
    reservationId: t.reservation_id,
    reservationNo: t.reservation_no,
    scheduledStart: t.scheduled_start,
    scheduledEnd: t.scheduled_end,
    calendarEventId: t.calendar_event_id,
    userId: null,
    assignedCount: t.assigned_count,
    expectedCount: t.expected_count,
    studyColor: t.study_color,
  };
}

function scheduleItemToBlock(t: PersonnelScheduleItem, userId: string): SchedulerBlock {
  return {
    id: t.id,
    kind: t.kind,
    taskTypeId: t.task_type_id,
    taskTypeName: t.task_type_name,
    roomName: t.room_name,
    reservationId: t.reservation_id,
    reservationNo: t.reservation_no,
    scheduledStart: t.scheduled_start,
    scheduledEnd: t.scheduled_end,
    calendarEventId: t.calendar_event_id,
    userId,
    assignedCount: null,
    expectedCount: null,
    studyColor: t.study_color,
  };
}

function blockToScheduleItem(block: SchedulerBlock): PersonnelScheduleItem {
  return {
    id: block.id,
    kind: block.kind,
    task_type_id: block.taskTypeId,
    task_type_name: block.taskTypeName,
    room_name: block.roomName,
    reservation_id: block.reservationId,
    reservation_no: block.reservationNo,
    scheduled_start: block.scheduledStart,
    scheduled_end: block.scheduledEnd,
    calendar_event_id: block.calendarEventId ?? "",
    study_color: block.studyColor,
  };
}

function employeeName(e: EmployeeListItem): string {
  return `${e.preferred_name?.trim() || e.first_name} ${e.last_name}`.trim();
}

/** ERP-535 — a plain personnel×date grid, the same shape as ERP-525's
 * `RoomAvailabilityGrid`, rather than FullCalendar's resource-timeline plugin
 * (Premium-only, not installed). Rows are employees with a linked user account;
 * the pinned amber row at the top holds every understaffed occurrence. */
export function SchedulerGrid({ filters }: { filters: SchedulerFilters }) {
  const qc = useQueryClient();
  const perms = useAppPermissions("facility");
  const conflict = useAssignmentConflict();
  const { clear: clearConflict } = conflict;

  const [error, setError] = useState<string | null>(null);
  /** The op a 409 rejected, replayed with `force` when the user overrides. */
  const [pendingOp, setPendingOp] = useState<SchedulerOp | null>(null);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
  );

  const days = useMemo(() => {
    const start = parseISO(filters.dateFrom);
    const span = differenceInCalendarDays(parseISO(filters.dateTo), start) + 1;
    const count = Math.min(Math.max(Number.isFinite(span) ? span : 1, 1), MAX_DAYS);
    return Array.from({ length: count }, (_, i) => format(addDays(start, i), "yyyy-MM-dd"));
  }, [filters.dateFrom, filters.dateTo]);

  const rangeParams = useMemo(
    () => ({ date_from: filters.dateFrom, date_to: filters.dateTo }),
    [filters.dateFrom, filters.dateTo],
  );

  const openTasksParams = useMemo(
    () => ({ ...rangeParams, task_type_id: filters.taskTypeId || undefined }),
    [rangeParams, filters.taskTypeId],
  );

  const {
    data: openTasks = [],
    isLoading: openLoading,
    error: openError,
  } = useQuery({
    queryKey: queryKeys.facility.openTasks.list(openTasksParams),
    queryFn: () => getOpenTasks(openTasksParams),
  });

  const {
    data: employees = [],
    isLoading: employeesLoading,
    error: employeesError,
  } = useQuery({
    queryKey: queryKeys.hr.employees.list({ status: "active", all: true }),
    queryFn: () =>
      fetchAllPages<EmployeeListItem>((page) =>
        getEmployees({ status: "active", page, size: 100 }),
      ),
    staleTime: 5 * 60 * 1000,
  });

  // Only employees with a linked user account can hold a calendar attendee row,
  // so they are the only ones the assign endpoints accept.
  const rows = useMemo(
    () =>
      employees
        .filter((e): e is EmployeeListItem & { user_id: string } => !!e.user_id)
        .map((e) => ({ userId: e.user_id, name: employeeName(e), jobTitle: e.job_title }))
        .sort((a, b) => a.name.localeCompare(b.name)),
    [employees],
  );

  const scheduleQueries = useQueries({
    queries: rows.map((row) => ({
      queryKey: queryKeys.facility.personnelSchedule.list(row.userId, rangeParams),
      queryFn: () => getPersonnelSchedule(row.userId, rangeParams),
    })),
  });

  const matchesFilters = useCallback(
    (block: SchedulerBlock) => {
      if (filters.taskTypeId && block.taskTypeId !== filters.taskTypeId) return false;
      if (filters.roomName && block.roomName !== filters.roomName) return false;
      if (filters.reservationId && block.reservationId !== filters.reservationId) return false;
      if (filters.taskId && block.id !== filters.taskId) return false;
      return true;
    },
    [filters.taskTypeId, filters.roomName, filters.reservationId, filters.taskId],
  );

  /** date → blocks, for the pinned Unassigned row. */
  const unassignedByDate = useMemo(() => {
    const map = new Map<string, SchedulerBlock[]>();
    for (const t of openTasks) {
      const block = openTaskToBlock(t);
      if (!matchesFilters(block)) continue;
      const key = dayKey(block.scheduledStart);
      map.set(key, [...(map.get(key) ?? []), block]);
    }
    return map;
  }, [openTasks, matchesFilters]);

  /** userId → date → blocks. Computed inline rather than memoized: `useQueries`
   * hands back a fresh result array on every render, so no dependency list can
   * make a memo here actually skip work. */
  const assignedByUser = new Map<string, Map<string, SchedulerBlock[]>>();
  rows.forEach((row, i) => {
    const byDate = new Map<string, SchedulerBlock[]>();
    for (const item of scheduleQueries[i]?.data ?? []) {
      const block = scheduleItemToBlock(item, row.userId);
      if (!matchesFilters(block)) continue;
      const key = dayKey(block.scheduledStart);
      byDate.set(key, [...(byDate.get(key) ?? []), block]);
    }
    assignedByUser.set(row.userId, byDate);
  });

  // ── optimistic cache plumbing ───────────────────────────────────────────

  const snapshot = useCallback(async (): Promise<OpSnapshot> => {
    await qc.cancelQueries({ queryKey: queryKeys.facility.openTasks.all() });
    await qc.cancelQueries({ queryKey: queryKeys.facility.personnelSchedule.all() });
    return {
      open: qc.getQueriesData<OpenTaskItem[]>({
        queryKey: queryKeys.facility.openTasks.all(),
      }),
      sched: qc.getQueriesData<PersonnelScheduleItem[]>({
        queryKey: queryKeys.facility.personnelSchedule.all(),
      }),
    };
  }, [qc]);

  const restore = useCallback(
    (ctx: OpSnapshot) => {
      for (const [key, data] of ctx.open) qc.setQueryData(key, data);
      for (const [key, data] of ctx.sched) qc.setQueryData(key, data);
    },
    [qc],
  );

  const applyOptimistic = useCallback(
    (op: SchedulerOp) => {
      const openKey = { queryKey: queryKeys.facility.openTasks.all() };
      const isSame = (r: OpenTaskItem) => r.id === op.block.id && r.kind === op.block.kind;

      if (op.type === "assign") {
        qc.setQueriesData<OpenTaskItem[]>(openKey, (data) =>
          (data ?? []).flatMap((r) => {
            if (!isSame(r) || r.assigned_user_ids.includes(op.userId)) return [r];
            const next = {
              ...r,
              assigned_count: r.assigned_count + 1,
              assigned_user_ids: [...r.assigned_user_ids, op.userId],
            };
            // The queue only lists understaffed work — a fully staffed
            // occurrence leaves it.
            return next.assigned_count >= next.expected_count ? [] : [next];
          }),
        );
        // Child-task personnel are facility link rows, not calendar attendees,
        // so they never surface in a personnel schedule (see
        // `getPersonnelSchedule`) — showing one there would only flicker.
        if (op.block.kind === "task") {
          qc.setQueryData<PersonnelScheduleItem[]>(
            queryKeys.facility.personnelSchedule.list(op.userId, rangeParams),
            (data) =>
              data ? [...data, blockToScheduleItem(op.block)].sort(byStart) : data,
          );
        }
        return;
      }

      if (op.type === "unassign") {
        // No synthetic re-insert into the open-tasks queue: a chip dragged out
        // of an employee row carries no `expected_count`, so the row can't be
        // rebuilt here. `onSettled` refetches it.
        qc.setQueriesData<OpenTaskItem[]>(openKey, (data) =>
          (data ?? []).map((r) =>
            isSame(r) && r.assigned_user_ids.includes(op.userId)
              ? {
                  ...r,
                  assigned_count: Math.max(0, r.assigned_count - 1),
                  assigned_user_ids: r.assigned_user_ids.filter((u) => u !== op.userId),
                }
              : r,
          ),
        );
        qc.setQueryData<PersonnelScheduleItem[]>(
          queryKeys.facility.personnelSchedule.list(op.userId, rangeParams),
          (data) => data?.filter((r) => r.id !== op.block.id),
        );
        return;
      }

      const times = shiftToDate(op.block, op.date);
      qc.setQueriesData<OpenTaskItem[]>(openKey, (data) =>
        (data ?? []).map((r) =>
          isSame(r)
            ? { ...r, scheduled_start: times.new_start_at, scheduled_end: times.new_end_at }
            : r,
        ),
      );
      if (op.block.userId) {
        qc.setQueryData<PersonnelScheduleItem[]>(
          queryKeys.facility.personnelSchedule.list(op.block.userId, rangeParams),
          (data) =>
            data
              ?.map((r) =>
                r.id === op.block.id
                  ? {
                      ...r,
                      scheduled_start: times.new_start_at,
                      scheduled_end: times.new_end_at,
                    }
                  : r,
              )
              .sort(byStart),
        );
      }
    },
    [qc, rangeParams],
  );

  const { mutateAsync: runOp, isPending: mutating } = useMutation({
    mutationFn: async ({ op, force }: { op: SchedulerOp; force: boolean }) => {
      if (op.type === "assign") {
        if (op.block.kind === "child_task") {
          await assignChildTaskPersonnel(op.block.id, op.userId, force);
        } else {
          await assignTaskPersonnel(op.block.id, op.userId, force);
        }
        return;
      }
      if (op.type === "unassign") {
        if (op.block.kind === "child_task") {
          await unassignChildTaskPersonnel(op.block.id, op.userId);
        } else {
          await unassignTaskPersonnel(op.block.id, op.userId);
        }
        return;
      }
      await rescheduleTask(op.block.id, shiftToDate(op.block, op.date));
    },
    onMutate: async ({ op }) => {
      const ctx = await snapshot();
      applyOptimistic(op);
      return ctx;
    },
    onError: (err, { op }, ctx) => {
      // Rolling back first is what "declining a conflict reverts the drag"
      // means — the chip is already back in place by the time the dialog opens.
      if (ctx) restore(ctx);
      setPendingOp(op);
      if (!conflict.handleError(err)) {
        setError(err instanceof ApiError ? err.message : "Failed to update the schedule.");
      }
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: queryKeys.facility.openTasks.all() });
      qc.invalidateQueries({ queryKey: queryKeys.facility.personnelSchedule.all() });
    },
  });

  const dispatch = useCallback(
    async (op: SchedulerOp, force = false): Promise<boolean> => {
      try {
        await runOp({ op, force });
        setPendingOp(null);
        return true;
      } catch {
        // Already classified in `onError`; swallowed so `mutateAsync` doesn't
        // surface as an unhandled rejection.
        return false;
      }
    },
    [runOp],
  );

  const moveBetweenPeople = useCallback(
    async (block: SchedulerBlock, fromUserId: string, toUserId: string) => {
      if (!(await dispatch({ type: "unassign", block, userId: fromUserId }))) return;
      // If this leg fails the occurrence stays unassigned — that is the real
      // server state, and better than a chip sitting under the wrong person.
      await dispatch({
        type: "assign",
        block: { ...block, userId: null },
        userId: toUserId,
      });
    },
    [dispatch],
  );

  const handleDragEnd = useCallback(
    (event: DragEndEvent) => {
      const block = event.active.data.current?.block as SchedulerBlock | undefined;
      const target = event.over?.data.current as DropTarget | undefined;
      if (!block || !target) return;

      setError(null);
      clearConflict();

      const sameUser = block.userId === target.userId;
      const sameDate = dayKey(block.scheduledStart) === target.date;
      if (sameUser && sameDate) return;

      if (!sameUser && !sameDate) {
        setError(
          "Move an occurrence to a different person or to a different day — not both in one drag.",
        );
        return;
      }

      if (sameUser) {
        if (block.kind === "child_task") {
          setError(
            "Child tasks take their timing from their schedule and can't be moved to another day here.",
          );
          return;
        }
        void dispatch({ type: "reschedule", block, date: target.date });
        return;
      }

      if (block.userId === null && target.userId !== null) {
        void dispatch({ type: "assign", block, userId: target.userId });
      } else if (block.userId !== null && target.userId === null) {
        void dispatch({ type: "unassign", block, userId: block.userId });
      } else if (block.userId !== null && target.userId !== null) {
        void moveBetweenPeople(block, block.userId, target.userId);
      }
    },
    [clearConflict, dispatch, moveBetweenPeople],
  );

  const handleOverride = useCallback(() => {
    const op = pendingOp;
    clearConflict();
    // Only assignment runs the availability check, so it is the only op with a
    // `force` override to replay.
    if (op?.type === "assign") void dispatch(op, true);
  }, [clearConflict, dispatch, pendingOp]);

  const handleChipUnassign = useCallback(
    (block: SchedulerBlock) => {
      if (!block.userId) return;
      setError(null);
      clearConflict();
      void dispatch({ type: "unassign", block, userId: block.userId });
    },
    [clearConflict, dispatch],
  );

  const loading = openLoading || employeesLoading;
  const loadError = openError ?? employeesError;
  const dragDisabled = !perms.canUpdate || mutating;

  return (
    <div className="flex flex-1 flex-col gap-3 overflow-hidden p-4">
      {loadError && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {loadError.message}
        </div>
      )}
      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {error}
        </div>
      )}
      {conflict.conflict?.kind === "hour_cap" && (
        <HourCapBanner
          caps={conflict.hourCaps}
          message={conflict.conflict.message}
          onOverride={pendingOp?.type === "assign" ? handleOverride : undefined}
          overriding={mutating}
          overrideLabel="Assign anyway"
        />
      )}
      {/* No override counterpart: the competency gate ignores `force`, so the
          drag is simply refused and the chip has already been rolled back. */}
      {conflict.conflict?.kind === "skill_mismatch" && (
        <SkillMismatchNotice
          mismatches={conflict.skillMismatches}
          message={conflict.conflict.message}
        />
      )}
      {!perms.canUpdate && (
        <p className="text-xs text-muted-foreground">
          You have read-only access to Facility — occurrences can be inspected but not
          reassigned.
        </p>
      )}

      <DndContext
        sensors={sensors}
        // pointerWithin, not closestCenter: this is a 2D grid of drop targets,
        // so the cell actually under the pointer is the intent — an unrelated
        // neighbouring cell must never win by proximity.
        collisionDetection={pointerWithin}
        onDragEnd={handleDragEnd}
      >
        <div className="min-h-0 flex-1 overflow-auto rounded-xl border border-border bg-card">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr>
                <th className="sticky left-0 top-0 z-30 h-9 min-w-52 border-b border-border bg-muted/95 px-3 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground backdrop-blur">
                  Personnel
                </th>
                {days.map((d) => (
                  <th
                    key={d}
                    className="sticky top-0 z-20 h-9 min-w-32 whitespace-nowrap border-b border-border bg-muted/95 px-2 text-center text-xs font-medium text-muted-foreground backdrop-blur"
                  >
                    {format(parseISO(d), "EEE M/d")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {/* Pinned directly beneath the 36px-tall header row. */}
              <tr>
                <th className="sticky left-0 top-9 z-30 min-w-52 border-b border-border bg-amber-50 px-3 py-2 text-left align-top dark:bg-amber-950/60">
                  <span className="block text-xs font-semibold text-amber-900 dark:text-amber-200">
                    Unassigned
                  </span>
                  <span className="block text-[11px] font-normal text-amber-800/80 dark:text-amber-300/80">
                    Needs staffing
                  </span>
                </th>
                {days.map((d) => (
                  <DropCell
                    key={d}
                    id={`unassigned:${d}`}
                    target={{ userId: null, date: d }}
                    disabled={dragDisabled}
                    className="sticky top-9 z-10 border-b border-border bg-amber-50 dark:bg-amber-950/60"
                  >
                    {(unassignedByDate.get(d) ?? []).map((block) => (
                      <SchedulerTaskChip
                        key={`${block.kind}-${block.id}`}
                        block={block}
                        disabled={dragDisabled}
                      />
                    ))}
                  </DropCell>
                ))}
              </tr>

              {loading &&
                Array.from({ length: 5 }).map((_, i) => (
                  <tr key={`skeleton-${i}`} className="animate-pulse border-b border-border">
                    <td className="sticky left-0 z-10 bg-card px-3 py-3">
                      <div className="h-3 w-32 rounded bg-muted" />
                    </td>
                    {days.map((d) => (
                      <td key={d} className="px-2 py-3">
                        <div className="h-6 rounded bg-muted" />
                      </td>
                    ))}
                  </tr>
                ))}

              {!loading &&
                rows.map((row) => {
                  const byDate = assignedByUser.get(row.userId);
                  return (
                    <tr key={row.userId} className="border-b border-border last:border-0">
                      <td className="sticky left-0 z-10 min-w-52 bg-card px-3 py-2 align-top">
                        <span className="block text-sm font-medium text-foreground">
                          {row.name}
                        </span>
                        {row.jobTitle && (
                          <span className="block text-xs text-muted-foreground">
                            {row.jobTitle}
                          </span>
                        )}
                      </td>
                      {days.map((d) => (
                        <DropCell
                          key={d}
                          id={`emp:${row.userId}:${d}`}
                          target={{ userId: row.userId, date: d }}
                          disabled={dragDisabled}
                        >
                          {(byDate?.get(d) ?? []).map((block) => (
                            <SchedulerTaskChip
                              key={`${block.kind}-${block.id}`}
                              block={block}
                              disabled={dragDisabled}
                              onUnassign={handleChipUnassign}
                              unassigning={mutating}
                            />
                          ))}
                        </DropCell>
                      ))}
                    </tr>
                  );
                })}
            </tbody>
          </table>

          {!loading && rows.length === 0 && (
            <div className="flex flex-col items-center justify-center gap-3 py-20 text-center">
              <Users className="size-12 text-primary/20" />
              <p className="text-sm font-semibold text-foreground">No schedulable personnel</p>
              <p className="text-xs text-muted-foreground">
                Only active employees with a linked user account can be assigned to tasks.
              </p>
            </div>
          )}

          {!loading && rows.length > 0 && unassignedByDate.size === 0 && (
            <div className="flex items-center justify-center gap-2 border-t border-border py-6 text-center text-xs text-muted-foreground">
              <CalendarRange className="size-4 text-primary/30" />
              Nothing is waiting for staffing in this range.
            </div>
          )}
        </div>
      </DndContext>

      {mutating && (
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Loader2 className="size-3.5 animate-spin" /> Updating schedule…
        </p>
      )}

      <ConflictDialog
        open={conflict.dialogOpen}
        conflicts={conflict.dialogConflicts}
        message={conflict.conflict?.message}
        kind={conflict.conflict?.kind === "leave" ? "leave" : "calendar"}
        timeZone="UTC"
        onClose={clearConflict}
        onOverride={handleOverride}
        overriding={mutating}
      />
    </div>
  );
}

/** One personnel×date cell. Also the drop target for the Unassigned row, where
 * `target.userId` is null. */
function DropCell({
  id,
  target,
  disabled,
  className,
  children,
}: {
  id: string;
  target: DropTarget;
  disabled: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  const { setNodeRef, isOver } = useDroppable({ id, data: target, disabled });

  return (
    <td
      ref={setNodeRef}
      className={cn(
        "min-w-32 p-0.5 align-top",
        isOver && !disabled && "ring-2 ring-inset ring-primary/60",
        className,
      )}
    >
      <div className="flex min-h-10 flex-col gap-1">{children}</div>
    </td>
  );
}
