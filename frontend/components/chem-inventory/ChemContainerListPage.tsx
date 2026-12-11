"use client";

/**
 * CRUD for the Container lookup — the one of the five pick-lists that is not
 * a plain `{name}` row. It carries `container_weight`/`container_weight_unit_id`
 * too (so a chemical's own weight-plus-container figure can be read against
 * the container's tare), which is what keeps it off `ChemLookupListPage`.
 *
 * Both used to be free text, with nothing stopping a non-numeric weight or
 * an invented unit from being typed — and in practice that is exactly what
 * happened. `container_weight` is a real decimal now and the unit is a real
 * `products.uoms` row, the same table `Chemical`'s own weight fields point
 * at (CLAUDE.md's `chem_inventory` dependency notes).
 *
 * Delete and bulk-delete still go through the generic lookup endpoints —
 * the id is all either one needs, whatever shape the row carries.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Plus, Trash2 } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ListPage, ListTable, PrimaryButton, Td, Th, Tr } from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { fetchUoMCategories, fetchUoMs } from "@/lib/products";
import { queryKeys } from "@/lib/query-keys";
import {
  bulkDeleteLookup,
  createContainer,
  deleteLookup,
  fetchContainers,
  updateContainer,
  type ContainerValue,
} from "@/lib/chem-inventory";

/** Real, convertible units of mass/volume from `products`' UoM table.
 *  Narrowed to Weight/Volume, same as the amount/weight fields on the
 *  chemical form itself. */
function useMassVolumeUoms() {
  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.products.uomCategories(),
    queryFn: () => fetchUoMCategories(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: page } = useQuery({
    queryKey: queryKeys.products.uoms(),
    queryFn: () => fetchUoMs(),
    staleTime: 5 * 60 * 1000,
  });
  const relevant = new Set(
    categories.filter((c) => c.name === "Weight" || c.name === "Volume").map((c) => c.id),
  );
  return (page?.items ?? []).filter((u) => u.active && relevant.has(u.category_id));
}

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function ChemContainerListPageContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<ContainerValue | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [weight, setWeight] = useState("");
  const [unit, setUnit] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<ContainerValue | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmingBulkDelete, setConfirmingBulkDelete] = useState(false);

  const {
    data: values = [],
    isLoading,
    error,
  } = useQuery({
    queryKey: queryKeys.chemInventory.lookups("container"),
    queryFn: () => fetchContainers(),
  });
  const units = useMassVolumeUoms();
  const unitName = (id: string | null) =>
    id ? (units.find((u) => u.id === id)?.name ?? "—") : "—";

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.chemInventory.lookups("container") });
  }

  function resetSelection() {
    setSelected(new Set());
  }

  const {
    mutate: save,
    isPending: saving,
    error: saveError,
  } = useMutation({
    mutationFn: () => {
      const data = {
        name: name.trim(),
        description: description.trim() || null,
        container_weight: weight.trim() || null,
        container_weight_unit_id: unit || null,
      };
      return editing ? updateContainer(editing.id, data) : createContainer(data);
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteLookup("container", id),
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
    mutationFn: () => bulkDeleteLookup("container", [...selected]),
    onSuccess: () => {
      resetSelection();
      setConfirmingBulkDelete(false);
      invalidate();
    },
  });

  function openCreate() {
    setEditing(null);
    setName("");
    setDescription("");
    setWeight("");
    setUnit("");
    setShowForm(true);
  }

  function openEdit(value: ContainerValue) {
    setEditing(value);
    setName(value.name);
    setDescription(value.description ?? "");
    setWeight(value.container_weight ?? "");
    setUnit(value.container_weight_unit_id ?? "");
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

  const deleteLabel = selected.size === 1 ? "this container" : `these ${selected.size} containers`;

  return (
    <ListPage
      title="Container"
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
              New Container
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
      <p className="px-4 pt-3 text-xs text-muted-foreground">
        Container types a chemical can be stored in, with the container&apos;s own tare
        weight so it can be read against the combined chemical-and-container figure.
      </p>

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
                <Th>Container</Th>
                <Th>Description</Th>
                <Th>Weight</Th>
                <Th>Unit of measure</Th>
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
                <Td>
                  <span className="text-xs text-muted-foreground">{value.description ?? "—"}</span>
                </Td>
                <Td>
                  <span className="text-xs text-muted-foreground">
                    {value.container_weight ?? "—"}
                  </span>
                </Td>
                <Td>
                  <span className="text-xs text-muted-foreground">
                    {unitName(value.container_weight_unit_id)}
                  </span>
                </Td>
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
        title={editing ? "Edit Container" : "New Container"}
      >
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Container</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoFocus
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Description</label>
            <input
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              maxLength={255}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">
                Container weight
              </label>
              <DecimalInput
                value={weight}
                onChange={setWeight}
                decimalPlaces={4}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Unit</label>
              <SearchableSelect
                value={unit}
                onChange={setUnit}
                placeholder="—"
                options={[
                  { value: "", label: "—" },
                  ...units.map((u) => ({ value: u.id, label: u.name })),
                ]}
              />
            </div>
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
        title="Delete Container"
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
        title="Delete containers"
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

export function ChemContainerListPage() {
  return (
    <PermissionGate appId="chem_inventory" action="read" fallback={<AccessDenied />}>
      <ChemContainerListPageContent />
    </PermissionGate>
  );
}
