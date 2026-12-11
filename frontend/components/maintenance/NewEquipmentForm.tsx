"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  CheckField,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
  controlClass,
  ErpInput,
} from "@/components/erp";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { createEquipment, fetchCategories, fetchTeams } from "@/lib/maintenance";
import { listUserDirectory } from "@/lib/user-directory";
import { queryKeys } from "@/lib/query-keys";

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function NewEquipmentFormInner() {
  const router = useRouter();

  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.maintenance.categories(),
    queryFn: fetchCategories,
  });
  const { data: teams = [] } = useQuery({
    queryKey: queryKeys.maintenance.teams(true),
    queryFn: () => fetchTeams(true),
  });
  const { data: users = [] } = useQuery({
    queryKey: ["user-directory", "active"],
    queryFn: () => listUserDirectory({ activeOnly: true }),
  });

  const [name, setName] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [effectiveDate, setEffectiveDate] = useState(
    new Date().toISOString().slice(0, 10),
  );
  const [serialNo, setSerialNo] = useState("");
  const [model, setModel] = useState("");
  const [location, setLocation] = useState("");
  const [ownerUserId, setOwnerUserId] = useState("");
  const [technicianUserId, setTechnicianUserId] = useState("");
  const [teamId, setTeamId] = useState("");
  const [period, setPeriod] = useState("0");
  const [dateOfCalibration, setDateOfCalibration] = useState("");
  const [useInPharmacy, setUseInPharmacy] = useState(false);

  const periodDays = Number(period) || 0;
  const needsTeam = periodDays > 0 && !teamId;

  const { mutate: save, isPending, error } = useMutation({
    mutationFn: () =>
      createEquipment({
        name: name.trim(),
        category_id: categoryId,
        effective_date: effectiveDate,
        serial_no: serialNo.trim() || null,
        model: model.trim() || null,
        location: location.trim() || null,
        owner_user_id: ownerUserId || null,
        technician_user_id: technicianUserId || null,
        maintenance_team_id: teamId || null,
        period: periodDays,
        date_of_calibration: dateOfCalibration || null,
        use_in_pharmacy: useInPharmacy,
      }),
    onSuccess: (equipment) => {
      router.push(`/maintenance/equipment/${equipment.id}`);
    },
  });

  const canSave = name.trim().length > 0 && categoryId.length > 0 && !needsTeam;

  return (
    <div className="flex flex-col h-full">
      <PageHeader
        title="New Equipment"
        crumbs={[
          { label: "Maintenance", href: "/maintenance" },
          { label: "Equipment", href: "/maintenance/equipment" },
        ]}
        actions={
          <div className="flex items-center gap-2">
            <GhostButton onClick={() => router.push("/maintenance/equipment")}>
              Cancel
            </GhostButton>
            <PrimaryButton onClick={() => canSave && save()} disabled={!canSave || isPending}>
              {isPending ? "Saving…" : "Create"}
            </PrimaryButton>
          </div>
        }
      />

      <div className="flex-1 overflow-auto py-6">
        {error && (
          <p className="mb-4 px-6 text-sm text-destructive">{messageFor(error)}</p>
        )}

        <FormSection heading="Details">
          <Field label="Equipment Name" required>
            <ErpInput value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Category" required>
            <SearchableSelect
              value={categoryId}
              onChange={setCategoryId}
              options={categories.map((c) => ({ value: c.id, label: c.name }))}
              placeholder="Select a category…"
            />
          </Field>
          <Field label="Effective Date" required>
            <ErpInput
              type="date"
              value={effectiveDate}
              onChange={(e) => setEffectiveDate(e.target.value)}
            />
          </Field>
          <Field label="Serial Number">
            <ErpInput value={serialNo} onChange={(e) => setSerialNo(e.target.value)} />
          </Field>
          <Field label="Model">
            <ErpInput value={model} onChange={(e) => setModel(e.target.value)} />
          </Field>
          <Field label="Used In Location">
            <ErpInput value={location} onChange={(e) => setLocation(e.target.value)} />
          </Field>
        </FormSection>

        <FormSection heading="Ownership">
          <Field label="Owner">
            <SearchableSelect
              value={ownerUserId}
              onChange={setOwnerUserId}
              options={[
                { value: "", label: "Unassigned" },
                ...users.map((u) => ({ value: u.id, label: u.full_name || u.email })),
              ]}
              placeholder="Unassigned"
            />
          </Field>
          <Field label="Technician">
            <SearchableSelect
              value={technicianUserId}
              onChange={setTechnicianUserId}
              options={[
                { value: "", label: "Defaults to category technician" },
                ...users.map((u) => ({ value: u.id, label: u.full_name || u.email })),
              ]}
              placeholder="Defaults to category technician"
            />
          </Field>
        </FormSection>

        <FormSection heading="Maintenance">
          <Field
            label="Preventive Maintenance Frequency (days)"
            help="0 disables preventive scheduling."
          >
            <input
              type="number"
              min={0}
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
              className={controlClass + " h-9"}
            />
          </Field>
          <Field
            label="Maintenance Team"
            required={periodDays > 0}
            help={needsTeam ? "Required when a frequency is set." : undefined}
          >
            <SearchableSelect
              value={teamId}
              onChange={setTeamId}
              options={[
                { value: "", label: "No team" },
                ...teams.map((t) => ({ value: t.id, label: t.name })),
              ]}
              placeholder="No team"
            />
          </Field>
          <Field label="Date of Calibration">
            <ErpInput
              type="date"
              value={dateOfCalibration}
              onChange={(e) => setDateOfCalibration(e.target.value)}
            />
          </Field>
          <CheckField
            label="Use in Pharmacy"
            help="Makes this equipment selectable as a balance for Pharmacy weighing."
            checked={useInPharmacy}
            onChange={setUseInPharmacy}
          />
        </FormSection>
      </div>
    </div>
  );
}

export function NewEquipmentForm() {
  return (
    <PermissionGate appId="maintenance" action="create" fallback={<AccessDenied />}>
      <NewEquipmentFormInner />
    </PermissionGate>
  );
}
