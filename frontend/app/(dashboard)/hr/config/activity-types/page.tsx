"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { useState, useEffect, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, Plus, Pencil, Trash2, AlertCircle, Loader2, Zap } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import {
  getActivityTypes,
  createActivityType,
  updateActivityType,
  deleteActivityType,
  fetchAllPages,
  bulkDeleteEach,
  type ActivityType,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";
import { SortHeader } from "@/components/shared/SortHeader";
import { useUrlFilters } from "@/lib/use-url-filters";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import {
  BulkDeleteControl,
  ListPager,
  RowCheckbox,
  SelectAllCheckbox,
  pageSlice,
} from "@/components/hr/ListKit";

/** Matches the name column (String(255)). */
const NAME_MAX = 255;

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir, page: 1 };

// ── Activity Type Modal ───────────────────────────────────────────────────────

function ActivityTypeModal({
  open,
  onClose,
  initial,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  initial?: ActivityType | null;
  onSaved: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [icon, setIcon] = useState(initial?.icon ?? "");
  const [defaultNote, setDefaultNote] = useState(initial?.default_note ?? "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  useEffect(() => {
    if (open) {
      setFieldErrors({});
      setName(initial?.name ?? "");
      setIcon(initial?.icon ?? "");
      setDefaultNote(initial?.default_note ?? "");
      setError(null);
    }
  }, [open, initial]);

  async function handleSubmit() {
    if (!name.trim()) { setFieldErrors({ name: "Name is required." }); return; }
    setSubmitting(true);
    setError(null);
    setFieldErrors({});
    try {
      await (initial
        ? updateActivityType(initial.id, {
            name: name.trim(),
            icon: icon.trim() || null,
            default_note: defaultNote.trim() || null,
          })
        : createActivityType({
            name: name.trim(),
            icon: icon.trim() || null,
            default_note: defaultNote.trim() || null,
          }));
      toast("Saved");
      onSaved();
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setError(formErrorFrom(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={initial ? "Edit Activity Type" : "New Activity Type"}>
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">
            Name <span className="text-destructive">*</span>
          </label>
          <Input
            value={name}
            onChange={(e) => { setName(e.target.value); setFieldErrors((f) => clearField(f, "name")); }}
            placeholder="e.g. Phone Call"
            disabled={submitting}
            maxLength={NAME_MAX}
            aria-invalid={!!fieldErrors.name}
            autoFocus
          />
          {fieldErrors.name && <p className="text-[11px] text-destructive">{fieldErrors.name}</p>}
        </div>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">Icon</label>
          <Input
            value={icon}
            onChange={(e) => { setIcon(e.target.value); setFieldErrors((f) => clearField(f, "icon")); }}
            placeholder="e.g. phone, email, meeting"
            disabled={submitting}
            maxLength={64}
          />
          {fieldErrors.icon && <p className="text-[11px] text-destructive">{fieldErrors.icon}</p>}
          <p className="text-[11px] text-muted-foreground">A short identifier for the icon (used by integrations).</p>
        </div>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">Default Note</label>
          <Input
            value={defaultNote}
            onChange={(e) => setDefaultNote(e.target.value)}
            placeholder="Optional default note template"
            disabled={submitting}
          />
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={onClose} disabled={submitting}>Cancel</Button>
          <Button size="sm" onClick={handleSubmit} disabled={submitting}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            {initial ? "Save Changes" : "Create"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ── Delete Confirm Modal ──────────────────────────────────────────────────────

function DeleteModal({
  open,
  onClose,
  item,
  onDeleted,
}: {
  open: boolean;
  onClose: () => void;
  item: ActivityType | null;
  onDeleted: () => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { if (open) setError(null); }, [open]);

  async function handleDelete() {
    if (!item) return;
    setDeleting(true);
    try {
      await deleteActivityType(item.id);
      onDeleted();
    } catch (err) {
      setError(formErrorFrom(err, "Couldn't delete. Please try again."));
    } finally {
      setDeleting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Delete Activity Type">
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <p className="text-sm text-muted-foreground">
          Delete <span className="font-semibold text-foreground">{item?.name}</span>? This cannot be undone.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={deleting}>Cancel</Button>
          <Button
            size="sm"
            className="bg-destructive hover:bg-destructive/90"
            onClick={handleDelete}
            disabled={deleting}
          >
            {deleting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            Delete
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ── Skeleton ──────────────────────────────────────────────────────────────────

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3"><div className="h-3.5 bg-muted rounded w-40" /></td>
      <td className="px-4 py-3"><div className="h-3.5 bg-muted rounded w-20" /></td>
      <td className="px-4 py-3"><div className="h-3.5 bg-muted rounded w-56" /></td>
      <td className="px-4 py-3"><div className="h-7 bg-muted rounded w-16 ml-auto" /></td>
    </tr>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function ActivityTypesPage() {
  return (
    <PermissionGate appId="hr_configuration" action="read" fallback={<AccessDenied />}>
      <ActivityTypesPageContent />
    </PermissionGate>
  );
}

function ActivityTypesPageContent() {
  const { canCreate, canDelete } = useAppPermissions("hr_configuration");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const qc = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const search = filters.q;
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });

  const [showCreate, setShowCreate] = useState(false);
  const [editTarget, setEditTarget] = useState<ActivityType | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ActivityType | null>(null);

  const { data: activityTypes = [], isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.hr.activityTypes(),
    queryFn: () => fetchAllPages((p) => getActivityTypes({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const error = queryError ? (queryError instanceof Error ? queryError.message : "Failed to load activity types.") : null;

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const matched = q
      ? activityTypes.filter(
          (a) =>
            a.name.toLowerCase().includes(q) ||
            (a.default_note ?? "").toLowerCase().includes(q),
        )
      : activityTypes;
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, {
      name: (a: ActivityType) => a.name,
      icon: (a: ActivityType) => a.icon,
      default_note: (a: ActivityType) => a.default_note,
    });
  }, [activityTypes, search, filters.sort, filters.dir]);

  // Paged on the client — the API returns these small config lists whole.
  const paged = pageSlice(filtered, filters.page);
  const pageIds = paged.rows.map((r) => r.id);

  function handleSaved() {
    qc.invalidateQueries({ queryKey: queryKeys.hr.activityTypes() });
    setShowCreate(false);
    setEditTarget(null);
  }

  function handleDeleted() {
    qc.invalidateQueries({ queryKey: queryKeys.hr.activityTypes() });
    setDeleteTarget(null);
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Configuration</span>
          <span>/</span>
          <span>Activity Types</span>
        </div>
        {canCreate && (
          <Button size="sm" className="h-8 gap-1.5 text-xs" onClick={() => setShowCreate(true)}>
            <Plus className="size-3.5" />
            New Activity Type
          </Button>
        )}
      </div>

      <div className="flex-1 overflow-auto px-6 py-5">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-5 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        <div className="flex items-center justify-between gap-4 mb-4">
          <div className="relative max-w-xs w-full">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              value={search}
              onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
              placeholder="Search activity types…"
              className="pl-8 h-8 text-xs"
            />
          </div>
          <div className="flex items-center gap-3">
          <BulkDeleteControl
            appId="hr_configuration"
            selectedCount={selected.size}
            noun={"activity types"}
            onDelete={() => bulkDeleteEach([...selected], deleteActivityType)}
            onDone={(outcome) => {
              setSelected(new Set(outcome.failed.map((f) => f.id)));
              qc.invalidateQueries({ queryKey: queryKeys.hr.activityTypes() });
              if (outcome.deleted.length > 0) toast(`${outcome.deleted.length} deleted`);
            }}
          />
          {!loading && (
            <p className="text-xs text-muted-foreground shrink-0">
              {filtered.length} of {activityTypes.length}
            </p>
          )}
          </div>
        </div>

        <div className="rounded-xl border border-border overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/40">
                {canDelete && (
                  <th className="w-8 px-4 py-2.5">
                    <SelectAllCheckbox ids={pageIds} selected={selected} onChange={setSelected} />
                  </th>
                )}
                <th aria-sort={ariaSort("name", sortState)} className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground">
                  <SortHeader field="name" state={sortState} onSort={onSort}>Name</SortHeader>
                </th>
                <th aria-sort={ariaSort("icon", sortState)} className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground">
                  <SortHeader field="icon" state={sortState} onSort={onSort}>Icon</SortHeader>
                </th>
                <th aria-sort={ariaSort("default_note", sortState)} className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground">
                  <SortHeader field="default_note" state={sortState} onSort={onSort}>Default Note</SortHeader>
                </th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {loading
                ? Array.from({ length: 6 }).map((_, i) => <SkeletonRow key={i} />)
                : paged.rows.map((at) => (
                    <tr
                      key={at.id}
                      className="border-b border-border last:border-0 hover:bg-muted/30 transition-colors"
                    >
                      {canDelete && (
                        <td className="px-4 py-3">
                          <RowCheckbox id={at.id} label={at.name} selected={selected} onChange={setSelected} />
                        </td>
                      )}
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          <div className="flex items-center justify-center size-7 rounded-lg bg-primary/10 shrink-0">
                            <Zap className="size-3.5 text-primary" />
                          </div>
                          <p className="font-medium text-foreground">{at.name}</p>
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs text-muted-foreground font-mono">
                        {at.icon ?? <span className="text-muted-foreground/40">—</span>}
                      </td>
                      <td className="px-4 py-3 text-xs text-muted-foreground max-w-xs truncate">
                        {at.default_note ?? <span className="text-muted-foreground/40">—</span>}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          <Button
                            variant="ghost" size="sm" className="h-7 w-7 p-0"
                            onClick={() => setEditTarget(at)} title="Edit" aria-label={`Edit ${at.name}`}
                          >
                            <Pencil className="size-3.5" />
                          </Button>
                          <Button
                            variant="ghost" size="sm"
                            className="h-7 w-7 p-0 hover:text-destructive hover:bg-destructive/5"
                            onClick={() => setDeleteTarget(at)} title="Delete" aria-label={`Delete ${at.name}`}
                          >
                            <Trash2 className="size-3.5" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))
              }
            </tbody>
          </table>

          {!loading && filtered.length === 0 && (
            <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
              <Zap className="size-10 text-primary/20" />
              <p className="text-sm font-medium text-foreground">
                {search ? `No results for "${search}"` : "No activity types yet."}
              </p>
            </div>
          )}
        </div>
        {!loading && (
          <ListPager page={paged.page} total={paged.total} onPage={(p) => setFilters({ page: p })} />
        )}
      </div>

      <ActivityTypeModal
        open={showCreate || editTarget !== null}
        onClose={() => { setShowCreate(false); setEditTarget(null); }}
        initial={editTarget}
        onSaved={handleSaved}
      />
      <DeleteModal
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        item={deleteTarget}
        onDeleted={handleDeleted}
      />
    </div>
  );
}
