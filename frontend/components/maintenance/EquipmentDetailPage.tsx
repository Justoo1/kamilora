"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import {
  CheckField,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
  StatusPill,
  TabRow,
  controlClass,
  ErpInput,
  ErpTextarea,
} from "@/components/erp";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { listUserDirectory } from "@/lib/user-directory";
import {
  fetchCategories,
  fetchEquipment,
  fetchTeams,
  markEquipmentInService,
  markEquipmentOutOfService,
  reassignAssetNumber,
  updateEquipment,
  type Equipment,
} from "@/lib/maintenance";

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

interface Draft {
  name: string;
  category_id: string;
  owner_user_id: string;
  technician_user_id: string;
  maintenance_team_id: string;
  partner_ref: string;
  location: string;
  model: string;
  serial_no: string;
  effective_date: string;
  warranty_date: string;
  cost: string;
  period: string;
  maintenance_duration: string;
  date_of_calibration: string;
  use_in_pharmacy: boolean;
  note: string;
}

function draftFrom(e: Equipment): Draft {
  return {
    name: e.name,
    category_id: e.category_id,
    owner_user_id: e.owner_user_id ?? "",
    technician_user_id: e.technician_user_id ?? "",
    maintenance_team_id: e.maintenance_team_id ?? "",
    partner_ref: e.partner_ref ?? "",
    location: e.location ?? "",
    model: e.model ?? "",
    serial_no: e.serial_no ?? "",
    effective_date: e.effective_date,
    warranty_date: e.warranty_date ?? "",
    cost: e.cost ?? "",
    period: String(e.period),
    maintenance_duration: e.maintenance_duration ?? "",
    date_of_calibration: e.date_of_calibration ?? "",
    use_in_pharmacy: e.use_in_pharmacy,
    note: e.note ?? "",
  };
}

function changedKeys(e: Equipment, draft: Draft): (keyof Draft)[] {
  const clean = draftFrom(e);
  return (Object.keys(clean) as (keyof Draft)[]).filter((key) => draft[key] !== clean[key]);
}

type Tab = "description" | "product" | "maintenance";

function EquipmentDetailInner({ id }: { id: string }) {
  const qc = useQueryClient();
  const perms = useAppPermissions("maintenance");
  const [tab, setTab] = useState<Tab>("description");
  const [confirmReassign, setConfirmReassign] = useState(false);

  const { data: equipment, isLoading, error } = useQuery({
    queryKey: queryKeys.maintenance.equipment.detail(id),
    queryFn: () => fetchEquipment(id),
  });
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

  const [draft, setDraft] = useState<Draft | null>(null);
  if (equipment && draft === null) {
    setDraft(draftFrom(equipment));
  }

  const changed = useMemo(
    () => (equipment && draft ? changedKeys(equipment, draft) : []),
    [equipment, draft],
  );
  const isDirty = changed.length > 0;

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: queryKeys.maintenance.equipment.detail(id) });

  const save = useMutation({
    mutationFn: () => {
      if (!equipment || !draft) throw new Error("Nothing to save");
      const payload: Record<string, unknown> = {};
      for (const key of changed) {
        if (key === "use_in_pharmacy") {
          payload[key] = draft.use_in_pharmacy;
        } else if (key === "period") {
          payload[key] = Number(draft.period) || 0;
        } else if (
          key === "category_id" ||
          key === "effective_date" ||
          key === "name"
        ) {
          payload[key] = draft[key];
        } else {
          payload[key] = draft[key] || null;
        }
      }
      return updateEquipment(id, payload);
    },
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.maintenance.equipment.detail(id), updated);
      setDraft(draftFrom(updated));
      invalidate();
    },
  });

  const toggleService = useMutation({
    mutationFn: () =>
      equipment?.active ? markEquipmentOutOfService(id) : markEquipmentInService(id),
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.maintenance.equipment.detail(id), updated);
    },
  });

  const reassign = useMutation({
    mutationFn: () => reassignAssetNumber(id),
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.maintenance.equipment.detail(id), updated);
      setConfirmReassign(false);
    },
  });

  if (isLoading || !equipment || !draft) {
    return <div className="p-8 text-sm text-muted-foreground">Loading…</div>;
  }
  if (error) {
    return <div className="p-8 text-sm text-destructive">{messageFor(error)}</div>;
  }

  const set = <K extends keyof Draft>(key: K, value: Draft[K]) =>
    setDraft((d) => (d ? { ...d, [key]: value } : d));

  return (
    <div className="flex flex-col h-full">
      <PageHeader
        title={`${equipment.asset_number || "Unassigned"} · ${equipment.name}`}
        crumbs={[
          { label: "Maintenance", href: "/maintenance" },
          { label: "Equipment", href: "/maintenance/equipment" },
        ]}
        status={
          <div className="flex items-center gap-2">
            {equipment.active ? (
              <StatusPill tone="good">In Service</StatusPill>
            ) : (
              <StatusPill tone="neutral">Out of Service</StatusPill>
            )}
            {isDirty && (
              <span className="text-xs text-amber-600 dark:text-amber-400">
                · unsaved changes
              </span>
            )}
          </div>
        }
        actions={
          <div className="flex items-center gap-2">
            <Link href={`/maintenance/requests?equipment_id=${id}`}>
              <GhostButton>
                Maintenance ({equipment.maintenance_count}
                {equipment.maintenance_open_count > 0
                  ? `, ${equipment.maintenance_open_count} open`
                  : ""}
                )
              </GhostButton>
            </Link>
            <PermissionGate appId="maintenance" action="create">
              <Link href={`/maintenance/requests/new?equipment_id=${id}`}>
                <GhostButton>New Request</GhostButton>
              </Link>
            </PermissionGate>
            <PermissionGate appId="maintenance" action="configure">
              <GhostButton onClick={() => setConfirmReassign(true)}>
                Reassign Asset #
              </GhostButton>
              <GhostButton onClick={() => toggleService.mutate()} disabled={toggleService.isPending}>
                {equipment.active ? "Mark Out of Service" : "Mark In Service"}
              </GhostButton>
            </PermissionGate>
            <PermissionGate appId="maintenance" action="update">
              <PrimaryButton onClick={() => save.mutate()} disabled={!isDirty || save.isPending}>
                {save.isPending ? "Saving…" : "Save"}
              </PrimaryButton>
              <GhostButton
                onClick={() => setDraft(draftFrom(equipment))}
                disabled={!isDirty || save.isPending}
              >
                Discard
              </GhostButton>
            </PermissionGate>
          </div>
        }
      />

      <div className="flex-1 overflow-auto py-6">
        {save.error && (
          <p className="mb-4 px-6 text-sm text-destructive">{messageFor(save.error)}</p>
        )}

        <FormSection heading="Details" columns={2}>
          <Field label="Equipment Name">
            <ErpInput value={draft.name} onChange={(e) => set("name", e.target.value)} />
          </Field>
          <Field label="Category" help="Changing this does not renumber the asset automatically.">
            <SearchableSelect
              value={draft.category_id}
              onChange={(id) => set("category_id", id)}
              options={categories.map((c) => ({ value: c.id, label: c.name }))}
              placeholder="Select a category…"
            />
          </Field>
          <Field label="Owner">
            <SearchableSelect
              value={draft.owner_user_id}
              onChange={(id) => set("owner_user_id", id)}
              options={[
                { value: "", label: "Unassigned" },
                ...users.map((u) => ({ value: u.id, label: u.full_name || u.email })),
              ]}
              placeholder="Unassigned"
            />
          </Field>
          <CheckField
            label="Use in Pharmacy"
            checked={draft.use_in_pharmacy}
            onChange={(v) => set("use_in_pharmacy", v)}
          />
        </FormSection>

        <FormSection heading="Maintenance Assignment" columns={2}>
          <Field
            label="Maintenance Team"
            required={(Number(draft.period) || 0) > 0}
          >
            <SearchableSelect
              value={draft.maintenance_team_id}
              onChange={(id) => set("maintenance_team_id", id)}
              options={[
                { value: "", label: "No team" },
                ...teams.map((t) => ({ value: t.id, label: t.name })),
              ]}
              placeholder="No team"
            />
          </Field>
          <Field label="Technician">
            <SearchableSelect
              value={draft.technician_user_id}
              onChange={(id) => set("technician_user_id", id)}
              options={[
                { value: "", label: "Unassigned" },
                ...users.map((u) => ({ value: u.id, label: u.full_name || u.email })),
              ]}
              placeholder="Unassigned"
            />
          </Field>
          <Field label="Used In Location">
            <ErpInput value={draft.location} onChange={(e) => set("location", e.target.value)} />
          </Field>
        </FormSection>

        <TabRow
          tabs={[
            { key: "description" as Tab, label: "Description" },
            { key: "product" as Tab, label: "Product Information" },
            { key: "maintenance" as Tab, label: "Maintenance" },
          ]}
          value={tab}
          onChange={setTab}
        />

        {tab === "description" && (
          <FormSection>
            <Field label="Internal Notes">
              <ErpTextarea
                value={draft.note}
                onChange={(e) => set("note", e.target.value)}
                rows={6}
              />
            </Field>
          </FormSection>
        )}

        {tab === "product" && (
          <FormSection columns={2}>
            <Field label="Vendor Reference">
              <ErpInput
                value={draft.partner_ref}
                onChange={(e) => set("partner_ref", e.target.value)}
              />
            </Field>
            <Field label="Model">
              <ErpInput value={draft.model} onChange={(e) => set("model", e.target.value)} />
            </Field>
            <Field label="Serial Number">
              <ErpInput
                value={draft.serial_no}
                onChange={(e) => set("serial_no", e.target.value)}
              />
            </Field>
            <Field label="Effective Date">
              <ErpInput
                type="date"
                value={draft.effective_date}
                onChange={(e) => set("effective_date", e.target.value)}
              />
            </Field>
            <Field label="Warranty Expiration">
              <ErpInput
                type="date"
                value={draft.warranty_date}
                onChange={(e) => set("warranty_date", e.target.value)}
              />
            </Field>
            {perms.has("read_cost") && (
              <Field label="Cost">
                <DecimalInput
                  value={draft.cost}
                  onChange={(v) => set("cost", v)}
                  decimalPlaces={2}
                  className={controlClass + " h-9"}
                />
              </Field>
            )}
          </FormSection>
        )}

        {tab === "maintenance" && (
          <FormSection columns={2}>
            <Field label="Next Preventive Maintenance" help="Read-only — computed from calibration date, frequency and request history.">
              <div className="flex h-9 items-center text-sm text-muted-foreground">
                {equipment.next_action_date || "Not scheduled"}
              </div>
            </Field>
            <Field label="Preventive Maintenance Frequency (days)">
              <input
                type="number"
                min={0}
                value={draft.period}
                onChange={(e) => set("period", e.target.value)}
                className={controlClass + " h-9"}
              />
            </Field>
            <Field label="Maintenance Duration (hours)">
              <DecimalInput
                value={draft.maintenance_duration}
                onChange={(v) => set("maintenance_duration", v)}
                decimalPlaces={2}
                className={controlClass + " h-9"}
              />
            </Field>
            <Field label="Date of Calibration">
              <ErpInput
                type="date"
                value={draft.date_of_calibration}
                onChange={(e) => set("date_of_calibration", e.target.value)}
              />
            </Field>
          </FormSection>
        )}

        <div className="mt-8 px-6">
          <Chatter resModel="maintenance_equipment" resId={id} />
        </div>
      </div>

      <ConfirmDialog
        open={confirmReassign}
        title="Reassign asset number?"
        message={`This issues a new asset number from this equipment's current category. The old number (${equipment.asset_number || "none"}) is recorded in the activity log and cannot number anything new again.`}
        confirmLabel="Reassign"
        destructive={false}
        pending={reassign.isPending}
        error={reassign.error ? messageFor(reassign.error) : undefined}
        onConfirm={() => reassign.mutate()}
        onCancel={() => setConfirmReassign(false)}
      />
    </div>
  );
}

export function EquipmentDetailPage({ id }: { id: string }) {
  return (
    <PermissionGate appId="maintenance" action="read" fallback={<AccessDenied />}>
      <EquipmentDetailInner id={id} />
    </PermissionGate>
  );
}
