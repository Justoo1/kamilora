"use client";

/**
 * Assessment types ("Class test", "Project", "End of term exam"), edited in
 * place like periods. Each type counts towards either the class score or
 * the exam score, which is how a subject's result is split. A type used by
 * assessments can't be deleted (mark it inactive instead); the API's
 * messages land under the field they name.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  ErpInput,
  ErpSelect,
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
import {
  COMPONENTS,
  COMPONENT_LABELS,
  EXM_LIMITS,
  createAssessmentType,
  deleteAssessmentType,
  listAssessmentTypes,
  updateAssessmentType,
  type AssessmentType,
  type AssessmentTypeInput,
  type Component,
} from "@/lib/exams";
import { nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir };
const MAX_ORDER = 9999;

interface Draft {
  id: string | null; // null = new row
  name: string;
  component: Component;
  sequence: string;
  is_active: boolean;
}

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

const usedLabel = (n: number) => `${n} assessment${n === 1 ? "" : "s"}`;

function toInput(d: Draft): AssessmentTypeInput {
  return {
    name: d.name.trim(),
    component: d.component,
    sequence: Number(d.sequence),
    is_active: d.is_active,
  };
}

function AssessmentTypeInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("exams").has("configure");

  const [draft, setDraft] = useState<Draft | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [rowError, setRowError] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<AssessmentType | null>(null);

  const { data: types, error } = useQuery({
    queryKey: queryKeys.exams.assessmentTypes(true),
    queryFn: () => listAssessmentTypes(true),
  });

  const sortState = { sort: filters.sort, dir: filters.dir };
  const rows = useMemo(() => {
    const q = filters.q.trim().toLowerCase();
    const matched = (types ?? []).filter((t) => !q || t.name.toLowerCase().includes(q));
    if (!filters.sort) return matched; // the API's order
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, {
      sequence: (t) => t.sequence,
      name: (t) => t.name,
      component: (t) => COMPONENT_LABELS[t.component],
      is_active: (t) => t.is_active,
      assessment_count: (t) => t.assessment_count,
    });
  }, [types, filters.q, filters.sort, filters.dir]);

  const original = draft?.id ? types?.find((t) => t.id === draft.id) : undefined;
  const dirty = draft
    ? draft.id === null
      ? Boolean(draft.name.trim())
      : !!original &&
        (draft.name.trim() !== original.name ||
          draft.component !== original.component ||
          draft.sequence !== String(original.sequence) ||
          draft.is_active !== original.is_active)
    : false;

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["exams", "assessment-types"] });
    queryClient.invalidateQueries({ queryKey: queryKeys.exams.assessments.all() });
  };

  const closeEditor = () => {
    setDraft(null);
    setErrors({});
    setRowError(null);
  };

  const saveMutation = useMutation({
    mutationFn: (d: Draft) =>
      d.id ? updateAssessmentType(d.id, toInput(d)) : createAssessmentType(toInput(d)),
    onSuccess: () => {
      closeEditor();
      invalidate();
      toast("Saved");
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setRowError(formErrorFrom(err, "Couldn't save the assessment type."));
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteAssessmentType(id),
    onSuccess: () => {
      setToDelete(null);
      invalidate();
      toast("Deleted");
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !saveMutation.isPending);

  const startEdit = (type: AssessmentType | null) =>
    guard(() => {
      setErrors({});
      setRowError(null);
      if (type) {
        setDraft({
          id: type.id,
          name: type.name,
          component: type.component,
          sequence: String(type.sequence),
          is_active: type.is_active,
        });
        return;
      }
      const highest = Math.max(0, ...(types ?? []).map((t) => t.sequence));
      setDraft({
        id: null,
        name: "",
        component: "class_score",
        sequence: String(Math.min(highest + 10, MAX_ORDER)),
        is_active: true,
      });
    });

  const save = () => {
    if (!draft) return;
    const next: FieldErrors = {};
    if (!draft.name.trim()) next.name = "Name is required.";
    const n = Number(draft.sequence);
    if (!draft.sequence.trim() || !Number.isInteger(n)) next.sequence = "Order must be a whole number.";
    else if (n < 0) next.sequence = "Order can't be negative.";
    else if (n > MAX_ORDER) next.sequence = `Order must be ${MAX_ORDER} or less.`;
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

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") {
      e.preventDefault();
      save();
    }
    if (e.key === "Escape") guard(closeEditor);
  };

  const editorRow = (key: string) =>
    draft && (
      <Tr key={key} highlight>
        <Td>
          <ErpInput
            aria-label="Order"
            type="number"
            min={0}
            max={MAX_ORDER}
            step={1}
            className="w-24"
            value={draft.sequence}
            onChange={(e) => patch({ sequence: e.target.value }, "sequence")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.sequence} />
        </Td>
        <Td>
          <ErpInput
            aria-label="Type name"
            value={draft.name}
            maxLength={EXM_LIMITS.typeName}
            autoFocus
            placeholder="Class test"
            onChange={(e) => patch({ name: e.target.value }, "name")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.name} />
          {rowError && <p className="mt-1 text-xs text-destructive">{rowError}</p>}
        </Td>
        <Td>
          <ErpSelect
            aria-label="Counts towards"
            value={draft.component}
            onChange={(e) => patch({ component: e.target.value as Component }, "component")}
          >
            {COMPONENTS.map((c) => (
              <option key={c} value={c}>
                {COMPONENT_LABELS[c]}
              </option>
            ))}
          </ErpSelect>
          <FieldError message={errors.component} />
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
          <FieldError message={errors.is_active} />
        </Td>
        <Td align="right" className="tabular-nums pt-4">{original?.assessment_count ?? 0}</Td>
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
        title="Assessment types"
        crumbs={[{ label: "Exams", href: "/exams" }]}
        actions={
          canConfigure ? (
            <PrimaryButton
              onClick={() => startEdit(null)}
              disabled={draft?.id === null}
              title={draft?.id === null ? "Finish the new type first" : undefined}
            >
              New Type
            </PrimaryButton>
          ) : undefined
        }
        filters={
          <FilterInput
            type="search"
            placeholder="Search by name…"
            aria-label="Search assessment types"
            maxLength={EXM_LIMITS.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value })}
          />
        }
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the assessment types.")}
          </div>
        )}
        <p className="border-b border-border px-6 py-2.5 text-[13px] text-muted-foreground">
          Every assessment has a type. Its &quot;Counts towards&quot; says which part of a
          subject&apos;s result its marks go into: the class score or the exam score. An inactive
          type stays on the assessments that use it but can&apos;t be picked for new ones.
        </p>
        <ListTable
          minWidth="min-w-[820px]"
          head={
            <>
              <SortableTh field="sequence" state={sortState} onSort={onSort}>Order</SortableTh>
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <SortableTh field="component" state={sortState} onSort={onSort}>Counts towards</SortableTh>
              <SortableTh field="is_active" state={sortState} onSort={onSort}>Status</SortableTh>
              <SortableTh field="assessment_count" state={sortState} onSort={onSort} align="right">
                Assessments
              </SortableTh>
              <Th className="w-0"><span className="sr-only">Actions</span></Th>
            </>
          }
        >
          {draft?.id === null && editorRow("new")}
          {rows.map((type) =>
            draft?.id === type.id ? (
              editorRow(type.id)
            ) : (
              <Tr key={type.id}>
                <Td className="tabular-nums">{type.sequence}</Td>
                <Td className="max-w-[18rem] truncate" title={type.name}>{type.name}</Td>
                <Td>
                  <StatusPill tone={type.component === "exam" ? "info" : "neutral"}>
                    {COMPONENT_LABELS[type.component]}
                  </StatusPill>
                </Td>
                <Td>
                  {type.is_active ? (
                    <StatusPill tone="good">Active</StatusPill>
                  ) : (
                    <StatusPill tone="neutral">Inactive</StatusPill>
                  )}
                </Td>
                <Td align="right" className="tabular-nums">{type.assessment_count}</Td>
                <Td>
                  {canConfigure && (
                    <div className="flex items-center justify-end gap-1">
                      <button
                        type="button"
                        aria-label={`Edit ${type.name}`}
                        title="Edit"
                        onClick={() => startEdit(type)}
                        className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                      >
                        <Pencil className="size-3.5" />
                      </button>
                      <button
                        type="button"
                        aria-label={`Delete ${type.name}`}
                        title={
                          type.assessment_count > 0
                            ? `Used by ${usedLabel(type.assessment_count)}. Mark it inactive instead.`
                            : "Delete"
                        }
                        disabled={type.assessment_count > 0}
                        onClick={() => {
                          deleteMutation.reset();
                          setToDelete(type);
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
              <Td colSpan={6} align="center">
                <span className="text-muted-foreground">
                  {types === undefined && !error
                    ? "Loading assessment types…"
                    : filters.q
                      ? "No assessment type matches this search."
                      : "No assessment types yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={toDelete !== null}
        title={`Delete ${toDelete?.name ?? "assessment type"}?`}
        message="The type is removed for good. A type used by assessments can't be deleted; mark it inactive instead."
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => toDelete && deleteMutation.mutate(toDelete.id)}
        onCancel={() => setToDelete(null)}
      />
      {dialog}
    </>
  );
}

export function AssessmentTypeList() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <AssessmentTypeInner />
    </PermissionGate>
  );
}
