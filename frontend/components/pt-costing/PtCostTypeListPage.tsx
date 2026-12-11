"use client";

/**
 * CRUD for Study Types (Cost Types). Carries `active` and `is_pk` on top of
 * the plain `{name}` shape `PtNameListPage` covers — `is_pk` is what tells
 * the estimate detail page to show the Pharmacokinetics Cost Detail tab
 * instead of the standard Pricing Compilation tables, so it needs its own
 * form rather than reusing the name-only one.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Plus, Trash2 } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { ListPage, ListTable, PrimaryButton, StatusPill, Td, Th, Tr } from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  bulkDeleteCostTypes,
  createCostType,
  deleteCostType,
  fetchCostTypes,
  updateCostType,
  type CostType,
} from "@/lib/pt-costing";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

export function PtCostTypeListPage() {
  return (
    <PermissionGate appId="pt_costing" action="read" fallback={<AccessDenied />}>
      <PtCostTypeListPageContent />
    </PermissionGate>
  );
}

function PtCostTypeListPageContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<CostType | null>(null);
  const [name, setName] = useState("");
  const [active, setActive] = useState(true);
  const [isPk, setIsPk] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<CostType | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmingBulkDelete, setConfirmingBulkDelete] = useState(false);

  const {
    data: values = [],
    isLoading,
    error,
  } = useQuery({
    queryKey: queryKeys.ptCosting.costTypes(),
    queryFn: fetchCostTypes,
  });

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.ptCosting.costTypes() });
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
        ? updateCostType(editing.id, { name: name.trim(), active, is_pk: isPk })
        : createCostType({ name: name.trim(), active, is_pk: isPk }),
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteCostType(id),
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
    mutationFn: () => bulkDeleteCostTypes([...selected]),
    onSuccess: () => {
      resetSelection();
      setConfirmingBulkDelete(false);
      invalidate();
    },
  });

  function openCreate() {
    setEditing(null);
    setName("");
    setActive(true);
    setIsPk(false);
    setShowForm(true);
  }

  function openEdit(value: CostType) {
    setEditing(value);
    setName(value.name);
    setActive(value.active);
    setIsPk(value.is_pk);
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

  const deleteLabel = selected.size === 1 ? "this study type" : `these ${selected.size} study types`;

  return (
    <ListPage
      title="Study Types"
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
              New Study Type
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
        Exactly one row should carry &quot;Pharmacokinetics&quot; — it is what switches an
        estimate from the standard Pricing Compilation tables to the Cost Detail tab.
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
                <Th>Study Type</Th>
                <Th>Pharmacokinetics</Th>
                <Th>Active</Th>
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
                  {value.is_pk && <StatusPill tone="info">PK</StatusPill>}
                </Td>
                <Td>
                  <StatusPill tone={value.active ? "good" : "neutral"}>
                    {value.active ? "Active" : "Inactive"}
                  </StatusPill>
                </Td>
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

      <Modal open={showForm} onClose={closeForm} title={editing ? "Edit Study Type" : "New Study Type"}>
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Name</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoFocus
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          <label className="flex items-center gap-2 text-sm text-foreground">
            <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
            Active
          </label>
          <label className="flex items-center gap-2 text-sm text-foreground">
            <input type="checkbox" checked={isPk} onChange={(e) => setIsPk(e.target.checked)} />
            Pharmacokinetics (switches to the Cost Detail tab)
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
        title="Delete Study Type"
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
        title="Delete study types"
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
