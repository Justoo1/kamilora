"use client";

import { useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
  controlClass,
  ErpSelect,
  ErpTextarea,
} from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import { listUserDirectory } from "@/lib/user-directory";
import {
  MAINTENANCE_TYPE_LABELS,
  PRIORITY_LABELS,
  createRequest,
  fetchEquipment,
  fetchTeams,
  type MaintenanceType,
} from "@/lib/maintenance";
import { EquipmentCombobox, type EquipmentRef } from "@/components/maintenance/EquipmentCombobox";
import { SearchableSelect } from "@/components/shared/SearchableSelect";

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function NewRequestFormInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const presetEquipmentId = searchParams.get("equipment_id");

  const { data: teams = [] } = useQuery({
    queryKey: queryKeys.maintenance.teams(true),
    queryFn: () => fetchTeams(true),
  });
  const { data: users = [] } = useQuery({
    queryKey: ["user-directory", "active"],
    queryFn: () => listUserDirectory({ activeOnly: true }),
  });

  const [name, setName] = useState("");
  const [equipment, setEquipment] = useState<EquipmentRef | null>(null);
  const [maintenanceType, setMaintenanceType] = useState<MaintenanceType>("corrective");
  const [priority, setPriority] = useState(2);
  const [teamId, setTeamId] = useState("");
  const [technicianUserId, setTechnicianUserId] = useState("");
  const [scheduleDate, setScheduleDate] = useState("");
  const [duration, setDuration] = useState("");
  const [description, setDescription] = useState("");

  useEffect(() => {
    if (!presetEquipmentId) return;
    fetchEquipment(presetEquipmentId)
      .then((e) =>
        setEquipment({
          id: e.id,
          label: e.asset_number ? `${e.asset_number} · ${e.name}` : e.name,
        }),
      )
      .catch(() => {
        /* Preset couldn't be loaded — leave the picker empty for a manual search. */
      });
  }, [presetEquipmentId]);

  const { mutate: save, isPending, error } = useMutation({
    mutationFn: () => {
      if (!equipment) throw new Error("Pick the equipment this request is for");
      return createRequest({
        name: name.trim(),
        equipment_id: equipment.id,
        maintenance_type: maintenanceType,
        priority,
        maintenance_team_id: teamId || null,
        user_id: technicianUserId || null,
        schedule_date: scheduleDate ? new Date(scheduleDate).toISOString() : null,
        duration: duration || null,
        description: description.trim() || null,
      });
    },
    onSuccess: (request) => {
      router.push(`/maintenance/requests/${request.id}`);
    },
  });

  const canSave = name.trim().length > 0 && !!equipment;

  return (
    <div className="flex flex-col h-full">
      <PageHeader
        title="New Maintenance Request"
        crumbs={[
          { label: "Maintenance", href: "/maintenance" },
          { label: "Requests", href: "/maintenance/requests" },
        ]}
        actions={
          <div className="flex items-center gap-2">
            <GhostButton onClick={() => router.push("/maintenance/requests")}>
              Cancel
            </GhostButton>
            <PrimaryButton onClick={() => canSave && save()} disabled={!canSave || isPending}>
              {isPending ? "Creating…" : "Create"}
            </PrimaryButton>
          </div>
        }
      />

      <div className="flex-1 overflow-auto py-6">
        {error && (
          <p className="mb-4 px-6 text-sm text-destructive">{messageFor(error)}</p>
        )}

        <FormSection>
          <Field label="Subject" required>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              className={controlClass + " h-9"}
            />
          </Field>
          <Field label="Equipment" required>
            <EquipmentCombobox value={equipment} onChange={setEquipment} />
          </Field>
          <Field label="Maintenance Type">
            <div className="flex gap-4 text-sm">
              {(Object.keys(MAINTENANCE_TYPE_LABELS) as MaintenanceType[]).map((t) => (
                <label key={t} className="flex items-center gap-1.5">
                  <input
                    type="radio"
                    name="maintenance_type"
                    checked={maintenanceType === t}
                    onChange={() => setMaintenanceType(t)}
                  />
                  {MAINTENANCE_TYPE_LABELS[t]}
                </label>
              ))}
            </div>
          </Field>
          <Field label="Priority">
            <ErpSelect value={priority} onChange={(e) => setPriority(Number(e.target.value))}>
              {Object.entries(PRIORITY_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </ErpSelect>
          </Field>
        </FormSection>

        <FormSection heading="Assignment" columns={2}>
          <Field label="Team" help="Defaults to the equipment's own team if left blank.">
            <SearchableSelect
              value={teamId}
              onChange={setTeamId}
              options={[
                { value: "", label: "Use equipment's team" },
                ...teams.map((t) => ({ value: t.id, label: t.name })),
              ]}
              placeholder="Use equipment's team"
            />
          </Field>
          <Field label="Technician">
            <SearchableSelect
              value={technicianUserId}
              onChange={setTechnicianUserId}
              options={[
                { value: "", label: "Defaults to equipment's technician" },
                ...users.map((u) => ({ value: u.id, label: u.full_name || u.email })),
              ]}
              placeholder="Defaults to equipment's technician"
            />
          </Field>
          <Field label="Scheduled Date">
            <input
              type="datetime-local"
              value={scheduleDate}
              onChange={(e) => setScheduleDate(e.target.value)}
              className={controlClass + " h-9"}
            />
          </Field>
          <Field label="Duration (hours)">
            <DecimalInput
              value={duration}
              onChange={setDuration}
              decimalPlaces={2}
              className={controlClass + " h-9"}
            />
          </Field>
        </FormSection>

        <FormSection heading="Internal Notes">
          <ErpTextarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={4}
          />
        </FormSection>
      </div>
    </div>
  );
}

export function NewRequestForm() {
  return (
    <PermissionGate appId="maintenance" action="create" fallback={<AccessDenied />}>
      <NewRequestFormInner />
    </PermissionGate>
  );
}
