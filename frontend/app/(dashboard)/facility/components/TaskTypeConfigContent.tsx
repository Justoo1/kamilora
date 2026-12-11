"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";

import { Plus, AlertCircle, Loader2, Pencil, Trash2 } from "lucide-react";

import {
  getTaskTypes,
  getSkills,
  createTaskType,
  updateTaskType,
  deleteTaskType,
  type TaskTypeResponse,
  FACILITY_LIMITS,
  numberFieldError,
} from "@/lib/facility";
import { queryKeys } from "@/lib/query-keys";
import { ApiError } from "@/lib/api-client";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { sortRows } from "@/lib/list-sort";
import { toast } from "@/lib/toast";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";

import { cn } from "@/lib/utils";

import {
  ClientPager,
  LIST_DEFAULTS,
  SearchBox,
  SortTh,
  TH_CLASS,
  pageSlice,
  useListFilters,
} from "./ListControls";

const PAGE_SIZE = 50;

/** Task types deliberately do NOT use the shared LookupConfigContent: that
 *  component is built for `{ name }` lookups a user types free-hand, and a task
 *  type has no name of its own. It is a thin overlay on an HR training skill —
 *  the user picks *which* skill to hang a default duration on, and HR stays the
 *  single source of truth for the name. Bending the generic component around
 *  one consumer's dropdown would cost more than this dedicated screen. */
export function TaskTypeConfigContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<TaskTypeResponse | "new" | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<TaskTypeResponse | null>(null);
  const [skillId, setSkillId] = useState("");
  const [duration, setDuration] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const { filters, setFilters, search, setSearch, sortState, onSort } = useListFilters(LIST_DEFAULTS);

  const queryKey = queryKeys.facility.taskTypes();

  const { data: taskTypes = [], isLoading: loading, error } = useQuery({
    queryKey: [...queryKey, { q: filters.q }],
    queryFn: () => getTaskTypes(false, filters.q || undefined),
  });
  // The create dropdown hides skills that already have a task type, so it
  // needs the whole list, not just what the search box matches.
  const { data: allTaskTypes = [] } = useQuery({
    queryKey: [...queryKey, { q: "" }],
    queryFn: () => getTaskTypes(),
  });

  const sorted = sortRows(taskTypes, sortState, {
    skill_name: (t) => t.skill_name,
    default_duration_minutes: (t) => t.default_duration_minutes,
    is_active: (t) => (t.is_active ? 1 : 0),
  });
  const { rows, page } = pageSlice(sorted, filters.page, PAGE_SIZE);

  const { data: skills = [] } = useQuery({
    queryKey: queryKeys.facility.skills(),
    queryFn: () => getSkills(),
    staleTime: 5 * 60 * 1000,
  });

  // Every skill already carrying an overlay row is filtered out of the create
  // dropdown; the backend's 409 is still the real guard (another user may add
  // one between this fetch and submit) and surfaces through saveError below.
  // When editing, the row's own skill stays selectable.
  const editingSkillId = editing && editing !== "new" ? editing.skill_id : null;
  const takenSkillIds = new Set(
    allTaskTypes.map((t) => t.skill_id).filter((id) => id !== editingSkillId),
  );
  const availableSkills = skills.filter((s) => !takenSkillIds.has(s.id));
  // Once tasks reference the row, their names come from its skill — so it is
  // only changeable while unused (the backend enforces the same rule).
  const skillLocked = editing !== null && editing !== "new" && editing.in_use;

  function openCreate() {
    setSkillId("");
    setDuration("");
    setFormError(null);
    setFieldErrors({});
    setEditing("new");
  }

  function openEdit(item: TaskTypeResponse) {
    setSkillId(item.skill_id);
    setDuration(item.default_duration_minutes != null ? String(item.default_duration_minutes) : "");
    setFormError(null);
    setFieldErrors({});
    setEditing(item);
  }

  const { mutate: save, isPending: saving } = useMutation({
    mutationFn: () => {
      const default_duration_minutes = duration === "" ? null : Number(duration);
      if (editing !== "new" && editing) {
        return updateTaskType(editing.id, {
          default_duration_minutes,
          ...(skillId !== editing.skill_id ? { skill_id: skillId } : {}),
        });
      }
      return createTaskType({ skill_id: skillId, default_duration_minutes });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey });
      setEditing(null);
      setFieldErrors({});
      toast("Saved");
    },
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    },
  });

  const { mutate: doDelete, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteTaskType(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey });
      setDeleteTarget(null);
      setDeleteError(null);
      toast("Deleted");
    },
    onError: (err) => {
      setDeleteError(err instanceof ApiError ? err.message : "Failed to delete.");
    },
  });

  const durationError = numberFieldError(duration, { min: 1, max: FACILITY_LIMITS.minutes });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const errors: FieldErrors = {};
    if (!skillId) errors.skill_id = "Training skill is required.";
    if (duration !== "" && Number(duration) <= 0) {
      errors.default_duration_minutes = "Default duration must be greater than zero.";
    } else if (durationError) {
      errors.default_duration_minutes = durationError;
    }
    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length > 0) return;
    save();
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Task Types</h1>
        </div>
        <PermissionGate appId="facility" action="manage_config">
          <button
            onClick={openCreate}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New Task Type
          </button>
        </PermissionGate>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <SearchBox value={search} onChange={setSearch} placeholder="Search task types…" label="Search task types" />
      </div>

      <div className="flex-1 overflow-auto p-4">
        <p className="mb-4 text-xs text-muted-foreground">
          A task type attaches a default duration to a training skill. Skills themselves are
          managed in HR / Training Setup / Training Skills.
        </p>

        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {error.message}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <SortTh field="skill_name" state={sortState} onSort={onSort}>Skill</SortTh>
                  <SortTh field="default_duration_minutes" state={sortState} onSort={onSort}>Duration</SortTh>
                  <SortTh field="is_active" state={sortState} onSort={onSort}>Status</SortTh>
                  <th className={cn(TH_CLASS, "text-right")}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {loading
                  ? Array.from({ length: 4 }).map((_, i) => (
                      <tr key={i} className="border-b border-border animate-pulse">
                        <td className="px-4 py-3">
                          <div className="h-3 bg-muted rounded w-40" />
                        </td>
                        <td className="px-4 py-3">
                          <div className="h-3 bg-muted rounded w-20" />
                        </td>
                        <td className="px-4 py-3">
                          <div className="h-3 bg-muted rounded w-16" />
                        </td>
                        <td className="px-4 py-3" />
                      </tr>
                    ))
                  : rows.map((item) => (
                      <tr
                        key={item.id}
                        className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors"
                      >
                        <td className="px-4 py-3 text-foreground">{item.skill_name}</td>
                        <td className="px-4 py-3 text-muted-foreground">
                          {item.default_duration_minutes != null
                            ? `${item.default_duration_minutes} min`
                            : "—"}
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={cn(
                              "rounded-full px-2.5 py-0.5 text-xs font-medium",
                              item.is_active
                                ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                                : "bg-muted text-muted-foreground",
                            )}
                          >
                            {item.is_active ? "Active" : "Inactive"}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex items-center justify-end gap-1">
                            <PermissionGate appId="facility" action="manage_config">
                              <button
                                onClick={() => openEdit(item)}
                                aria-label={`Edit ${item.skill_name}`}
                                title="Edit"
                                className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors"
                              >
                                <Pencil className="size-3.5" />
                              </button>
                            </PermissionGate>
                            <PermissionGate appId="facility" action="delete_config">
                              <button
                                onClick={() => {
                                  setDeleteError(null);
                                  setDeleteTarget(item);
                                }}
                                aria-label={`Delete ${item.skill_name}`}
                                title="Delete"
                                className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-destructive hover:bg-destructive/5 transition-colors"
                              >
                                <Trash2 className="size-3.5" />
                              </button>
                            </PermissionGate>
                          </div>
                        </td>
                      </tr>
                    ))}
              </tbody>
            </table>
          </div>
          {!loading && taskTypes.length === 0 && (
            <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
              <p className="text-sm font-semibold text-foreground">No task types found</p>
              <p className="text-xs text-muted-foreground">
                {filters.q
                  ? `Nothing matches “${filters.q}”.`
                  : "Pick a training skill and give it a default duration to get started."}
              </p>
            </div>
          )}
          {!loading && (
            <ClientPager
              page={page}
              pageSize={PAGE_SIZE}
              total={sorted.length}
              onPage={(next) => setFilters({ page: next })}
            />
          )}
        </div>
      </div>

      <Modal
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={editing === "new" ? "New Task Type" : "Edit Task Type"}
      >
        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          {formError && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {formError}
            </div>
          )}

          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">
              Training Skill
              {!skillLocked && <span className="text-destructive ml-0.5">*</span>}
            </label>
            {!skillLocked ? (
              <SearchableSelect
                value={skillId}
                onChange={(v) => {
                  setSkillId(v);
                  setFieldErrors((prev) => clearField(prev, "skill_id"));
                }}
                options={availableSkills.map((s) => ({ value: s.id, label: s.name }))}
                placeholder="Select a training skill"
              />
            ) : (
              <>
                <p className="rounded-lg border border-border bg-muted/30 px-3 py-2 text-sm text-muted-foreground">
                  {editing?.skill_name}
                </p>
                <p className="text-xs text-muted-foreground">
                  The skill can&apos;t be changed once a task type is in use — existing tasks and
                  calendar events take their name from it. Create a new task type for a
                  different skill instead.
                </p>
              </>
            )}
            {fieldErrors.skill_id && <p className="text-xs text-destructive">{fieldErrors.skill_id}</p>}
            {editing === "new" && availableSkills.length === 0 && (
              <p className="text-xs text-muted-foreground">
                Every training skill already has a task type. Add a new skill in HR / Training
                Setup first.
              </p>
            )}
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">
              Default Duration (minutes)
            </label>
            <input
              type="number"
              step="1"
              min="1"
              max={FACILITY_LIMITS.minutes}
              value={duration}
              onChange={(e) => {
                setDuration(e.target.value);
                setFieldErrors((prev) => clearField(prev, "default_duration_minutes"));
              }}
              aria-invalid={!!(durationError ?? fieldErrors.default_duration_minutes)}
              className={cn(
                "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary",
                (durationError ?? fieldErrors.default_duration_minutes) && "border-destructive",
              )}
            />
            {(durationError ?? fieldErrors.default_duration_minutes) && (
              <p className="text-xs text-destructive">{durationError ?? fieldErrors.default_duration_minutes}</p>
            )}
          </div>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditing(null)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </form>
      </Modal>

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title="Delete Task Type">
        <p className="text-sm text-muted-foreground">
          Are you sure you want to delete the task type for{" "}
          <strong>{deleteTarget?.skill_name}</strong>? This action cannot be undone and does not
          remove the skill itself. If it has been used elsewhere, deactivate it instead.
        </p>
        {deleteError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {deleteError}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setDeleteTarget(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={() => deleteTarget && doDelete(deleteTarget.id)}
            disabled={deleting}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {deleting && <Loader2 className="size-3.5 animate-spin" />}
            Delete
          </button>
        </div>
      </Modal>
    </div>
  );
}
