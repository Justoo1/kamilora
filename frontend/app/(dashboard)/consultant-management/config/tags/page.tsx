"use client";

import { Suspense, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Pencil, Trash2, Loader2, AlertCircle, Search } from "lucide-react";

import {
  CONSULTANT_LIMITS,
  getConsultantTags,
  createConsultantTag,
  updateConsultantTag,
  deleteConsultantTag,
  type TagResponse,
} from "@/lib/consultant-management";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useDebouncedValue } from "@/lib/use-list-state";
import { useUrlFilters } from "@/lib/use-url-filters";
import { SortHeader } from "@/components/shared/SortHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { cn } from "@/lib/utils";

const PRESET_COLORS = [
  "#ef4444", "#f97316", "#f59e0b", "#22c55e",
  "#14b8a6", "#3b82f6", "#8b5cf6", "#ec4899",
];

export default function ConsultantTagsPage() {
  return (
    <PermissionGate appId="consultant_tags" action="read" fallback={<AccessDenied />}>
      <Suspense>
        <ConsultantTagsPageContent />
      </Suspense>
    </PermissionGate>
  );
}

// Search + sort live in the URL like every other list (CB-16). The API returns
// the whole (small) tag list, so headings sort it client-side.
const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir };

const TAG_SORT_ACCESSORS = {
  name: (t: TagResponse) => t.name,
  consultant_count: (t: TagResponse) => t.consultant_count,
};

function ConsultantTagsPageContent() {
  const qc = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const search = useDebouncedValue(filters.q.trim());
  const sortState = { sort: filters.sort, dir: filters.dir === "desc" ? "desc" : "asc" } as const;
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [editing, setEditing] = useState<TagResponse | null>(null);
  const [name, setName] = useState("");
  const [color, setColor] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<TagResponse | null>(null);

  const { data: rawTags = [], isLoading: loading, error } = useQuery({
    queryKey: [...queryKeys.consultantManagement.tags(), "list", { q: search || null }],
    queryFn: () => getConsultantTags({ q: search || undefined }),
  });
  const tags = sortRows(rawTags, sortState, TAG_SORT_ACCESSORS);

  function handleSort(field: string) {
    setFilters(nextSort(sortState, field));
  }

  const {
    mutate: save,
    isPending: saving,
    error: saveError,
    reset: resetSave,
  } = useMutation({
    mutationFn: () =>
      editing
        ? updateConsultantTag(editing.id, { name: name.trim(), color })
        : createConsultantTag({ name: name.trim(), color }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.consultantManagement.tags() });
      toast("Saved");
      closeForm();
    },
    onError: (err) => setFieldErrors(fieldErrorsFrom(err)),
  });
  const saveFormError = saveError ? formErrorFrom(saveError) : null;

  const {
    mutate: remove,
    isPending: deleting,
    error: deleteError,
    reset: resetDelete,
  } = useMutation({
    mutationFn: (id: string) => deleteConsultantTag(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.consultantManagement.tags() });
      // Consultants showing the tag refresh too.
      qc.invalidateQueries({ queryKey: queryKeys.consultantManagement.consultants.all() });
      setDeleteTarget(null);
    },
  });

  // Every open starts clean — no error or value left over from last time (CB-20).
  function openCreate() {
    resetSave();
    setFieldErrors({});
    setEditing(null);
    setName("");
    setColor(null);
    setShowForm(true);
  }

  function openEdit(tag: TagResponse) {
    resetSave();
    setFieldErrors({});
    setEditing(tag);
    setName(tag.name);
    setColor(tag.color ?? null);
    setShowForm(true);
  }

  function closeForm() {
    resetSave();
    setFieldErrors({});
    setShowForm(false);
    setEditing(null);
    setName("");
    setColor(null);
  }

  function handleSave() {
    if (!name.trim()) {
      setFieldErrors({ name: "Name is required." });
      return;
    }
    save();
  }

  const unchanged = !!editing && name.trim() === editing.name && (color ?? null) === (editing.color ?? null);

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Consultant Management / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Tags</h1>
        </div>
        <PermissionGate appId="consultant_tags" action="create">
          <button
            onClick={openCreate}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New Tag
          </button>
        </PermissionGate>
      </div>

      <div className="flex-1 overflow-auto px-4 py-4">
        <div className="relative mb-4 max-w-sm">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="search"
            aria-label="Search tags"
            placeholder="Search tags…"
            maxLength={CONSULTANT_LIMITS.tagName}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value })}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>

        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive mb-4">
            <AlertCircle className="size-4 shrink-0" />
            {error.message}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th
                  aria-sort={ariaSort("name", sortState)}
                  className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide"
                >
                  <SortHeader field="name" state={sortState} onSort={handleSort}>
                    Name
                  </SortHeader>
                </th>
                <th
                  aria-sort={ariaSort("consultant_count", sortState)}
                  className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide"
                >
                  <SortHeader field="consultant_count" state={sortState} onSort={handleSort}>
                    Consultants
                  </SortHeader>
                </th>
                <th className="px-4 py-2.5">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={3} className="px-4 py-8 text-center text-muted-foreground text-sm">
                    Loading…
                  </td>
                </tr>
              ) : tags.length === 0 ? (
                <tr>
                  <td colSpan={3} className="px-4 py-12 text-center text-muted-foreground text-sm">
                    {search ? "No tags match this search." : "No tags yet."}
                  </td>
                </tr>
              ) : (
                tags.map((tag) => (
                  <tr key={tag.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3">
                      <span
                        style={tag.color ? { borderColor: tag.color + "40", color: tag.color } : undefined}
                        className="inline-flex max-w-[320px] items-center rounded-full border border-border px-2.5 py-0.5 text-xs font-medium"
                        title={tag.name}
                      >
                        <span className="truncate">{tag.name}</span>
                      </span>
                    </td>
                    <td className="px-4 py-3 text-sm text-muted-foreground">
                      {tag.consultant_count}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-1">
                        <PermissionGate appId="consultant_tags" action="update">
                          <button
                            onClick={() => openEdit(tag)}
                            aria-label={`Edit tag ${tag.name}`}
                            title="Edit"
                            className="flex items-center justify-center size-7 rounded-md hover:bg-muted/50 transition-colors text-muted-foreground"
                          >
                            <Pencil className="size-3.5" />
                          </button>
                        </PermissionGate>
                        <PermissionGate appId="consultant_tags" action="delete">
                          <button
                            onClick={() => {
                              resetDelete();
                              setDeleteTarget(tag);
                            }}
                            aria-label={`Delete tag ${tag.name}`}
                            title="Delete"
                            className="flex items-center justify-center size-7 rounded-md hover:bg-destructive/10 transition-colors text-destructive"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </PermissionGate>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <Modal open={showForm} onClose={closeForm} title={editing ? "Edit Tag" : "New Tag"}>
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <label htmlFor="tag-name" className="text-xs font-medium text-muted-foreground">
              Name<span className="text-destructive ml-0.5">*</span>
            </label>
            <input
              id="tag-name"
              value={name}
              maxLength={CONSULTANT_LIMITS.tagName}
              aria-invalid={!!fieldErrors.name}
              onChange={(e) => {
                setName(e.target.value);
                setFieldErrors((errs) => clearField(errs, "name"));
              }}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            />
            {fieldErrors.name && <p className="text-xs text-destructive">{fieldErrors.name}</p>}
          </div>
          <div className="flex flex-col gap-2">
            <label className="text-xs font-medium text-muted-foreground">Color</label>
            <div className="flex items-center gap-2 flex-wrap">
              {PRESET_COLORS.map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setColor(color === c ? null : c)}
                  className={cn(
                    "size-6 rounded-full border-2 transition-transform hover:scale-110",
                    color === c ? "border-foreground scale-110" : "border-transparent",
                  )}
                  style={{ background: c }}
                  aria-label={c}
                />
              ))}
              {color && (
                <button
                  type="button"
                  onClick={() => setColor(null)}
                  className="text-xs text-muted-foreground hover:text-foreground underline"
                >
                  Clear
                </button>
              )}
            </div>
            {color && (
              <div className="flex items-center gap-2 mt-1">
                <span className="text-xs text-muted-foreground">Preview:</span>
                <span
                  className="inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium"
                  style={{ borderColor: color + "40", color }}
                >
                  {name || "Tag name"}
                </span>
              </div>
            )}
          </div>
          {(fieldErrors.color || saveFormError) && (
            <p className="text-xs text-destructive">{fieldErrors.color ?? saveFormError}</p>
          )}
          <div className="flex justify-end gap-2 pt-1">
            <button
              onClick={closeForm}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={handleSave}
              disabled={saving || unchanged}
              title={unchanged ? "Nothing has changed yet" : undefined}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </div>
      </Modal>

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title="Delete Tag">
        <p className="text-sm text-muted-foreground">
          Delete tag <strong>{deleteTarget?.name}</strong>?
          {deleteTarget && deleteTarget.consultant_count > 0 && (
            <>
              {" "}It will be removed from {deleteTarget.consultant_count}{" "}
              {deleteTarget.consultant_count === 1 ? "consultant" : "consultants"}.
            </>
          )}{" "}
          This cannot be undone.
        </p>
        {deleteError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {formErrorFrom(deleteError, "Failed to delete.")}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setDeleteTarget(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={() => deleteTarget && remove(deleteTarget.id)}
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
