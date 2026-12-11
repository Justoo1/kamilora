"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { useState, useEffect, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, Plus, Pencil, Trash2, AlertCircle, Loader2, MapPin } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import {
  getWorkLocations,
  createWorkLocation,
  updateWorkLocation,
  deleteWorkLocation,
  fetchAllPages,
  bulkDeleteEach,
  type WorkLocation,
  type WorkLocationType,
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

// ── Constants ─────────────────────────────────────────────────────────────────

const LOCATION_TYPE_LABELS: Record<WorkLocationType, string> = {
  office: "Office",
  remote: "Remote",
  hybrid: "Hybrid",
};

const LOCATION_TYPE_COLORS: Record<WorkLocationType, string> = {
  office:  "bg-blue-500/10 text-blue-700 border-blue-500/20",
  remote:  "bg-emerald-500/10 text-emerald-700 border-emerald-500/20",
  hybrid:  "bg-amber-500/10 text-amber-700 border-amber-500/20",
};

// ── Work Location Modal ───────────────────────────────────────────────────────

function WorkLocationModal({
  open,
  onClose,
  initial,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  initial?: WorkLocation | null;
  onSaved: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [locationType, setLocationType] = useState<WorkLocationType>(initial?.location_type ?? "office");
  const [address, setAddress] = useState(initial?.address ?? "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  useEffect(() => {
    if (open) {
      setFieldErrors({});
      setName(initial?.name ?? "");
      setLocationType(initial?.location_type ?? "office");
      setAddress(initial?.address ?? "");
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
        ? updateWorkLocation(initial.id, {
            name: name.trim(),
            location_type: locationType,
            address: address.trim() || null,
          })
        : createWorkLocation({
            name: name.trim(),
            location_type: locationType,
            address: address.trim() || null,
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
    <Modal open={open} onClose={onClose} title={initial ? "Edit Work Location" : "New Work Location"}>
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
            placeholder="e.g. Nairobi HQ"
            disabled={submitting}
            maxLength={NAME_MAX}
            aria-invalid={!!fieldErrors.name}
            autoFocus
          />
          {fieldErrors.name && <p className="text-[11px] text-destructive">{fieldErrors.name}</p>}
        </div>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">Type</label>
          <div className="flex gap-2">
            {(["office", "remote", "hybrid"] as WorkLocationType[]).map((t) => (
              <button
                key={t}
                type="button"
                disabled={submitting}
                onClick={() => setLocationType(t)}
                className={cn(
                  "flex-1 h-9 rounded-md border text-xs font-medium transition-colors",
                  locationType === t
                    ? "bg-primary border-primary text-white"
                    : "border-input text-muted-foreground hover:border-primary/50 hover:text-foreground",
                )}
              >
                {LOCATION_TYPE_LABELS[t]}
              </button>
            ))}
          </div>
        </div>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">Address</label>
          <Input
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            placeholder="Optional"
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
  item: WorkLocation | null;
  onDeleted: () => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { if (open) setError(null); }, [open]);

  async function handleDelete() {
    if (!item) return;
    setDeleting(true);
    try {
      await deleteWorkLocation(item.id);
      onDeleted();
    } catch (err) {
      setError(formErrorFrom(err, "Couldn't delete. Please try again."));
    } finally {
      setDeleting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Delete Work Location">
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
      <td className="px-4 py-3"><div className="h-5 bg-muted rounded-full w-16" /></td>
      <td className="px-4 py-3"><div className="h-3.5 bg-muted rounded w-48" /></td>
      <td className="px-4 py-3"><div className="h-7 bg-muted rounded w-16 ml-auto" /></td>
    </tr>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function WorkLocationsPage() {
  return (
    <PermissionGate appId="hr_configuration" action="read" fallback={<AccessDenied />}>
      <WorkLocationsPageContent />
    </PermissionGate>
  );
}

function WorkLocationsPageContent() {
  const { canCreate, canDelete } = useAppPermissions("hr_configuration");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const qc = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const search = filters.q;
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });

  const [showCreate, setShowCreate] = useState(false);
  const [editTarget, setEditTarget] = useState<WorkLocation | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<WorkLocation | null>(null);

  const { data: locations = [], isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.hr.workLocations(),
    queryFn: () => fetchAllPages((p) => getWorkLocations({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const error = queryError ? (queryError instanceof Error ? queryError.message : "Failed to load work locations.") : null;

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const matched = q
      ? locations.filter(
          (l) =>
            l.name.toLowerCase().includes(q) ||
            (l.address?.toLowerCase().includes(q) ?? false) ||
            LOCATION_TYPE_LABELS[l.location_type].toLowerCase().includes(q),
        )
      : locations;
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, {
      name: (l: WorkLocation) => l.name,
      location_type: (l: WorkLocation) => LOCATION_TYPE_LABELS[l.location_type],
      address: (l: WorkLocation) => l.address,
    });
  }, [locations, search, filters.sort, filters.dir]);

  // Paged on the client — the API returns these small config lists whole.
  const paged = pageSlice(filtered, filters.page);
  const pageIds = paged.rows.map((r) => r.id);

  function handleSaved() {
    qc.invalidateQueries({ queryKey: queryKeys.hr.workLocations() });
    setShowCreate(false);
    setEditTarget(null);
  }

  function handleDeleted() {
    qc.invalidateQueries({ queryKey: queryKeys.hr.workLocations() });
    setDeleteTarget(null);
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Configuration</span>
          <span>/</span>
          <span>Work Locations</span>
        </div>
        {canCreate && (
          <Button size="sm" className="h-8 gap-1.5 text-xs" onClick={() => setShowCreate(true)}>
            <Plus className="size-3.5" />
            New Location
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
              placeholder="Search locations…"
              className="pl-8 h-8 text-xs"
            />
          </div>
          <div className="flex items-center gap-3">
          <BulkDeleteControl
            appId="hr_configuration"
            selectedCount={selected.size}
            noun={"work locations"}
            onDelete={() => bulkDeleteEach([...selected], deleteWorkLocation)}
            onDone={(outcome) => {
              setSelected(new Set(outcome.failed.map((f) => f.id)));
              qc.invalidateQueries({ queryKey: queryKeys.hr.workLocations() });
              if (outcome.deleted.length > 0) toast(`${outcome.deleted.length} deleted`);
            }}
          />
          {!loading && (
            <p className="text-xs text-muted-foreground shrink-0">
              {filtered.length} of {locations.length}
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
                  <SortHeader field="name" state={sortState} onSort={onSort}>Location</SortHeader>
                </th>
                <th aria-sort={ariaSort("location_type", sortState)} className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground">
                  <SortHeader field="location_type" state={sortState} onSort={onSort}>Type</SortHeader>
                </th>
                <th aria-sort={ariaSort("address", sortState)} className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground">
                  <SortHeader field="address" state={sortState} onSort={onSort}>Address</SortHeader>
                </th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {loading
                ? Array.from({ length: 6 }).map((_, i) => <SkeletonRow key={i} />)
                : paged.rows.map((loc) => (
                    <tr
                      key={loc.id}
                      className="border-b border-border last:border-0 hover:bg-muted/30 transition-colors"
                    >
                      {canDelete && (
                        <td className="px-4 py-3">
                          <RowCheckbox id={loc.id} label={loc.name} selected={selected} onChange={setSelected} />
                        </td>
                      )}
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          <div className="flex items-center justify-center size-7 rounded-lg bg-primary/10 shrink-0">
                            <MapPin className="size-3.5 text-primary" />
                          </div>
                          <p className="font-medium text-foreground">{loc.name}</p>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <span className={cn(
                          "inline-flex items-center text-[11px] font-medium px-2 py-0.5 rounded-full border",
                          LOCATION_TYPE_COLORS[loc.location_type],
                        )}>
                          {LOCATION_TYPE_LABELS[loc.location_type]}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-xs text-muted-foreground">
                        {loc.address ?? <span className="text-muted-foreground/40">—</span>}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          <Button
                            variant="ghost" size="sm" className="h-7 w-7 p-0"
                            onClick={() => setEditTarget(loc)} title="Edit" aria-label={`Edit ${loc.name}`}
                          >
                            <Pencil className="size-3.5" />
                          </Button>
                          <Button
                            variant="ghost" size="sm"
                            className="h-7 w-7 p-0 hover:text-destructive hover:bg-destructive/5"
                            onClick={() => setDeleteTarget(loc)} title="Delete" aria-label={`Delete ${loc.name}`}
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
              <MapPin className="size-10 text-primary/20" />
              <p className="text-sm font-medium text-foreground">
                {search ? `No results for "${search}"` : "No work locations yet."}
              </p>
            </div>
          )}
        </div>
        {!loading && (
          <ListPager page={paged.page} total={paged.total} onPage={(p) => setFilters({ page: p })} />
        )}
      </div>

      <WorkLocationModal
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
