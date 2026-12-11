"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import {
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
  StatusPill,
  controlClass,
  ErpSelect,
  ErpTextarea,
} from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import { listUserDirectory } from "@/lib/user-directory";
import {
  EquipmentCombobox,
  type EquipmentRef,
} from "@/components/maintenance/EquipmentCombobox";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  MAINTENANCE_TYPE_LABELS,
  PRIORITY_LABELS,
  cancelRequest,
  changeRequestStage,
  fetchCategories,
  fetchEquipment,
  fetchRequest,
  fetchStages,
  fetchTeams,
  reopenRequest,
  updateRequest,
  type MaintenanceRequest,
  type MaintenanceType,
} from "@/lib/maintenance";

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

interface Draft {
  name: string;
  equipment_id: string;
  maintenance_type: MaintenanceType;
  priority: number;
  maintenance_team_id: string;
  user_id: string;
  schedule_date: string;
  duration: string;
  description: string;
}

function draftFrom(r: MaintenanceRequest): Draft {
  return {
    name: r.name,
    equipment_id: r.equipment_id,
    maintenance_type: r.maintenance_type,
    priority: r.priority,
    maintenance_team_id: r.maintenance_team_id,
    user_id: r.user_id ?? "",
    schedule_date: r.schedule_date ? r.schedule_date.slice(0, 16) : "",
    duration: r.duration ?? "",
    description: r.description ?? "",
  };
}

function changedKeys(r: MaintenanceRequest, draft: Draft): (keyof Draft)[] {
  const clean = draftFrom(r);
  return (Object.keys(clean) as (keyof Draft)[]).filter((key) => draft[key] !== clean[key]);
}

function RequestDetailInner({ id }: { id: string }) {
  const qc = useQueryClient();
  const [equipmentRef, setEquipmentRef] = useState<EquipmentRef | null>(null);

  const { data: request, isLoading, error } = useQuery({
    queryKey: queryKeys.maintenance.requests.detail(id),
    queryFn: () => fetchRequest(id),
  });
  const { data: stages = [] } = useQuery({
    queryKey: queryKeys.maintenance.stages(),
    queryFn: fetchStages,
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
  const { data: equipment } = useQuery({
    queryKey: queryKeys.maintenance.equipment.detail(request?.equipment_id ?? ""),
    queryFn: () => fetchEquipment(request!.equipment_id),
    enabled: !!request,
  });

  const [draft, setDraft] = useState<Draft | null>(null);
  if (request && draft === null) {
    setDraft(draftFrom(request));
    setEquipmentRef(null);
  }

  const changed = useMemo(
    () => (request && draft ? changedKeys(request, draft) : []),
    [request, draft],
  );
  const isDirty = changed.length > 0;

  const sortedStages = [...stages].sort((a, b) => a.sequence - b.sequence);
  const currentStage = stages.find((s) => s.id === request?.stage_id);
  const category = request?.category_id
    ? categories.find((c) => c.id === request.category_id)
    : undefined;

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: queryKeys.maintenance.requests.detail(id) });

  const save = useMutation({
    mutationFn: () => {
      if (!request || !draft) throw new Error("Nothing to save");
      const payload: Record<string, unknown> = {};
      for (const key of changed) {
        if (key === "equipment_id") {
          payload.equipment_id = equipmentRef?.id ?? draft.equipment_id;
        } else if (key === "priority") {
          payload.priority = draft.priority;
        } else if (key === "schedule_date") {
          payload.schedule_date = draft.schedule_date
            ? new Date(draft.schedule_date).toISOString()
            : null;
        } else if (key === "duration") {
          payload.duration = draft.duration || null;
        } else if (key === "user_id" || key === "maintenance_team_id") {
          payload[key] = draft[key] || null;
        } else if (key === "description") {
          payload.description = draft.description || null;
        } else {
          payload[key] = draft[key];
        }
      }
      return updateRequest(id, payload);
    },
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.maintenance.requests.detail(id), updated);
      setDraft(draftFrom(updated));
      setEquipmentRef(null);
      invalidate();
    },
  });

  const changeStage = useMutation({
    mutationFn: (stageId: string) => changeRequestStage(id, stageId),
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.maintenance.requests.detail(id), updated);
    },
  });

  const cancel = useMutation({
    mutationFn: () => cancelRequest(id),
    onSuccess: (updated) => qc.setQueryData(queryKeys.maintenance.requests.detail(id), updated),
  });
  const reopen = useMutation({
    mutationFn: () => reopenRequest(id),
    onSuccess: (updated) => qc.setQueryData(queryKeys.maintenance.requests.detail(id), updated),
  });

  if (isLoading || !request || !draft) {
    return <div className="p-8 text-sm text-muted-foreground">Loading…</div>;
  }
  if (error) {
    return <div className="p-8 text-sm text-destructive">{messageFor(error)}</div>;
  }

  const set = <K extends keyof Draft>(key: K, value: Draft[K]) =>
    setDraft((d) => (d ? { ...d, [key]: value } : d));

  const effectiveEquipmentLabel =
    equipmentRef?.label ??
    (equipment ? (equipment.asset_number ? `${equipment.asset_number} · ${equipment.name}` : equipment.name) : "…");

  return (
    <div className="flex flex-col h-full">
      <PageHeader
        title={request.name}
        crumbs={[
          { label: "Maintenance", href: "/maintenance" },
          { label: "Requests", href: "/maintenance/requests" },
        ]}
        status={
          <div className="flex items-center gap-2">
            {request.archive && <StatusPill tone="neutral">Cancelled</StatusPill>}
            {request.kanban_state === "blocked" && <StatusPill tone="warn">Blocked</StatusPill>}
            {request.kanban_state === "done" && (
              <StatusPill tone="good">Ready for next stage</StatusPill>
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
            <PermissionGate appId="maintenance" action="update">
              {request.archive ? (
                <GhostButton onClick={() => reopen.mutate()} disabled={reopen.isPending}>
                  Reopen
                </GhostButton>
              ) : (
                <GhostButton onClick={() => cancel.mutate()} disabled={cancel.isPending}>
                  Cancel Request
                </GhostButton>
              )}
              <PrimaryButton onClick={() => save.mutate()} disabled={!isDirty || save.isPending}>
                {save.isPending ? "Saving…" : "Save"}
              </PrimaryButton>
              <GhostButton
                onClick={() => {
                  setDraft(draftFrom(request));
                  setEquipmentRef(null);
                }}
                disabled={!isDirty || save.isPending}
              >
                Discard
              </GhostButton>
            </PermissionGate>
          </div>
        }
      />

      {!request.archive && (
        <div className="flex items-center gap-1 overflow-x-auto border-b border-border bg-muted/10 px-6 py-2">
          {sortedStages.map((s) => (
            <button
              key={s.id}
              onClick={() => s.id !== request.stage_id && changeStage.mutate(s.id)}
              disabled={changeStage.isPending}
              className={
                "shrink-0 rounded-full px-3 py-1 text-xs font-medium transition-colors " +
                (s.id === request.stage_id
                  ? "bg-primary text-primary-foreground"
                  : "bg-muted text-muted-foreground hover:bg-muted/70")
              }
            >
              {s.name}
            </button>
          ))}
        </div>
      )}

      <div className="flex-1 overflow-auto py-6">
        {save.error && (
          <p className="mb-4 px-6 text-sm text-destructive">{messageFor(save.error)}</p>
        )}

        <FormSection columns={2}>
          <Field label="Subject">
            <input
              value={draft.name}
              onChange={(e) => set("name", e.target.value)}
              className={controlClass + " h-9"}
            />
          </Field>
          <Field label="Equipment">
            <EquipmentCombobox
              value={{ id: draft.equipment_id, label: effectiveEquipmentLabel }}
              onChange={(ref) => {
                if (ref) {
                  set("equipment_id", ref.id);
                  setEquipmentRef(ref);
                }
              }}
            />
          </Field>
          <Field label="Category" help="Derived from the equipment.">
            <div className="flex h-9 items-center text-sm text-muted-foreground">
              {category?.name ?? "—"}
            </div>
          </Field>
          <Field label="Request Date">
            <div className="flex h-9 items-center text-sm text-muted-foreground">
              {request.request_date}
            </div>
          </Field>
          {currentStage?.done && (
            <Field label="Close Date">
              <div className="flex h-9 items-center text-sm text-muted-foreground">
                {request.close_date ?? "—"}
              </div>
            </Field>
          )}
          <Field label="Maintenance Type">
            <div className="flex gap-4 text-sm pt-2">
              {(Object.keys(MAINTENANCE_TYPE_LABELS) as MaintenanceType[]).map((t) => (
                <label key={t} className="flex items-center gap-1.5">
                  <input
                    type="radio"
                    name="maintenance_type"
                    checked={draft.maintenance_type === t}
                    onChange={() => set("maintenance_type", t)}
                  />
                  {MAINTENANCE_TYPE_LABELS[t]}
                </label>
              ))}
            </div>
          </Field>
        </FormSection>

        <FormSection heading="Assignment" columns={2}>
          <Field label="Team">
            <SearchableSelect
              value={draft.maintenance_team_id}
              onChange={(id) => set("maintenance_team_id", id)}
              options={teams.map((t) => ({ value: t.id, label: t.name }))}
              placeholder="Select a team…"
            />
          </Field>
          <Field label="Technician (Responsible)">
            <SearchableSelect
              value={draft.user_id}
              onChange={(id) => set("user_id", id)}
              options={[
                { value: "", label: "Unassigned" },
                ...users.map((u) => ({ value: u.id, label: u.full_name || u.email })),
              ]}
              placeholder="Unassigned"
            />
          </Field>
          <Field label="Scheduled Date">
            <input
              type="datetime-local"
              value={draft.schedule_date}
              onChange={(e) => set("schedule_date", e.target.value)}
              className={controlClass + " h-9"}
            />
          </Field>
          <Field label="Duration (hours)">
            <DecimalInput
              value={draft.duration}
              onChange={(v) => set("duration", v)}
              decimalPlaces={2}
              className={controlClass + " h-9"}
            />
          </Field>
          <Field label="Priority">
            <ErpSelect
              value={draft.priority}
              onChange={(e) => set("priority", Number(e.target.value))}
            >
              {Object.entries(PRIORITY_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </ErpSelect>
          </Field>
        </FormSection>

        <FormSection heading="Internal Notes">
          <ErpTextarea
            value={draft.description}
            onChange={(e) => set("description", e.target.value)}
            rows={4}
          />
        </FormSection>

        {equipment && (
          <p className="px-6 text-[11px] text-muted-foreground mb-6">
            <Link href={`/maintenance/equipment/${equipment.id}`} className="text-primary hover:underline">
              View equipment record
            </Link>
          </p>
        )}

        <div className="px-6">
          <Chatter resModel="maintenance_request" resId={id} />
        </div>
      </div>
    </div>
  );
}

export function RequestDetailPage({ id }: { id: string }) {
  return (
    <PermissionGate appId="maintenance" action="read" fallback={<AccessDenied />}>
      <RequestDetailInner id={id} />
    </PermissionGate>
  );
}
