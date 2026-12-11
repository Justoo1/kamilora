"use client";

/**
 * Create or edit an alarm limit. One component for both — the route decides,
 * via the presence of an `[id]` param.
 *
 * The three tuning fields below are the ones with no equivalent in the legacy
 * system, and each help text says what goes wrong without them. They are the
 * difference between an alarm people act on and an alarm people mute.
 *
 * API errors land under their own field (CB-18), a save says "Saved" (CB-21),
 * leaving with unsaved edits asks first (CB-22), and an edit route for a
 * deleted threshold shows "not found" rather than a blank New form (CB-23).
 */

import { useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  CheckField,
  ErpInput,
  ErpSelect,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
} from "@/components/erp";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { getRooms } from "@/lib/facility";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  ALARM_SEVERITY_LABELS,
  MAX_INT,
  MAX_LEN,
  MAX_LIMIT,
  METRIC_LABELS,
  METRIC_UNITS,
  THRESHOLD_PAGER_SCOPE,
  THRESHOLD_SCOPE_LABELS,
  createThreshold,
  fetchAllDevices,
  fetchThreshold,
  fetchThresholdPagerPage,
  updateThreshold,
  type AlarmSeverity,
  type Metric,
  type Threshold,
  type ThresholdScope,
} from "@/lib/environmental";

/**
 * Loads the record on an edit route, then mounts the fields with it.
 *
 * The split exists so the fields can seed their state straight from props
 * rather than through an effect. Seeding with `useEffect(..., [existing])`
 * works, but it renders the form empty first and again with the values — a
 * wasted render, and a visible flash of blank inputs on a slow connection.
 */
function ThresholdFormLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;

  const { data: existing, isLoading, error } = useQuery({
    queryKey: queryKeys.environmental.thresholds.detail(id ?? ""),
    queryFn: () => fetchThreshold(id!),
    enabled: Boolean(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (id && isNotFound(error)) {
    return (
      <RecordNotFound
        listHref="/environmental/configuration/thresholds"
        listLabel="Thresholds"
        what="threshold"
      />
    );
  }

  if (id && error && !existing) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this threshold.")}
      </div>
    );
  }

  if (id && (isLoading || !existing)) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }

  // `key` remounts the fields if the record's identity changes, so state is
  // re-seeded without an effect watching for it.
  return <ThresholdFormFields key={id ?? "new"} initial={existing} />;
}

function ThresholdFormFields({ initial }: { initial?: Threshold }) {
  const router = useRouter();
  const id = initial?.id;
  const isEdit = Boolean(initial);
  const queryClient = useQueryClient();

  const [name, setName] = useState(initial?.name ?? "");
  const [metric, setMetric] = useState<Metric>(initial?.metric ?? "temperature");
  const [scope, setScope] = useState<ThresholdScope>(initial?.scope ?? "company");
  const [roomId, setRoomId] = useState(initial?.room_id ?? "");
  const [deviceId, setDeviceId] = useState(initial?.device_id ?? "");
  const [minValue, setMinValue] = useState(initial?.min_value?.toString() ?? "");
  const [maxValue, setMaxValue] = useState(initial?.max_value?.toString() ?? "");
  const [hysteresis, setHysteresis] = useState(
    initial?.hysteresis?.toString() ?? "0.5",
  );
  const [debounce, setDebounce] = useState(
    initial?.min_duration_minutes?.toString() ?? "15",
  );
  const [renotify, setRenotify] = useState(
    initial?.renotify_after_minutes?.toString() ?? "240",
  );
  const [severity, setSeverity] = useState<AlarmSeverity>(
    initial?.severity ?? "warning",
  );
  const [isActive, setIsActive] = useState(initial?.is_active ?? true);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const change = (field: string) => setErrors((prev) => clearField(prev, field));

  const { data: rooms } = useQuery({
    queryKey: queryKeys.facility.rooms.list(),
    queryFn: () => getRooms(),
  });

  const { data: devices } = useQuery({
    queryKey: queryKeys.environmental.devices.list({ status: "active", all: true }),
    // Active only, and paged: unfiltered this spent its 100-row budget on
    // retired loggers before reaching the ones you can actually scope a
    // threshold to.
    queryFn: () => fetchAllDevices({ status: "active" }),
  });

  const roomOptions = useMemo(
    () => (rooms ?? []).map((room) => ({ value: room.id, label: room.name })),
    [rooms],
  );
  const deviceOptions = useMemo(
    () =>
      (devices ?? []).map((d) => ({
        value: d.id,
        label: d.display_name ?? d.serial_number,
      })),
    [devices],
  );

  const payload = {
    name: name.trim().replace(/\s+/g, " "),
    metric,
    scope,
    // Only the target matching the scope is sent — the backend rejects a
    // device-scoped threshold carrying a room, and vice versa.
    room_id: scope === "room" ? roomId || null : null,
    device_id: scope === "device" ? deviceId || null : null,
    min_value: minValue === "" ? null : Number(minValue),
    max_value: maxValue === "" ? null : Number(maxValue),
    hysteresis: Number(hysteresis),
    min_duration_minutes: Number(debounce),
    renotify_after_minutes: Number(renotify),
    severity,
    is_active: isActive,
  };

  const dirty = initial
    ? payload.name !== initial.name ||
      metric !== initial.metric ||
      scope !== initial.scope ||
      payload.room_id !== initial.room_id ||
      payload.device_id !== initial.device_id ||
      payload.min_value !== initial.min_value ||
      payload.max_value !== initial.max_value ||
      payload.hysteresis !== initial.hysteresis ||
      payload.min_duration_minutes !== initial.min_duration_minutes ||
      payload.renotify_after_minutes !== initial.renotify_after_minutes ||
      severity !== initial.severity ||
      isActive !== initial.is_active
    : Boolean(name.trim() || minValue || maxValue || roomId || deviceId);

  const mutation = useMutation({
    mutationFn: () =>
      isEdit ? updateThreshold(id!, payload) : createThreshold(payload),
    onSuccess: () => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      queryClient.invalidateQueries({
        queryKey: queryKeys.environmental.thresholds.all(),
      });
      router.push("/environmental/configuration/thresholds");
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Could not save the threshold."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(
    dirty && !mutation.isPending && !mutation.isSuccess,
  );

  /** A number field's problem, or null. Mirrors the API's bounds. */
  const numberError = (
    raw: string,
    label: string,
    opts: { min: number; max: number; integer?: boolean; required?: boolean },
  ): string | null => {
    if (raw.trim() === "") return opts.required ? `${label} is required.` : null;
    const n = Number(raw);
    if (!Number.isFinite(n)) return `${label} must be a number.`;
    if (opts.integer && !Number.isInteger(n)) return `${label} must be a whole number.`;
    if (n < opts.min) {
      return opts.min === 0 ? `${label} can't be negative.` : `${label} must be ${opts.min} or more.`;
    }
    if (n > opts.max) return `${label} must be ${opts.max} or less.`;
    return null;
  };

  const validate = (): boolean => {
    // Every problem at once, each under its own field (CB-18).
    const next: FieldErrors = {};
    if (!name.trim()) next.name = "Name is required.";
    if (scope === "room" && !roomId) {
      next.room_id = "Room is required when the threshold applies to one room.";
    }
    if (scope === "device" && !deviceId) {
      next.device_id = "Logger is required when the threshold applies to one logger.";
    }
    const checks: [string, string | null][] = [
      ["min_value", numberError(minValue, "Minimum", { min: -MAX_LIMIT, max: MAX_LIMIT })],
      ["max_value", numberError(maxValue, "Maximum", { min: -MAX_LIMIT, max: MAX_LIMIT })],
      [
        "hysteresis",
        numberError(hysteresis, "Hysteresis", { min: 0, max: MAX_LIMIT, required: true }),
      ],
      [
        "min_duration_minutes",
        numberError(debounce, "Debounce", { min: 0, max: MAX_INT, integer: true, required: true }),
      ],
      [
        "renotify_after_minutes",
        numberError(renotify, "Re-notify after", {
          min: 1,
          max: MAX_INT,
          integer: true,
          required: true,
        }),
      ],
    ];
    for (const [field, message] of checks) if (message) next[field] = message;
    if (minValue === "" && maxValue === "") {
      next.min_value = "Set a minimum, a maximum, or both — otherwise nothing is monitored.";
    } else if (
      !next.min_value &&
      !next.max_value &&
      minValue !== "" &&
      maxValue !== "" &&
      Number(maxValue) <= Number(minValue)
    ) {
      next.max_value = "Maximum must be greater than Minimum.";
    }
    setErrors(next);
    setFormError(null);
    return Object.keys(next).length === 0;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!validate()) return;
    mutation.mutate();
  };

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      router.push("/environmental/configuration/thresholds");
    });

  const unit = METRIC_UNITS[metric];
  const fieldError = (field: string) =>
    errors[field] ? <p className="mt-1 text-xs text-destructive">{errors[field]}</p> : null;

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "Environmental", href: "/environmental" },
          { label: "Thresholds", href: "/environmental/configuration/thresholds" },
        ]}
        title={isEdit ? name || "Threshold" : "New Threshold"}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton onClick={cancel}>Cancel</GhostButton>
            <span title={isEdit && !dirty ? "Nothing has changed yet" : undefined}>
              <PrimaryButton
                type="submit"
                disabled={mutation.isPending || (isEdit && !dirty)}
              >
                {mutation.isPending ? "Saving…" : isEdit ? "Save changes" : "Create"}
              </PrimaryButton>
            </span>
            {id && (
              <RecordPager
                scope={THRESHOLD_PAGER_SCOPE}
                id={id}
                fetchPage={fetchThresholdPagerPage}
                hrefFor={(thresholdId) => `/environmental/configuration/thresholds/${thresholdId}`}
                className="ml-1"
              />
            )}
          </div>
        }
      />

      <div className="flex-1 overflow-y-auto">
        {formError && (
          <div className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}

        <FormSection heading="What this applies to" columns={2}>
          <Field label="Name" required>
            <ErpInput
              value={name}
              maxLength={MAX_LEN.threshold_name}
              onChange={(e) => {
                setName(e.target.value);
                change("name");
              }}
              placeholder="Rodent housing temperature"
              autoFocus={!isEdit}
            />
            {fieldError("name")}
          </Field>

          <Field label="Metric">
            <ErpSelect
              value={metric}
              onChange={(e) => {
                setMetric(e.target.value as Metric);
                change("metric");
              }}
            >
              {(Object.keys(METRIC_LABELS) as Metric[]).map((m) => (
                <option key={m} value={m}>
                  {METRIC_LABELS[m]} ({METRIC_UNITS[m]})
                </option>
              ))}
            </ErpSelect>
            {fieldError("metric")}
          </Field>

          <Field
            label="Scope"
            help="The most specific active threshold wins: logger beats room, room beats company."
          >
            <ErpSelect
              value={scope}
              onChange={(e) => {
                setScope(e.target.value as ThresholdScope);
                setErrors((prev) =>
                  clearField(clearField(clearField(prev, "scope"), "room_id"), "device_id"),
                );
              }}
            >
              {(Object.keys(THRESHOLD_SCOPE_LABELS) as ThresholdScope[]).map((sc) => (
                <option key={sc} value={sc}>
                  {THRESHOLD_SCOPE_LABELS[sc]}
                </option>
              ))}
            </ErpSelect>
            {fieldError("scope")}
          </Field>

          {scope === "room" && (
            <Field label="Room" required>
              <SearchableSelect
                value={roomId}
                onChange={(v) => {
                  setRoomId(v);
                  change("room_id");
                }}
                options={roomOptions}
                placeholder="Choose a room…"
                searchPlaceholder="Search rooms…"
              />
              {fieldError("room_id")}
            </Field>
          )}

          {scope === "device" && (
            <Field label="Logger" required>
              <SearchableSelect
                value={deviceId}
                onChange={(v) => {
                  setDeviceId(v);
                  change("device_id");
                }}
                options={deviceOptions}
                placeholder="Choose a logger…"
                searchPlaceholder="Search loggers…"
              />
              {fieldError("device_id")}
            </Field>
          )}
        </FormSection>

        <FormSection heading="Acceptable band" columns={2}>
          <Field label={`Minimum (${unit})`} help="Leave blank for no lower bound.">
            <ErpInput
              type="number"
              step="any"
              min={-MAX_LIMIT}
              max={MAX_LIMIT}
              value={minValue}
              onChange={(e) => {
                setMinValue(e.target.value);
                change("min_value");
              }}
            />
            {fieldError("min_value")}
          </Field>

          <Field label={`Maximum (${unit})`} help="Leave blank for no upper bound.">
            <ErpInput
              type="number"
              step="any"
              min={-MAX_LIMIT}
              max={MAX_LIMIT}
              value={maxValue}
              onChange={(e) => {
                setMaxValue(e.target.value);
                change("max_value");
              }}
            />
            {fieldError("max_value")}
          </Field>
        </FormSection>

        <FormSection heading="Alarm behaviour" columns={3}>
          <Field
            label="Debounce (minutes)"
            help="A breach must last this long before an alarm opens. Without it, one sample from somebody holding a door open raises an alarm."
          >
            <ErpInput
              type="number"
              min={0}
              max={MAX_INT}
              step={1}
              value={debounce}
              onChange={(e) => {
                setDebounce(e.target.value);
                change("min_duration_minutes");
              }}
            />
            {fieldError("min_duration_minutes")}
          </Field>

          <Field
            label={`Hysteresis (${unit})`}
            help="How far back inside the band a reading must come before the alarm closes. Without it, a value sitting on the limit opens and closes forever."
          >
            <ErpInput
              type="number"
              min={0}
              max={MAX_LIMIT}
              step="any"
              value={hysteresis}
              onChange={(e) => {
                setHysteresis(e.target.value);
                change("hysteresis");
              }}
            />
            {fieldError("hysteresis")}
          </Field>

          <Field
            label="Re-notify after (minutes)"
            help="While an alarm is open and unacknowledged, repeat at most this often. Acknowledging stops the reminders entirely."
          >
            <ErpInput
              type="number"
              min={1}
              max={MAX_INT}
              step={1}
              value={renotify}
              onChange={(e) => {
                setRenotify(e.target.value);
                change("renotify_after_minutes");
              }}
            />
            {fieldError("renotify_after_minutes")}
          </Field>

          <Field label="Severity">
            <ErpSelect
              value={severity}
              onChange={(e) => setSeverity(e.target.value as AlarmSeverity)}
            >
              {(["critical", "warning", "info"] as AlarmSeverity[]).map((sev) => (
                <option key={sev} value={sev}>
                  {ALARM_SEVERITY_LABELS[sev]}
                </option>
              ))}
            </ErpSelect>
          </Field>

          <Field label="Active">
            <CheckField
              label="Monitor this metric"
              help="Turning this off keeps the limits on record but stops raising alarms."
              checked={isActive}
              onChange={setIsActive}
            />
          </Field>
        </FormSection>

        {initial && (
          <div className="px-6 pb-6">
            <h2 className="mb-2 text-sm font-semibold text-foreground">History</h2>
            <Chatter resModel="env_threshold" resId={initial.id} />
          </div>
        )}
      </div>
      {dialog}
    </form>
  );
}

export function ThresholdForm() {
  return (
    <PermissionGate
      appId="environmental"
      action="manage_thresholds"
      fallback={<AccessDenied />}
    >
      <ThresholdFormLoader />
    </PermissionGate>
  );
}
