"use client";

import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, CheckCircle2, Loader2, Plus, X } from "lucide-react";
import { addMinutes, differenceInCalendarDays, format, parseISO } from "date-fns";

import { Modal } from "@/components/shared/Modal";
import { ApiError } from "@/lib/api-client";
import { listCompanyUsers, type UserOption } from "@/lib/calendar";
import { queryKeys } from "@/lib/query-keys";
import {
  checkPersonnelAvailability,
  createScheduleDetail,
  createScheduleGroup,
  getCompetentPersonnel,
  getTaskTypes,
  type PersonnelAvailabilityCheck,
  type ScheduleDetailCreate,
  type ScheduleGroupCreate,
  type SchedulePattern,
  type SuggestedSlot,
  FACILITY_LIMITS,
  numberFieldError,
} from "@/lib/facility";
import { cn } from "@/lib/utils";

// Calendar owns the attendee picker; Facility reuses it rather than shipping a
// second one. `is_primary` is layered on below in this form's own state so
// AttendeePicker itself stays generic (ERP-526).
import { AttendeePicker } from "@/app/(dashboard)/calendar/components/AttendeePicker";
import { ConflictDialog } from "@/app/(dashboard)/calendar/components/ConflictDialog";

import { HourCapBanner } from "./HourCapBanner";
import { emptyGroupDraftRow, GroupDraftRow, type GroupDraftRowData } from "./ScheduleGroupEditor";
import { SkillMismatchNotice } from "./SkillMismatchNotice";
import { useAssignmentConflict, utcDateTime } from "./useAssignmentConflict";

const inputClass =
  "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

const PATTERNS: { value: SchedulePattern; label: string }[] = [
  { value: "single", label: "Single occurrence" },
  { value: "every_day", label: "Every day" },
  { value: "weekdays_only", label: "Weekdays only" },
  { value: "custom", label: "Custom dates" },
];

const DRY_RUN_DEBOUNCE_MS = 500;

/** Thrown when the schedule detail itself saved but one of its queued dosing
 * groups failed afterward — lets `onError` tell the coordinator the record
 * already exists instead of reading like nothing happened. */
class PartialGroupSaveError extends Error {
  constructor(
    public groupsSaved: number,
    public totalGroups: number,
  ) {
    super(`${groupsSaved}/${totalGroups} dosing groups saved`);
  }
}

function Field({
  label,
  required,
  children,
}: {
  label: string;
  required?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-xs font-medium text-muted-foreground">
        {label}
        {required && <span className="text-destructive ml-0.5">*</span>}
      </label>
      {children}
    </div>
  );
}

function displayName(user: UserOption): string {
  return user.full_name?.trim() || user.email;
}

export function ScheduleDetailFormModal({
  open,
  onClose,
  reservationId,
  checkinDate,
  checkoutDate,
  speciesId,
  maxTestSystems,
}: {
  open: boolean;
  onClose: () => void;
  reservationId: string;
  /** The reservation's check-in — the default and earliest allowed start date,
   * and the lower bound on a `custom` pattern's dates. No schedule date may
   * fall outside [checkinDate, checkoutDate]; the backend rejects it with a
   * 422 either way, this just keeps the pickers honest. */
  checkinDate: string;
  /** The reservation's check-out — the latest allowed start/custom date. */
  checkoutDate: string;
  /** The reservation's species — what the competency gate matches each
   * assignee's HR hands-on records against. `null` disables the check entirely
   * server-side (there is no species-agnostic certification to fall back on),
   * so the dry run below sends it through unchanged rather than guessing. */
  speciesId: string | null;
  /** The reservation's own Number of Test Systems — a schedule detail can
   * cover fewer (e.g. a procedure done on a subset), but never more. */
  maxTestSystems: number;
}) {
  const qc = useQueryClient();

  const [taskTypeId, setTaskTypeId] = useState("");
  const [noOfTestSystems, setNoOfTestSystems] = useState("1");
  const [dosingInterval, setDosingInterval] = useState("");
  const [pattern, setPattern] = useState<SchedulePattern>("single");
  const [selectedDates, setSelectedDates] = useState<string[]>([]);
  const [dateDraft, setDateDraft] = useState("");
  // `null` means "still on the default" — so the field tracks the
  // reservation's own check-in until the coordinator picks something else,
  // and an edit to the reservation's dates can't leave a stale (now
  // out-of-range) value behind on this long-lived mounted component.
  const [pickedStartDate, setPickedStartDate] = useState<string | null>(null);
  const [startTime, setStartTime] = useState("09:00");
  const [personnelIds, setPersonnelIds] = useState<string[]>([]);
  const [primaryUserId, setPrimaryUserId] = useState<string | null>(null);
  const [isNonSkilled, setIsNonSkilled] = useState(false);
  const [allowOvertime, setAllowOvertime] = useState(false);
  const [groupDrafts, setGroupDrafts] = useState<GroupDraftRowData[]>([]);
  const [formError, setFormError] = useState<string | null>(null);
  /** Confirms a picked suggestion — the conflict dialog closes on pick, so
   * without this the only sign anything happened is a changed time field. */
  const [pickedNotice, setPickedNotice] = useState<string | null>(null);

  // Two independent instances: the debounced pre-submit check renders inline
  // and must never steal focus, while a real 409 on submit is modal.
  const preCheck = useAssignmentConflict();
  const submitConflict = useAssignmentConflict();
  // Pulled out so the debounce effect below depends on the stable callbacks
  // rather than the whole hook object.
  const { clear: clearPreCheck, handleError: handlePreCheckError } = preCheck;

  const { data: taskTypes = [] } = useQuery({
    queryKey: queryKeys.facility.taskTypes(),
    queryFn: () => getTaskTypes(),
    staleTime: 5 * 60 * 1000,
    enabled: open,
  });

  const { data: users = [] } = useQuery({
    queryKey: queryKeys.users.directory(),
    queryFn: () => listCompanyUsers(),
    staleTime: 5 * 60 * 1000,
    enabled: open,
  });

  const taskType = taskTypes.find((t) => t.id === taskTypeId) ?? null;
  const durationMinutes = taskType?.default_duration_minutes ?? null;

  // Pre-filters the Personnel picker to staff certified for this task type's
  // skill × the reservation's species — the same pairing `check_task_competency`
  // gates on server-side, just surfaced before submit instead of after. Ticking
  // "No certification required", not yet picking a task type, or a
  // species-less reservation (the competency check itself no-ops then) all
  // fall back to the full company directory.
  const competencyFilterActive = !isNonSkilled && !!taskTypeId && !!speciesId;
  const { data: competentUserIds } = useQuery({
    queryKey: queryKeys.facility.competentPersonnel(taskTypeId, speciesId ?? ""),
    queryFn: () => getCompetentPersonnel({ task_type_id: taskTypeId, species_id: speciesId! }),
    enabled: open && competencyFilterActive,
    staleTime: 60 * 1000,
  });
  const allowedPersonnelIds = competencyFilterActive ? (competentUserIds ?? []) : null;

  // Dosing groups are optional, and only apply to a single-occurrence
  // schedule (only that pattern produces exactly one concrete event to
  // extend — see ScheduleGroupEditor's doc comment). Drafted here rather
  // than only after the schedule detail is saved, so a coordinator who
  // already knows the batches can set them up in one pass;
  // `create_schedule_group` is called once per drafted group right after the
  // detail itself is created, and each call extends that ONE shared event's
  // duration by the group's own dosing_interval × size — never spawning a
  // separate event per group.
  const dosingIntervalNum = dosingInterval === "" ? null : Number(dosingInterval);
  const dosingIntervalError = numberFieldError(dosingInterval, {
    min: 1,
    max: FACILITY_LIMITS.minutes,
  });
  const testSystemsError = numberFieldError(noOfTestSystems, { min: 1, max: maxTestSystems });
  const groupSizeSum = groupDrafts.reduce((sum, r) => sum + (Number(r.group_size) || 0), 0);
  const groupsRemaining = (Number(noOfTestSystems) || 0) - groupSizeSum;

  // The real total once dosing groups are drafted — groups run back-to-back,
  // so their durations simply sum. Stale drafts left over from switching
  // away from "single" are ignored rather than trusted.
  const groupDurationTotal =
    pattern === "single" && dosingIntervalNum != null
      ? groupDrafts.reduce((sum, r) => {
          const size = Number(r.group_size);
          return sum + (Number.isFinite(size) && size > 0 ? dosingIntervalNum * size : 0);
        }, 0)
      : 0;
  const effectiveDurationMinutes =
    pattern === "single" && groupDrafts.length > 0 ? groupDurationTotal : durationMinutes;

  const startDate = pickedStartDate ?? checkinDate;

  /** The first occurrence's UTC window — the exact span the backend checks.
   * `null` whenever it can't be derived yet (no task type, no duration, or a
   * `custom` pattern with no dates picked). Reflects the drafted dosing
   * groups' summed duration once any exist, not just the task type's flat
   * default. */
  const occurrenceWindow = useMemo(() => {
    if (effectiveDurationMinutes == null || !startTime) return null;
    const anchor =
      pattern === "custom"
        ? selectedDates.length > 0
          ? [...selectedDates].sort()[0]
          : null
        : startDate || null;
    if (!anchor) return null;
    const start = parseISO(`${anchor}T${startTime}:00Z`);
    if (Number.isNaN(start.getTime())) return null;
    return {
      start_at: start.toISOString(),
      end_at: addMinutes(start, effectiveDurationMinutes).toISOString(),
    };
  }, [effectiveDurationMinutes, startTime, pattern, selectedDates, startDate]);

  const { mutate: runPreCheck, isPending: checking } = useMutation({
    mutationFn: (data: PersonnelAvailabilityCheck) => checkPersonnelAvailability(data),
    onSuccess: () => clearPreCheck(),
    onError: (err) => {
      // A pre-submit check only ever reports conflicts; anything else is
      // surfaced on submit instead of nagging mid-edit.
      if (!handlePreCheckError(err)) clearPreCheck();
    },
  });

  // Debounced dry run whenever the personnel, the first-occurrence window or the
  // competency inputs change. `checkPersonnelAvailability` is a no-op
  // server-side, so this is safe to fire repeatedly. The task type, species and
  // waiver ride along so a `skill_mismatch` — the one 409 with no override —
  // surfaces here rather than as a dead end on submit.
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
          is_non_skilled: isNonSkilled,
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
    isNonSkilled,
    runPreCheck,
    clearPreCheck,
  ]);

  const { mutate: save, isPending: saving } = useMutation({
    mutationFn: async ({
      detail,
      groups,
    }: {
      detail: ScheduleDetailCreate;
      groups: ScheduleGroupCreate[];
    }) => {
      const created = await createScheduleDetail(reservationId, detail);
      let groupsSaved = 0;
      try {
        // Sequential on purpose, same reason ScheduleGroupEditor's own save
        // loop is: the backend derives each group's start offset from the
        // groups already stored for this schedule detail, so order matters.
        for (const payload of groups) {
          await createScheduleGroup(created.id, payload);
          groupsSaved++;
        }
      } catch {
        throw new PartialGroupSaveError(groupsSaved, groups.length);
      }
    },
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: queryKeys.facility.scheduleDetails.list(reservationId),
      });
      qc.invalidateQueries({ queryKey: queryKeys.facility.openTasks.all() });
      handleClose();
    },
    onError: (err) => {
      // Even a group-save failure means the schedule detail itself already
      // exists server-side — refresh so it shows up rather than reading as
      // if nothing happened.
      qc.invalidateQueries({
        queryKey: queryKeys.facility.scheduleDetails.list(reservationId),
      });
      if (err instanceof PartialGroupSaveError) {
        setFormError(
          `Schedule saved, but only ${err.groupsSaved} of ${err.totalGroups} dosing groups ` +
            "could be added. Add the rest from the reservation's Personnel Schedules card.",
        );
        return;
      }
      if (submitConflict.handleError(err)) return;
      setFormError(err instanceof ApiError ? err.message : "Failed to save schedule.");
    },
  });

  function reset() {
    setTaskTypeId("");
    setNoOfTestSystems("1");
    setDosingInterval("");
    setPattern("single");
    setSelectedDates([]);
    setDateDraft("");
    setPickedStartDate(null);
    setStartTime("09:00");
    setPersonnelIds([]);
    setPrimaryUserId(null);
    setIsNonSkilled(false);
    setAllowOvertime(false);
    setGroupDrafts([]);
    setFormError(null);
    setPickedNotice(null);
    preCheck.clear();
    submitConflict.clear();
  }

  function handleClose() {
    reset();
    onClose();
  }

  function setPersonnel(ids: string[]) {
    setPersonnelIds(ids);
    if (primaryUserId && !ids.includes(primaryUserId)) setPrimaryUserId(null);
  }

  function addDate() {
    if (!dateDraft || selectedDates.includes(dateDraft)) return;
    // `min`/`max` on the input are advisory (typed input can still be out of
    // range), so the reservation window is re-checked before the chip is added.
    if (dateDraft < checkinDate || dateDraft > checkoutDate) {
      setFormError(
        `Dates must fall within the reservation (${checkinDate} to ${checkoutDate}).`,
      );
      return;
    }
    setFormError(null);
    setSelectedDates((dates) => [...dates, dateDraft].sort());
    setDateDraft("");
  }

  /** `overtime` is passed explicitly rather than read off state: the 409
   * override buttons force it true for that one submit without silently
   * flipping the checkbox the coordinator left unticked. */
  function buildPayload(overtime: boolean): ScheduleDetailCreate {
    return {
      task_type_id: taskTypeId,
      no_of_test_systems: Number(noOfTestSystems) || 1,
      dosing_interval_minutes: dosingInterval === "" ? null : Number(dosingInterval),
      schedule_pattern: pattern,
      selected_dates: pattern === "custom" ? selectedDates : null,
      start_date: pattern === "custom" ? null : startDate,
      start_time: `${startTime}:00`,
      allow_overtime: overtime,
      is_non_skilled: isNonSkilled,
      personnel_links: personnelIds.map((id) => ({
        user_id: id,
        is_primary: id === primaryUserId,
      })),
    };
  }

  /** Validates the drafted dosing groups and returns their create payloads,
   * or `null` (after setting `formError`) if any row is invalid. Re-run on
   * every `submit()` call — including the 409-override retries below — since
   * the drafts live in this form's own state and can't have gone stale
   * between one submit attempt and the next. */
  function buildGroupPayloads(): ScheduleGroupCreate[] | null {
    // Dosing groups only apply to a single-occurrence schedule — ignore any
    // drafts left over from switching away from that pattern rather than
    // submitting them (the backend would 422 the mismatch anyway).
    if (pattern !== "single") return [];
    const payloads: ScheduleGroupCreate[] = [];
    for (const row of groupDrafts) {
      if (!row.group_label.trim()) {
        setFormError("Every dosing group needs a label.");
        return null;
      }
      const size = Number(row.group_size);
      if (!Number.isFinite(size) || size <= 0) {
        setFormError("Dosing group size must be a positive number.");
        return null;
      }
      payloads.push({
        group_label: row.group_label.trim(),
        group_size: size,
      });
    }
    const total = payloads.reduce((sum, p) => sum + p.group_size, 0);
    if (total > (Number(noOfTestSystems) || 0)) {
      setFormError(
        `Dosing groups total ${total}, exceeding Number of Test Systems (${noOfTestSystems}).`,
      );
      return null;
    }
    return payloads;
  }

  function submit(overtime: boolean) {
    setFormError(null);
    setPickedNotice(null);
    submitConflict.clear();
    const groups = buildGroupPayloads();
    if (groups == null) return;
    save({ detail: buildPayload(overtime), groups });
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!taskTypeId) return setFormError("Task type is required.");
    if (durationMinutes == null)
      return setFormError(
        `Task type "${taskType?.skill_name ?? ""}" has no default duration — set one in Facility / Configuration / Task Types before scheduling personnel against it.`,
      );
    if (personnelIds.length === 0) return setFormError("Assign at least one person.");
    if (!noOfTestSystems || Number(noOfTestSystems) < 1)
      return setFormError("Number of Test Systems must be at least 1.");
    if (Number(noOfTestSystems) > maxTestSystems)
      return setFormError(
        `Number of Test Systems cannot exceed the reservation's total (${maxTestSystems}).`,
      );
    if (dosingIntervalError)
      return setFormError(`Dosing Interval: ${dosingIntervalError}`);
    if (!startTime) return setFormError("Start time is required.");
    if (pattern !== "custom") {
      if (!startDate) return setFormError("Start date is required.");
      if (startDate < checkinDate || startDate > checkoutDate)
        return setFormError(
          `Start date must fall within the reservation (${checkinDate} to ${checkoutDate}).`,
        );
    }
    if (pattern === "custom") {
      if (selectedDates.length === 0)
        return setFormError("Pick at least one date for a custom pattern.");
      const outOfRange = selectedDates.filter(
        (d) => d < checkinDate || d > checkoutDate,
      );
      if (outOfRange.length > 0)
        return setFormError(
          `These dates fall outside the reservation (${checkinDate} to ${checkoutDate}): ${outOfRange.join(", ")}.`,
        );
    }
    // Honours the up-front "Allow Overtime" choice, so a coordinator who
    // already knows the slot is over cap doesn't need a conflict-then-override
    // round trip. The 409 override buttons below still force it to true.
    submit(allowOvertime);
  }

  const selectedUsers = users.filter((u) => personnelIds.includes(u.id));

  // ERP-528 — "Suggest alternative times" beside the submit-time conflict.
  // Slots are scanned for the assignee the 409 actually named (falling back to
  // the primary, or first, assignee), and must suit everyone else assigned too
  // — otherwise picking one just moves the clash onto a co-assignee.
  const conflictedUserId = submitConflict.dialogConflicts
    .map((c) => c.user_id)
    .find((id) => personnelIds.includes(id));
  const suggestForUserId = conflictedUserId ?? primaryUserId ?? personnelIds[0] ?? null;
  // `occurrenceWindow.start_at` is a UTC ISO string, so its date part is the
  // UTC day the backend would schedule — the right scan anchor.
  const scanStart = occurrenceWindow?.start_at.slice(0, 10) ?? null;
  // Never scan past the reservation's checkout: a slot outside it can't be
  // picked (the backend would reject the date), so it would only mislead.
  const daysToScan =
    scanStart && checkoutDate
      ? Math.min(
          Math.max(differenceInCalendarDays(parseISO(checkoutDate), parseISO(scanStart)) + 1, 1),
          7,
        )
      : 3;
  const suggestRequest =
    suggestForUserId && effectiveDurationMinutes != null && scanStart
      ? {
          userId: suggestForUserId,
          duration_minutes: effectiveDurationMinutes,
          date_range_start: scanStart,
          days_to_scan: daysToScan,
          other_user_ids: personnelIds.filter((id) => id !== suggestForUserId),
        }
      : null;

  function handlePickSlot(slot: SuggestedSlot) {
    // The form's `start_time` is a wall-clock time that `occurrenceWindow`
    // recomposes as UTC, so take the time-of-day off the ISO string rather than
    // through the browser's local zone (the dialog shows slots in UTC too).
    const slotTime = slot.start_at.slice(11, 16);
    const slotDate = slot.start_at.slice(0, 10);
    setStartTime(slotTime);
    // A suggestion can move the anchor onto a different day for any pattern
    // now that the start date is explicit — but never outside the
    // reservation's own window, which the backend would reject.
    if (slotDate >= checkinDate && slotDate <= checkoutDate) {
      if (pattern === "custom") setSelectedDates([slotDate]);
      else setPickedStartDate(slotDate);
    }
    submitConflict.clear();
    setFormError(null);
    setPickedNotice(
      `Moved to ${format(parseISO(slotDate), "MMM d, yyyy")} at ${slotTime} UTC. Click Save Schedule to confirm.`,
    );
  }

  return (
    <>
      <Modal open={open} onClose={handleClose} title="Add Schedule" maxWidth="max-w-2xl">
        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          {pickedNotice && !formError && (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
              <CheckCircle2 className="size-4 shrink-0" />
              {pickedNotice}
            </div>
          )}
          {formError && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {formError}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Task Type" required>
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
            </Field>

            <Field label="Duration">
              <p className="rounded-lg border border-border bg-muted/20 px-3 py-2 text-sm text-muted-foreground">
                {taskType == null
                  ? "Select a task type"
                  : durationMinutes == null
                    ? "No duration set for this task type"
                    : `${effectiveDurationMinutes} min`}
              </p>
              {pattern === "single" && groupDrafts.length > 0 && (
                <p className="text-xs text-muted-foreground">
                  Total across {groupDrafts.length} dosing group
                  {groupDrafts.length === 1 ? "" : "s"} — see below.
                </p>
              )}
            </Field>

            {/* `custom` picks its own dates below, so the single anchor date
                only applies to the other three patterns. */}
            {pattern !== "custom" && (
              <Field label="Start Date" required>
                <input
                  type="date"
                  value={startDate}
                  min={checkinDate}
                  max={checkoutDate}
                  onChange={(e) => setPickedStartDate(e.target.value)}
                  className={inputClass}
                />
                <p className="text-xs text-muted-foreground">
                  {pattern === "single"
                    ? "The day this task runs."
                    : "First occurrence — the pattern repeats through check-out."}{" "}
                  Must fall within {checkinDate} – {checkoutDate}.
                </p>
              </Field>
            )}

            <Field label="Start Time" required>
              <input
                type="time"
                value={startTime}
                onChange={(e) => setStartTime(e.target.value)}
                className={inputClass}
              />
            </Field>

            <Field label="Number of Test Systems">
              <input
                type="number"
                min={1}
                max={maxTestSystems}
                value={noOfTestSystems}
                onChange={(e) => setNoOfTestSystems(e.target.value)}
                aria-invalid={!!testSystemsError}
                className={cn(inputClass, testSystemsError && "border-destructive")}
              />
              {testSystemsError && <p className="text-xs text-destructive">{testSystemsError}</p>}
              <p className="text-xs text-muted-foreground">
                Up to {maxTestSystems}{" "}— the reservation&apos;s own total.
              </p>
            </Field>

            <Field label="Dosing Interval (minutes)">
              <input
                type="number"
                min={1}
                max={FACILITY_LIMITS.minutes}
                value={dosingInterval}
                onChange={(e) => setDosingInterval(e.target.value)}
                placeholder="Leave blank for no staggering"
                aria-invalid={!!dosingIntervalError}
                className={cn(inputClass, dosingIntervalError && "border-destructive")}
              />
              {dosingIntervalError && (
                <p className="text-xs text-destructive">{dosingIntervalError}</p>
              )}
            </Field>

            <Field label="Schedule Pattern">
              <select
                value={pattern}
                onChange={(e) => setPattern(e.target.value as SchedulePattern)}
                className={inputClass}
              >
                {PATTERNS.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </select>
            </Field>
          </div>

          {dosingIntervalNum != null && pattern !== "single" && (
            <p className="text-xs text-muted-foreground">
              Dosing groups are only available for a single-occurrence
              schedule.
            </p>
          )}

          {dosingIntervalNum != null && pattern === "single" && (
            <div className="flex flex-col gap-2 rounded-lg border border-border bg-muted/20 px-3 py-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-muted-foreground">Dosing Groups</span>
                <span className="text-xs text-muted-foreground">
                  {groupsRemaining} of {noOfTestSystems || 0} ungrouped ·{" "}
                  {groupDurationTotal} min total
                </span>
              </div>
              {groupDrafts.map((row, i) => (
                <GroupDraftRow
                  key={i}
                  row={row}
                  dosingIntervalMinutes={dosingIntervalNum}
                  onChange={(patch) =>
                    setGroupDrafts((rows) =>
                      rows.map((r, idx) => (idx === i ? { ...r, ...patch } : r)),
                    )
                  }
                  onRemove={() =>
                    setGroupDrafts((rows) => rows.filter((_, idx) => idx !== i))
                  }
                />
              ))}
              <button
                type="button"
                onClick={() => setGroupDrafts((rows) => [...rows, emptyGroupDraftRow()])}
                className="flex w-fit items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
              >
                <Plus className="size-3.5" />
                Add Group
              </button>
              <p className="text-xs text-muted-foreground">
                Optional — split the test systems into staggered batches that
                run back-to-back, each with its own duration; their total
                becomes this schedule&apos;s real duration. Skip this to
                schedule everyone at once, using the task type&apos;s default
                duration instead.
              </p>
            </div>
          )}

          <div className="flex flex-col gap-2 rounded-lg border border-border bg-muted/20 px-3 py-2.5">
            <label className="flex items-start gap-2 text-xs text-foreground">
              <input
                type="checkbox"
                checked={isNonSkilled}
                onChange={(e) => setIsNonSkilled(e.target.checked)}
                className="mt-0.5 size-3.5 rounded border-border"
              />
              <span>
                No certification required (any active employee may be assigned)
                <span className="block text-muted-foreground">
                  Skips the skill × species competency check against each
                  assignee&apos;s approved HR hands-on records.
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
          </div>

          {pattern === "custom" && (
            <Field label="Dates" required>
              <div className="flex flex-col gap-2">
                <div className="flex items-center gap-2">
                  <input
                    type="date"
                    value={dateDraft}
                    min={checkinDate}
                    max={checkoutDate}
                    onChange={(e) => setDateDraft(e.target.value)}
                    className={`${inputClass} flex-1`}
                  />
                  <button
                    type="button"
                    onClick={addDate}
                    disabled={!dateDraft}
                    className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
                  >
                    <Plus className="size-3.5" />
                    Add
                  </button>
                </div>
                <p className="text-xs text-muted-foreground">
                  Only dates within {checkinDate} – {checkoutDate}{" "}(the
                  reservation&apos;s own window) can be scheduled.
                </p>
                {selectedDates.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {selectedDates.map((d) => (
                      <span
                        key={d}
                        className="flex items-center gap-1 rounded-full border border-border bg-muted/40 px-2 py-0.5 text-xs text-foreground"
                      >
                        {format(parseISO(d), "MMM d, yyyy")}
                        <button
                          type="button"
                          onClick={() =>
                            setSelectedDates((dates) => dates.filter((x) => x !== d))
                          }
                          className="text-muted-foreground hover:text-foreground"
                        >
                          <X className="size-3" />
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </Field>
          )}

          <Field label="Personnel" required>
            <AttendeePicker
              selectedUserIds={personnelIds}
              onChange={setPersonnel}
              allowedUserIds={allowedPersonnelIds}
            />
            {competencyFilterActive && (
              <p className="text-xs text-muted-foreground">
                Only staff certified for {taskType?.skill_name ?? "this skill"}{" "}with the
                reservation&apos;s species are offered. Tick &ldquo;No certification
                required&rdquo; above to pick from everyone instead.
              </p>
            )}
          </Field>

          {selectedUsers.length > 0 && (
            <div className="flex flex-col gap-1.5 rounded-lg border border-border bg-muted/20 px-3 py-2.5">
              <span className="text-xs font-medium text-muted-foreground">
                Primary assignee
              </span>
              {selectedUsers.map((u) => (
                <label
                  key={u.id}
                  className="flex items-center gap-2 text-xs text-foreground"
                >
                  <input
                    type="radio"
                    name="primary-assignee"
                    checked={primaryUserId === u.id}
                    onChange={() => setPrimaryUserId(u.id)}
                    className="size-3.5"
                  />
                  {displayName(u)}
                </label>
              ))}
            </div>
          )}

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
                    {c.event_title} · {utcDateTime.format(new Date(c.start_at))} UTC
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={handleClose}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className={cn(
                "flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors",
              )}
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save Schedule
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
        </form>
      </Modal>

      <ConflictDialog
        open={submitConflict.dialogOpen}
        conflicts={submitConflict.dialogConflicts}
        message={submitConflict.conflict?.message}
        kind={submitConflict.conflict?.kind === "leave" ? "leave" : "calendar"}
        timeZone="UTC"
        onClose={submitConflict.clear}
        onOverride={() => submit(true)}
        overriding={saving}
        onSuggestSlots={
          suggestRequest ? () => submitConflict.suggestSlots(suggestRequest) : undefined
        }
        suggesting={submitConflict.suggesting}
        suggestedSlots={submitConflict.suggestedSlots}
        onPickSlot={handlePickSlot}
      />
    </>
  );
}
