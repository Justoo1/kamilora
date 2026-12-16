"use client";

/**
 * Grade levels ("Primary 1", "JHS 2"), edited in place. The order number is
 * what promotion uses to find the next level up, so it is shown and sortable.
 * One row is edited at a time; a level used by a class can't be deleted
 * (mark it inactive instead), and the API's 409 says so in the dialog.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Trash2, Wand2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SetupPresetDialog } from "@/components/school/SetupPresetDialog";
import {
  ErpInput,
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import { nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import {
  MAX_LEN,
  createGradeLevel,
  deleteGradeLevel,
  fetchGradeLevels,
  updateGradeLevel,
  type GradeLevel,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir };

interface Draft {
  id: string | null; // null = new row
  name: string;
  sequence: string;
  is_active: boolean;
}

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

function GradeLevelInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("school").has("configure");

  const [draft, setDraft] = useState<Draft | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [rowError, setRowError] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<GradeLevel | null>(null);
  const [presetOpen, setPresetOpen] = useState(false);

  const { data: levels, error } = useQuery({
    queryKey: queryKeys.school.gradeLevels(true),
    queryFn: () => fetchGradeLevels(true),
  });

  const sortState = { sort: filters.sort, dir: filters.dir };
  const rows = useMemo(() => {
    const q = filters.q.trim().toLowerCase();
    const matched = (levels ?? []).filter((l) => !q || l.name.toLowerCase().includes(q));
    if (!filters.sort) return matched; // the API's order: by order number
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, {
      name: (l) => l.name,
      sequence: (l) => l.sequence,
      is_active: (l) => l.is_active,
      class_count: (l) => l.class_count,
    });
  }, [levels, filters.q, filters.sort, filters.dir]);

  const original = draft?.id ? levels?.find((l) => l.id === draft.id) : undefined;
  const dirty = draft
    ? draft.id === null
      ? Boolean(draft.name.trim())
      : !!original &&
        (draft.name.trim() !== original.name ||
          draft.sequence !== String(original.sequence) ||
          draft.is_active !== original.is_active)
    : false;

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["school", "grade-levels"] });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.dashboard() });
  };

  const closeEditor = () => {
    setDraft(null);
    setErrors({});
    setRowError(null);
  };

  const saveMutation = useMutation({
    mutationFn: (d: Draft) => {
      const body = { name: d.name.trim(), sequence: Number(d.sequence), is_active: d.is_active };
      return d.id ? updateGradeLevel(d.id, body) : createGradeLevel(body);
    },
    onSuccess: () => {
      closeEditor();
      invalidate();
      toast("Saved");
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setRowError(formErrorFrom(err, "Couldn't save the grade level."));
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteGradeLevel(id),
    onSuccess: () => {
      setToDelete(null);
      invalidate();
      toast("Deleted");
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !saveMutation.isPending);

  const startEdit = (level: GradeLevel | null) =>
    guard(() => {
      setErrors({});
      setRowError(null);
      if (level) {
        setDraft({
          id: level.id,
          name: level.name,
          sequence: String(level.sequence),
          is_active: level.is_active,
        });
      } else {
        const highest = Math.max(0, ...(levels ?? []).map((l) => l.sequence));
        setDraft({ id: null, name: "", sequence: String(highest + 10), is_active: true });
      }
    });

  const save = () => {
    if (!draft) return;
    const next: FieldErrors = {};
    if (!draft.name.trim()) next.name = "Name is required.";
    const n = Number(draft.sequence);
    if (!draft.sequence.trim() || !Number.isInteger(n)) next.sequence = "Order must be a whole number.";
    else if (n < 0 || n > 9999) next.sequence = "Order must be between 0 and 9999.";
    setErrors(next);
    setRowError(null);
    if (Object.keys(next).length) return;
    saveMutation.mutate(draft);
  };

  const onSort = (field: string) => setFilters(nextSort(sortState, field));
  const patch = (p: Partial<Draft>, field: string) => {
    setDraft((d) => (d ? { ...d, ...p } : d));
    setErrors((prev) => clearField(prev, field));
  };

  const editorRow = (key: string) =>
    draft && (
      <Tr key={key} highlight>
        <Td>
          <ErpInput
            aria-label="Grade level name"
            value={draft.name}
            maxLength={MAX_LEN.gradeName}
            autoFocus
            placeholder="Primary 1"
            onChange={(e) => patch({ name: e.target.value }, "name")}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                save();
              }
              if (e.key === "Escape") guard(closeEditor);
            }}
          />
          <FieldError message={errors.name} />
          {rowError && <p className="mt-1 text-xs text-destructive">{rowError}</p>}
        </Td>
        <Td>
          <ErpInput
            aria-label="Order"
            type="number"
            min={0}
            max={9999}
            step={1}
            className="w-24"
            value={draft.sequence}
            onChange={(e) => patch({ sequence: e.target.value }, "sequence")}
          />
          <FieldError message={errors.sequence} />
        </Td>
        <Td>
          <label className="flex items-center gap-2 pt-2 text-[13px]">
            <input
              type="checkbox"
              checked={draft.is_active}
              onChange={(e) => patch({ is_active: e.target.checked }, "is_active")}
              className="size-3.5"
            />
            Active
          </label>
        </Td>
        <Td align="right" className="tabular-nums pt-4">{original?.class_count ?? 0}</Td>
        <Td>
          <div className="flex items-center justify-end gap-2">
            <GhostButton onClick={() => guard(closeEditor)}>Cancel</GhostButton>
            <PrimaryButton
              onClick={save}
              disabled={saveMutation.isPending || (draft.id !== null && !dirty)}
              title={draft.id !== null && !dirty ? "Nothing has changed yet" : undefined}
            >
              {saveMutation.isPending ? "Saving…" : "Save"}
            </PrimaryButton>
          </div>
        </Td>
      </Tr>
    );

  return (
    <>
      <ListPage
        title="Grade Levels"
        crumbs={[{ label: "School", href: "/school" }]}
        actions={
          canConfigure ? (
            <div className="flex flex-wrap items-center gap-2">
              <GhostButton
                onClick={() => guard(() => {
                  closeEditor();
                  setPresetOpen(true);
                })}
                title="Add Ghana's grade levels (KG, Primary, JHS, SHS) for your school"
              >
                <Wand2 className="size-3.5" />
                Fill in for me
              </GhostButton>
              <PrimaryButton onClick={() => startEdit(null)} disabled={draft?.id === null}>
                New Grade Level
              </PrimaryButton>
            </div>
          ) : undefined
        }
        filters={
          <FilterInput
            type="search"
            placeholder="Search by name…"
            aria-label="Search grade levels"
            maxLength={MAX_LEN.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value })}
          />
        }
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the grade levels.")}
          </div>
        )}
        <p className="border-b border-border px-6 py-2.5 text-[13px] text-muted-foreground">
          The order number decides which level comes next when a class is promoted: the next
          active level with a higher number.
        </p>
        <ListTable
          minWidth="min-w-[720px]"
          head={
            <>
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <SortableTh field="sequence" state={sortState} onSort={onSort}>Order</SortableTh>
              <SortableTh field="is_active" state={sortState} onSort={onSort}>Status</SortableTh>
              <SortableTh field="class_count" state={sortState} onSort={onSort} align="right">
                Classes
              </SortableTh>
              <Th className="w-0"><span className="sr-only">Actions</span></Th>
            </>
          }
        >
          {draft?.id === null && editorRow("new")}
          {rows.map((level) =>
            draft?.id === level.id ? (
              editorRow(level.id)
            ) : (
              <Tr key={level.id}>
                <Td className="max-w-[18rem] truncate" title={level.name}>{level.name}</Td>
                <Td className="tabular-nums">{level.sequence}</Td>
                <Td>
                  {level.is_active ? (
                    <StatusPill tone="good">Active</StatusPill>
                  ) : (
                    <StatusPill tone="neutral">Inactive</StatusPill>
                  )}
                </Td>
                <Td align="right" className="tabular-nums">{level.class_count}</Td>
                <Td>
                  {canConfigure && (
                    <div className="flex items-center justify-end gap-1">
                      <button
                        type="button"
                        aria-label={`Edit ${level.name}`}
                        title="Edit"
                        onClick={() => startEdit(level)}
                        className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                      >
                        <Pencil className="size-3.5" />
                      </button>
                      <button
                        type="button"
                        aria-label={`Delete ${level.name}`}
                        title={
                          level.class_count > 0
                            ? `Used by ${level.class_count} class${level.class_count === 1 ? "" : "es"}. Mark it inactive instead.`
                            : "Delete"
                        }
                        disabled={level.class_count > 0}
                        onClick={() => {
                          deleteMutation.reset();
                          setToDelete(level);
                        }}
                        className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        <Trash2 className="size-3.5" />
                      </button>
                    </div>
                  )}
                </Td>
              </Tr>
            ),
          )}
          {rows.length === 0 && draft?.id !== null && (
            <Tr>
              <Td colSpan={5} align="center">
                <span className="text-muted-foreground">
                  {levels === undefined
                    ? "Loading grade levels…"
                    : filters.q
                      ? "No grade level matches this search."
                      : "No grade levels yet. Add them in order, lowest first."}
                </span>
                {levels?.length === 0 && !filters.q && canConfigure && (
                  <div className="mt-3 flex justify-center">
                    <PrimaryButton onClick={() => setPresetOpen(true)}>
                      <Wand2 className="size-3.5" />
                      Fill in the grade levels for me
                    </PrimaryButton>
                  </div>
                )}
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={toDelete !== null}
        title={`Delete ${toDelete?.name ?? "grade level"}?`}
        message="A grade level used by a class can't be deleted; mark it inactive instead."
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => toDelete && deleteMutation.mutate(toDelete.id)}
        onCancel={() => setToDelete(null)}
      />
      <SetupPresetDialog
        open={presetOpen}
        onClose={() => setPresetOpen(false)}
        kind="grade-levels"
        title="Fill in the grade levels"
        onDone={invalidate}
      />
      {dialog}
    </>
  );
}

export function GradeLevelList() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <GradeLevelInner />
    </PermissionGate>
  );
}
