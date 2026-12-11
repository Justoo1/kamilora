"use client";

/**
 * CRUD for one of Chemical Inventory's four plain name-only lookups (fate,
 * storage condition, storage option, receipt condition) — one component
 * rather than four near-identical files, the same reasoning Projects'
 * own `ReferenceValueListPage` uses for its pick-lists.
 *
 * Container is NOT built on this: it carries two extra fields
 * (`container_weight`, `unit_of_measure`) the plain `{name}` shape here has
 * no room for, so it gets its own small page — `ChemContainerListPage` in
 * this same directory.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Plus, Trash2 } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { ListPage, ListTable, PrimaryButton, Td, Th, Tr } from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  bulkDeleteLookup,
  createLookup,
  deleteLookup,
  fetchLookup,
  updateLookup,
  type LookupKind,
  type LookupValue,
} from "@/lib/chem-inventory";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

export function ChemLookupListPage({
  kind,
  title,
  description,
}: {
  kind: LookupKind;
  title: string;
  description: string;
}) {
  return (
    <PermissionGate appId="chem_inventory" action="read" fallback={<AccessDenied />}>
      <ChemLookupListPageContent kind={kind} title={title} description={description} />
    </PermissionGate>
  );
}

function ChemLookupListPageContent({
  kind,
  title,
  description,
}: {
  kind: LookupKind;
  title: string;
  description: string;
}) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<LookupValue | null>(null);
  const [name, setName] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<LookupValue | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmingBulkDelete, setConfirmingBulkDelete] = useState(false);

  const {
    data: values = [],
    isLoading,
    error,
  } = useQuery({
    queryKey: queryKeys.chemInventory.lookups(kind),
    queryFn: () => fetchLookup(kind),
  });

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.chemInventory.lookups(kind) });
  }

  function resetSelection() {
    setSelected(new Set());
  }

  const {
    mutate: save,
    isPending: saving,
    error: saveError,
  } = useMutation({
    mutationFn: () =>
      editing
        ? updateLookup(kind, editing.id, { name: name.trim() })
        : createLookup(kind, { name: name.trim() }),
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteLookup(kind, id),
    onSuccess: () => {
      invalidate();
      setDeleteTarget(null);
    },
  });

  const {
    mutate: bulkRemove,
    isPending: bulkDeleting,
    error: bulkDeleteError,
  } = useMutation({
    mutationFn: () => bulkDeleteLookup(kind, [...selected]),
    onSuccess: () => {
      resetSelection();
      setConfirmingBulkDelete(false);
      invalidate();
    },
  });

  function openCreate() {
    setEditing(null);
    setName("");
    setShowForm(true);
  }

  function openEdit(value: LookupValue) {
    setEditing(value);
    setName(value.name);
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
    setEditing(null);
  }

  const allSelected = values.length > 0 && values.every((v) => selected.has(v.id));
  function toggleAll() {
    setSelected(allSelected ? new Set() : new Set(values.map((v) => v.id)));
  }
  function toggleOne(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const deleteLabel = selected.size === 1 ? "this value" : `these ${selected.size} values`;

  return (
    <ListPage
      title={title}
      crumbs={[{ label: "Chemical Inventory", href: "/chem-inventory/chemicals" }]}
      actions={
        <div className="flex items-center gap-2">
          {selected.size > 0 && (
            <PermissionGate appId="chem_inventory" action="configure">
              <button
                onClick={() => setConfirmingBulkDelete(true)}
                disabled={bulkDeleting}
                className="flex h-8 items-center gap-1.5 rounded-md border border-destructive/40 px-3 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60"
              >
                <Trash2 className="h-3.5 w-3.5" />
                {bulkDeleting ? "Deleting…" : `Delete (${selected.size})`}
              </button>
            </PermissionGate>
          )}
          <PermissionGate appId="chem_inventory" action="configure">
            <PrimaryButton onClick={openCreate}>
              <Plus className="h-3.5 w-3.5" />
              New {title}
            </PrimaryButton>
          </PermissionGate>
        </div>
      }
    >
      {error && (
        <div className="m-4 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
          {messageFor(error)}
        </div>
      )}
      <p className="px-4 pt-3 text-xs text-muted-foreground">{description}</p>

      {isLoading ? (
        <div className="p-6 text-sm text-muted-foreground">Loading…</div>
      ) : values.length === 0 ? (
        <div className="py-16 text-center text-sm text-muted-foreground">Nothing here yet.</div>
      ) : (
        <div className="p-4">
          <ListTable
            head={
              <>
                <Th className="w-8">
                  <input
                    type="checkbox"
                    aria-label="Select all"
                    checked={allSelected}
                    onChange={toggleAll}
                  />
                </Th>
                <Th>{title}</Th>
                <Th />
              </>
            }
          >
            {values.map((value) => (
              <Tr key={value.id}>
                <Td>
                  <input
                    type="checkbox"
                    aria-label={`Select ${value.name}`}
                    checked={selected.has(value.id)}
                    onChange={() => toggleOne(value.id)}
                  />
                </Td>
                <Td>{value.name}</Td>
                <Td align="right">
                  <PermissionGate appId="chem_inventory" action="configure">
                    <div className="flex items-center justify-end gap-3">
                      <button
                        onClick={() => openEdit(value)}
                        className="text-xs text-primary hover:underline"
                      >
                        Edit
                      </button>
                      <button
                        onClick={() => setDeleteTarget(value)}
                        className="text-xs text-destructive hover:underline"
                      >
                        Delete
                      </button>
                    </div>
                  </PermissionGate>
                </Td>
              </Tr>
            ))}
          </ListTable>
        </div>
      )}

      <Modal
        open={showForm}
        onClose={closeForm}
        title={editing ? `Edit ${title}` : `New ${title}`}
      >
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">{title}</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoFocus
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          {saveError && <p className="text-xs text-destructive">{messageFor(saveError)}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <button
              onClick={closeForm}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={() => name.trim() && save()}
              disabled={saving || !name.trim()}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title={`Delete ${title}`}
        message={
          <>
            Delete <strong>{deleteTarget?.name}</strong>? This cannot be undone.
          </>
        }
        confirmLabel="Delete"
        pending={deleting}
        error={null}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && remove(deleteTarget.id)}
      />

      <ConfirmDialog
        open={confirmingBulkDelete}
        title={`Delete ${title.toLowerCase()} values`}
        message={`Delete ${deleteLabel}? This cannot be undone.`}
        confirmLabel="Delete"
        pending={bulkDeleting}
        error={bulkDeleteError}
        onCancel={() => setConfirmingBulkDelete(false)}
        onConfirm={() => bulkRemove()}
      />
    </ListPage>
  );
}
