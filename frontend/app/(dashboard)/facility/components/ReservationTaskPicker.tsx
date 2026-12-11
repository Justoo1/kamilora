"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, CalendarRange, Check, Loader2, UserPlus } from "lucide-react";

import { useSettings } from "@/context/settings-context";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { fetchAllPages, getEmployees, type EmployeeListItem } from "@/lib/hr";
import {
  getReservationTasks,
  getReservations,
  type OpenTaskItem,
  type ReservationListItem,
} from "@/lib/facility";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { cn } from "@/lib/utils";

const selectClass =
  "h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary";

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-3 py-2.5">
        <div className="h-3 w-4 rounded bg-muted" />
      </td>
      <td className="px-3 py-2.5">
        <div className="h-3 w-28 rounded bg-muted" />
      </td>
      <td className="px-3 py-2.5">
        <div className="h-3 w-36 rounded bg-muted" />
      </td>
      <td className="px-3 py-2.5">
        <div className="h-3 w-20 rounded bg-muted" />
      </td>
      <td className="px-3 py-2.5">
        <div className="h-3 w-10 rounded bg-muted" />
      </td>
    </tr>
  );
}

function employeeName(e: EmployeeListItem): string {
  return `${e.preferred_name?.trim() || e.first_name} ${e.last_name}`.trim();
}

function itemKey(item: Pick<OpenTaskItem, "kind" | "id">): string {
  return `${item.kind}-${item.id}`;
}

/**
 * Reservation-first "Assign to Task" flow: pick a reservation that isn't
 * done/cancelled or already past its check-out date, pick one of its schedule
 * events (staffed or not), see who is already on it, then assign an employee.
 *
 * Deliberately owns no mutation, same as the picker it replaced: assignment
 * 409s all go through `useAssignmentConflict()`, and the host screen renders
 * the resulting `ConflictDialog`/`HourCapBanner`/`SkillMismatchNotice` and
 * decides what to invalidate afterwards. `kind` rides on the selected item so
 * the caller can route it to the task vs. child-task assign endpoint.
 */
export function ReservationTaskPicker({
  onAssign,
  defaultUserId,
  assigning,
}: {
  onAssign: (item: OpenTaskItem, userId: string) => void;
  /** Seeds the assignee select — e.g. the employee whose profile this sits on. */
  defaultUserId?: string;
  /** True while the host's assign mutation is in flight. */
  assigning?: boolean;
}) {
  const { formatDate, formatDateTime, settings } = useSettings();
  // Company-time-zone today, as YYYY-MM-DD — compared as a string against
  // the reservations' date-only check-out dates.
  const today = todayIsoInZone(settings.timezone);
  const [reservationId, setReservationId] = useState("");
  const [selectedItem, setSelectedItem] = useState<OpenTaskItem | null>(null);
  const [userId, setUserId] = useState(defaultUserId ?? "");

  const { data: reservations = [], isLoading: reservationsLoading } = useQuery({
    queryKey: queryKeys.facility.reservations.list({ all: true }),
    queryFn: () =>
      fetchAllPages<ReservationListItem>((page) => getReservations({ page, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  // Only reservations still in progress can be staffed here — a done or
  // cancelled reservation has no work left to assign anyone to, and one whose
  // check-out date has passed is over. (The Facility module's own screens can
  // still correct who did past work; this employee-profile shortcut is for
  // upcoming work only.)
  const isPast = (r: ReservationListItem) => r.checkout_date < today;
  const reservationOptions = useMemo(
    () =>
      reservations
        .filter((r) => r.state !== "done" && r.state !== "cancel" && r.checkout_date >= today)
        .map((r) => ({
          value: r.id,
          label: r.partner_name ? `${r.reservation_no} · ${r.partner_name}` : r.reservation_no,
        }))
        .sort((a, b) => a.label.localeCompare(b.label)),
    [reservations, today],
  );

  // The list leaves past reservations out, but one can still end up selected
  // — e.g. the dialog was left open past midnight. Then explain and block.
  const selectedReservation = reservations.find((r) => r.id === reservationId) ?? null;
  const reservationPast = !!selectedReservation && isPast(selectedReservation);

  const {
    data: tasks = [],
    isLoading: tasksLoading,
    error: tasksError,
  } = useQuery({
    queryKey: queryKeys.facility.reservationTasks.list(reservationId),
    queryFn: () => getReservationTasks(reservationId),
    enabled: !!reservationId && !reservationPast,
  });

  // Only employees with a linked user account can hold a calendar attendee
  // row, so they are the only ones the assign endpoints accept.
  const { data: employees = [] } = useQuery({
    queryKey: queryKeys.hr.employees.list({ status: "active", all: true }),
    queryFn: () =>
      fetchAllPages<EmployeeListItem>((page) =>
        getEmployees({ status: "active", page, size: 100 }),
      ),
    staleTime: 5 * 60 * 1000,
  });

  const assignees = useMemo(
    () =>
      employees
        .filter((e): e is EmployeeListItem & { user_id: string } => !!e.user_id)
        .map((e) => ({ userId: e.user_id, name: employeeName(e) }))
        .sort((a, b) => a.name.localeCompare(b.name)),
    [employees],
  );

  const attendeeNames = useMemo(() => {
    if (!selectedItem) return [];
    const byId = new Map(assignees.map((a) => [a.userId, a.name]));
    return selectedItem.assigned_user_ids.map((id) => byId.get(id) ?? id);
  }, [selectedItem, assignees]);

  const alreadyAssigned =
    !!selectedItem && !!userId && selectedItem.assigned_user_ids.includes(userId);

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <label className="text-xs font-medium text-muted-foreground">Reservation</label>
        <SearchableSelect
          value={reservationId}
          onChange={(v) => {
            setReservationId(v);
            setSelectedItem(null);
          }}
          options={reservationOptions}
          placeholder={
            reservationsLoading
              ? "Loading reservations…"
              : reservationOptions.length === 0
                ? "No current reservations"
                : "Select a reservation"
          }
          searchPlaceholder="Search reservation no. or sponsor…"
        />
        <p className="text-[11px] text-muted-foreground">
          Reservations whose check-out date has passed aren&apos;t listed.
        </p>
      </div>

      {reservationPast && selectedReservation ? (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-amber-300/60 bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:border-amber-800/60 dark:bg-amber-950 dark:text-amber-200"
        >
          <AlertCircle className="mt-0.5 size-4 shrink-0" />
          <span>
            {selectedReservation.reservation_no} ended on{" "}
            {formatDate(selectedReservation.checkout_date)}. Past reservations can&apos;t be
            assigned — pick a current one.
          </span>
        </div>
      ) : !reservationId ? (
        <div className="flex flex-col items-center justify-center gap-2 py-12 text-center">
          <CalendarRange className="size-10 text-primary/20" />
          <p className="text-sm font-semibold text-foreground">Pick a reservation</p>
          <p className="text-xs text-muted-foreground">
            Its schedule events will show up here once selected.
          </p>
        </div>
      ) : (
        <>
          {tasksError && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" /> {tasksError.message}
            </div>
          )}

          {!tasksLoading && tasks.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-2 py-12 text-center">
              <CalendarRange className="size-10 text-primary/20" />
              <p className="text-sm font-semibold text-foreground">
                No schedule events for this reservation
              </p>
              <p className="text-xs text-muted-foreground">
                Nothing has been scheduled yet for it.
              </p>
            </div>
          ) : (
            <div className="max-h-64 overflow-auto rounded-xl border border-border bg-card">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/30">
                    <th className="w-8 px-3 py-2" />
                    <th className="whitespace-nowrap px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      When
                    </th>
                    <th className="whitespace-nowrap px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Task
                    </th>
                    <th className="whitespace-nowrap px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Room
                    </th>
                    <th className="whitespace-nowrap px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Staffed
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {tasksLoading
                    ? Array.from({ length: 4 }).map((_, i) => <SkeletonRow key={i} />)
                    : tasks.map((item) => {
                        const selected =
                          !!selectedItem && itemKey(selectedItem) === itemKey(item);
                        return (
                          <tr
                            key={itemKey(item)}
                            onClick={() => setSelectedItem(item)}
                            className={cn(
                              "cursor-pointer border-b border-border last:border-0 hover:bg-muted/20",
                              selected && "bg-primary/5",
                            )}
                          >
                            <td className="px-3 py-2.5">
                              {selected && <Check className="size-3.5 text-primary" />}
                            </td>
                            <td className="whitespace-nowrap px-3 py-2.5 font-mono text-xs tabular-nums text-foreground">
                              {formatDateTime(item.scheduled_start)}
                            </td>
                            <td className="px-3 py-2.5">
                              <span className="text-sm text-foreground">
                                {item.task_type_name}
                              </span>
                              {item.kind === "child_task" && (
                                <span className="ml-2 rounded-full bg-muted px-2 py-0.5 text-[10px] uppercase tracking-wide text-muted-foreground">
                                  Child task
                                </span>
                              )}
                            </td>
                            <td className="px-3 py-2.5 text-xs text-muted-foreground">
                              {item.room_name ?? "—"}
                            </td>
                            <td className="px-3 py-2.5">
                              <span
                                className={cn(
                                  "rounded-full px-2 py-0.5 text-xs font-medium tabular-nums",
                                  item.assigned_count === 0
                                    ? "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300"
                                    : "bg-muted text-muted-foreground",
                                )}
                              >
                                {item.assigned_count}/{item.expected_count}
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {selectedItem && !reservationPast && (
        <div className="flex flex-col gap-3 rounded-xl border border-border bg-muted/10 p-3">
          <div>
            <p className="text-xs font-medium text-muted-foreground">Attendees</p>
            {attendeeNames.length === 0 ? (
              <p className="mt-1 text-xs text-muted-foreground">No one assigned yet.</p>
            ) : (
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {attendeeNames.map((name, i) => (
                  <span
                    key={i}
                    className="rounded-full bg-muted px-2 py-0.5 text-xs text-foreground"
                  >
                    {name}
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label className="text-xs font-medium text-muted-foreground">Assign to</label>
            <select
              value={userId}
              onChange={(e) => setUserId(e.target.value)}
              className={`${selectClass} min-w-48`}
            >
              <option value="">Select a person</option>
              {assignees.map((a) => (
                <option key={a.userId} value={a.userId}>
                  {a.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => userId && !reservationPast && onAssign(selectedItem, userId)}
              disabled={!userId || alreadyAssigned || assigning}
              title={
                alreadyAssigned
                  ? "Already assigned to this person"
                  : !userId
                    ? "Pick who to assign first"
                    : undefined
              }
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-xs font-medium text-foreground transition-colors hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {assigning ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <UserPlus className="size-3.5" />
              )}
              {alreadyAssigned ? "Assigned" : "Assign"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
