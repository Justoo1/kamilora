"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Check,
  Clock,
  HelpCircle,
  Loader2,
  MapPin,
  Pencil,
  Trash2,
  Users,
  X,
} from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  deleteEvent,
  respondToInvite,
  type AttendeeStatus,
  type CalendarEventResponse,
  type RecurrenceUpdateMode,
} from "@/lib/calendar";
import {
  RESERVATION_STATE_LABELS,
  getChildTaskSummary,
  getReservationSummary,
  getTaskSummary,
} from "@/lib/facility";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

import { PlanTaskActions } from "@/app/(dashboard)/facility/components/planner/PlanTaskActions";
import { getPlanTaskForEvent } from "@/lib/facility-planner";

import { LinkedRecordChip } from "./LinkedRecordChip";
import { RecurrenceEditDialog } from "./RecurrenceEditDialog";

const STATUS_STYLES: Record<AttendeeStatus, string> = {
  accepted: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  declined: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
  tentative: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  needs_action: "bg-muted text-muted-foreground",
};

const STATUS_LABELS: Record<AttendeeStatus, string> = {
  accepted: "Accepted",
  declined: "Declined",
  tentative: "Tentative",
  needs_action: "Pending",
};

/** The event's time range in the company's date format and time zone
 *  (CB-04/05), e.g. "10/16/2026, 09:00 AM – 10:00 AM". */
function formatRange(
  event: CalendarEventResponse,
  settings: Pick<
    ReturnType<typeof useSettings>,
    "formatDate" | "formatDateTime" | "formatTime"
  >,
): string {
  const { formatDate, formatDateTime, formatTime } = settings;
  if (event.all_day) {
    // An all-day end is exclusive (midnight after the last day).
    const lastDay = new Date(new Date(event.end_at).getTime() - 1).toISOString();
    const first = formatDate(event.start_at);
    const last = formatDate(lastDay);
    return first === last ? first : `${first} – ${last}`;
  }
  const sameDay = formatDate(event.start_at) === formatDate(event.end_at);
  return sameDay
    ? `${formatDateTime(event.start_at)} – ${formatTime(new Date(event.end_at))}`
    : `${formatDateTime(event.start_at)} – ${formatDateTime(event.end_at)}`;
}

export function EventDetailPopover({
  open,
  event,
  currentUserId,
  onClose,
  onEdit,
}: {
  open: boolean;
  event: CalendarEventResponse | null;
  currentUserId: string;
  onClose: () => void;
  onEdit: () => void;
}) {
  const qc = useQueryClient();
  const settings = useSettings();
  const [showDeleteRecurrence, setShowDeleteRecurrence] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function invalidateCalendar() {
    qc.invalidateQueries({ queryKey: ["calendar", "events"] });
    qc.invalidateQueries({ queryKey: queryKeys.calendar.myInvitations() });
  }

  const respondMutation = useMutation({
    mutationFn: (status: AttendeeStatus) => respondToInvite(event!.id, status),
    onSuccess: () => {
      setError(null);
      invalidateCalendar();
      if (event) qc.invalidateQueries({ queryKey: queryKeys.calendar.event(event.id) });
      toast("Saved");
    },
    onError: (err) => setError(formErrorFrom(err, "Couldn't save your response.")),
  });

  const deleteMutation = useMutation({
    mutationFn: (mode: RecurrenceUpdateMode) => deleteEvent(event!.id, mode),
    onSuccess: () => {
      invalidateCalendar();
      setShowDeleteRecurrence(false);
      setConfirmDelete(false);
      toast("Event deleted");
      onClose();
    },
    onError: (err) => {
      // The recurring chooser has no error slot — return to the event and
      // show it there. A single delete shows it inside its ConfirmDialog.
      if (showDeleteRecurrence) {
        setShowDeleteRecurrence(false);
        setError(formErrorFrom(err, "Couldn't delete the event."));
      }
    },
  });

  const isFacilityReservation = event?.res_model === "facility_reservation";
  const isFacilityTask = event?.res_model === "facility_task";
  const isFacilityChildTask = event?.res_model === "facility_child_task";

  const { data: reservationSummary } = useQuery({
    queryKey: queryKeys.facility.reservationSummary(event?.res_id ?? ""),
    queryFn: () => getReservationSummary(event!.res_id!),
    enabled: isFacilityReservation,
  });

  const { data: taskSummary } = useQuery({
    queryKey: queryKeys.facility.taskSummary(event?.res_id ?? ""),
    queryFn: () => getTaskSummary(event!.res_id!),
    enabled: isFacilityTask,
  });

  const { data: childTaskSummary } = useQuery({
    queryKey: queryKeys.facility.childTaskSummary(event?.res_id ?? ""),
    queryFn: () => getChildTaskSummary(event!.res_id!),
    enabled: isFacilityChildTask,
  });

  // A task written by the Facility study planner: answered with a reason and
  // recorded as Started / Done / Couldn't do (404 for a hand-made schedule).
  const { data: planTask } = useQuery({
    queryKey: queryKeys.facility.planTaskForEvent(event?.id ?? ""),
    queryFn: () => getPlanTaskForEvent(event!.id),
    enabled: open && event?.res_model === "facility_schedule_detail",
    retry: false,
  });

  if (!event) return null;

  const myAttendee = event.attendees.find((a) => a.user_id === currentUserId);
  const isRecurring = !!event.recurrence_id && !event.is_exception;

  // Every delete asks first (CB-28): a recurring event through the
  // this/following/all chooser, a single event through ConfirmDialog.
  function handleDeleteClick() {
    deleteMutation.reset();
    setError(null);
    if (isRecurring) {
      setShowDeleteRecurrence(true);
    } else {
      setConfirmDelete(true);
    }
  }

  return (
    <>
      <Modal
        open={open && !showDeleteRecurrence && !confirmDelete}
        onClose={onClose}
        title={event.title}
        maxWidth="max-w-md"
      >
        <div className="flex flex-col gap-4">
          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {error}
            </div>
          )}

          <div className="flex items-start gap-2 text-sm text-foreground">
            <Clock className="size-4 shrink-0 mt-0.5 text-muted-foreground" />
            {formatRange(event, settings)}
          </div>

          {event.location && (
            <div className="flex items-start gap-2 text-sm text-foreground">
              <MapPin className="size-4 shrink-0 mt-0.5 text-muted-foreground" />
              <span className="min-w-0 break-words">{event.location}</span>
            </div>
          )}

          {event.description && (
            <p className="text-sm text-muted-foreground whitespace-pre-wrap break-words">
              {event.description}
            </p>
          )}

          <LinkedRecordChip
            resModel={event.res_model}
            resId={event.res_id}
            label={
              reservationSummary?.reservation_no ??
              taskSummary?.task_type_name ??
              (childTaskSummary
                ? `${childTaskSummary.kind === "blood_collection" ? "Blood Collection" : "Child Task"}: ${childTaskSummary.task_type_name}`
                : undefined)
            }
            href={
              childTaskSummary
                ? `/facility/reservations/${childTaskSummary.reservation_id}`
                : undefined
            }
          />

          {isFacilityReservation && reservationSummary && (
            <div className="flex flex-col gap-1 rounded-lg border border-border bg-muted/20 px-3 py-2 text-xs text-muted-foreground">
              <span>
                Room{reservationSummary.room_names.length > 1 ? "s" : ""}:{" "}
                {reservationSummary.room_names.join(", ") || "—"}
              </span>
              {reservationSummary.study_number && (
                <span>Study: {reservationSummary.study_number}</span>
              )}
              <span>
                State:{" "}
                {RESERVATION_STATE_LABELS[reservationSummary.state] ??
                  reservationSummary.state}
              </span>
            </div>
          )}

          {isFacilityTask && taskSummary && (
            <div className="flex flex-col gap-1 rounded-lg border border-border bg-muted/20 px-3 py-2 text-xs text-muted-foreground">
              <span>Room: {taskSummary.room_name}</span>
              <span>Reservation: {taskSummary.reservation_no}</span>
            </div>
          )}

          {isFacilityChildTask && childTaskSummary && (
            <div className="flex flex-col gap-1 rounded-lg border border-border bg-muted/20 px-3 py-2 text-xs text-muted-foreground">
              <span>
                Type:{" "}
                {childTaskSummary.kind === "blood_collection"
                  ? "Blood Collection"
                  : "Child Task"}
              </span>
              <span>Reservation: {childTaskSummary.reservation_no}</span>
            </div>
          )}

          {event.attendees.length > 0 && (
            <div className="flex flex-col gap-1.5">
              <div className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground uppercase tracking-wide">
                <Users className="size-3.5" />
                Attendees
              </div>
              <div className="flex flex-col gap-1">
                {event.attendees.map((a) => (
                  <div
                    key={a.user_id}
                    className="flex items-center justify-between text-sm"
                  >
                    <span className="min-w-0 truncate text-foreground">
                      {a.full_name || a.email || "Unknown user"}
                      {a.is_organizer && (
                        <span className="ml-1 text-xs text-muted-foreground">
                          (Organizer)
                        </span>
                      )}
                    </span>
                    <span
                      className={cn(
                        "rounded-full px-2 py-0.5 text-[11px] font-medium",
                        STATUS_STYLES[a.status],
                      )}
                    >
                      {STATUS_LABELS[a.status]}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {planTask && (planTask.on_task || planTask.can_record || planTask.my_status) ? (
            <div className="rounded-lg border border-border bg-muted/20 px-3 py-2">
              <PlanTaskActions status={planTask} compact />
            </div>
          ) : null}

          {!planTask && myAttendee && myAttendee.status === "needs_action" && (
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => respondMutation.mutate("accepted")}
                disabled={respondMutation.isPending}
                className="flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-60 transition-colors"
              >
                <Check className="size-3.5" />
                Accept
              </button>
              <button
                type="button"
                onClick={() => respondMutation.mutate("tentative")}
                disabled={respondMutation.isPending}
                className="flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                <HelpCircle className="size-3.5" />
                Maybe
              </button>
              <button
                type="button"
                onClick={() => respondMutation.mutate("declined")}
                disabled={respondMutation.isPending}
                className="flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
              >
                <X className="size-3.5" />
                Decline
              </button>
            </div>
          )}

          {(event.can_delete || event.can_edit) && (
            <div className="flex justify-end gap-2 border-t border-border pt-3">
              {event.can_delete && (
                <button
                  type="button"
                  onClick={handleDeleteClick}
                  disabled={deleteMutation.isPending}
                  className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
                >
                  {deleteMutation.isPending ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <Trash2 className="size-3.5" />
                  )}
                  Delete
                </button>
              )}
              {event.can_edit && (
                <button
                  type="button"
                  onClick={onEdit}
                  className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
                >
                  <Pencil className="size-3.5" />
                  Edit
                </button>
              )}
            </div>
          )}
        </div>
      </Modal>

      <RecurrenceEditDialog
        open={showDeleteRecurrence}
        action="delete"
        onClose={() => setShowDeleteRecurrence(false)}
        onConfirm={(mode) => deleteMutation.mutate(mode)}
        submitting={deleteMutation.isPending}
      />

      <ConfirmDialog
        open={confirmDelete}
        title="Delete event?"
        message={
          <>
            <span className="font-medium text-foreground">{event.title}</span> will be
            removed from every attendee&apos;s calendar, and they&apos;ll be told it was
            cancelled.
          </>
        }
        confirmLabel="Delete"
        pending={deleteMutation.isPending}
        error={
          deleteMutation.isError
            ? new Error(formErrorFrom(deleteMutation.error, "Couldn't delete the event.") ?? "")
            : undefined
        }
        onConfirm={() => deleteMutation.mutate("this_event")}
        onCancel={() => {
          setConfirmDelete(false);
          deleteMutation.reset();
        }}
      />
    </>
  );
}
