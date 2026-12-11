"use client";

import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, Droplet, Loader2, Plus } from "lucide-react";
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
  type ChildTaskResponse,
  type PersonnelAvailabilityCheck,
  type RelativeTo,
  type TimeUnit,
  FACILITY_LIMITS,
  numberFieldError,
} from "@/lib/facility";

import { HourCapBanner } from "./HourCapBanner";
import { SkillMismatchNotice } from "./SkillMismatchNotice";
import { useAssignmentConflict } from "./useAssignmentConflict";

const inputClass =
  "rounded-lg border border-border bg-background px-2.5 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

const DRY_RUN_DEBOUNCE_MS = 500;

const UNITS: { value: TimeUnit; label: string }[] = [
  { value: "hours", label: "hours" },
  { value: "minutes", label: "minutes" },
];

const RELATIVE_TO: { value: RelativeTo; label: string }[] = [
  { value: "before_dose", label: "Before dose" },
  { value: "after_dose", label: "After dose" },
];

const RELATIVE_TO_LABELS: Record<RelativeTo, string> = {
  before_dose: "before dose",
  after_dose: "after dose",
};

const UNIT_ABBR: Record<TimeUnit, string> = { hours: "h", minutes: "min" };

function displayName(user: UserOption | undefined, userId: string): string {
  if (!user) return userId.slice(0, 8);
  return user.full_name?.trim() || user.email;
}

/** ERP-520 — blood-collection child tasks under an existing schedule detail.
 *
 * Legacy Odoo's own blood-collection model (`drug.test.schedule.timepoint`)
 * never had a raw date/time picker either — the coordinator only ever chose
 * a time-point offset, and the actual draw time was a read-only, computed
 * display (`dose_time`/`first_bleed_time`/`last_bleed_time`, every one
 * `readonly` in the legacy form). This mirrors that: the offset stays the
 * only input, but — unlike before — a live "Scheduled for" preview now shows
 * exactly where it lands, computed from `baseDate`/`baseTime` the same way
 * the backend computes it, so the coordinator sees the real date/time before
 * saving instead of only an abstract offset.
 *
 * Gated by the same pair `create_schedule_detail` uses — availability
 * (bypassable via "Allow Overtime") and competency (no force override;
 * waived only by "No certification required", on this task or its parent) —
 * with the same two-instance debounced-preview/submit-time pattern
 * `ScheduleDetailFormModal` uses. */
export function BloodCollectionEditor({
  scheduleDetailId,
  baseDate,
  baseTime,
  speciesId,
  isNonSkilled,
}: {
  scheduleDetailId: string;
  /** The schedule detail's own anchor date/time — display-only; the backend's
   * `_schedule_detail_base_date` stays the actual source of truth. */
  baseDate: string;
  baseTime: string;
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
  const preCheck = useAssignmentConflict();
  const submitConflict = useAssignmentConflict();
  const [open, setOpen] = useState(false);
  const [taskTypeId, setTaskTypeId] = useState("");
  const [timePointValue, setTimePointValue] = useState("");
  const [timePointUnit, setTimePointUnit] = useState<TimeUnit>("hours");
  const [relativeTo, setRelativeTo] = useState<RelativeTo>("after_dose");
  const [personnelIds, setPersonnelIds] = useState<string[]>([]);
  const [allowOvertime, setAllowOvertime] = useState(false);
  /** This child task's own "No certification required". */
  const [ownNonSkilled, setOwnNonSkilled] = useState(false);
  /** Waived by either this task's own tick or the parent schedule's. */
  const nonSkilled = isNonSkilled || ownNonSkilled;
  const [formError, setFormError] = useState<string | null>(null);

  const { data: taskTypes = [] } = useQuery({
    queryKey: queryKeys.facility.taskTypes(),
    queryFn: () => getTaskTypes(),
    staleTime: 5 * 60 * 1000,
  });

  const taskType = taskTypes.find((t) => t.id === taskTypeId) ?? null;
  const durationMinutes = taskType?.default_duration_minutes ?? null;

  const previewDate = useMemo(() => {
    const value = Number(timePointValue);
    if (!baseDate || !baseTime || !Number.isFinite(value) || value <= 0) return null;
    const time = baseTime.length === 5 ? `${baseTime}:00` : baseTime;
    const base = parseISO(`${baseDate}T${time}Z`);
    if (Number.isNaN(base.getTime())) return null;
    const minutes = timePointUnit === "hours" ? value * 60 : value;
    return addMinutes(base, relativeTo === "before_dose" ? -minutes : minutes);
  }, [baseDate, baseTime, timePointValue, timePointUnit, relativeTo]);

  /** The proposed occurrence's UTC window — `null` until enough of the form
   * is filled in to derive it. */
  const occurrenceWindow = useMemo(() => {
    if (!previewDate || durationMinutes == null) return null;
    return {
      start_at: previewDate.toISOString(),
      end_at: addMinutes(previewDate, durationMinutes).toISOString(),
    };
  }, [previewDate, durationMinutes]);

  const { data: childTasks = [], isLoading: loading } = useQuery({
    queryKey: queryKeys.facility.scheduleDetails.childTasks(scheduleDetailId),
    queryFn: () => listChildTasks(scheduleDetailId),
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

  const collections = childTasks.filter((c) => c.kind === "blood_collection");

  const { clear: clearPreCheck, handleError: handlePreCheckError } = preCheck;

  const { mutate: runPreCheck, isPending: checking } = useMutation({
    mutationFn: (data: PersonnelAvailabilityCheck) => checkPersonnelAvailability(data),
    onSuccess: () => clearPreCheck(),
    onError: (err) => {
      if (!handlePreCheckError(err)) clearPreCheck();
    },
  });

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
        kind: "blood_collection",
        task_type_id: taskTypeId,
        personnel_user_ids: personnelIds,
        time_point_value: Number(timePointValue),
        time_point_unit: timePointUnit,
        relative_to: relativeTo,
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
        err instanceof ApiError ? err.message : "Failed to add the blood collection.",
      );
    },
  });

  function reset() {
    setTaskTypeId("");
    setTimePointValue("");
    setTimePointUnit("hours");
    setRelativeTo("after_dose");
    setPersonnelIds([]);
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

  const timePointError = numberFieldError(timePointValue, {
    min: 1,
    max: FACILITY_LIMITS.timePoint,
  });

  function handleSave() {
    if (!taskTypeId) return setFormError("Task type is required.");
    const value = Number(timePointValue);
    if (!Number.isFinite(value) || value <= 0)
      return setFormError("Time point must be a positive number.");
    if (timePointError) return setFormError(`Time point: ${timePointError}`);
    if (personnelIds.length === 0) return setFormError("Assign at least one person.");
    submit(allowOvertime);
  }

  function timePoint(task: ChildTaskResponse): string {
    if (task.time_point_value == null || task.time_point_unit == null) return "—";
    const relative = task.relative_to ? ` ${RELATIVE_TO_LABELS[task.relative_to]}` : "";
    return `${task.time_point_value} ${UNIT_ABBR[task.time_point_unit]}${relative}`;
  }

  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex items-center gap-1.5">
        <Droplet className="size-3.5 text-muted-foreground" />
        <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          Blood Collection
        </span>
      </div>

      {loading ? (
        <div className="h-3 w-40 animate-pulse rounded bg-muted" />
      ) : collections.length > 0 ? (
        <div className="flex flex-col gap-1.5">
          {collections.map((task) => (
            <div
              key={task.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border px-3 py-1.5 text-xs"
            >
              <span className="text-foreground">
                {taskTypeById.get(task.task_type_id)?.skill_name ?? "Task"} ·{" "}
                {timePoint(task)} ·{" "}
                <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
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
        <p className="text-xs text-muted-foreground">No blood collections yet.</p>
      )}

      {formError && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="size-3.5 shrink-0" />
          {formError}
        </div>
      )}

      {open && (
        <div className="flex flex-col gap-2 rounded-lg border border-border bg-muted/20 px-3 py-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={taskTypeId}
              onChange={(e) => setTaskTypeId(e.target.value)}
              className={`${inputClass} flex-1 min-w-[140px]`}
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
            <input
              type="number"
              min={1}
              max={FACILITY_LIMITS.timePoint}
              value={timePointValue}
              onChange={(e) => setTimePointValue(e.target.value)}
              placeholder="Time point"
              aria-invalid={!!timePointError}
              title={timePointError ?? undefined}
              className={`${inputClass} w-24 ${timePointError ? "border-destructive" : ""}`}
            />
            <select
              value={timePointUnit}
              onChange={(e) => setTimePointUnit(e.target.value as TimeUnit)}
              className={`${inputClass} w-28`}
            >
              {UNITS.map((u) => (
                <option key={u.value} value={u.value}>
                  {u.label}
                </option>
              ))}
            </select>
            <select
              value={relativeTo}
              onChange={(e) => setRelativeTo(e.target.value as RelativeTo)}
              className={`${inputClass} w-32`}
            >
              {RELATIVE_TO.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </div>
          {timePointError && (
            <p className="text-xs text-destructive">Time point: {timePointError}</p>
          )}

          {previewDate && (
            <p className="text-xs text-muted-foreground">
              Scheduled for: {formatDateTime(previewDate.toISOString())}
            </p>
          )}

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
              Save Blood Collection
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

          {submitConflict.conflict?.kind === "hour_cap" && (
            <HourCapBanner
              caps={submitConflict.hourCaps}
              message={submitConflict.conflict.message}
              onOverride={() => submit(true)}
              overriding={saving}
            />
          )}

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
          Add Blood Collection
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
