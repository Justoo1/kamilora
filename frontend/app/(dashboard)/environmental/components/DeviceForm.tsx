"use client";

/**
 * Create or edit a logger. One component for both — the route decides, via
 * the presence of an `[id]` param, the same split `ThresholdForm` uses.
 *
 * Edit exists so a logger can be **retired** from the UI: a logger that has
 * recorded readings can't be deleted (its history is GLP evidence), and the
 * delete refusal says "set its status to Retired instead" — which needs a
 * place to do it. The room is not edited here; a move is a dated interval on
 * the device's Room History tab.
 *
 * Local state per field, validation mirroring the backend's own rules, API
 * errors shown under their field (CB-18), a "Saved" toast (CB-21) and an
 * unsaved-changes guard (CB-22).
 */

import { useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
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
  DEVICE_STATUS_LABELS,
  DEVICE_VENDOR_LABELS,
  MAX_INT,
  MAX_LEN,
  createDevice,
  fetchDevice,
  updateDevice,
  type Device,
  type DeviceStatus,
  type DeviceVendor,
} from "@/lib/environmental";

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

function DeviceFormLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;

  const { data: existing, isLoading, error } = useQuery({
    queryKey: queryKeys.environmental.devices.detail(id ?? ""),
    queryFn: () => fetchDevice(id!),
    enabled: Boolean(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (id && isNotFound(error)) {
    return (
      <RecordNotFound
        listHref="/environmental/devices"
        listLabel="Devices"
        what="device"
      />
    );
  }
  if (id && error && !existing) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this device.")}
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

  return <DeviceFormFields key={id ?? "new"} initial={existing} />;
}

function DeviceFormFields({ initial }: { initial?: Device }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const isEdit = Boolean(initial);

  const [serial, setSerial] = useState(initial?.serial_number ?? "");
  const [label, setLabel] = useState(initial?.label ?? "");
  const [vendor, setVendor] = useState<DeviceVendor>(initial?.vendor ?? "hobolink");
  const [deviceModel, setDeviceModel] = useState(initial?.device_model ?? "");
  const [assetReference, setAssetReference] = useState(initial?.asset_reference ?? "");
  const [status, setStatus] = useState<DeviceStatus>(initial?.status ?? "active");
  const [roomId, setRoomId] = useState("");
  const [pollEnabled, setPollEnabled] = useState(initial?.poll_enabled ?? true);
  const [offlineAfter, setOfflineAfter] = useState(
    String(initial?.offline_after_minutes ?? 30),
  );
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  // `getRooms` returns a plain array — the facility endpoint is not paginated.
  const { data: rooms } = useQuery({
    queryKey: queryKeys.facility.rooms.list(),
    queryFn: () => getRooms(),
    enabled: !isEdit,
  });
  const roomOptions = useMemo(
    () => [
      { value: "", label: "Unassigned" },
      ...(rooms ?? []).map((room) => ({ value: room.id, label: room.name })),
    ],
    [rooms],
  );

  const payload = {
    serial_number: serial.trim(),
    label: label.trim() || null,
    vendor,
    device_model: deviceModel.trim() || null,
    asset_reference: assetReference.trim() || null,
    poll_enabled: pollEnabled,
    offline_after_minutes: Number(offlineAfter),
  };

  const dirty = isEdit
    ? payload.serial_number !== initial!.serial_number ||
      payload.label !== (initial!.label ?? null) ||
      payload.vendor !== initial!.vendor ||
      payload.device_model !== (initial!.device_model ?? null) ||
      payload.asset_reference !== (initial!.asset_reference ?? null) ||
      status !== initial!.status ||
      payload.poll_enabled !== initial!.poll_enabled ||
      offlineAfter !== String(initial!.offline_after_minutes)
    : Boolean(
        serial.trim() ||
          label.trim() ||
          deviceModel.trim() ||
          assetReference.trim() ||
          roomId ||
          offlineAfter !== "30" ||
          !pollEnabled ||
          vendor !== "hobolink",
      );

  const mutation = useMutation({
    mutationFn: () =>
      isEdit
        ? updateDevice(initial!.id, { ...payload, status })
        : createDevice({ ...payload, room_id: roomId || null }),
    onSuccess: (device) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      queryClient.invalidateQueries({ queryKey: queryKeys.environmental.devices.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.environmental.dashboard() });
      router.push(`/environmental/devices/${device.id}`);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Could not save the device."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending && !mutation.isSuccess);

  const validate = (): boolean => {
    // Every problem at once, not one per submit (CB-18).
    const next: FieldErrors = {};
    if (!serial.trim()) next.serial_number = "Serial number is required.";
    const minutes = Number(offlineAfter);
    if (offlineAfter.trim() === "" || !Number.isInteger(minutes)) {
      next.offline_after_minutes = "Offline after must be a whole number of minutes.";
    } else if (minutes < 1) {
      next.offline_after_minutes = "Offline after must be 1 or more.";
    } else if (minutes > MAX_INT) {
      next.offline_after_minutes = `Offline after must be ${MAX_INT} or less.`;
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

  const change = (field: string) => setErrors((prev) => clearField(prev, field));

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      router.push(isEdit ? `/environmental/devices/${initial!.id}` : "/environmental/devices");
    });

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "Environmental", href: "/environmental" },
          { label: "Devices", href: "/environmental/devices" },
        ]}
        title={isEdit ? initial!.display_name ?? initial!.serial_number : "New Device"}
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
          </div>
        }
      />

      <div className="flex-1 overflow-y-auto">
        {formError && (
          <div className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}

        <FormSection heading="Identity" columns={2}>
          <Field
            label="Serial number"
            required
            help="Exactly as the vendor reports it. This is the key every API call uses."
          >
            <ErpInput
              value={serial}
              maxLength={MAX_LEN.serial_number}
              onChange={(e) => {
                setSerial(e.target.value);
                change("serial_number");
              }}
              placeholder="21320977"
              autoFocus={!isEdit}
            />
            <FieldError message={errors.serial_number} />
          </Field>

          <Field label="Label" help="A human name, e.g. the asset sticker AS-L-051.">
            <ErpInput
              value={label}
              maxLength={MAX_LEN.label}
              onChange={(e) => {
                setLabel(e.target.value);
                change("label");
              }}
            />
            <FieldError message={errors.label} />
          </Field>

          <Field
            label="Vendor"
            help="HOBOlink loggers report to LiCOR Cloud. InTemp uses a different API addressed by configuration date."
          >
            <ErpSelect
              value={vendor}
              onChange={(e) => {
                setVendor(e.target.value as DeviceVendor);
                change("vendor");
              }}
            >
              <option value="hobolink">{DEVICE_VENDOR_LABELS.hobolink} (LiCOR Cloud)</option>
              <option value="intemp">{DEVICE_VENDOR_LABELS.intemp}</option>
            </ErpSelect>
            <FieldError message={errors.vendor} />
          </Field>

          <Field label="Model">
            <ErpInput
              value={deviceModel}
              maxLength={MAX_LEN.device_model}
              onChange={(e) => {
                setDeviceModel(e.target.value);
                change("device_model");
              }}
              placeholder="MX1104"
            />
            <FieldError message={errors.device_model} />
          </Field>

          <Field label="Asset number" help="Free text — this platform has no equipment registry.">
            <ErpInput
              value={assetReference}
              maxLength={MAX_LEN.asset_reference}
              onChange={(e) => {
                setAssetReference(e.target.value);
                change("asset_reference");
              }}
            />
            <FieldError message={errors.asset_reference} />
          </Field>

          {isEdit && (
            <Field
              label="Status"
              help="Only Active loggers are polled. Retire a logger to stop polling it and keep its history."
            >
              <ErpSelect
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value as DeviceStatus);
                  change("status");
                }}
              >
                {(Object.keys(DEVICE_STATUS_LABELS) as DeviceStatus[]).map((s) => (
                  <option key={s} value={s}>
                    {DEVICE_STATUS_LABELS[s]}
                  </option>
                ))}
              </ErpSelect>
              <FieldError message={errors.status} />
            </Field>
          )}
        </FormSection>

        {!isEdit && (
          <FormSection heading="Placement" columns={2}>
            <Field
              label="Room"
              help="Leave unassigned for a logger on the shelf. Moves are recorded as dated intervals, so historical readings keep naming the room they were taken in."
            >
              <SearchableSelect
                value={roomId}
                onChange={(v) => {
                  setRoomId(v);
                  change("room_id");
                }}
                options={roomOptions}
                placeholder="Unassigned"
                searchPlaceholder="Search rooms…"
              />
              <FieldError message={errors.room_id} />
            </Field>
          </FormSection>
        )}

        <FormSection heading="Polling" columns={2}>
          <Field label="Polling">
            <CheckField
              label="Poll this logger every 5 minutes"
              checked={pollEnabled}
              onChange={setPollEnabled}
            />
          </Field>

          <Field
            label="Offline after (minutes)"
            required
            help="Silence longer than this raises an offline alarm. While a logger is offline, nothing is monitoring that room."
          >
            <ErpInput
              type="number"
              min={1}
              max={MAX_INT}
              step={1}
              value={offlineAfter}
              onChange={(e) => {
                setOfflineAfter(e.target.value);
                change("offline_after_minutes");
              }}
            />
            <FieldError message={errors.offline_after_minutes} />
          </Field>
        </FormSection>
      </div>
      {dialog}
    </form>
  );
}

export function DeviceForm() {
  return (
    <PermissionGate
      appId="environmental"
      action="configure"
      fallback={<AccessDenied />}
    >
      <DeviceFormLoader />
    </PermissionGate>
  );
}
