"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Loader2, Pencil, Plus, Search, Trash2 } from "lucide-react";

import {
  PRIORITY_LABELS,
  PRIORITY_ORDER,
  SEVERITY_LABELS,
  createCareType,
  createClinicalSign,
  createRoundRoom,
  deleteCareType,
  deleteClinicalSign,
  deleteRoundRoom,
  fetchCareTypes,
  fetchClinicalSigns,
  fetchRoomOptions,
  fetchRoundRooms,
  fetchSettings,
  fetchVetOptions,
  updateCareType,
  updateClinicalSign,
  updateRoundRoom,
  updateSettings,
  type CasePriority,
  type CareType,
  type ClinicalSign,
  type RoundRoom,
  type Severity,
  type VetSettings,
  VET_LIMITS,
} from "@/lib/veterinary";
import { ApiError } from "@/lib/api-client";
import { clearField, fieldErrorsFrom, type FieldErrors } from "@/lib/api-errors";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";

import { ErpSelect } from "@/components/erp";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SortHeader } from "@/components/shared/SortHeader";

import { cn } from "@/lib/utils";

import { DialogButtons, FieldError, FormError } from "./CaseDialogs";
import { CARE_COLOR_NAMES, CARE_ICON_NAMES, CareTypeChip, SectionCard, careColor, CareIcon, messageFor } from "./ui";

const INPUT =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

function Shell({ title, action, children }: { title: string; action?: React.ReactNode; children: React.ReactNode }) {
  return (
    <PermissionGate appId="veterinary" action="configure" fallback={<AccessDenied />}>
      <div className="flex h-full flex-col">
        <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
          <div>
            <p className="text-[11px] text-muted-foreground">Veterinary Care / Configuration</p>
            <h1 className="text-base font-semibold leading-tight text-foreground">{title}</h1>
          </div>
          {action}
        </div>
        <div className="flex-1 overflow-auto px-4 py-5">
          <div className="mx-auto max-w-4xl">{children}</div>
        </div>
      </div>
    </PermissionGate>
  );
}

const LIST_FILTERS = { q: "", sort: "", dir: "asc" as SortDir };

/** A config list's search box: `q` goes to the API (ilike, `%`/`_` literal). */
function SearchBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <div className="relative mb-3 max-w-xs">
      <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
      <input
        type="search"
        value={value}
        maxLength={VET_LIMITS.search}
        onChange={(e) => onChange(e.target.value)}
        aria-label="Search"
        placeholder={placeholder}
        className="h-8 w-full rounded-md border border-border bg-card pl-8 pr-3 text-sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none"
      />
    </div>
  );
}

/** A sortable heading for these hand-rolled config tables. */
function Th({
  field,
  state,
  onSort,
  children,
}: {
  field: string;
  state: { sort: string; dir: SortDir };
  onSort: (f: string) => void;
  children: React.ReactNode;
}) {
  return (
    <th aria-sort={ariaSort(field, state)} className="px-4 py-2 font-medium">
      <SortHeader field={field} state={state} onSort={onSort}>
        {children}
      </SortHeader>
    </th>
  );
}

function AddButton({ onClick, label }: { onClick: () => void; label: string }) {
  return (
    <button type="button" onClick={onClick} className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90">
      <Plus className="size-3.5" /> {label}
    </button>
  );
}

function ActiveDot({ active }: { active: boolean }) {
  return <span className={cn("rounded-full px-2 py-0.5 text-[11px]", active ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300" : "bg-muted text-muted-foreground")}>{active ? "Active" : "Inactive"}</span>;
}

// ── Care types ───────────────────────────────────────────────────────────

function CareTypeDialog({ initial, onClose, onSaved }: { initial: CareType | null; onClose: () => void; onSaved: () => void }) {
  const [v, setV] = useState({
    name: initial?.name ?? "",
    icon: initial?.icon ?? "stethoscope",
    color: initial?.color ?? "blue",
    default_priority: (initial?.default_priority ?? "medium") as CasePriority,
    sla_hours: initial?.sla_hours?.toString() ?? "",
    is_clinical: initial?.is_clinical ?? true,
    sequence: initial?.sequence ?? 10,
    active: initial?.active ?? true,
  });
  const [errors, setErrors] = useState<FieldErrors>({});
  const put = (patch: Partial<typeof v>) => {
    setV({ ...v, ...patch });
    setErrors(Object.keys(patch).reduce(clearField, errors));
  };
  const save = useMutation({
    mutationFn: () => {
      const payload = { ...v, name: v.name.trim(), sla_hours: v.sla_hours ? Number(v.sla_hours) : null };
      return initial ? updateCareType(initial.id, payload) : createCareType(payload);
    },
    onSuccess: () => {
      toast("Saved");
      onSaved();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });
  function validate(): FieldErrors {
    const out: FieldErrors = {};
    if (!v.name.trim()) out.name = "Name is required.";
    if (v.sla_hours) {
      const n = Number(v.sla_hours);
      if (!Number.isInteger(n) || n < 1 || n > VET_LIMITS.maxSlaHours)
        out.sla_hours = `Due within must be a whole number of hours, 1–${VET_LIMITS.maxSlaHours}.`;
    }
    return out;
  }
  return (
    <Modal open onClose={onClose} title={initial ? `Edit ${initial.name}` : "New care type"}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const found = validate();
          setErrors(found);
          if (!Object.keys(found).length) save.mutate();
        }}
      >
        <label className="block">
          <span className="mb-1 block text-xs text-muted-foreground">Name *</span>
          <input value={v.name} maxLength={VET_LIMITS.careTypeName} onChange={(e) => put({ name: e.target.value })} className={INPUT} autoFocus />
          <FieldError message={errors.name ?? errors.code} />
        </label>
        <div>
          <span className="mb-1 block text-xs text-muted-foreground">Icon</span>
          <div className="flex flex-wrap gap-1.5">
            {CARE_ICON_NAMES.map((name) => {
              return (
                <button type="button" key={name} onClick={() => put({ icon: name })} aria-label={name} title={name}
                  className={cn("flex size-9 items-center justify-center rounded-lg border", v.icon === name ? "border-primary bg-primary/10" : "border-border hover:bg-muted/40")}>
                  <CareIcon name={name} className="size-4" />
                </button>
              );
            })}
          </div>
        </div>
        <div>
          <span className="mb-1 block text-xs text-muted-foreground">Colour</span>
          <div className="flex flex-wrap gap-1.5">
            {CARE_COLOR_NAMES.map((c) => (
              <button type="button" key={c} onClick={() => put({ color: c })} aria-label={c} title={c}
                className={cn("size-7 rounded-full border-2", careColor(c).dot, v.color === c ? "border-foreground" : "border-transparent")} />
            ))}
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <label className="block">
            <span className="mb-1 block text-xs text-muted-foreground">Default priority</span>
            <ErpSelect value={v.default_priority} onChange={(e) => put({ default_priority: e.target.value as CasePriority })}>
              {PRIORITY_ORDER.map((p) => <option key={p} value={p}>{PRIORITY_LABELS[p]}</option>)}
            </ErpSelect>
          </label>
          <label className="block">
            <span className="mb-1 block text-xs text-muted-foreground">Due within (hours)</span>
            <input type="number" min={1} max={VET_LIMITS.maxSlaHours} step={1} value={v.sla_hours} onChange={(e) => put({ sla_hours: e.target.value })} className={INPUT} placeholder="Default rule" />
            <FieldError message={errors.sla_hours} />
          </label>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={v.is_clinical} onChange={(e) => put({ is_clinical: e.target.checked })} className="size-4" />
          Clinical — completing needs an outcome and notes
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={v.active} onChange={(e) => put({ active: e.target.checked })} className="size-4" />
          Active
        </label>
        <FormError error={save.error} />
        <DialogButtons onCancel={onClose} confirmLabel="Save" pending={save.isPending} />
      </form>
    </Modal>
  );
}

/**
 * Delete a configuration row. A row in use can't be deleted: the server says
 * why (409), and the dialog then shows that reason and offers to deactivate
 * the row instead, rather than inviting a retry that would fail again.
 */
function DeleteOrDeactivateDialog({
  target,
  thing,
  hint,
  remove,
  deactivate,
  onClose,
  onChanged,
}: {
  target: { id: string; name: string; active: boolean };
  thing: string;
  hint: string;
  remove: (id: string) => Promise<unknown>;
  deactivate: (id: string) => Promise<unknown>;
  onClose: () => void;
  onChanged: () => void;
}) {
  const del = useMutation({
    mutationFn: remove,
    onSuccess: () => {
      toast(`${thing} deleted`);
      onChanged();
      onClose();
    },
  });
  const off = useMutation({
    mutationFn: deactivate,
    onSuccess: () => {
      toast(`${thing} deactivated`);
      onChanged();
      onClose();
    },
  });
  const inUse = del.error instanceof ApiError && del.error.status === 409 ? del.error.message : null;

  if (inUse && target.active) {
    return (
      <ConfirmDialog
        open
        title={`Can't delete ${target.name}`}
        message={inUse}
        confirmLabel="Deactivate"
        destructive={false}
        pending={off.isPending}
        error={off.error ? messageFor(off.error) : undefined}
        onConfirm={() => off.mutate(target.id)}
        onCancel={onClose}
      />
    );
  }
  return (
    <ConfirmDialog
      open
      title={`Delete ${target.name}?`}
      message={hint}
      confirmLabel="Delete"
      destructive
      pending={del.isPending}
      error={del.error ? messageFor(del.error) : undefined}
      onConfirm={() => del.mutate(target.id)}
      onCancel={onClose}
    />
  );
}

export function CareTypesSettings() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<CareType | null | "new">(null);
  const [deleting, setDeleting] = useState<CareType | null>(null);
  const { filters, setFilters } = useUrlFilters(LIST_FILTERS);
  const q = filters.q.trim();
  const key = queryKeys.veterinary.careTypes(true, q);
  const { data = [], isLoading } = useQuery({ queryKey: key, queryFn: () => fetchCareTypes(true, q || undefined) });
  const rows = sortRows(data, filters, {
    name: (r) => r.name,
    default_priority: (r) => PRIORITY_ORDER.indexOf(r.default_priority),
    sla_hours: (r) => r.sla_hours,
    is_clinical: (r) => (r.is_clinical ? 1 : 0),
    active: (r) => (r.active ? 1 : 0),
  });
  const onSort = (f: string) => setFilters(nextSort(filters, f));
  const refresh = () => qc.invalidateQueries({ queryKey: ["veterinary", "care-types"] });

  return (
    <Shell title="Care Types" action={<AddButton onClick={() => setEditing("new")} label="New care type" />}>
      <SearchBox value={filters.q} onChange={(v) => setFilters({ q: v })} placeholder="Search care types…" />
      <SectionCard title="What can be requested" bodyClassName="px-0">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs text-muted-foreground">
              <Th field="name" state={filters} onSort={onSort}>Care type</Th>
              <Th field="default_priority" state={filters} onSort={onSort}>Default priority</Th>
              <Th field="sla_hours" state={filters} onSort={onSort}>Due within</Th>
              <Th field="is_clinical" state={filters} onSort={onSort}>Clinical</Th>
              <Th field="active" state={filters} onSort={onSort}>Status</Th>
              <th className="px-4 py-2"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {isLoading && <tr><td colSpan={6} className="px-4 py-6 text-center text-xs text-muted-foreground">Loading…</td></tr>}
            {!isLoading && rows.length === 0 && (
              <tr><td colSpan={6} className="px-4 py-6 text-center text-xs text-muted-foreground">{q ? "No care types match your search." : "No care types yet."}</td></tr>
            )}
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="px-4 py-2.5"><CareTypeChip careType={r} /></td>
                <td className="px-4 py-2.5 text-xs">{PRIORITY_LABELS[r.default_priority]}</td>
                <td className="px-4 py-2.5 text-xs">{r.sla_hours ? `${r.sla_hours} h` : "Default"}</td>
                <td className="px-4 py-2.5 text-xs">{r.is_clinical ? "Yes" : "No"}</td>
                <td className="px-4 py-2.5"><ActiveDot active={r.active} /></td>
                <td className="whitespace-nowrap px-4 py-2.5 text-right">
                  <button type="button" onClick={() => setEditing(r)} className="rounded p-1 text-muted-foreground hover:bg-muted" aria-label={`Edit ${r.name}`} title="Edit"><Pencil className="size-3.5" /></button>
                  <button type="button" onClick={() => setDeleting(r)} className="rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive" aria-label={`Delete ${r.name}`} title="Delete"><Trash2 className="size-3.5" /></button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </SectionCard>
      {editing && (
        <CareTypeDialog initial={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); refresh(); }} />
      )}
      {deleting && (
        <DeleteOrDeactivateDialog
          key={deleting.id}
          target={deleting}
          thing="Care type"
          hint="A care type used by any case can't be deleted — deactivate it instead."
          remove={deleteCareType}
          deactivate={(id) => updateCareType(id, { active: false })}
          onClose={() => setDeleting(null)}
          onChanged={refresh}
        />
      )}
    </Shell>
  );
}

// ── Clinical signs ───────────────────────────────────────────────────────

const CATEGORIES = ["general", "behaviour", "gi", "respiratory", "skin", "musculoskeletal", "neuro", "other"];
const CATEGORY_LABELS: Record<string, string> = {
  general: "General",
  behaviour: "Behaviour",
  gi: "Gastrointestinal",
  respiratory: "Respiratory",
  skin: "Skin & coat",
  musculoskeletal: "Musculoskeletal",
  neuro: "Neurological",
  other: "Other",
};

function SignDialog({ initial, onClose, onSaved }: { initial: ClinicalSign | null; onClose: () => void; onSaved: () => void }) {
  const [v, setV] = useState({
    name: initial?.name ?? "",
    category: initial?.category ?? "general",
    default_severity: (initial?.default_severity ?? "mild") as Severity,
    is_critical: initial?.is_critical ?? false,
    active: initial?.active ?? true,
    sequence: initial?.sequence ?? 100,
  });
  const [errors, setErrors] = useState<FieldErrors>({});
  const put = (patch: Partial<typeof v>) => {
    setV({ ...v, ...patch });
    setErrors(Object.keys(patch).reduce(clearField, errors));
  };
  const save = useMutation({
    mutationFn: () => {
      const payload = { ...v, name: v.name.trim() };
      return initial ? updateClinicalSign(initial.id, payload) : createClinicalSign(payload);
    },
    onSuccess: () => {
      toast("Saved");
      onSaved();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });
  return (
    <Modal open onClose={onClose} title={initial ? `Edit ${initial.name}` : "New clinical sign"}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (!v.name.trim()) return setErrors({ name: "Name is required." });
          save.mutate();
        }}
      >
        <label className="block">
          <span className="mb-1 block text-xs text-muted-foreground">Name *</span>
          <input value={v.name} maxLength={VET_LIMITS.signName} onChange={(e) => put({ name: e.target.value })} className={INPUT} autoFocus />
          <FieldError message={errors.name} />
        </label>
        <div className="grid grid-cols-2 gap-3">
          <label className="block">
            <span className="mb-1 block text-xs text-muted-foreground">Group</span>
            <SearchableSelect value={v.category} onChange={(c) => put({ category: c || "general" })} options={CATEGORIES.map((c) => ({ value: c, label: CATEGORY_LABELS[c] ?? c }))} />
            <FieldError message={errors.category} />
          </label>
          <label className="block">
            <span className="mb-1 block text-xs text-muted-foreground">Default severity</span>
            <ErpSelect value={v.default_severity} onChange={(e) => put({ default_severity: e.target.value as Severity })}>
              {(Object.keys(SEVERITY_LABELS) as Severity[]).map((s) => <option key={s} value={s}>{SEVERITY_LABELS[s]}</option>)}
            </ErpSelect>
          </label>
        </div>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" checked={v.is_critical} onChange={(e) => put({ is_critical: e.target.checked })} className="mt-0.5 size-4" />
          <span>Critical — reporting it opens an urgent case and alerts the vets immediately</span>
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={v.active} onChange={(e) => put({ active: e.target.checked })} className="size-4" />
          Active
        </label>
        <FormError error={save.error} />
        <DialogButtons onCancel={onClose} confirmLabel="Save" pending={save.isPending} />
      </form>
    </Modal>
  );
}

export function ClinicalSignsSettings() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<ClinicalSign | null | "new">(null);
  const [deleting, setDeleting] = useState<ClinicalSign | null>(null);
  const { filters, setFilters } = useUrlFilters(LIST_FILTERS);
  const q = filters.q.trim();
  const { data = [], isLoading } = useQuery({
    queryKey: queryKeys.veterinary.signs(true, q),
    queryFn: () => fetchClinicalSigns(true, q || undefined),
  });
  const SEVERITY_RANK: Record<Severity, number> = { mild: 0, moderate: 1, severe: 2 };
  const rows = sortRows(data, filters, {
    name: (r) => r.name,
    category: (r) => CATEGORY_LABELS[r.category] ?? r.category,
    default_severity: (r) => SEVERITY_RANK[r.default_severity],
    active: (r) => (r.active ? 1 : 0),
  });
  const onSort = (f: string) => setFilters(nextSort(filters, f));
  const refresh = () => qc.invalidateQueries({ queryKey: ["veterinary", "signs"] });

  return (
    <Shell title="Clinical Signs" action={<AddButton onClick={() => setEditing("new")} label="New sign" />}>
      <p className="mb-3 text-xs text-muted-foreground">The tap-chips on a cage-side report and an abnormal round check.</p>
      <SearchBox value={filters.q} onChange={(v) => setFilters({ q: v })} placeholder="Search signs or groups…" />
      <SectionCard title="Signs" bodyClassName="px-0">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs text-muted-foreground">
              <Th field="name" state={filters} onSort={onSort}>Sign</Th>
              <Th field="category" state={filters} onSort={onSort}>Group</Th>
              <Th field="default_severity" state={filters} onSort={onSort}>Severity</Th>
              <Th field="active" state={filters} onSort={onSort}>Status</Th>
              <th className="px-4 py-2"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {isLoading && <tr><td colSpan={5} className="px-4 py-6 text-center text-xs text-muted-foreground">Loading…</td></tr>}
            {!isLoading && rows.length === 0 && (
              <tr><td colSpan={5} className="px-4 py-6 text-center text-xs text-muted-foreground">{q ? "No signs match your search." : "No signs yet."}</td></tr>
            )}
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="px-4 py-2.5">
                  {r.name}
                  {r.is_critical && <span className="ml-2 rounded-full bg-rose-600 px-2 py-0.5 text-[10px] font-medium text-white">Critical</span>}
                </td>
                <td className="px-4 py-2.5 text-xs">{CATEGORY_LABELS[r.category] ?? r.category}</td>
                <td className="px-4 py-2.5 text-xs">{SEVERITY_LABELS[r.default_severity]}</td>
                <td className="px-4 py-2.5"><ActiveDot active={r.active} /></td>
                <td className="whitespace-nowrap px-4 py-2.5 text-right">
                  <button type="button" onClick={() => setEditing(r)} className="rounded p-1 text-muted-foreground hover:bg-muted" aria-label={`Edit ${r.name}`} title="Edit"><Pencil className="size-3.5" /></button>
                  <button type="button" onClick={() => setDeleting(r)} className="rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive" aria-label={`Delete ${r.name}`} title="Delete"><Trash2 className="size-3.5" /></button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </SectionCard>
      {editing && <SignDialog initial={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); refresh(); }} />}
      {deleting && (
        <DeleteOrDeactivateDialog
          key={deleting.id}
          target={deleting}
          thing="Clinical sign"
          hint="A sign recorded on any report can't be deleted — deactivate it instead."
          remove={deleteClinicalSign}
          deactivate={(id) => updateClinicalSign(id, { active: false })}
          onClose={() => setDeleting(null)}
          onChanged={refresh}
        />
      )}
    </Shell>
  );
}

// ── Round rooms ──────────────────────────────────────────────────────────

export function RoundRoomsSettings() {
  const qc = useQueryClient();
  const [roomId, setRoomId] = useState("");
  const [time, setTime] = useState("");
  const [removing, setRemoving] = useState<RoundRoom | null>(null);
  const [addErrors, setAddErrors] = useState<FieldErrors>({});
  const { filters, setFilters } = useUrlFilters(LIST_FILTERS);
  const q = filters.q.trim();
  const key = queryKeys.veterinary.roundRooms(q);
  const { data = [], isLoading } = useQuery({ queryKey: key, queryFn: () => fetchRoundRooms(q || undefined) });
  const rows = sortRows(data, filters, {
    room: (r) => r.room.name,
    animal_count: (r) => r.animal_count,
    due_time: (r) => r.due_time,
    active: (r) => (r.active ? 1 : 0),
  });
  const onSort = (f: string) => setFilters(nextSort(filters, f));
  // Rooms already configured, whatever the search shows.
  const { data: allConfigured = [] } = useQuery({ queryKey: queryKeys.veterinary.roundRooms(), queryFn: () => fetchRoundRooms() });
  const { data: rooms = [] } = useQuery({ queryKey: queryKeys.veterinary.rooms(), queryFn: fetchRoomOptions, staleTime: 5 * 60_000 });
  const refresh = () => qc.invalidateQueries({ queryKey: ["veterinary", "round-rooms"] });
  const add = useMutation({
    mutationFn: () => createRoundRoom({ room_id: roomId, due_time: time || null }),
    onSuccess: () => {
      setRoomId("");
      setTime("");
      setAddErrors({});
      toast("Room added");
      refresh();
    },
    onError: (err) => setAddErrors(fieldErrorsFrom(err)),
  });
  const update = useMutation({
    mutationFn: ({ id, data }: { id: string; data: { due_time?: string | null; active?: boolean } }) => updateRoundRoom(id, data),
    onSuccess: () => {
      toast("Saved");
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => deleteRoundRoom(id),
    onSuccess: () => {
      setRemoving(null);
      toast("Room removed from daily rounds");
      refresh();
    },
  });
  const used = new Set(allConfigured.map((r) => r.room.id));

  return (
    <Shell title="Health Round Rooms">
      <p className="mb-3 text-xs text-muted-foreground">
        Each room here gets one health round a day, with a check for every animal whose cage sits in that room.
        A round still open two hours after its due time is marked missed and managers are told.
      </p>
      <SectionCard title="Add a room" bodyClassName="py-4">
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (!roomId) return setAddErrors({ room_id: "Choose a room." });
            add.mutate();
          }}
        >
          <label className="block min-w-56 flex-1">
            <span className="mb-1 block text-xs text-muted-foreground">Room</span>
            <SearchableSelect
              value={roomId}
              onChange={(v) => {
                setRoomId(v);
                setAddErrors(clearField(addErrors, "room_id"));
              }}
              options={rooms.filter((r) => !used.has(r.id)).map((r) => ({ value: r.id, label: r.name }))}
              placeholder="Choose a room"
            />
            <FieldError message={addErrors.room_id} />
          </label>
          <label className="block w-36">
            <span className="mb-1 block text-xs text-muted-foreground">Due by</span>
            <input type="time" value={time} onChange={(e) => setTime(e.target.value)} className={INPUT} />
          </label>
          <button type="submit" disabled={add.isPending} className="flex h-[38px] items-center gap-1.5 rounded-lg bg-primary px-3 text-xs font-medium text-primary-foreground disabled:opacity-60">
            {add.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Plus className="size-3.5" />} Add
          </button>
        </form>
        <FormError error={add.error ?? update.error} />
      </SectionCard>
      <div className="mt-4">
        <SearchBox value={filters.q} onChange={(v) => setFilters({ q: v })} placeholder="Search rooms…" />
      </div>
      <SectionCard title="Rooms with daily rounds" bodyClassName="px-0">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs text-muted-foreground">
              <Th field="room" state={filters} onSort={onSort}>Room</Th>
              <Th field="animal_count" state={filters} onSort={onSort}>Animals housed</Th>
              <Th field="due_time" state={filters} onSort={onSort}>Due by</Th>
              <Th field="active" state={filters} onSort={onSort}>Active</Th>
              <th className="px-4 py-2"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {isLoading && <tr><td colSpan={5} className="px-4 py-6 text-center text-xs text-muted-foreground">Loading…</td></tr>}
            {!isLoading && rows.length === 0 && (
              <tr><td colSpan={5} className="px-4 py-6 text-center text-xs text-muted-foreground">{q ? "No rooms match your search." : "No rooms yet."}</td></tr>
            )}
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="px-4 py-2.5 font-medium">{r.room.name}</td>
                <td className="px-4 py-2.5 font-mono text-xs">{r.animal_count}</td>
                <td className="px-4 py-2.5">
                  <input
                    type="time"
                    defaultValue={r.due_time?.slice(0, 5) ?? ""}
                    onBlur={(e) => e.target.value !== (r.due_time?.slice(0, 5) ?? "") && update.mutate({ id: r.id, data: { due_time: e.target.value || null } })}
                    className="h-8 rounded-md border border-border bg-background px-2 text-xs"
                  />
                </td>
                <td className="px-4 py-2.5">
                  <input type="checkbox" checked={r.active} onChange={(e) => update.mutate({ id: r.id, data: { active: e.target.checked } })} className="size-4" aria-label={`${r.room.name} active`} />
                </td>
                <td className="px-4 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => {
                      remove.reset();
                      setRemoving(r);
                    }}
                    className="rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                    aria-label={`Remove ${r.room.name} from daily rounds`}
                    title="Remove from daily rounds"
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </SectionCard>
      <ConfirmDialog
        open={!!removing}
        title={`Stop daily rounds in ${removing?.room.name ?? ""}?`}
        message="No new rounds are generated for this room. Rounds already recorded stay on the record. To pause instead, untick Active."
        confirmLabel="Remove"
        destructive
        pending={remove.isPending}
        error={remove.error ? messageFor(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing.id)}
        onCancel={() => setRemoving(null)}
      />
    </Shell>
  );
}

// ── Thresholds & alerts ──────────────────────────────────────────────────

export function GeneralSettings() {
  const { data: settings, isLoading } = useQuery({ queryKey: queryKeys.veterinary.settings(), queryFn: fetchSettings });
  return (
    <Shell title="Thresholds & Alerts">
      {isLoading || !settings ? (
        <div className="h-40 animate-pulse rounded-xl bg-muted/40" />
      ) : (
        <GeneralSettingsForm settings={settings} />
      )}
    </Shell>
  );
}

/** Seeded once from the loaded settings — the parent only mounts it after
 *  they arrive, so no effect has to copy server state into local state. */
function GeneralSettingsForm({ settings }: { settings: VetSettings }) {
  const qc = useQueryClient();
  const { data: vets = [] } = useQuery({ queryKey: queryKeys.veterinary.vets(), queryFn: fetchVetOptions, staleTime: 5 * 60_000 });
  const [v, setV] = useState({
    endpoint_warn_score: String(settings.endpoint_warn_score),
    endpoint_critical_score: String(settings.endpoint_critical_score),
    weight_loss_warn_pct: String(Number(settings.weight_loss_warn_pct)),
    weight_loss_critical_pct: String(Number(settings.weight_loss_critical_pct)),
    round_due_time: settings.round_due_time.slice(0, 5),
    notify_study_director: settings.notify_study_director,
    default_assignee_id: settings.default_assignee?.id ?? "",
  });
  const [saved, setSaved] = useState(v);
  const [errors, setErrors] = useState<FieldErrors>({});
  const dirty = (Object.keys(v) as (keyof typeof v)[]).some((k) => v[k] !== saved[k]);
  const put = (patch: Partial<typeof v>) => {
    setV({ ...v, ...patch });
    setErrors(Object.keys(patch).reduce(clearField, errors));
  };

  const save = useMutation({
    mutationFn: () =>
      updateSettings({
        endpoint_warn_score: Number(v.endpoint_warn_score),
        endpoint_critical_score: Number(v.endpoint_critical_score),
        weight_loss_warn_pct: v.weight_loss_warn_pct,
        weight_loss_critical_pct: v.weight_loss_critical_pct,
        round_due_time: v.round_due_time,
        notify_study_director: v.notify_study_director,
        default_assignee_id: v.default_assignee_id || null,
      }),
    onSuccess: (s) => {
      qc.setQueryData(queryKeys.veterinary.settings(), s);
      setSaved(v);
      setErrors({});
      toast("Saved");
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });
  const { dialog } = useUnsavedChanges(dirty && !save.isPending);

  function validate(): FieldErrors {
    const out: FieldErrors = {};
    const intIn = (key: "endpoint_warn_score" | "endpoint_critical_score", label: string, lo: number) => {
      const n = Number(v[key]);
      if (v[key] === "" || !Number.isInteger(n) || n < lo || n > 18) out[key] = `${label} must be a whole number from ${lo} to 18.`;
    };
    intIn("endpoint_warn_score", "Watch score", 1);
    intIn("endpoint_critical_score", "Critical score", 2);
    const pctIn = (key: "weight_loss_warn_pct" | "weight_loss_critical_pct", label: string) => {
      const n = Number(v[key]);
      if (v[key] === "" || !Number.isFinite(n) || n <= 0 || n >= 100) out[key] = `${label} must be more than 0 and less than 100.`;
      else if ((v[key].split(".")[1] ?? "").length > 2) out[key] = `${label} can have at most 2 decimal places.`;
    };
    pctIn("weight_loss_warn_pct", "Watch weight loss");
    pctIn("weight_loss_critical_pct", "Critical weight loss");
    if (!out.endpoint_critical_score && !out.endpoint_warn_score && Number(v.endpoint_critical_score) <= Number(v.endpoint_warn_score))
      out.endpoint_critical_score = "Critical score must be higher than the watch score.";
    if (!out.weight_loss_critical_pct && !out.weight_loss_warn_pct && Number(v.weight_loss_critical_pct) <= Number(v.weight_loss_warn_pct))
      out.weight_loss_critical_pct = "Critical weight loss must be higher than the watch weight loss.";
    if (!v.round_due_time) out.round_due_time = "Round due time is required.";
    return out;
  }

  return (
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            const found = validate();
            setErrors(found);
            if (!Object.keys(found).length) save.mutate();
          }}
        >
          <SectionCard title="Humane endpoints" bodyClassName="py-4 grid gap-4 sm:grid-cols-2">
            <label className="block">
              <span className="mb-1 block text-xs text-muted-foreground">Watch at total score ≥</span>
              <input type="number" min={1} max={18} value={v.endpoint_warn_score} onChange={(e) => put({ endpoint_warn_score: e.target.value })} className={INPUT} />
              <FieldError message={errors.endpoint_warn_score} />
            </label>
            <label className="block">
              <span className="mb-1 block text-xs text-muted-foreground">Critical at total score ≥ (alerts vets, opens urgent case)</span>
              <input type="number" min={2} max={18} value={v.endpoint_critical_score} onChange={(e) => put({ endpoint_critical_score: e.target.value })} className={INPUT} />
              <FieldError message={errors.endpoint_critical_score} />
            </label>
            <label className="block">
              <span className="mb-1 block text-xs text-muted-foreground">Watch at weight loss ≥ (%)</span>
              <input type="number" min={1} max={99} step="0.5" value={v.weight_loss_warn_pct} onChange={(e) => put({ weight_loss_warn_pct: e.target.value })} className={INPUT} />
              <FieldError message={errors.weight_loss_warn_pct} />
            </label>
            <label className="block">
              <span className="mb-1 block text-xs text-muted-foreground">Critical at weight loss ≥ (%) — a hard stop</span>
              <input type="number" min={1} max={99} step="0.5" value={v.weight_loss_critical_pct} onChange={(e) => put({ weight_loss_critical_pct: e.target.value })} className={INPUT} />
              <FieldError message={errors.weight_loss_critical_pct} />
            </label>
          </SectionCard>
          <SectionCard title="Routing & rounds" bodyClassName="py-4 grid gap-4 sm:grid-cols-2">
            <label className="block">
              <span className="mb-1 block text-xs text-muted-foreground">Attending veterinarian (receives unassigned requests)</span>
              <SearchableSelect
                value={v.default_assignee_id}
                onChange={(id) => put({ default_assignee_id: id })}
                options={[{ value: "", label: "— Triage queue —" }, ...vets.map((x) => ({ value: x.id, label: x.name }))]}
                placeholder="Triage queue"
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-xs text-muted-foreground">Default round due time</span>
              <input type="time" value={v.round_due_time} onChange={(e) => put({ round_due_time: e.target.value })} className={INPUT} />
              <FieldError message={errors.round_due_time} />
            </label>
            <label className="flex items-center gap-2 text-sm sm:col-span-2">
              <input type="checkbox" checked={v.notify_study_director} onChange={(e) => put({ notify_study_director: e.target.checked })} className="size-4" />
              Tell the Study Director when a treatment starts on an animal that is on their study
            </label>
          </SectionCard>
          <FormError error={save.error} />
          <div className="flex items-center justify-end gap-3">
            {dirty && (
              <button
                type="button"
                onClick={() => {
                  setV(saved);
                  setErrors({});
                }}
                className="rounded-lg border border-border px-4 py-2 text-xs font-medium hover:bg-muted/50"
              >
                Discard
              </button>
            )}
            <button
              type="submit"
              disabled={save.isPending || !dirty}
              title={!dirty ? "Nothing has changed yet" : undefined}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-xs font-medium text-primary-foreground disabled:opacity-60"
            >
              {save.isPending && <Loader2 className="size-3.5 animate-spin" />} Save settings
            </button>
          </div>
          {dialog}
        </form>
  );
}
