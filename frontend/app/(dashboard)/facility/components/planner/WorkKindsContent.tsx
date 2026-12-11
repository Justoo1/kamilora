"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, ChevronLeft, ChevronRight, Loader2, Plus, Search, Trash2, Wand2 } from "lucide-react";

import {
  applyWorkKindSuggestions as applySuggestions,
  createWorkKind,
  deleteWorkKinds,
  listProcedureLibrary,
  listWorkKinds,
  saveWorkKind,
  type WorkKind,
} from "@/lib/facility-planner";
import { getRooms, getSkills, getTaskTypes } from "@/lib/facility";
import { queryKeys } from "@/lib/query-keys";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SortHeader } from "@/components/shared/SortHeader";

import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, Pill, inputCls } from "./parts";

// Kinds of work: each kind the design reader names ("Dosing", "Blood
// collection"…) is booked as a Facility Task Type when a plan is applied, and
// can have a default room. The choice is an HR Training Skill: its Task Type is
// made (30 minutes, changed on Task Types) when it has none yet. A skill of the
// same name, or a "Dose ..." skill naming a dosing route, is suggested.

const PAGE_SIZE = 25;
const FILTER_DEFAULTS = { q: "", status: "", sort: "", dir: "asc" as SortDir, page: "1" };
type Status = "saved" | "suggested" | "unmapped";
const STATUS_LABELS: Record<Status, string> = {
  saved: "Chosen",
  suggested: "Suggested",
  unmapped: "Not mapped",
};

function statusOf(k: WorkKind): Status {
  if (k.saved) return k.task_type_id ? "saved" : "unmapped";
  return k.task_type_id || k.suggested_skill_id ? "suggested" : "unmapped";
}

export function WorkKindsContent() {
  const qc = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const sortState = { sort: filters.sort, dir: filters.dir };
  const page = Math.max(1, Number(filters.page) || 1);
  const { data, isLoading, error } = useQuery({ queryKey: queryKeys.facility.workKinds(), queryFn: listWorkKinds });
  const { data: taskTypes = [] } = useQuery({
    queryKey: queryKeys.facility.taskTypes(false),
    queryFn: () => getTaskTypes(false),
    staleTime: 5 * 60 * 1000,
  });
  const { data: skills = [] } = useQuery({
    queryKey: queryKeys.facility.skills(),
    queryFn: () => getSkills(),
    staleTime: 5 * 60 * 1000,
  });
  const suggest = useMutation({
    mutationFn: applySuggestions,
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.workKinds() });
      void qc.invalidateQueries({ queryKey: queryKeys.facility.taskTypes(false) });
      toast(`${r.saved} kind${r.saved === 1 ? "" : "s"} of work saved from suggestions.`);
    },
    onError: (e) => toast(formErrorFrom(e, "Couldn't save the suggestions.") ?? "Couldn't save the suggestions.", "error"),
  });
  const { data: rooms = [] } = useQuery({
    queryKey: queryKeys.facility.rooms.list({}),
    queryFn: () => getRooms(),
    staleTime: 5 * 60 * 1000,
  });

  const remove = useMutation({
    mutationFn: () => deleteWorkKinds(selected),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.workKinds() });
      setSelected([]);
      setConfirmDelete(false);
      toast(`${r.deleted} kind${r.deleted === 1 ? "" : "s"} of work deleted.`);
    },
  });

  const rows = useMemo(() => {
    const t = filters.q.trim().toLowerCase();
    const filtered = (data ?? []).filter(
      (k) =>
        (!filters.status || statusOf(k) === filters.status) &&
        (!t || `${k.skill} ${k.task_type_name ?? ""} ${k.procedures.join(" ")}`.toLowerCase().includes(t)),
    );
    if (!filters.sort) return [...filtered].sort((a, b) => a.skill.localeCompare(b.skill));
    return sortRows(filtered, sortState, {
      skill: (k) => k.skill,
      task_type: (k) => k.task_type_name,
      room: (k) => k.default_room_name,
      training: (k) => (k.no_training ? 0 : 1) + (k.any_species ? 0 : 2),
      status: (k) => STATUS_LABELS[statusOf(k)],
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, filters.q, filters.status, filters.sort, filters.dir]);

  const total = rows.length;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const shown = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const unmapped = (data ?? []).filter((k) => statusOf(k) === "unmapped" && !k.route).length;
  const suggestions = (data ?? []).filter((k) => !k.saved && k.suggested_skill_id).length;
  const withTaskType = new Map(taskTypes.map((t) => [t.skill_id, t.default_duration_minutes]));
  const skillOptions = [
    { value: "", label: "—" },
    ...skills.map((sk) => ({
      value: sk.id,
      label: withTaskType.has(sk.id) ? sk.name : `${sk.name} (new Task Type, 30 min)`,
    })),
  ];
  const roomOptions = [
    { value: "", label: "— (the reservation's room)" },
    ...rooms.filter((r) => r.status !== "maintenance").map((r) => ({ value: r.id, label: r.name })),
  ];
  const onSort = (field: string) => {
    const next = nextSort(sortState, field);
    setFilters({ sort: next.sort, dir: next.dir, page: "1" });
  };

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">Facility / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Kinds of work</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {unmapped ? <Pill tone="amber">{unmapped} not mapped</Pill> : null}
          <PermissionGate appId="facility" action="manage_config">
            <button
              type="button"
              className={BUTTON_SECONDARY}
              disabled={!suggestions || suggest.isPending}
              title={!suggestions ? "No suggestion left to use." : "Save every suggested Training Skill, making Task Types where needed"}
              onClick={() => suggest.mutate()}
            >
              {suggest.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Wand2 className="size-3.5" />} Use
              suggestions ({suggestions})
            </button>
            {selected.length ? (
              <button type="button" className={BUTTON_SECONDARY} onClick={() => setConfirmDelete(true)}>
                <Trash2 className="size-3.5" /> Delete ({selected.length})
              </button>
            ) : null}
            <button type="button" className={BUTTON_PRIMARY} onClick={() => setCreating(true)}>
              <Plus className="size-3.5" /> New kind of work
            </button>
          </PermissionGate>
        </div>
      </div>
      {/* Everything under the header scrolls; the header stays put. */}
      <div className="flex-1 min-h-0 overflow-auto">

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            aria-label="Search kinds of work"
            placeholder="Kind of work, Task Type, procedure"
            maxLength={100}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: "1" })}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
          {[{ label: "All", value: "" }, ...Object.entries(STATUS_LABELS).map(([value, label]) => ({ value, label }))].map((tab) => (
            <button
              key={tab.value}
              type="button"
              onClick={() => setFilters({ status: tab.value, page: "1" })}
              className={
                filters.status === tab.value
                  ? "rounded-md px-3 py-1 text-xs font-medium bg-card text-foreground shadow-sm"
                  : "rounded-md px-3 py-1 text-xs font-medium text-muted-foreground hover:text-foreground"
              }
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      <p className="px-4 py-3 text-xs text-muted-foreground">
        Choose the HR Training Skill for each kind of work: the plan books it as that skill&apos;s Task Type (made at 30
        minutes when it has none; change the duration on Task Types), and people need that skill&apos;s Hands-On Training.
        &ldquo;Dosing (SC)&rdquo; and the other routes are used for a study dosed that way; a route left empty uses
        &ldquo;Dosing&rdquo;.
      </p>

      {error ? (
        <div className="mx-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formErrorFrom(error, "Couldn't load the kinds of work.")}
        </div>
      ) : null}

      <div className="mx-4 mb-4 rounded-xl border border-border bg-card">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[860px] text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="w-8 px-3 py-2.5" aria-label="Select" />
                {(
                  [
                    ["skill", "Kind of work"],
                    ["task_type", "Training Skill (Task Type)"],
                    ["room", "Default room"],
                    ["training", "Training"],
                    ["status", "Status"],
                  ] as const
                ).map(([field, label]) => (
                  <th
                    key={field}
                    aria-sort={ariaSort(field, sortState)}
                    className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap"
                  >
                    <SortHeader field={field} state={sortState} onSort={onSort}>
                      {label}
                    </SortHeader>
                  </th>
                ))}
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading
                ? Array.from({ length: 6 }).map((_, i) => (
                    <tr key={i} className="border-b border-border animate-pulse">
                      <td className="px-4 py-3" colSpan={7}>
                        <div className="h-3 bg-muted rounded w-64" />
                      </td>
                    </tr>
                  ))
                : shown.map((k) => (
                    <WorkKindRow
                      key={`${k.skill}-${k.saved}-${k.task_type_id}`}
                      kind={k}
                      skillOptions={skillOptions}
                      roomOptions={roomOptions}
                      selected={selected.includes(k.skill)}
                      onSelect={(on) => setSelected(on ? [...selected, k.skill] : selected.filter((x) => x !== k.skill))}
                    />
                  ))}
              {!isLoading && shown.length === 0 ? (
                <tr>
                  <td className="px-4 py-10 text-center text-sm text-muted-foreground" colSpan={7}>
                    No kind of work matches.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        {!isLoading && total > 0 ? (
          <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
            <span>
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)} of {total}
              {filters.q || filters.status ? " (filtered)" : ""}
            </span>
            {pages > 1 ? (
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  aria-label="Previous page"
                  title="Previous page"
                  disabled={page <= 1}
                  onClick={() => setFilters({ page: String(page - 1) })}
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40"
                >
                  <ChevronLeft className="size-3.5" />
                </button>
                <span className="px-2">
                  {page} / {pages}
                </span>
                <button
                  type="button"
                  aria-label="Next page"
                  title="Next page"
                  disabled={page >= pages}
                  onClick={() => setFilters({ page: String(page + 1) })}
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40"
                >
                  <ChevronRight className="size-3.5" />
                </button>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
      {creating ? (
        <NewWorkKindDialog skillOptions={skillOptions} roomOptions={roomOptions} onClose={() => setCreating(false)} />
      ) : null}
      <ConfirmDialog
        open={confirmDelete}
        title="Delete kinds of work?"
        message={`${selected.join(", ")} will be deleted. Procedures can't be booked as ${selected.length === 1 ? "it" : "them"} any more; Task Types and past plans are kept.`}
        confirmLabel="Delete"
        destructive
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => remove.mutate()}
        onCancel={() => {
          setConfirmDelete(false);
          remove.reset();
        }}
      />
      </div>
    </div>
  );
}

function NewWorkKindDialog({
  skillOptions,
  roomOptions,
  onClose,
}: {
  skillOptions: { value: string; label: string }[];
  roomOptions: { value: string; label: string }[];
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [skill, setSkill] = useState("");
  const [room, setRoom] = useState("");
  const [noTraining, setNoTraining] = useState(false);
  const [anySpecies, setAnySpecies] = useState(false);
  const [procs, setProcs] = useState<string[]>([]);
  const [procQ, setProcQ] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const dirty = !!(name.trim() || skill || room || noTraining || anySpecies || procs.length);
  const { data: library = [] } = useQuery({
    queryKey: queryKeys.facility.procedureLibrary(),
    queryFn: listProcedureLibrary,
    staleTime: 5 * 60 * 1000,
  });
  const pt = procQ.trim().toLowerCase();
  const procList = library
    .filter((e) => !pt || `${e.name} ${e.skill}`.toLowerCase().includes(pt))
    .sort((a, b) => a.name.localeCompare(b.name));
  const { guard, dialog } = useUnsavedChanges(dirty);
  const save = useMutation({
    mutationFn: () =>
      createWorkKind({
        skill: name.trim(),
        training_skill_id: skill || null,
        default_room_id: room || null,
        no_training: noTraining,
        any_species: anySpecies,
        procedure_keys: procs,
      }),
    onSuccess: (k) => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.workKinds() });
      void qc.invalidateQueries({ queryKey: queryKeys.facility.taskTypes(false) });
      void qc.invalidateQueries({ queryKey: queryKeys.facility.procedureLibrary() });
      toast(
        procs.length
          ? `Saved: ${k.skill}, used by ${procs.length} procedure${procs.length === 1 ? "" : "s"}.`
          : `Saved: ${k.skill}. Assign procedures to it here or in the Procedure Library.`,
      );
      onClose();
    },
    onError: (e) => {
      const f = fieldErrorsFrom(e);
      setErrors(f);
      setFormError(Object.keys(f).length ? null : formErrorFrom(e, "Couldn't save the kind of work."));
    },
  });
  function submit() {
    const next: FieldErrors = {};
    if (!name.trim()) next.skill = "Name is required.";
    setErrors(next);
    if (!Object.keys(next).length) save.mutate();
  }
  const lbl = "flex flex-col gap-1 text-xs font-medium text-muted-foreground";
  return (
    <Modal open onClose={() => guard(onClose)} title="New kind of work" maxWidth="max-w-xl">
      <div className="flex flex-col gap-4">
        <label className={lbl}>
          Name
          <input
            type="text"
            aria-label="Name"
            className={inputCls}
            maxLength={64}
            value={name}
            placeholder="Cage change"
            onChange={(e) => {
              setName(e.target.value);
              setErrors(clearField(errors, "skill"));
            }}
          />
          {errors.skill ? <span className="text-destructive">{errors.skill}</span> : null}
        </label>
        <div className={lbl}>
          Training Skill (Task Type)
          <SearchableSelect value={skill} onChange={setSkill} options={skillOptions} placeholder="Choose a Training Skill" />
          {errors.training_skill_id ? <span className="text-destructive">{errors.training_skill_id}</span> : null}
        </div>
        <div className={lbl}>
          Default room
          <SearchableSelect value={room} onChange={setRoom} options={roomOptions} placeholder="The reservation's room" />
          {errors.default_room_id ? <span className="text-destructive">{errors.default_room_id}</span> : null}
        </div>
        <div className="flex flex-col gap-1 text-sm">
          <label className="inline-flex items-center gap-2" title="Anyone in the technical pool (Facility Technician group) may do it">
            <input type="checkbox" checked={noTraining} onChange={(e) => setNoTraining(e.target.checked)} />
            No training needed
          </label>
          <label className="inline-flex items-center gap-2" title="Hands-On Training for any species counts">
            <input type="checkbox" checked={anySpecies} onChange={(e) => setAnySpecies(e.target.checked)} />
            Any species
          </label>
        </div>
        <div className={lbl}>
          Procedures that use it (optional)
          <input
            type="text"
            aria-label="Search procedures"
            placeholder="Search procedures"
            maxLength={100}
            className={inputCls}
            value={procQ}
            onChange={(e) => setProcQ(e.target.value)}
          />
          <ul className="mt-1 max-h-48 overflow-auto rounded-lg border border-border divide-y divide-border">
            {procList.map((e) => (
              <li key={e.key}>
                <label className="flex items-center gap-2 px-3 py-1.5 text-sm text-foreground">
                  <input
                    type="checkbox"
                    checked={procs.includes(e.key)}
                    onChange={(ev) => {
                      setProcs(ev.target.checked ? [...procs, e.key] : procs.filter((x) => x !== e.key));
                      setErrors(clearField(errors, "procedure_keys"));
                    }}
                  />
                  <span className="truncate" title={e.name}>
                    {e.name}
                  </span>
                  <span className="ml-auto shrink-0 text-xs text-muted-foreground">{e.skill ? `now: ${e.skill}` : "no kind yet"}</span>
                </label>
              </li>
            ))}
            {procList.length === 0 ? <li className="px-3 py-3 text-sm text-muted-foreground">No procedure matches.</li> : null}
          </ul>
          {errors.procedure_keys ? <span className="text-destructive">{errors.procedure_keys}</span> : null}
          <span className="font-normal">
            {procs.length
              ? `${procs.length} chosen. A procedure has one kind of work: these move from their current kind to this one, for every study.`
              : "None chosen: you can assign procedures later in the Procedure Library."}
          </span>
        </div>
        {formError ? <p className="text-sm text-destructive">{formError}</p> : null}
      </div>
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className={BUTTON_SECONDARY} onClick={() => guard(onClose)}>
          Cancel
        </button>
        <button type="button" className={BUTTON_PRIMARY} disabled={save.isPending} onClick={submit}>
          {save.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
          Save
        </button>
      </div>
      {dialog}
    </Modal>
  );
}

function WorkKindRow({
  kind,
  skillOptions,
  roomOptions,
  selected,
  onSelect,
}: {
  kind: WorkKind;
  skillOptions: { value: string; label: string }[];
  roomOptions: { value: string; label: string }[];
  selected: boolean;
  onSelect: (on: boolean) => void;
}) {
  const qc = useQueryClient();
  const initialSkill = kind.training_skill_id ?? (kind.saved ? "" : kind.suggested_skill_id ?? "");
  const [taskType, setTaskType] = useState(initialSkill);
  const [room, setRoom] = useState(kind.default_room_id ?? "");
  const [noTraining, setNoTraining] = useState(kind.no_training);
  const [anySpecies, setAnySpecies] = useState(kind.any_species);
  const [err, setErr] = useState<string | null>(null);
  // Saving a suggestion as it stands makes it the company's choice.
  const dirty =
    taskType !== initialSkill ||
    room !== (kind.default_room_id ?? "") ||
    noTraining !== kind.no_training ||
    anySpecies !== kind.any_species ||
    !kind.saved;
  const save = useMutation({
    mutationFn: () =>
      saveWorkKind({
        skill: kind.skill,
        training_skill_id: taskType || null,
        default_room_id: room || null,
        no_training: noTraining,
        any_species: anySpecies,
      }),
    onSuccess: () => {
      setErr(null);
      void qc.invalidateQueries({ queryKey: queryKeys.facility.workKinds() });
      void qc.invalidateQueries({ queryKey: queryKeys.facility.taskTypes(false) });
      toast("Saved");
    },
    onError: (e) => {
      const f = fieldErrorsFrom(e);
      setErr(f.training_skill_id ?? f.task_type_id ?? f.default_room_id ?? formErrorFrom(e, "Couldn't save."));
    },
  });
  const status = statusOf(kind);

  return (
    <tr className="border-b border-border last:border-0 align-top">
      <td className="px-3 py-3">
        <PermissionGate appId="facility" action="manage_config">
          <input
            type="checkbox"
            aria-label={`Select ${kind.skill}`}
            disabled={!kind.custom}
            title={kind.custom ? undefined : "Used by the Procedure Library or the planner itself: it can't be deleted."}
            checked={selected}
            onChange={(e) => onSelect(e.target.checked)}
          />
        </PermissionGate>
      </td>
      <td className="px-4 py-3 max-w-[260px]">
        <div className="font-medium truncate" title={kind.skill}>
          {kind.skill}
        </div>
        {kind.procedures.length ? (
          <div className="text-xs text-muted-foreground truncate" title={kind.procedures.join(", ")}>
            {kind.procedures.join(", ")}
          </div>
        ) : kind.custom ? (
          <div className="text-xs text-amber-700 dark:text-amber-300">
            Not used by any procedure yet: assign it in the Procedure Library.
          </div>
        ) : null}
      </td>
      <td className="px-4 py-3 w-64">
        <PermissionGate appId="facility" action="manage_config" fallback={<span>{kind.task_type_name ?? "Not mapped"}</span>}>
          <SearchableSelect value={taskType} onChange={setTaskType} options={skillOptions} placeholder="Choose a Training Skill" />
        </PermissionGate>
        {!kind.saved && kind.suggested_skill_name ? (
          <p className="mt-1 text-xs text-muted-foreground" title="Save to use it">
            Suggested: {kind.suggested_skill_name}
          </p>
        ) : null}
        {err ? <p className="mt-1 text-xs text-destructive">{err}</p> : null}
      </td>
      <td className="px-4 py-3 w-64">
        <PermissionGate appId="facility" action="manage_config" fallback={<span>{kind.default_room_name ?? "The reservation's room"}</span>}>
          <SearchableSelect value={room} onChange={setRoom} options={roomOptions} placeholder="The reservation's room" />
        </PermissionGate>
      </td>
      <td className="px-4 py-3">
        <div className="flex flex-col gap-1 text-xs">
          <label className="inline-flex items-center gap-1" title="Anyone in the technical pool (Facility Technician group) may do it">
            <input
              type="checkbox"
              checked={noTraining}
              disabled={kind.fixed_no_training}
              onChange={(e) => setNoTraining(e.target.checked)}
            />
            No training needed
          </label>
          <label className="inline-flex items-center gap-1" title="Hands-On Training for any species counts">
            <input type="checkbox" checked={anySpecies} onChange={(e) => setAnySpecies(e.target.checked)} />
            Any species
          </label>
        </div>
      </td>
      <td className="px-4 py-3">
        <Pill tone={status === "saved" ? "emerald" : status === "suggested" ? "blue" : "amber"}>{STATUS_LABELS[status]}</Pill>
      </td>
      <td className="px-4 py-3 text-right">
        <PermissionGate appId="facility" action="manage_config">
          <button
            type="button"
            className={BUTTON_PRIMARY}
            disabled={!dirty || save.isPending}
            title={!dirty ? "Nothing has changed." : undefined}
            onClick={() => save.mutate()}
          >
            {save.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
            Save
          </button>
        </PermissionGate>
      </td>
    </tr>
  );
}
