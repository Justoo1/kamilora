"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useDraggable } from "@dnd-kit/core";
import { Loader2, MapPin, UserMinus, X } from "lucide-react";
import { format, parseISO } from "date-fns";

import { queryKeys } from "@/lib/query-keys";
import { getTaskSummary } from "@/lib/facility";
import { cn } from "@/lib/utils";

/** One draggable occurrence on the scheduler grid.
 *
 * Deliberately flat rather than a `PersonnelScheduleItem | OpenTaskItem` union:
 * the two backend shapes overlap but differ (open tasks carry staffing counts
 * and a nullable room, personnel schedules carry neither), and the grid needs
 * one type it can move between rows. */
export interface SchedulerBlock {
  id: string;
  /** Routes assign/unassign to the task vs. child-task endpoints. */
  kind: "task" | "child_task";
  taskTypeId: string;
  taskTypeName: string;
  roomName: string | null;
  reservationId: string;
  reservationNo: string;
  scheduledStart: string;
  scheduledEnd: string;
  calendarEventId: string | null;
  /** `null` while the block sits in the Unassigned row. */
  userId: string | null;
  /** Staffing progress — only known for open (understaffed) tasks. */
  assignedCount: number | null;
  expectedCount: number | null;
  /** `#RRGGBB` from the reservation's study colour scheme, or null when the
   * study has none. Rendered as a left accent rather than as the chip's
   * background — see the note in `SchedulerTaskChip`. */
  studyColor: string | null;
}

/** Stable, collision-free draggable id: the same occurrence can appear both in
 * the Unassigned row (still understaffed) and in an assignee's row. */
export function blockDragId(block: SchedulerBlock): string {
  return `${block.userId ?? "unassigned"}|${block.kind}|${block.id}`;
}

function timeRange(block: SchedulerBlock): string {
  return `${format(parseISO(block.scheduledStart), "h:mm a")} – ${format(
    parseISO(block.scheduledEnd),
    "h:mm a",
  )}`;
}

export function SchedulerTaskChip({
  block,
  disabled,
  onUnassign,
  unassigning,
}: {
  block: SchedulerBlock;
  /** True when the viewer lacks `facility.update`, or a mutation is in flight. */
  disabled?: boolean;
  onUnassign?: (block: SchedulerBlock) => void;
  unassigning?: boolean;
}) {
  // Anchored to the chip's viewport rect rather than nested inside it: the grid
  // scrolls on both axes, and an in-flow popover would be clipped by the
  // table's overflow container.
  const [anchor, setAnchor] = useState<{ top: number; left: number } | null>(null);

  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({
    id: blockDragId(block),
    data: { block },
    disabled,
  });

  const unassigned = block.userId === null;

  return (
    <>
      <button
        ref={setNodeRef}
        type="button"
        {...listeners}
        {...attributes}
        // The study colour tints a left accent bar, never the chip's own
        // background: the background is load-bearing status (amber =
        // understaffed, blue = assigned), and an arbitrary user-picked hex
        // behind it would both destroy that signal and risk illegible text on
        // whatever colour a coordinator happened to choose.
        style={{
          ...(transform
            ? { transform: `translate3d(${transform.x}px, ${transform.y}px, 0)` }
            : {}),
          ...(block.studyColor ? { borderLeftColor: block.studyColor } : {}),
        }}
        onClick={(e) => {
          // Read the rect now: `e.currentTarget` is nulled once the handler
          // returns, and the state updater below may run after that.
          const rect = e.currentTarget.getBoundingClientRect();
          setAnchor((a) => (a ? null : { top: rect.bottom + 4, left: rect.left }));
        }}
        title={`${block.taskTypeName} · ${timeRange(block)}`}
        className={cn(
          "w-full rounded-md px-1.5 py-1 text-left text-[10px] font-medium leading-tight transition-colors",
          disabled ? "cursor-default" : "cursor-grab active:cursor-grabbing",
          isDragging && "opacity-50",
          unassigned
            ? "bg-amber-100 text-amber-900 hover:bg-amber-200 dark:bg-amber-900/50 dark:text-amber-200 dark:hover:bg-amber-900/70"
            : "bg-blue-100 text-blue-900 hover:bg-blue-200 dark:bg-blue-900/50 dark:text-blue-200 dark:hover:bg-blue-900/70",
          block.studyColor && "border-l-4",
        )}
      >
        <span className="block truncate">{block.taskTypeName}</span>
        <span className="block truncate font-normal opacity-80">
          {format(parseISO(block.scheduledStart), "h:mm a")}
          {block.assignedCount != null && block.expectedCount != null
            ? ` · ${block.assignedCount}/${block.expectedCount}`
            : ""}
        </span>
      </button>

      {anchor && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setAnchor(null)} />
          <SchedulerTaskPopover
            block={block}
            anchor={anchor}
            onClose={() => setAnchor(null)}
            onUnassign={
              onUnassign && !unassigned && !disabled
                ? () => {
                    setAnchor(null);
                    onUnassign(block);
                  }
                : undefined
            }
            unassigning={unassigning}
          />
        </>
      )}
    </>
  );
}

/** Click-to-open detail — also the keyboard/no-drag path to unassigning, so the
 * grid stays usable without a pointer drag. */
function SchedulerTaskPopover({
  block,
  anchor,
  onClose,
  onUnassign,
  unassigning,
}: {
  block: SchedulerBlock;
  anchor: { top: number; left: number };
  onClose: () => void;
  onUnassign?: () => void;
  unassigning?: boolean;
}) {
  // There is no /child-tasks/{id}/summary endpoint, so child-task chips render
  // what the open-tasks queue already gave us.
  const { data: summary, isLoading } = useQuery({
    queryKey: queryKeys.facility.taskSummary(block.id),
    queryFn: () => getTaskSummary(block.id),
    enabled: block.kind === "task",
    staleTime: 5 * 60 * 1000,
  });

  const roomName = summary?.room_name ?? block.roomName;
  const reservationNo = summary?.reservation_no ?? block.reservationNo;

  return (
    <div
      style={{ top: anchor.top, left: anchor.left }}
      className="fixed z-50 w-64 rounded-xl border border-border bg-card p-3 shadow-lg"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex flex-col gap-0.5">
          <p className="text-sm font-semibold text-foreground">
            {summary?.task_type_name ?? block.taskTypeName}
          </p>
          <p className="text-xs text-muted-foreground">{timeRange(block)}</p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="text-muted-foreground hover:text-foreground"
        >
          <X className="size-3.5" />
        </button>
      </div>

      <div className="mt-2 flex flex-col gap-1 text-xs text-muted-foreground">
        {isLoading && (
          <span className="flex items-center gap-1.5">
            <Loader2 className="size-3 animate-spin" /> Loading detail…
          </span>
        )}
        <span className="flex items-center gap-1.5">
          <MapPin className="size-3 shrink-0" />
          {roomName || "No room"}
        </span>
        <span className="flex items-center gap-1.5">
          {block.studyColor && (
            <span
              style={{ backgroundColor: block.studyColor }}
              className="size-2.5 shrink-0 rounded-sm border border-border"
            />
          )}
          Reservation {reservationNo}
        </span>
        {block.kind === "child_task" && (
          <span className="text-[11px] uppercase tracking-wide">Child task</span>
        )}
        {block.assignedCount != null && block.expectedCount != null && (
          <span>
            {block.assignedCount} of {block.expectedCount} assigned
          </span>
        )}
      </div>

      {onUnassign && (
        <button
          type="button"
          onClick={onUnassign}
          disabled={unassigning}
          className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
        >
          {unassigning ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <UserMinus className="size-3.5" />
          )}
          Unassign
        </button>
      )}
    </div>
  );
}
