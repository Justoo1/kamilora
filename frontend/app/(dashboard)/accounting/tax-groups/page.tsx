"use client";

import { useState, useEffect, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Plus, Pencil, Trash2, Loader2 } from "lucide-react";
import {
  fetchTaxGroups,
  createTaxGroup,
  updateTaxGroup,
  deleteTaxGroup,
  type TaxGroupResponse,
} from "@/lib/accounting";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SortHeader } from "@/components/shared/SortHeader";
import { ListSearch } from "../components/ListSearch";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useAppPermissions } from "@/lib/use-app-permissions";

/** Mirror TaxGroupCreate (backend): name String(128), sequence 0..1,000,000. */
const NAME_MAX = 128;
const SEQUENCE_MAX = 1_000_000;

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir };

const SORT_ACCESSORS = {
  name: (g: TaxGroupResponse) => g.name,
  sequence: (g: TaxGroupResponse) => g.sequence,
};

/** Client-side mirror of the sequence rule — every message at once (CB-18). */
function sequenceError(value: string): string | null {
  if (value.trim() === "") return "Sequence is required.";
  const n = Number(value);
  if (!Number.isInteger(n)) return "Sequence must be a whole number.";
  if (n < 0) return "Sequence can't be negative.";
  if (n > SEQUENCE_MAX) return `Sequence must be ${SEQUENCE_MAX.toLocaleString("en-US")} or less.`;
  return null;
}

// ── Tax group form modal (create + edit) ────────────────────────────────────

function TaxGroupFormModal({
  open,
  group,
  onClose,
  onSuccess,
}: {
  open: boolean;
  group: TaxGroupResponse | null;
  onClose: () => void;
  onSuccess: (group: TaxGroupResponse) => void;
}) {
  const isEdit = !!group;
  const [name, setName] = useState("");
  const [sequence, setSequence] = useState("10");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // Reset every time the dialog opens (CB-20).
  useEffect(() => {
    if (!open) return;
    setError(null);
    setFieldErrors({});
    if (group) {
      setName(group.name);
      setSequence(String(group.sequence));
    } else {
      setName("");
      setSequence("10");
    }
  }, [open, group]);

  const dirty =
    !group || name.trim() !== group.name || sequence.trim() !== String(group.sequence);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const errs: FieldErrors = {};
    if (!name.trim()) errs.name = "Name is required.";
    const seqErr = sequenceError(sequence);
    if (seqErr) errs.sequence = seqErr;
    setFieldErrors(errs);
    setError(null);
    if (Object.keys(errs).length > 0) return;

    setSubmitting(true);
    const payload = { name: name.trim(), sequence: Number(sequence) };
    try {
      const result = isEdit
        ? await updateTaxGroup(group!.id, payload)
        : await createTaxGroup(payload);
      toast("Saved");
      onSuccess(result);
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setError(formErrorFrom(err, "Couldn't save the tax group. Please try again."));
    } finally {
      setSubmitting(false);
    }
  }

  const inputClass = "w-full rounded-lg border border-border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary";

  return (
    <Modal open={open} onClose={() => { if (!submitting) onClose(); }} title={isEdit ? "Edit Tax Group" : "Add Tax Group"} maxWidth="max-w-md">
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <div className="space-y-1">
          <label htmlFor="tax-group-name" className="text-xs font-medium text-muted-foreground">Name *</label>
          <input
            id="tax-group-name"
            type="text"
            value={name}
            onChange={(e) => { setName(e.target.value); setFieldErrors((f) => clearField(f, "name")); }}
            maxLength={NAME_MAX}
            className={inputClass}
            placeholder="e.g. VAT"
            aria-invalid={!!fieldErrors.name}
            disabled={submitting}
          />
          {fieldErrors.name && <p className="text-[11px] text-destructive">{fieldErrors.name}</p>}
        </div>
        <div className="space-y-1">
          <label htmlFor="tax-group-sequence" className="text-xs font-medium text-muted-foreground">Sequence *</label>
          <input
            id="tax-group-sequence"
            type="number"
            value={sequence}
            onChange={(e) => { setSequence(e.target.value); setFieldErrors((f) => clearField(f, "sequence")); }}
            min={0}
            max={SEQUENCE_MAX}
            step={1}
            className={inputClass}
            aria-invalid={!!fieldErrors.sequence}
            disabled={submitting}
          />
          {fieldErrors.sequence && <p className="text-[11px] text-destructive">{fieldErrors.sequence}</p>}
          <p className="text-[11px] text-muted-foreground">Controls display order on invoices.</p>
        </div>
        <div className="flex gap-2 pt-1">
          <button type="button" onClick={onClose} disabled={submitting} className="flex-1 rounded-lg border border-border px-4 py-2 text-sm font-medium hover:bg-muted/50 disabled:opacity-60 transition-colors">Cancel</button>
          <button
            type="submit"
            disabled={submitting || !dirty}
            title={!dirty && !submitting ? "No changes to save" : undefined}
            className="flex-1 flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors">
            {submitting && <Loader2 className="size-3.5 animate-spin" />}
            {submitting ? "Saving…" : isEdit ? "Save Changes" : "Create Group"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────────

function TaxGroupsPageContent() {
  const perms = useAppPermissions("taxes");
  const qc = useQueryClient();

  const [addOpen, setAddOpen] = useState(false);
  const [editGroup, setEditGroup] = useState<TaxGroupResponse | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<TaxGroupResponse | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<unknown>(null);

  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters(nextSort(sortState, field));

  const { data: groups = [], isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.taxGroups(),
    queryFn: () => fetchTaxGroups(),
  });

  const error = queryError?.message ?? null;

  const query = filters.q.trim().toLowerCase();
  const rows = useMemo(() => {
    const matched = query ? groups.filter((g) => g.name.toLowerCase().includes(query)) : groups;
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, SORT_ACCESSORS);
  }, [groups, query, filters.sort, filters.dir]);

  function openDelete(group: TaxGroupResponse) {
    setDeleteError(null);
    setDeleteTarget(group);
  }

  async function handleDeleteConfirm() {
    if (!deleteTarget) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteTaxGroup(deleteTarget.id);
      setDeleteTarget(null);
      toast("Tax group deleted");
      qc.invalidateQueries({ queryKey: queryKeys.accounting.taxGroups() });
    } catch (err) {
      // A 409 names what still uses the group — shown inside the dialog.
      setDeleteError(err);
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">
            Accounting <span className="mx-1 opacity-40">/</span> Configuration
          </p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Tax Groups</h1>
        </div>
        {perms.canCreate && (
          <button
            onClick={() => setAddOpen(true)}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New Tax Group
          </button>
        )}
      </div>

      <div className="flex-1 overflow-auto px-4 py-4">
        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        <div className="mb-3 flex flex-wrap items-center gap-3">
          <div className="flex w-72 max-w-full">
            <ListSearch
              value={filters.q}
              onChange={(q) => setFilters({ q })}
              placeholder="Search tax groups…"
            />
          </div>
          {!loading && (
            <p className="ml-auto text-xs text-muted-foreground">
              {query ? `${rows.length} of ${groups.length}` : groups.length} tax group{groups.length === 1 ? "" : "s"}
            </p>
          )}
        </div>

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th aria-sort={ariaSort("name", sortState)} className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                    <SortHeader field="name" state={sortState} onSort={onSort}>Name</SortHeader>
                  </th>
                  <th aria-sort={ariaSort("sequence", sortState)} className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                    <SortHeader field="sequence" state={sortState} onSort={onSort}>Sequence</SortHeader>
                  </th>
                  <th className="px-4 py-2.5"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  Array.from({ length: 3 }).map((_, i) => (
                    <tr key={i} className="border-b border-border animate-pulse">
                      {Array.from({ length: 3 }).map((_, j) => (
                        <td key={j} className="px-4 py-3"><div className="h-3 bg-muted rounded w-24" /></td>
                      ))}
                    </tr>
                  ))
                ) : rows.length === 0 ? (
                  <tr>
                    <td colSpan={3} className="px-4 py-12 text-center text-sm text-muted-foreground">
                      {query
                        ? `No tax groups match "${filters.q.trim()}".`
                        : "No tax groups configured. Create one to get started."}
                    </td>
                  </tr>
                ) : (
                  rows.map((group) => (
                    <tr key={group.id} className="border-b border-border last:border-0">
                      <td className="max-w-[360px] truncate px-4 py-3 font-medium text-foreground" title={group.name}>{group.name}</td>
                      <td className="px-4 py-3 text-xs text-muted-foreground tabular-nums">{group.sequence}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2 justify-end">
                          {perms.canUpdate && (
                            <button
                              onClick={() => setEditGroup(group)}
                              className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors"
                              title="Edit"
                              aria-label={`Edit ${group.name}`}
                            >
                              <Pencil className="size-3.5" />
                            </button>
                          )}
                          {perms.canDelete && (
                            <button
                              onClick={() => openDelete(group)}
                              className="flex items-center justify-center size-7 rounded-md border border-destructive/30 hover:bg-destructive/5 text-destructive/70 hover:text-destructive disabled:opacity-40 transition-colors"
                              title="Delete"
                              aria-label={`Delete ${group.name}`}
                            >
                              <Trash2 className="size-3.5" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      <TaxGroupFormModal
        open={addOpen}
        group={null}
        onClose={() => setAddOpen(false)}
        onSuccess={() => {
          setAddOpen(false);
          qc.invalidateQueries({ queryKey: queryKeys.accounting.taxGroups() });
        }}
      />

      <TaxGroupFormModal
        open={!!editGroup}
        group={editGroup}
        onClose={() => setEditGroup(null)}
        onSuccess={() => {
          setEditGroup(null);
          qc.invalidateQueries({ queryKey: queryKeys.accounting.taxGroups() });
        }}
      />

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete Tax Group"
        pending={deleting}
        error={deleteError}
        onConfirm={handleDeleteConfirm}
        onCancel={() => { setDeleteTarget(null); setDeleteError(null); }}
        message={
          <>
            Delete <strong className="text-foreground break-words">{deleteTarget?.name}</strong>? This is
            blocked if any tax is assigned to it.
          </>
        }
      />
    </div>
  );
}

export default function TaxGroupsPage() {
  return (
    <PermissionGate appId="taxes" action="read" fallback={<AccessDenied />}>
      <TaxGroupsPageContent />
    </PermissionGate>
  );
}
