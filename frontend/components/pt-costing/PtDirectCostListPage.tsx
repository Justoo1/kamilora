"use client";

/**
 * CRUD for Direct Costs — the one catalogue list with a product picker, a
 * Cost Kind select and a numeric Cost field, so it gets its own component
 * the way `chem-inventory/ChemContainerListPage.tsx` did for its own
 * one-off shape. `product_id` is write-once (the backend's own
 * `DirectCostUpdate` schema has no `product_id` field — see
 * `pt_costing/schemas.py`), so the picker only appears on create; editing
 * swaps to a read-only product name.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Plus, Trash2 } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { ProductCombobox } from "@/components/shared/ProductCombobox";
import { ListPage, ListTable, PrimaryButton, StatusPill, Td, Th, Tr } from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { fetchProductCategories } from "@/lib/products";
import {
  bulkDeleteDirectCosts,
  createDirectCost,
  deleteDirectCost,
  fetchDirectCosts,
  updateDirectCost,
  COST_KIND_LABELS,
  type CostKind,
  type DirectCost,
} from "@/lib/pt-costing";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

const COST_KINDS = Object.keys(COST_KIND_LABELS) as CostKind[];

export function PtDirectCostListPage() {
  return (
    <PermissionGate appId="pt_costing" action="read" fallback={<AccessDenied />}>
      <PtDirectCostListPageContent />
    </PermissionGate>
  );
}

function PtDirectCostListPageContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<DirectCost | null>(null);
  const [productId, setProductId] = useState<string | null>(null);
  const [productLabel, setProductLabel] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [costKind, setCostKind] = useState<CostKind>("consumable");
  const [cost, setCost] = useState("0");
  const [description, setDescription] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<DirectCost | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmingBulkDelete, setConfirmingBulkDelete] = useState(false);

  const {
    data: values = [],
    isLoading,
    error,
  } = useQuery({
    queryKey: queryKeys.ptCosting.directCosts(),
    queryFn: fetchDirectCosts,
  });
  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.products.categories(),
    queryFn: () => fetchProductCategories(),
    staleTime: 5 * 60 * 1000,
  });
  const categoryName = (id: string | null) =>
    id ? categories.find((c) => c.id === id)?.name ?? "—" : "—";

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.ptCosting.directCosts() });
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
      if (editing) {
        return updateDirectCost(editing.id, {
          category_id: categoryId || null,
          cost_kind: costKind,
          cost,
          description: description.trim() || null,
          is_default: isDefault,
        });
      }
      if (!productId) throw new Error("Pick a product first");
      return createDirectCost({
        product_id: productId,
        category_id: categoryId || null,
        cost_kind: costKind,
        cost,
        description: description.trim() || null,
        is_default: isDefault,
      });
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteDirectCost(id),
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
    mutationFn: () => bulkDeleteDirectCosts([...selected]),
    onSuccess: () => {
      resetSelection();
      setConfirmingBulkDelete(false);
      invalidate();
    },
  });

  function openCreate() {
    setEditing(null);
    setProductId(null);
    setProductLabel("");
    setCategoryId("");
    setCostKind("consumable");
    setCost("0");
    setDescription("");
    setIsDefault(false);
    setShowForm(true);
  }

  function openEdit(value: DirectCost) {
    setEditing(value);
    setProductId(value.product_id);
    setProductLabel(value.product_name ?? "");
    setCategoryId(value.category_id ?? "");
    setCostKind(value.cost_kind);
    setCost(value.cost);
    setDescription(value.description ?? "");
    setIsDefault(value.is_default);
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

  const deleteLabel =
    selected.size === 1 ? "this direct cost" : `these ${selected.size} direct costs`;
  const ready = editing ? true : !!productId;

  return (
    <ListPage
      title="Direct Costs"
      crumbs={[{ label: "Cost Estimate", href: "/pt-costing/cost-estimates" }]}
      actions={
        <div className="flex items-center gap-2">
          {selected.size > 0 && (
            <PermissionGate appId="pt_costing" action="configure">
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
          <PermissionGate appId="pt_costing" action="configure">
            <PrimaryButton onClick={openCreate}>
              <Plus className="h-3.5 w-3.5" />
              New Direct Cost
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
                <Th>Product</Th>
                <Th>Category</Th>
                <Th>Cost Kind</Th>
                <Th align="right">Cost</Th>
                <Th>Default</Th>
                <Th />
              </>
            }
          >
            {values.map((value) => (
              <Tr key={value.id}>
                <Td>
                  <input
                    type="checkbox"
                    aria-label={`Select ${value.product_name ?? value.id}`}
                    checked={selected.has(value.id)}
                    onChange={() => toggleOne(value.id)}
                  />
                </Td>
                <Td>{value.product_name ?? "—"}</Td>
                <Td>
                  <span className="text-xs text-muted-foreground">
                    {categoryName(value.category_id)}
                  </span>
                </Td>
                <Td>{COST_KIND_LABELS[value.cost_kind]}</Td>
                <Td align="right">
                  <span className="tabular-nums">{Number(value.cost).toFixed(2)}</span>
                </Td>
                <Td>{value.is_default && <StatusPill tone="info">Default</StatusPill>}</Td>
                <Td align="right">
                  <PermissionGate appId="pt_costing" action="configure">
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
        title={editing ? "Edit Direct Cost" : "New Direct Cost"}
        maxWidth="max-w-lg"
      >
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Product</label>
            {editing ? (
              <p className="rounded-lg border border-border bg-muted/50 px-3 py-2 text-sm text-muted-foreground">
                {productLabel || "—"}
              </p>
            ) : productId ? (
              <div className="flex items-center justify-between rounded-lg border border-border bg-background px-3 py-2 text-sm">
                <span className="truncate">{productLabel}</span>
                <button
                  type="button"
                  onClick={() => {
                    setProductId(null);
                    setProductLabel("");
                  }}
                  className="text-xs text-muted-foreground hover:text-foreground"
                >
                  Change
                </button>
              </div>
            ) : (
              <ProductCombobox
                onSelect={(result) => {
                  if (!result.variant_id) return;
                  setProductId(result.variant_id);
                  setProductLabel(result.display_name);
                }}
                variantsOnly
                placeholder="Search purchasable products…"
              />
            )}
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Category</label>
            <select
              value={categoryId}
              onChange={(e) => setCategoryId(e.target.value)}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
            >
              <option value="">—</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.complete_name ?? c.name}
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Cost Kind</label>
              <select
                value={costKind}
                onChange={(e) => setCostKind(e.target.value as CostKind)}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
              >
                {COST_KINDS.map((k) => (
                  <option key={k} value={k}>
                    {COST_KIND_LABELS[k]}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Cost</label>
              <input
                value={cost}
                onChange={(e) => setCost(e.target.value)}
                inputMode="decimal"
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
              />
            </div>
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Description</label>
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              rows={2}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
            />
          </div>

          <label className="flex items-center gap-2 text-sm text-foreground">
            <input
              type="checkbox"
              checked={isDefault}
              onChange={(e) => setIsDefault(e.target.checked)}
            />
            Default (auto-added when Build Costing runs)
          </label>

          {saveError && <p className="text-xs text-destructive">{messageFor(saveError)}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <button
              onClick={closeForm}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={() => ready && save()}
              disabled={saving || !ready}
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
        title="Delete Direct Cost"
        message={
          <>
            Delete <strong>{deleteTarget?.product_name}</strong>? This cannot be undone.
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
        title="Delete direct costs"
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
