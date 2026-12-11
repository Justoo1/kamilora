"use client";

import { useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  ClipboardCheck,
  LayoutGrid,
  List,
  Loader2,
  MapPin,
} from "lucide-react";

import { useSettings } from "@/context/settings-context";
import { ApiError } from "@/lib/api-client";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import {
  completeChildTask,
  completeTask,
  getMyTodayTasks,
  type TodayTaskItem,
} from "@/lib/facility";
import { cn } from "@/lib/utils";

import { ActivityCard } from "./TodayActivityDashboardContent";
import { PlanTaskButton } from "./planner/PlanTaskButton";
import { RoomPinButton } from "./planner/RoomPinButton";

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3">
        <div className="h-3 w-24 rounded bg-muted" />
      </td>
      <td className="px-4 py-3">
        <div className="h-3 w-40 rounded bg-muted" />
      </td>
      <td className="px-4 py-3">
        <div className="h-3 w-28 rounded bg-muted" />
      </td>
      <td className="px-4 py-3">
        <div className="h-3 w-20 rounded bg-muted" />
      </td>
      <td className="px-4 py-3 text-right">
        <div className="ml-auto h-6 w-24 rounded bg-muted" />
      </td>
    </tr>
  );
}

/** "Done by Kwame at 10:42 AM". Completion is shared — one person marks it
 * done for everyone on the task — so the label names who did. */
function completedLabel(by: string | null, at: string | null, fmt: (d: Date) => string): string {
  const time = at ? ` at ${fmt(new Date(at))}` : "";
  return by ? `Done by ${by}${time}` : `Done${time}`;
}

/** An open task whose scheduled end has passed (CB-03). */
function isOverdue(task: TodayTaskItem): boolean {
  return !task.is_completed && new Date(task.scheduled_end).getTime() < Date.now();
}

/** Why a task is on your list — shown in both views. */
function RoleBadges({ task, className }: { task: TodayTaskItem; className?: string }) {
  return (
    <span className={cn("flex flex-wrap gap-1", className)}>
      {isOverdue(task) && (
        <span className="rounded-full bg-rose-50 px-2 py-0.5 text-[10px] font-medium text-rose-700 dark:bg-rose-950 dark:text-rose-300">
          Overdue
        </span>
      )}
      {task.my_roles?.includes("assigned") && (
        <span className="rounded-full bg-primary/10 px-2 py-0.5 text-[10px] font-medium text-primary">
          Assigned to you
        </span>
      )}
      {task.my_roles?.includes("organizer") && (
        <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-medium text-amber-700 dark:bg-amber-950 dark:text-amber-300">
          You organized this
        </span>
      )}
    </span>
  );
}

function CompleteControl({
  task,
  pending,
  onComplete,
}: {
  task: TodayTaskItem;
  pending: boolean;
  onComplete: (task: TodayTaskItem) => void;
}) {
  const { formatTime } = useSettings();
  // A study-planner task is answered and recorded (Started / Done / Couldn't do).
  if (task.is_plan_task && !task.is_completed) return <PlanTaskButton task={task} />;
  if (task.is_completed) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
        <CheckCircle2 className="size-3.5" />
        {completedLabel(task.completed_by_name, task.completed_at, formatTime)}
      </span>
    );
  }
  return (
    <button
      type="button"
      onClick={() => onComplete(task)}
      disabled={pending}
      className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-muted/50 disabled:opacity-60"
    >
      {pending ? <Loader2 className="size-3.5 animate-spin" /> : <CheckCircle2 className="size-3.5" />}
      Mark complete
    </button>
  );
}

/** Card view: the same detailed card as Today's Activity, in two columns —
 * what's still to do and what's done. The footer row is drawn on a neutral
 * chip so the badges and button stay legible on any study colour. */
function TaskBoard({
  rows,
  completingId,
  onComplete,
}: {
  rows: TodayTaskItem[];
  completingId: string | null;
  onComplete: (task: TodayTaskItem) => void;
}) {
  const { formatTime } = useSettings();
  const columns = [
    { key: "todo", title: "To do", items: rows.filter((t) => !t.is_completed) },
    { key: "done", title: "Completed", items: rows.filter((t) => t.is_completed) },
  ];
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      {columns.map((column) => (
        <section key={column.key} className="flex flex-col gap-3 rounded-xl border border-border bg-muted/20 p-3">
          <h2 className="flex items-center justify-between px-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            {column.title}
            <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] tabular-nums">{column.items.length}</span>
          </h2>
          {column.items.length === 0 ? (
            <p className="px-1 py-6 text-center text-xs text-muted-foreground">
              {column.key === "todo" ? "Nothing left to do." : "Nothing completed yet."}
            </p>
          ) : (
            column.items.map((task) => {
              const footer = (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-card/95 px-2.5 py-2 text-foreground">
                  <RoleBadges task={task} />
                  <CompleteControl task={task} pending={completingId === task.id} onComplete={onComplete} />
                </div>
              );
              return task.activity ? (
                <ActivityCard key={`${task.kind}-${task.id}`} item={task.activity} footer={footer} />
              ) : (
                <div key={`${task.kind}-${task.id}`} className="flex flex-col gap-2 rounded-2xl border border-border bg-card p-4">
                  <span className="text-sm font-semibold text-foreground">{task.task_type_name}</span>
                  <span className="text-xs text-muted-foreground">
                    {formatTime(new Date(task.scheduled_start))} – {formatTime(new Date(task.scheduled_end))}
                    {task.room_name ? ` · ${task.room_name}` : ""} · {task.reservation_no}
                  </span>
                  {footer}
                </div>
              );
            })
          )}
        </section>
      ))}
    </div>
  );
}

/** ERP-527 — the day's work for whoever is signed in, from
 * `GET /facility/tasks/my-today`: tasks assigned to them and tasks they
 * organized (created), each badged with which. Deliberately a plain list with one action:
 * this is read by the technician doing the work, not by a coordinator staffing
 * it (that view is the Scheduler). */
export function MyTodayTasksContent() {
  const qc = useQueryClient();
  const { formatDate, formatTime, settings } = useSettings();

  // The backend defaults to the UTC date; sending today in the company's time
  // zone keeps "today" meaning the header clock's day (CB-05), and doubles as
  // a way to look at another day.
  const [day, setDay] = useState(() => todayIsoInZone(settings.timezone));
  const [view, setView] = useState<"list" | "cards">("list");
  const [actionError, setActionError] = useState<string | null>(null);
  /** The row whose mutation is in flight, so only its button spins. */
  const [completingId, setCompletingId] = useState<string | null>(null);

  const {
    data: tasks = [],
    isLoading: loading,
    error,
  } = useQuery({
    queryKey: queryKeys.facility.myTodayTasks(day),
    queryFn: () => getMyTodayTasks(day),
  });

  // Opened from a room screen's QR code: only that room's tasks.
  const router = useRouter();
  const room = useSearchParams().get("room");
  const rows = useMemo(
    () =>
      [...tasks]
        .filter((t) => !room || t.room_name === room)
        .sort((a, b) => a.scheduled_start.localeCompare(b.scheduled_start)),
    [tasks, room],
  );

  const remaining = rows.filter((t) => !t.is_completed).length;

  const { mutate: markComplete } = useMutation({
    // Returns void rather than the two endpoints' different response shapes —
    // nothing here reads the body, the invalidations below refetch instead.
    mutationFn: async (task: TodayTaskItem) => {
      if (task.kind === "child_task") {
        await completeChildTask(task.id);
      } else {
        await completeTask(task.id);
      }
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.facility.myTodayTasks(day) });
      // A completed occurrence no longer needs staffing attention elsewhere.
      qc.invalidateQueries({ queryKey: queryKeys.facility.openTasks.all() });
    },
    onError: (err) => {
      setActionError(
        err instanceof ApiError ? err.message : "Failed to mark the task complete.",
      );
    },
    onSettled: () => setCompletingId(null),
  });

  function handleComplete(task: TodayTaskItem) {
    setActionError(null);
    setCompletingId(task.id);
    markComplete(task);
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">My Tasks</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <RoomPinButton />
          {!loading && rows.length > 0 && (
            <span className="text-xs text-muted-foreground">
              {remaining} of {rows.length} remaining
            </span>
          )}
          <div className="flex items-center rounded-lg border border-border bg-muted/40 p-0.5" role="group" aria-label="View">
            {(
              [
                { value: "list", label: "List", icon: List },
                { value: "cards", label: "Cards", icon: LayoutGrid },
              ] as const
            ).map(({ value, label, icon: Icon }) => (
              <button
                key={value}
                type="button"
                onClick={() => setView(value)}
                aria-pressed={view === value}
                className={cn(
                  "flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                  view === value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
                )}
              >
                <Icon className="size-3.5" />
                {label}
              </button>
            ))}
          </div>
          <input
            type="date"
            value={day}
            onChange={(e) => {
              setDay(e.target.value);
              setActionError(null);
            }}
            className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
      </div>

      <div className="flex flex-1 flex-col gap-3 overflow-auto p-4">
        {room ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-blue-300 bg-blue-50 px-4 py-2.5 text-sm text-blue-950 dark:bg-blue-950 dark:text-blue-100">
            <span>
              Your tasks in <strong>{room}</strong>, from its room screen. Open a task to record Started, Done or
              Couldn&apos;t do.
            </span>
            <button type="button" className="text-xs underline" onClick={() => router.replace("/facility/my-tasks")}>
              Show all my tasks
            </button>
          </div>
        ) : null}
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {error.message}
          </div>
        )}
        {actionError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {actionError}
          </div>
        )}

        {!loading && rows.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 py-24 text-center">
            <ClipboardCheck className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">Nothing scheduled</p>
            <p className="text-xs text-muted-foreground">
              You have no facility tasks assigned to you or organized by you for{" "}
              {formatDate(day)}.
            </p>
          </div>
        ) : view === "cards" && !loading ? (
          <TaskBoard rows={rows} completingId={completingId} onComplete={handleComplete} />
        ) : (
          <div className="rounded-xl border border-border bg-card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/30">
                    <th className="whitespace-nowrap px-4 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Time
                    </th>
                    <th className="whitespace-nowrap px-4 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Task
                    </th>
                    <th className="whitespace-nowrap px-4 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Room
                    </th>
                    <th className="whitespace-nowrap px-4 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Reservation
                    </th>
                    <th className="whitespace-nowrap px-4 py-2.5 text-right text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Status
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {loading
                    ? Array.from({ length: 6 }).map((_, i) => <SkeletonRow key={i} />)
                    : rows.map((task) => (
                        <tr
                          key={`${task.kind}-${task.id}`}
                          className={cn(
                            "border-b border-border last:border-0",
                            task.is_completed && "bg-muted/20",
                          )}
                        >
                          <td className="whitespace-nowrap px-4 py-3 font-mono text-xs tabular-nums text-foreground">
                            {formatTime(new Date(task.scheduled_start))} –{" "}
                            {formatTime(new Date(task.scheduled_end))}
                          </td>
                          <td className="px-4 py-3">
                            <span
                              className={cn(
                                "text-sm text-foreground",
                                task.is_completed && "text-muted-foreground line-through",
                              )}
                            >
                              {task.task_type_name}
                            </span>
                            {task.kind === "child_task" && (
                              <span className="ml-2 rounded-full bg-muted px-2 py-0.5 text-[10px] uppercase tracking-wide text-muted-foreground">
                                Child task
                              </span>
                            )}
                            <RoleBadges task={task} className="mt-1" />
                          </td>
                          <td className="px-4 py-3">
                            <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
                              <MapPin className="size-3 shrink-0" />
                              {task.room_name ?? "—"}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-xs text-muted-foreground">
                            {task.reservation_no}
                          </td>
                          <td className="px-4 py-3 text-right">
                            <CompleteControl
                              task={task}
                              pending={completingId === task.id}
                              onComplete={handleComplete}
                            />
                          </td>
                        </tr>
                      ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
