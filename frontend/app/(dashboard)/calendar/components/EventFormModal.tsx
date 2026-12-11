"use client";

import { useMemo, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Plus, X } from "lucide-react";
import { format } from "date-fns";

import { Modal } from "@/components/shared/Modal";
import { ApiError } from "@/lib/api-client";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import {
  ALARM_TYPE_LABELS,
  EVENT_DESCRIPTION_MAX,
  EVENT_LOCATION_MAX,
  EVENT_TITLE_MAX,
  PRIVACY_LABELS,
  RECURRENCE_FREQ_LABELS,
  SHOW_AS_LABELS,
  createEvent,
  updateEvent,
  type AlarmCreate,
  type AlarmType,
  type CalendarEventCreate,
  type CalendarEventResponse,
  type CalendarEventUpdate,
  type CalendarPrivacy,
  type CalendarShowAs,
  type ConflictInfo,
  type RecurrenceFreq,
  type RecurrenceUpdateMode,
} from "@/lib/calendar";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";

import { AttendeePicker } from "./AttendeePicker";
import { ConflictDialog } from "./ConflictDialog";
import { RecurrenceEditDialog } from "./RecurrenceEditDialog";

const REMINDER_PRESETS = [
  { label: "10 minutes before", minutes: 10 },
  { label: "30 minutes before", minutes: 30 },
  { label: "1 hour before", minutes: 60 },
  { label: "1 day before", minutes: 1440 },
];

function toLocalInputValue(date: Date): string {
  return format(date, "yyyy-MM-dd'T'HH:mm");
}

/** A `datetime-local` value → Date, or null when blank/unparseable (a cleared
 *  input gives "", and `format(new Date(""))` would throw). */
function parseLocalInput(value: string): Date | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** Whole number in [min, max], or null — "abc", "", "1.5" and out-of-range
 *  values are refused with a message rather than coerced to 1 (CB-08). */
function parseWhole(value: string, min: number, max: number): number | null {
  if (!/^\d+$/.test(value.trim())) return null;
  const n = Number(value);
  return n >= min && n <= max ? n : null;
}

/** Escape pressed on a native <select> closes its option list (or nothing, if
 *  it was already closed) — it must not also reach the shared Modal's window
 *  keydown listener and close the whole form (CAL-BUG-06 / CB-22). */
function keepEscapeInsideSelects(e: React.KeyboardEvent) {
  if (e.key === "Escape" && (e.target as HTMLElement).tagName === "SELECT") {
    e.stopPropagation();
  }
}

function Field({
  label,
  error,
  htmlFor,
  children,
}: {
  label: string;
  error?: string;
  htmlFor?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={htmlFor} className="text-xs font-medium text-muted-foreground">
        {label}
      </label>
      {children}
      {error && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}

/** API field keys this form shows under an input — anything else goes in the banner. */
const FORM_FIELDS = new Set([
  "title",
  "start_at",
  "end_at",
  "location",
  "description",
  "attendee_user_ids",
  "privacy",
  "show_as",
  "alarms",
  "recurrence",
  "recurrence.until",
  "recurrence.interval",
  "recurrence.count",
]);

const inputClass =
  "w-full min-w-0 rounded-lg border border-border bg-background px-3 py-1.5 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";
const invalidClass = "border-destructive focus:ring-destructive";

export type EventFormSeed = {
  start: Date;
  end: Date;
  allDay: boolean;
};

export function EventFormModal({
  open,
  onClose,
  event,
  seed,
  currentUserId,
}: {
  open: boolean;
  onClose: () => void;
  /** Present when editing an existing event. */
  event?: CalendarEventResponse | null;
  /** Present when creating a new event from a drag-select. */
  seed?: EventFormSeed | null;
  currentUserId: string;
}) {
  const isEdit = !!event;
  const qc = useQueryClient();

  // The parent remounts this component (a new `key`) on every open, so all of
  // this — values, field errors, the banner — starts fresh each time (CB-20).
  const [title, setTitle] = useState(event?.title ?? "");
  const [description, setDescription] = useState(event?.description ?? "");
  const [location, setLocation] = useState(event?.location ?? "");
  const [allDay, setAllDay] = useState(event?.all_day ?? seed?.allDay ?? false);
  // Kept as the raw input strings so a cleared input is "" (shown as an
  // error on Save) instead of an Invalid Date that crashes the formatter.
  const [startText, setStartText] = useState(() =>
    toLocalInputValue(event ? new Date(event.start_at) : (seed?.start ?? new Date())),
  );
  const [endText, setEndText] = useState(() =>
    toLocalInputValue(
      event
        ? new Date(event.end_at)
        : (seed?.end ?? new Date(Date.now() + 60 * 60 * 1000)),
    ),
  );
  const [privacy, setPrivacy] = useState<CalendarPrivacy>(event?.privacy ?? "public");
  const [showAs, setShowAs] = useState<CalendarShowAs>(event?.show_as ?? "busy");
  const [attendeeUserIds, setAttendeeUserIds] = useState<string[]>(
    event?.attendees.map((a) => a.user_id) ?? [currentUserId],
  );
  const [alarms, setAlarms] = useState<AlarmCreate[]>(
    event?.alarms.map((a) => ({
      alarm_type: a.alarm_type,
      minutes_before: a.minutes_before,
    })) ?? [],
  );

  const [recurrenceFreq, setRecurrenceFreq] = useState<RecurrenceFreq | "none">("none");
  const [recurrenceInterval, setRecurrenceInterval] = useState("1");
  const [recurrenceCount, setRecurrenceCount] = useState("10");

  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [pendingPayload, setPendingPayload] = useState<
    CalendarEventCreate | CalendarEventUpdate | null
  >(null);
  const [conflicts, setConflicts] = useState<ConflictInfo[] | null>(null);
  const [showRecurrenceDialog, setShowRecurrenceDialog] = useState(false);

  const isRecurringExisting = !!event?.recurrence_id && !event.is_exception;

  const timezone = useMemo(
    () => Intl.DateTimeFormat().resolvedOptions().timeZone,
    [],
  );

  // What the form held when it opened — "dirty" is any difference from it.
  const snapshot = JSON.stringify({
    title,
    description,
    location,
    allDay,
    startText,
    endText,
    privacy,
    showAs,
    attendeeUserIds,
    alarms,
    recurrenceFreq,
    recurrenceInterval,
    recurrenceCount,
  });
  const [initialSnapshot] = useState(snapshot);
  const dirty = snapshot !== initialSnapshot;

  function invalidateCalendar() {
    qc.invalidateQueries({ queryKey: ["calendar", "events"] });
    qc.invalidateQueries({ queryKey: queryKeys.calendar.myInvitations() });
    if (event) qc.invalidateQueries({ queryKey: queryKeys.calendar.event(event.id) });
  }

  function handleSaved() {
    invalidateCalendar();
    toast("Saved");
    handleClose();
  }

  const createMutation = useMutation({
    mutationFn: (data: CalendarEventCreate) => createEvent(data),
    onSuccess: handleSaved,
    onError: handleMutationError,
  });

  const updateMutation = useMutation({
    mutationFn: (data: CalendarEventUpdate) => updateEvent(event!.id, data),
    onSuccess: handleSaved,
    onError: handleMutationError,
  });

  const saving = createMutation.isPending || updateMutation.isPending;

  // Closing a dirty form — Escape, the backdrop, the X or Cancel — asks
  // "Leave this page?" first (CAL-BUG-06 / CB-22). Only while it is open, so
  // a closed instance never holds the browser's leave-page prompt.
  const { guard, dialog: unsavedDialog } = useUnsavedChanges(open && dirty && !saving);

  function handleMutationError(err: unknown) {
    if (err instanceof ApiError && err.code === "calendar_conflict") {
      const details = err.details as { conflicts?: ConflictInfo[] } | null;
      setConflicts(details?.conflicts ?? []);
      return;
    }
    // Each message under its own input; the banner only for what no input
    // here owns (formErrorFrom returns null once any field has a message, so
    // a field this form has no input for is carried into the banner too).
    const fields = fieldErrorsFrom(err);
    const unowned = Object.entries(fields)
      .filter(([key]) => !FORM_FIELDS.has(key))
      .map(([, message]) => message);
    setFieldErrors(fields);
    setFormError(
      unowned.length > 0
        ? unowned.join(" ")
        : formErrorFrom(err, "Couldn't save the event. Please try again."),
    );
  }

  function handleClose() {
    setFieldErrors({});
    setFormError(null);
    setConflicts(null);
    setPendingPayload(null);
    setShowRecurrenceDialog(false);
    onClose();
  }

  function requestClose() {
    guard(handleClose);
  }

  function clearError(field: string) {
    setFieldErrors((prev) => clearField(prev, field));
    setFormError(null);
  }

  function addAlarm(minutes: number, type: AlarmType) {
    if (alarms.some((a) => a.minutes_before === minutes && a.alarm_type === type)) return;
    setAlarms([...alarms, { alarm_type: type, minutes_before: minutes }]);
  }

  function removeAlarm(index: number) {
    setAlarms(alarms.filter((_, i) => i !== index));
  }

  function buildPayload(
    startAt: Date,
    endAt: Date,
    allowOvertime: boolean,
  ): CalendarEventCreate | CalendarEventUpdate {
    const base = {
      title: title.trim(),
      description: description.trim() || null,
      location: location.trim() || null,
      start_at: startAt.toISOString(),
      end_at: endAt.toISOString(),
      all_day: allDay,
      timezone,
      privacy,
      show_as: showAs,
      allow_overtime: allowOvertime,
      attendee_user_ids: attendeeUserIds,
      alarms,
    };
    if (isEdit) return base as CalendarEventUpdate;
    const create: CalendarEventCreate = { ...base };
    if (recurrenceFreq !== "none") {
      create.recurrence = {
        freq: recurrenceFreq,
        interval: parseWhole(recurrenceInterval, 1, 365) ?? 1,
        count: parseWhole(recurrenceCount, 1, 720) ?? 1,
      };
    }
    return create;
  }

  function submit(payload: CalendarEventCreate | CalendarEventUpdate, mode?: RecurrenceUpdateMode) {
    setFieldErrors({});
    setFormError(null);
    if (isEdit) {
      const withMode: CalendarEventUpdate = {
        ...(payload as CalendarEventUpdate),
        recurrence_update: mode ?? "this_event",
      };
      updateMutation.mutate(withMode);
    } else {
      createMutation.mutate(payload as CalendarEventCreate);
    }
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    // Every problem at once, each under its own field (CB-18) — mirrors the
    // backend's rules in calendar/schemas.py.
    const errors: FieldErrors = {};
    const startAt = parseLocalInput(startText);
    const endAt = parseLocalInput(endText);
    if (!title.trim()) errors.title = "Title is required.";
    if (!startAt) errors.start_at = "Start is required.";
    if (!endAt) errors.end_at = "End is required.";
    if (startAt && endAt && endAt <= startAt) {
      errors.end_at = "End time must be after start time.";
    }
    if (!isEdit && recurrenceFreq !== "none") {
      if (parseWhole(recurrenceInterval, 1, 365) === null) {
        errors["recurrence.interval"] = "Every N must be a whole number from 1 to 365.";
      }
      if (parseWhole(recurrenceCount, 1, 720) === null) {
        errors["recurrence.count"] = "Occurrences must be a whole number from 1 to 720.";
      }
    }
    if (Object.keys(errors).length > 0 || !startAt || !endAt) {
      setFieldErrors(errors);
      setFormError(null);
      return;
    }
    const payload = buildPayload(startAt, endAt, false);
    setPendingPayload(payload);
    if (isRecurringExisting) {
      setShowRecurrenceDialog(true);
      return;
    }
    submit(payload);
  }

  function handleOverride() {
    if (!pendingPayload) return;
    const overridden = { ...pendingPayload, allow_overtime: true };
    setConflicts(null);
    submit(overridden, isRecurringExisting ? recurrenceModeRef.current : undefined);
  }

  // Remembers the chosen recurrence-update mode between the recurrence dialog
  // and a subsequent conflict-override retry of the same submit. Must survive
  // the re-render triggered by setConflicts(), so a ref (not a plain local) is
  // required here.
  const recurrenceModeRef = useRef<RecurrenceUpdateMode | undefined>(undefined);

  function handleRecurrenceConfirm(mode: RecurrenceUpdateMode) {
    recurrenceModeRef.current = mode;
    setShowRecurrenceDialog(false);
    if (pendingPayload) submit(pendingPayload, mode);
  }

  const unchangedEdit = isEdit && !dirty;

  return (
    <>
      <Modal
        open={open && !conflicts && !showRecurrenceDialog}
        onClose={requestClose}
        title={isEdit ? "Edit Event" : "New Event"}
        maxWidth="max-w-lg"
      >
        <form
          onSubmit={handleSubmit}
          onKeyDown={keepEscapeInsideSelects}
          noValidate
          className="flex flex-col gap-4"
        >
          {formError && (
            <div
              role="alert"
              className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive"
            >
              <AlertCircle className="size-4 shrink-0" />
              {formError}
            </div>
          )}

          <Field label="Title" htmlFor="event-title" error={fieldErrors.title}>
            <input
              id="event-title"
              value={title}
              onChange={(e) => {
                setTitle(e.target.value);
                clearError("title");
              }}
              maxLength={EVENT_TITLE_MAX}
              placeholder="Event title"
              aria-invalid={!!fieldErrors.title}
              className={cn(inputClass, fieldErrors.title && invalidClass)}
              autoFocus
            />
          </Field>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Start" htmlFor="event-start" error={fieldErrors.start_at}>
              <input
                id="event-start"
                type="datetime-local"
                value={startText}
                onChange={(e) => {
                  setStartText(e.target.value);
                  clearError("start_at");
                  clearError("end_at");
                }}
                aria-invalid={!!fieldErrors.start_at}
                className={cn(inputClass, fieldErrors.start_at && invalidClass)}
              />
            </Field>
            <Field label="End" htmlFor="event-end" error={fieldErrors.end_at}>
              <input
                id="event-end"
                type="datetime-local"
                value={endText}
                min={startText || undefined}
                onChange={(e) => {
                  setEndText(e.target.value);
                  clearError("end_at");
                }}
                aria-invalid={!!fieldErrors.end_at}
                className={cn(inputClass, fieldErrors.end_at && invalidClass)}
              />
            </Field>
          </div>

          <label className="flex items-center gap-2 text-xs text-foreground">
            <input
              type="checkbox"
              checked={allDay}
              onChange={(e) => setAllDay(e.target.checked)}
              className="accent-primary"
            />
            All day
          </label>

          <Field label="Location" htmlFor="event-location" error={fieldErrors.location}>
            <input
              id="event-location"
              value={location}
              onChange={(e) => {
                setLocation(e.target.value);
                clearError("location");
              }}
              maxLength={EVENT_LOCATION_MAX}
              placeholder="Optional"
              aria-invalid={!!fieldErrors.location}
              className={cn(inputClass, fieldErrors.location && invalidClass)}
            />
          </Field>

          <Field
            label="Description"
            htmlFor="event-description"
            error={fieldErrors.description}
          >
            <textarea
              id="event-description"
              value={description}
              onChange={(e) => {
                setDescription(e.target.value);
                clearError("description");
              }}
              maxLength={EVENT_DESCRIPTION_MAX}
              rows={2}
              placeholder="Optional"
              aria-invalid={!!fieldErrors.description}
              className={cn(inputClass, "resize-none", fieldErrors.description && invalidClass)}
            />
          </Field>

          <Field label="Attendees" error={fieldErrors.attendee_user_ids}>
            <AttendeePicker
              selectedUserIds={attendeeUserIds}
              onChange={(ids) => {
                setAttendeeUserIds(ids);
                clearError("attendee_user_ids");
              }}
              organizerId={event?.owner_id ?? currentUserId}
            />
          </Field>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Privacy" htmlFor="event-privacy" error={fieldErrors.privacy}>
              <select
                id="event-privacy"
                value={privacy}
                onChange={(e) => {
                  setPrivacy(e.target.value as CalendarPrivacy);
                  clearError("privacy");
                }}
                className={inputClass}
              >
                {(Object.keys(PRIVACY_LABELS) as CalendarPrivacy[]).map((p) => (
                  <option key={p} value={p}>
                    {PRIVACY_LABELS[p]}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Show as" htmlFor="event-show-as" error={fieldErrors.show_as}>
              <select
                id="event-show-as"
                value={showAs}
                onChange={(e) => {
                  setShowAs(e.target.value as CalendarShowAs);
                  clearError("show_as");
                }}
                className={inputClass}
              >
                {(Object.keys(SHOW_AS_LABELS) as CalendarShowAs[]).map((v) => (
                  <option key={v} value={v}>
                    {SHOW_AS_LABELS[v]}
                  </option>
                ))}
              </select>
            </Field>
          </div>

          <Field label="Reminders" error={fieldErrors.alarms}>
            <div className="flex flex-col gap-2">
              {alarms.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {alarms.map((a, i) => {
                    const preset = REMINDER_PRESETS.find(
                      (p) => p.minutes === a.minutes_before,
                    );
                    const label = `${preset?.label ?? `${a.minutes_before} min before`} (${ALARM_TYPE_LABELS[a.alarm_type]})`;
                    return (
                      <span
                        key={`${a.alarm_type}-${a.minutes_before}-${i}`}
                        className="flex items-center gap-1 rounded-full border border-border bg-muted/40 px-2 py-0.5 text-xs text-foreground"
                      >
                        {label}
                        <button
                          type="button"
                          onClick={() => {
                            removeAlarm(i);
                            clearError("alarms");
                          }}
                          aria-label={`Remove reminder: ${label}`}
                          title="Remove reminder"
                        >
                          <X className="size-3 text-muted-foreground hover:text-foreground" />
                        </button>
                      </span>
                    );
                  })}
                </div>
              )}
              <div className="flex flex-wrap gap-1.5">
                {REMINDER_PRESETS.map((p) => (
                  <button
                    key={p.minutes}
                    type="button"
                    onClick={() => {
                      addAlarm(p.minutes, "notification");
                      clearError("alarms");
                    }}
                    className="flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-muted/40 hover:text-foreground transition-colors"
                  >
                    <Plus className="size-3" />
                    {p.label}
                  </button>
                ))}
              </div>
            </div>
          </Field>

          {!isEdit && (
            <Field
              label="Repeats"
              htmlFor="event-repeats"
              error={fieldErrors.recurrence ?? fieldErrors["recurrence.until"]}
            >
              <div className="flex flex-col gap-2">
                <select
                  id="event-repeats"
                  value={recurrenceFreq}
                  onChange={(e) => {
                    setRecurrenceFreq(e.target.value as RecurrenceFreq | "none");
                    clearError("recurrence");
                    clearError("recurrence.until");
                  }}
                  className={inputClass}
                >
                  <option value="none">Does not repeat</option>
                  {(Object.keys(RECURRENCE_FREQ_LABELS) as RecurrenceFreq[]).map((f) => (
                    <option key={f} value={f}>
                      {RECURRENCE_FREQ_LABELS[f]}
                    </option>
                  ))}
                </select>
                {recurrenceFreq !== "none" && (
                  <div className="grid grid-cols-2 gap-3">
                    <Field
                      label="Every N"
                      htmlFor="event-repeat-interval"
                      error={fieldErrors["recurrence.interval"]}
                    >
                      <input
                        id="event-repeat-interval"
                        type="number"
                        inputMode="numeric"
                        min={1}
                        max={365}
                        step={1}
                        value={recurrenceInterval}
                        onChange={(e) => {
                          setRecurrenceInterval(e.target.value);
                          clearError("recurrence.interval");
                        }}
                        aria-invalid={!!fieldErrors["recurrence.interval"]}
                        className={cn(
                          inputClass,
                          fieldErrors["recurrence.interval"] && invalidClass,
                        )}
                      />
                    </Field>
                    <Field
                      label="Occurrences"
                      htmlFor="event-repeat-count"
                      error={fieldErrors["recurrence.count"]}
                    >
                      <input
                        id="event-repeat-count"
                        type="number"
                        inputMode="numeric"
                        min={1}
                        max={720}
                        step={1}
                        value={recurrenceCount}
                        onChange={(e) => {
                          setRecurrenceCount(e.target.value);
                          clearError("recurrence.count");
                        }}
                        aria-invalid={!!fieldErrors["recurrence.count"]}
                        className={cn(
                          inputClass,
                          fieldErrors["recurrence.count"] && invalidClass,
                        )}
                      />
                    </Field>
                  </div>
                )}
              </div>
            </Field>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={requestClose}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving || unchangedEdit}
              title={unchangedEdit ? "Nothing has changed yet." : undefined}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              {isEdit ? "Save Changes" : "Create Event"}
            </button>
          </div>
        </form>
      </Modal>

      {unsavedDialog}

      <RecurrenceEditDialog
        open={showRecurrenceDialog}
        action="save"
        onClose={() => setShowRecurrenceDialog(false)}
        onConfirm={handleRecurrenceConfirm}
        submitting={saving}
      />

      <ConflictDialog
        open={!!conflicts}
        conflicts={conflicts ?? []}
        onClose={() => setConflicts(null)}
        onOverride={handleOverride}
        overriding={saving}
      />
    </>
  );
}
