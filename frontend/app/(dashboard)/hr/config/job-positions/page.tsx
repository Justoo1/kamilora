"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { useState, useEffect, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, Plus, Pencil, Trash2, AlertCircle, Loader2, Briefcase } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import {
  getJobPositions,
  createJobPosition,
  updateJobPosition,
  deleteJobPosition,
  getDepartments,
  fetchAllPages,
  bulkDeleteEach,
  type JobPosition,
  type DepartmentListItem,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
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

/** Matches job_positions.name (String(255)). */
const NAME_MAX = 255;

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir, page: 1 };

const SORT_ACCESSORS = {
  name: (r: JobPosition) => r.name,
  department: (r: JobPosition) => r.department?.name,
  employee_count: (r: JobPosition) => r.employee_count,
};

// ── Job Position Modal ────────────────────────────────────────────────────────

function JobPositionModal({
  open,
  onClose,
  initial,
  departments,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  initial?: JobPosition | null;
  departments: DepartmentListItem[];
  onSaved: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [departmentId, setDepartmentId] = useState(initial?.department_id ?? "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // Sync when opening with different initial data
  useEffect(() => {
    if (open) {
      setName(initial?.name ?? "");
      setDescription(initial?.description ?? "");
      setDepartmentId(initial?.department_id ?? "");
      setError(null);
      setFieldErrors({});
    }
  }, [open, initial]);

  async function handleSubmit() {
    if (!name.trim()) { setFieldErrors({ name: "Name is required." }); return; }
    setSubmitting(true);
    setError(null);
    setFieldErrors({});
    try {
      const data = {
        name: name.trim(),
        description: description.trim() || null,
        department_id: departmentId || null,
      };
      await (initial
        ? updateJobPosition(initial.id, data)
        : createJobPosition(data));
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
    <Modal open={open} onClose={onClose} title={initial ? "Edit Job Position" : "New Job Position"}>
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
            placeholder="e.g. Senior Researcher"
            disabled={submitting}
            maxLength={NAME_MAX}
            aria-invalid={!!fieldErrors.name}
          />
          {fieldErrors.name && <p className="text-[11px] text-destructive">{fieldErrors.name}</p>}
        </div>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">Description</label>
          <Input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional"
            disabled={submitting}
          />
        </div>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">Department</label>
          <SearchableSelect
            value={departmentId}
            onChange={(v) => { setDepartmentId(v); setFieldErrors((f) => clearField(f, "department_id")); }}
            disabled={submitting}
            placeholder="— None —"
            options={[{ value: "", label: "—" }, ...departments.map((d) => ({ value: d.id, label: d.name }))]}
          />
          {fieldErrors.department_id && <p className="text-[11px] text-destructive">{fieldErrors.department_id}</p>}
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button size="sm" onClick={handleSubmit} disabled={submitting}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            {initial ? "Save Changes" : "Create"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ── Delete Confirm Modal ───────────────────────────────────────────────────────

function DeleteModal({
  open,
  onClose,
  item,
  onDeleted,
}: {
  open: boolean;
  onClose: () => void;
  item: JobPosition | null;
  onDeleted: () => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { if (open) setError(null); }, [open]);

  async function handleDelete() {
    if (!item) return;
    setDeleting(true);
    try {
      await deleteJobPosition(item.id);
      onDeleted();
    } catch (err) {
      setError(formErrorFrom(err, "Couldn't delete. Please try again."));
    } finally {
      setDeleting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Delete Job Position">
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
      <td className="px-4 py-3"><div className="h-3.5 bg-muted rounded w-28" /></td>
      <td className="px-4 py-3"><div className="h-3.5 bg-muted rounded w-8" /></td>
      <td className="px-4 py-3"><div className="h-7 bg-muted rounded w-16 ml-auto" /></td>
    </tr>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function JobPositionsPage() {
  return (
    <PermissionGate appId="hr_configuration" action="read" fallback={<AccessDenied />}>
      <JobPositionsPageContent />
    </PermissionGate>
  );
}

function JobPositionsPageContent() {
  const { canCreate, canDelete } = useAppPermissions("hr_configuration");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const qc = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const search = filters.q;
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });

  const [showCreate, setShowCreate] = useState(false);
  const [editTarget, setEditTarget] = useState<JobPosition | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<JobPosition | null>(null);

  const { data: positions = [], isLoading: positionsLoading, error: positionsError } = useQuery({
    queryKey: queryKeys.hr.jobPositions(),
    queryFn: () => fetchAllPages((p) => getJobPositions({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const { data: departments = [] } = useQuery<DepartmentListItem[]>({
    queryKey: queryKeys.hr.departments.all(),
    queryFn: () => fetchAllPages((p) => getDepartments({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const loading = positionsLoading;
  const error = positionsError ? (positionsError instanceof Error ? positionsError.message : "Failed to load job positions.") : null;

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const matched = q
      ? positions.filter(
          (p) =>
            p.name.toLowerCase().includes(q) ||
            (p.description ?? "").toLowerCase().includes(q) ||
            (p.department?.name ?? "").toLowerCase().includes(q),
        )
      : positions;
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, SORT_ACCESSORS);
  }, [positions, search, filters.sort, filters.dir]);

  // Paged on the client — the API returns these small config lists whole.
  const paged = pageSlice(filtered, filters.page);
  const pageIds = paged.rows.map((r) => r.id);

  function handleSaved() {
    qc.invalidateQueries({ queryKey: queryKeys.hr.jobPositions() });
    setShowCreate(false);
    setEditTarget(null);
  }

  function handleDeleted() {
    qc.invalidateQueries({ queryKey: queryKeys.hr.jobPositions() });
    setDeleteTarget(null);
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Configuration</span>
          <span>/</span>
          <span>Job Positions</span>
        </div>
        {canCreate && (
          <Button size="sm" className="h-8 gap-1.5 text-xs" onClick={() => setShowCreate(true)}>
            <Plus className="size-3.5" />
            New Job Position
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

        {/* Search + count */}
        <div className="flex items-center justify-between gap-4 mb-4">
          <div className="relative max-w-xs w-full">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              value={search}
              onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
              placeholder="Search positions…"
              className="pl-8 h-8 text-xs"
            />
          </div>
          <div className="flex items-center gap-3">
          <BulkDeleteControl
            appId="hr_configuration"
            selectedCount={selected.size}
            noun={"job positions"}
            onDelete={() => bulkDeleteEach([...selected], deleteJobPosition)}
            onDone={(outcome) => {
              setSelected(new Set(outcome.failed.map((f) => f.id)));
              qc.invalidateQueries({ queryKey: queryKeys.hr.jobPositions() });
              if (outcome.deleted.length > 0) toast(`${outcome.deleted.length} deleted`);
            }}
          />
          {!loading && (
            <p className="text-xs text-muted-foreground shrink-0">
              {filtered.length} of {positions.length}
            </p>
          )}
          </div>
        </div>

        {/* Table */}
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
                  <SortHeader field="name" state={sortState} onSort={onSort}>Position</SortHeader>
                </th>
                <th aria-sort={ariaSort("department", sortState)} className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground">
                  <SortHeader field="department" state={sortState} onSort={onSort}>Department</SortHeader>
                </th>
                <th aria-sort={ariaSort("employee_count", sortState)} className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground">
                  <SortHeader field="employee_count" state={sortState} onSort={onSort}>Employees</SortHeader>
                </th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {loading
                ? Array.from({ length: 6 }).map((_, i) => <SkeletonRow key={i} />)
                : paged.rows.map((pos) => (
                    <tr
                      key={pos.id}
                      className="border-b border-border last:border-0 hover:bg-muted/30 transition-colors"
                    >
                      {canDelete && (
                        <td className="px-4 py-3">
                          <RowCheckbox id={pos.id} label={pos.name} selected={selected} onChange={setSelected} />
                        </td>
                      )}
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          <div className="flex items-center justify-center size-7 rounded-lg bg-primary/10 shrink-0">
                            <Briefcase className="size-3.5 text-primary" />
                          </div>
                          <div>
                            <p className="font-medium text-foreground">{pos.name}</p>
                            {pos.description && (
                              <p className="text-[11px] text-muted-foreground truncate max-w-xs">{pos.description}</p>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">
                        {pos.department?.name ?? <span className="text-muted-foreground/50">—</span>}
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">{pos.employee_count}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-7 w-7 p-0"
                            onClick={() => setEditTarget(pos)}
                            title="Edit"
                            aria-label={`Edit ${pos.name}`}
                          >
                            <Pencil className="size-3.5" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            className={cn(
                              "h-7 w-7 p-0",
                              pos.employee_count > 0
                                ? "opacity-30 cursor-not-allowed"
                                : "hover:text-destructive hover:bg-destructive/5"
                            )}
                            onClick={() => pos.employee_count === 0 && setDeleteTarget(pos)}
                            title={pos.employee_count > 0 ? "Can't delete — employees are assigned to this position" : "Delete"}
                            aria-label={`Delete ${pos.name}`}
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
              <Briefcase className="size-10 text-primary/20" />
              <p className="text-sm font-medium text-foreground">
                {search ? `No results for "${search}"` : "No job positions yet."}
              </p>
            </div>
          )}
        </div>
        {!loading && (
          <ListPager page={paged.page} total={paged.total} onPage={(p) => setFilters({ page: p })} />
        )}
      </div>

      <JobPositionModal
        open={showCreate || editTarget !== null}
        onClose={() => { setShowCreate(false); setEditTarget(null); }}
        initial={editTarget}
        departments={departments}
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
