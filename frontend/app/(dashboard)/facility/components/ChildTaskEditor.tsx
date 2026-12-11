"use client";

import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, ListTree, Loader2, Plus } from "lucide-react";
import { addMinutes, parseISO } from "date-fns";

import { AttendeePicker } from "@/app/(dashboard)/calendar/components/AttendeePicker";
import { ConflictDialog } from "@/app/(dashboard)/calendar/components/ConflictDialog";
import { ApiError } from "@/lib/api-client";
import { listCompanyUsers, type UserOption } from "@/lib/calendar";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import {
  checkPersonnelAvailability,
  createChildTask,
  getTaskTypes,
  listChildTasks,
  type PersonnelAvailabilityCheck,
} from "@/lib/facility";

import { HourCapBanner } from "./HourCapBanner";
import { SkillMismatchNotice } from "./SkillMismatchNotice";
import { useAssignmentConflict } from "./useAssignmentConflict";

const inputClass =
  "rounded-lg border border-border bg-background px-2.5 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

const DRY_RUN_DEBOUNCE_MS = 500;

function displayName(user: UserOption | undefined, userId: string): string {
  if (!user) return userId.slice(0, 8);
  return user.full_name?.trim() || user.email;
}

/** ERP-520 — plain (`kind=general`) child tasks under an existing schedule
 * detail: extra work alongside the parent task, on whatever date/time the
 * coordinator picks for it — independent of the parent's own start time,
 * required rather than optional (matching legacy Odoo's `tasks.multiple`,
 * which had genuine user-editable start/end fields). The time-point fields a
 * blood collection carries are rejected for this kind, which is why they are
 * absent here rather than optional.
 *
 * Gated by the same pair `create_schedule_detail` uses — availability
 * (bypassable via "Allow Overtime") and competency (no force override;
 * waived only by "No certification required", on this task or its parent) —
 * with the same two-instance debounced-preview/submit-time pattern
 * `ScheduleDetailFormModal` uses. */
export function ChildTaskEditor({
  scheduleDetailId,
  checkinDate,
  checkoutDate,
  speciesId,
  isNonSkilled,
}: {
  scheduleDetailId: string;
  /** The reservation's own window — a child task's date must fall inside it,
   * same bound the backend enforces. */
  checkinDate: string;
  checkoutDate: string;
  /** The reservation's species — what the competency gate matches each
   * assignee's HR hands-on records against, fed into the dry-run preview. */
  speciesId: string | null;
  /** The parent schedule detail's own waiver. When set, it covers this
   * child task too and the tick below shows locked on; otherwise the child
   * task can be waived on its own. */
  isNonSkilled: boolean;
}) {
  const { formatDateTime } = useSettings();
  const qc = useQueryClient();
  // Two independent instances, same reason ScheduleDetailFormModal has two:
  // the debounced pre-submit check renders inline and must never steal
  // focus, while a real 409 on submit is modal.
  const preCheck = useAssignmentConflict();
  const submitConflict = useAssignmentConflict();
  const [open, setOpen] = useState(false);
  const [taskTypeId, setTaskTypeId] = useState("");
  const [personnelIds, setPersonnelIds] = useState<string[]>([]);
  const [startDate, setStartDate] = useState(checkinDate);
  const [startTime, setStartTime] = useState("09:00");
  const [allowOvertime, setAllowOvertime] = useState(false);
  /** This child task's own "No certification required". */
  const [ownNonSkilled, setOwnNonSkilled] = useState(false);
  /** Waived by either this task's own tick or the parent schedule's. */
  const nonSkilled = isNonSkilled || ownNonSkilled;
  const [formError, setFormError] = useState<string | null>(null);

  // Shares its cache entry with `BloodCollectionEditor` — one read backs both,
  // and each filters by `kind`.
  const { data: childTasks = [], isLoading: loading } = useQuery({
    queryKey: queryKeys.facility.scheduleDetails.childTasks(scheduleDetailId),
    queryFn: () => listChildTasks(scheduleDetailId),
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

  const taskTypeById = useMemo(
    () => new Map(taskTypes.map((t) => [t.id, t])),
    [taskTypes],
  );
  const userById = useMemo(() => new Map(users.map((u) => [u.id, u])), [users]);

  const generalTasks = childTasks.filter((c) => c.kind === "general");

  const taskType = taskTypes.find((t) => t.id === taskTypeId) ?? null;
  const durationMinutes = taskType?.default_duration_minutes ?? null;

  /** The proposed occurrence's UTC window — `null` until enough of the form
   * is filled in to derive it. */
  const occurrenceWindow = useMemo(() => {
    if (durationMinutes == null || !startDate || !startTime) return null;
    const start = parseISO(`${startDate}T${startTime}:00Z`);
    if (Number.isNaN(start.getTime())) return null;
    return {
      start_at: start.toISOString(),
      end_at: addMinutes(start, durationMinutes).toISOString(),
    };
  }, [durationMinutes, startDate, startTime]);

  const { clear: clearPreCheck, handleError: handlePreCheckError } = preCheck;

  const { mutate: runPreCheck, isPending: checking } = useMutation({
    mutationFn: (data: PersonnelAvailabilityCheck) => checkPersonnelAvailability(data),
    onSuccess: () => clearPreCheck(),
    onError: (err) => {
      if (!handlePreCheckError(err)) clearPreCheck();
    },
  });

  // Debounced dry run whenever personnel, the window, or the competency
  // inputs change — safe to fire repeatedly since it changes nothing
  // server-side.
  useEffect(() => {
    if (!open || personnelIds.length === 0 || !occurrenceWindow) {
      clearPreCheck();
      return;
    }
    const timer = setTimeout(
      () =>
        runPreCheck({
          user_ids: personnelIds,
          ...occurrenceWindow,
          task_type_id: taskTypeId || null,
          species_id: speciesId,
          is_non_skilled: nonSkilled,
        }),
      DRY_RUN_DEBOUNCE_MS,
    );
    return () => clearTimeout(timer);
  }, [
    open,
    personnelIds,
    occurrenceWindow,
    taskTypeId,
    speciesId,
    nonSkilled,
    runPreCheck,
    clearPreCheck,
  ]);

  const { mutate: create, isPending: saving } = useMutation({
    mutationFn: (overtime: boolean) =>
      createChildTask(scheduleDetailId, {
        kind: "general",
        task_type_id: taskTypeId,
        personnel_user_ids: personnelIds,
        start_date: startDate,
        start_time: `${startTime}:00`,
        allow_overtime: overtime,
        is_non_skilled: ownNonSkilled,
      }),
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: queryKeys.facility.scheduleDetails.childTasks(scheduleDetailId),
      });
      qc.invalidateQueries({ queryKey: queryKeys.facility.openTasks.all() });
      reset();
      setOpen(false);
    },
    onError: (err) => {
      if (submitConflict.handleError(err)) return;
      setFormError(
        err instanceof ApiError ? err.message : "Failed to add the child task.",
      );
    },
  });

  function reset() {
    setTaskTypeId("");
    setPersonnelIds([]);
    setStartDate(checkinDate);
    setStartTime("09:00");
    setAllowOvertime(false);
    setOwnNonSkilled(false);
    setFormError(null);
    preCheck.clear();
    submitConflict.clear();
  }

  function submit(overtime: boolean) {
    setFormError(null);
    submitConflict.clear();
    create(overtime);
  }

  function handleSave() {
    if (!taskTypeId) return setFormError("Task type is required.");
    if (personnelIds.length === 0) return setFormError("Assign at least one person.");
    if (!startDate) return setFormError("Start date is required.");
    if (startDate < checkinDate || startDate > checkoutDate)
      return setFormError(
        `Start date must fall within the reservation (${checkinDate} to ${checkoutDate}).`,
      );
    if (!startTime) return setFormError("Start time is required.");
    submit(allowOvertime);
  }

  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex items-center gap-1.5">
        <ListTree className="size-3.5 text-muted-foreground" />
        <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          Child Tasks
        </span>
      </div>

      {loading ? (
        <div className="h-3 w-40 animate-pulse rounded bg-muted" />
      ) : generalTasks.length > 0 ? (
        <div className="flex flex-col gap-1.5">
          {generalTasks.map((task) => (
            <div
              key={task.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border px-3 py-1.5 text-xs"
            >
              <span className="text-foreground">
                {taskTypeById.get(task.task_type_id)?.skill_name ?? "Task"}
                <span className="ml-1.5 font-mono text-[11px] tabular-nums text-muted-foreground">
                  {formatDateTime(task.scheduled_start)}
                </span>
              </span>
              <span className="text-muted-foreground">
                {task.personnel_user_ids
                  .map((id) => displayName(userById.get(id), id))
                  .join(", ")}
                {task.calendar_event_id ? " · on calendar" : ""}
                {task.is_completed ? " · complete" : ""}
              </span>
            </div>
          ))}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">No child tasks yet.</p>
      )}

      {formError && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="size-3.5 shrink-0" />
          {formError}
        </div>
      )}

      {open && (
        <div className="flex flex-col gap-2 rounded-lg border border-border bg-muted/20 px-3 py-2.5">
          <select
            value={taskTypeId}
            onChange={(e) => setTaskTypeId(e.target.value)}
            className={inputClass}
          >
            <option value="">Select a task type</option>
            {taskTypes.map((t) => (
              <option key={t.id} value={t.id}>
                {t.skill_name}
                {t.default_duration_minutes != null
                  ? ` (${t.default_duration_minutes} min)`
                  : " — no duration set"}
              </option>
            ))}
          </select>

          <div className="flex items-center gap-2">
            <input
              type="date"
              value={startDate}
              min={checkinDate}
              max={checkoutDate}
              onChange={(e) => setStartDate(e.target.value)}
              className={inputClass}
            />
            <input
              type="time"
              value={startTime}
              onChange={(e) => setStartTime(e.target.value)}
              className={inputClass}
            />
          </div>

          <AttendeePicker selectedUserIds={personnelIds} onChange={setPersonnelIds} />

          <label className="flex items-start gap-2 text-xs text-foreground">
            <input
              type="checkbox"
              checked={nonSkilled}
              disabled={isNonSkilled}
              onChange={(e) => setOwnNonSkilled(e.target.checked)}
              className="mt-0.5 size-3.5 rounded border-border disabled:opacity-60"
            />
            <span>
              No certification required (any active employee may be assigned)
              <span className="block text-muted-foreground">
                {isNonSkilled
                  ? "Already waived by the parent schedule, which applies to all of its tasks."
                  : "Skips the skill × species competency check for this task only."}
              </span>
            </span>
          </label>

          <label className="flex items-start gap-2 text-xs text-foreground">
            <input
              type="checkbox"
              checked={allowOvertime}
              onChange={(e) => setAllowOvertime(e.target.checked)}
              className="mt-0.5 size-3.5 rounded border-border"
            />
            <span>
              Allow Overtime
              <span className="block text-muted-foreground">
                Schedules through an assignee&apos;s daily/weekly hours cap and
                existing bookings without prompting.
              </span>
            </span>
          </label>

          {/* Debounced pre-submit availability check — advisory only, never blocks. */}
          {checking && (
            <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Loader2 className="size-3.5 animate-spin" />
              Checking availability…
            </p>
          )}
          {!checking && preCheck.conflict?.kind === "hour_cap" && (
            <HourCapBanner caps={preCheck.hourCaps} message={preCheck.conflict.message} />
          )}
          {!checking && preCheck.conflict?.kind === "skill_mismatch" && (
            <SkillMismatchNotice
              mismatches={preCheck.skillMismatches}
              message={preCheck.conflict.message}
            />
          )}
          {!checking && preCheck.dialogOpen && (
            <div className="flex flex-col gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2.5 dark:border-amber-900 dark:bg-amber-950/40">
              <div className="flex items-start gap-2 text-sm text-amber-800 dark:text-amber-300">
                <AlertTriangle className="size-4 shrink-0 mt-0.5" />
                <span>{preCheck.conflict?.message}</span>
              </div>
              <ul className="flex flex-col gap-0.5 pl-6">
                {preCheck.dialogConflicts.map((c, i) => (
                  <li
                    key={`${c.event_id}-${c.user_id}-${i}`}
                    className="text-xs text-amber-800/90 dark:text-amber-300/90"
                  >
                    {c.event_title} · {formatDateTime(c.start_at)}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleSave}
              disabled={saving}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save Child Task
            </button>
            <button
              type="button"
              onClick={() => {
                reset();
                setOpen(false);
              }}
              className="rounded-lg border border-border px-2.5 py-1 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
          </div>

          {/* Submit-time hour-cap 409 — inline, with an explicit override. */}
          {submitConflict.conflict?.kind === "hour_cap" && (
            <HourCapBanner
              caps={submitConflict.hourCaps}
              message={submitConflict.conflict.message}
              onOverride={() => submit(true)}
              overriding={saving}
            />
          )}

          {/* Submit-time competency 409 — inline and terminal: no override
              exists, so re-submitting unchanged would fail identically. */}
          {submitConflict.conflict?.kind === "skill_mismatch" && (
            <SkillMismatchNotice
              mismatches={submitConflict.skillMismatches}
              message={submitConflict.conflict.message}
            />
          )}
        </div>
      )}

      {!open && (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="flex items-center gap-1.5 self-start rounded-lg border border-border px-2.5 py-1 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
        >
          <Plus className="size-3.5" />
          Add Child Task
        </button>
      )}

      <ConflictDialog
        open={submitConflict.dialogOpen}
        conflicts={submitConflict.dialogConflicts}
        message={submitConflict.conflict?.message}
        kind={submitConflict.conflict?.kind === "leave" ? "leave" : "calendar"}
        timeZone="UTC"
        onClose={submitConflict.clear}
        onOverride={() => submit(true)}
        overriding={saving}
      />
    </div>
  );
}
