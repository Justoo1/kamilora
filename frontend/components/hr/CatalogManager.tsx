"use client";

import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Pencil, Plus, Search, Tag, Trash2 } from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { SortHeader } from "@/components/shared/SortHeader";
import { useAppPermissions } from "@/lib/use-app-permissions";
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
import { bulkDeleteEach, type TrainingCatalogItem } from "@/lib/hr";

/** Matches the `name` column (String(255)) and the API schema. */
const NAME_MAX = 255;

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir, page: 1 };

const SORT_ACCESSORS = {
  name: (r: TrainingCatalogItem) => r.name,
};

export interface CatalogManagerProps {
  /** Plural heading, e.g. "Training Skills". */
  title: string;
  /** Singular noun, e.g. "Skill" — used in modal titles and placeholders. */
  singular: string;
  queryKey: readonly unknown[];
  queryFn: () => Promise<TrainingCatalogItem[]>;
  create: (body: { name: string }) => Promise<TrainingCatalogItem>;
  update: (id: string, body: { name: string }) => Promise<TrainingCatalogItem>;
  remove: (id: string) => Promise<void>;
}

/**
 * Reusable list/CRUD page for a name-only training catalog, gated by
 * `hr_training_config`. Mirrors the HR job-titles configuration page.
 */
export function CatalogManager(props: CatalogManagerProps) {
  return (
    <PermissionGate appId="hr_training_config" action="read" fallback={<AccessDenied />}>
      <CatalogManagerContent {...props} />
    </PermissionGate>
  );
}

function CatalogModal({
  open,
  onClose,
  singular,
  initial,
  create,
  update,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  singular: string;
  initial: TrainingCatalogItem | null;
  create: CatalogManagerProps["create"];
  update: CatalogManagerProps["update"];
  onSaved: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  useEffect(() => {
    if (open) {
      setName(initial?.name ?? "");
      setError(null);
      setFieldErrors({});
    }
  }, [open, initial]);

  async function handleSubmit() {
    if (!name.trim()) {
      setFieldErrors({ name: "Name is required." });
      return;
    }
    setSubmitting(true);
    setError(null);
    setFieldErrors({});
    try {
      await (initial
        ? update(initial.id, { name: name.trim() })
        : create({ name: name.trim() }));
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
    <Modal
      open={open}
      onClose={onClose}
      title={initial ? `Edit ${singular}` : `New ${singular}`}
    >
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
            onChange={(e) => {
              setName(e.target.value);
              setFieldErrors((f) => clearField(f, "name"));
            }}
            placeholder={`e.g. ${singular} name`}
            disabled={submitting}
            maxLength={NAME_MAX}
            aria-invalid={!!fieldErrors.name}
            autoFocus
            onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
          />
          {fieldErrors.name && (
            <p className="text-[11px] text-destructive">{fieldErrors.name}</p>
          )}
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button size="sm" onClick={handleSubmit} disabled={submitting}>
            {submitting && <Loader2 className="mr-1.5 size-3.5 animate-spin" />}
            {initial ? "Save Changes" : "Create"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function DeleteModal({
  open,
  onClose,
  singular,
  item,
  remove,
  onDeleted,
}: {
  open: boolean;
  onClose: () => void;
  singular: string;
  item: TrainingCatalogItem | null;
  remove: CatalogManagerProps["remove"];
  onDeleted: () => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) setError(null);
  }, [open]);

  async function handleDelete() {
    if (!item) return;
    setDeleting(true);
    try {
      await remove(item.id);
      onDeleted();
    } catch (err) {
      setError(formErrorFrom(err, "Couldn't delete. Please try again."));
    } finally {
      setDeleting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={`Delete ${singular}`}>
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <p className="text-sm text-muted-foreground">
          Delete <span className="font-semibold text-foreground">{item?.name}</span>? This
          cannot be undone.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={deleting}>
            Cancel
          </Button>
          <Button
            size="sm"
            className="bg-destructive hover:bg-destructive/90"
            onClick={handleDelete}
            disabled={deleting}
          >
            {deleting && <Loader2 className="mr-1.5 size-3.5 animate-spin" />}
            Delete
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function CatalogManagerContent({
  title,
  singular,
  queryKey,
  queryFn,
  create,
  update,
  remove,
}: CatalogManagerProps) {
  const { canCreate, canDelete } = useAppPermissions("hr_training_config");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const qc = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const search = filters.q;
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });

  const [showCreate, setShowCreate] = useState(false);
  const [editTarget, setEditTarget] = useState<TrainingCatalogItem | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<TrainingCatalogItem | null>(null);

  const { data: items = [], isLoading: loading, error: queryError } = useQuery({
    queryKey,
    queryFn,
    staleTime: 5 * 60 * 1000,
  });

  const error = queryError ? (queryError instanceof Error ? queryError.message : "Failed to load.") : null;

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const matched = q ? items.filter((t) => t.name.toLowerCase().includes(q)) : items;
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, SORT_ACCESSORS);
  }, [items, search, filters.sort, filters.dir]);

  // Paged on the client — the API returns these small config lists whole.
  const paged = pageSlice(filtered, filters.page);
  const pageIds = paged.rows.map((r) => r.id);

  function handleSaved() {
    qc.invalidateQueries({ queryKey });
    setShowCreate(false);
    setEditTarget(null);
  }

  function handleDeleted() {
    qc.invalidateQueries({ queryKey });
    setDeleteTarget(null);
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-6 py-3">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="font-medium text-foreground">Training Setup</span>
          <span>/</span>
          <span>{title}</span>
        </div>
        {canCreate && (
          <Button
            size="sm"
            className="h-8 gap-1.5 text-xs"
            onClick={() => setShowCreate(true)}
          >
            <Plus className="size-3.5" />
            New {singular}
          </Button>
        )}
      </div>

      <div className="flex-1 overflow-auto px-6 py-5">
        {error && (
          <div className="mb-5 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        <div className="mb-4 flex items-center justify-between gap-4">
          <div className="relative w-full max-w-xs">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={search}
              onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
              placeholder={`Search ${title.toLowerCase()}…`}
              className="h-8 pl-8 text-xs"
            />
          </div>
          <div className="flex items-center gap-3">
          <BulkDeleteControl
            appId="hr_training_config"
            selectedCount={selected.size}
            noun={title.toLowerCase()}
            onDelete={() => bulkDeleteEach([...selected], remove)}
            onDone={(outcome) => {
              setSelected(new Set(outcome.failed.map((f) => f.id)));
              qc.invalidateQueries({ queryKey: queryKey });
              if (outcome.deleted.length > 0) toast(`${outcome.deleted.length} deleted`);
            }}
          />
          {!loading && (
            <p className="shrink-0 text-xs text-muted-foreground">
              {filtered.length} of {items.length}
            </p>
          )}
          </div>
        </div>

        <div className="overflow-hidden rounded-xl border border-border">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/40">
                {canDelete && (
                  <th className="w-8 px-4 py-2.5">
                    <SelectAllCheckbox ids={pageIds} selected={selected} onChange={setSelected} />
                  </th>
                )}
                <th
                  aria-sort={ariaSort("name", sortState)}
                  className="px-4 py-2.5 text-left text-xs font-semibold text-muted-foreground"
                >
                  <SortHeader field="name" state={sortState} onSort={onSort}>
                    Name
                  </SortHeader>
                </th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {loading ? (
                Array.from({ length: 6 }).map((_, i) => (
                  <tr key={i} className="animate-pulse border-b border-border">
                    <td className="px-4 py-3">
                      <div className="h-3.5 w-40 rounded bg-muted" />
                    </td>
                    <td className="px-4 py-3">
                      <div className="ml-auto h-7 w-16 rounded bg-muted" />
                    </td>
                  </tr>
                ))
              ) : (
                paged.rows.map((it) => (
                  <tr
                    key={it.id}
                    className="border-b border-border transition-colors last:border-0 hover:bg-muted/30"
                  >
                    {canDelete && (
                      <td className="px-4 py-3">
                        <RowCheckbox id={it.id} label={it.name} selected={selected} onChange={setSelected} />
                      </td>
                    )}
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2.5">
                        <div className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-primary/10">
                          <Tag className="size-3.5 text-primary" />
                        </div>
                        <p className="truncate font-medium text-foreground" title={it.name}>
                          {it.name}
                        </p>
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center justify-end gap-1.5">
                        <Button
                          variant="ghost"
                          size="sm"
                          className="size-7 p-0"
                          onClick={() => setEditTarget(it)}
                          title="Edit"
                          aria-label={`Edit ${it.name}`}
                        >
                          <Pencil className="size-3.5" />
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="size-7 p-0 hover:bg-destructive/5 hover:text-destructive"
                          onClick={() => setDeleteTarget(it)}
                          title="Delete"
                          aria-label={`Delete ${it.name}`}
                        >
                          <Trash2 className="size-3.5" />
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>

          {!loading && filtered.length === 0 && (
            <div className="flex flex-col items-center justify-center gap-2 py-16 text-center">
              <Tag className="size-10 text-primary/20" />
              <p className="text-sm font-medium text-foreground">
                {search ? `No results for "${search}"` : `No ${title.toLowerCase()} yet.`}
              </p>
            </div>
          )}
        </div>
        {!loading && (
          <ListPager page={paged.page} total={paged.total} onPage={(p) => setFilters({ page: p })} />
        )}
      </div>

      <CatalogModal
        open={showCreate || editTarget !== null}
        onClose={() => {
          setShowCreate(false);
          setEditTarget(null);
        }}
        singular={singular}
        initial={editTarget}
        create={create}
        update={update}
        onSaved={() => handleSaved()}
      />
      <DeleteModal
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        singular={singular}
        item={deleteTarget}
        remove={remove}
        onDeleted={() => handleDeleted()}
      />
    </div>
  );
}
