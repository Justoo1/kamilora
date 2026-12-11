"use client";

/**
 * CRUD for "Sub Tasks" (`CostTask`) — each one belongs to a Phase, so this
 * gets its own form with a Phase select rather than reusing the name-only
 * `PtNameListPage`.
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
  bulkDeleteTasks,
  createTask,
  deleteTask,
  fetchPhases,
  fetchTasks,
  updateTask,
  type CostTask,
} from "@/lib/pt-costing";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

export function PtTaskListPage() {
  return (
    <PermissionGate appId="pt_costing" action="read" fallback={<AccessDenied />}>
      <PtTaskListPageContent />
    </PermissionGate>
  );
}

function PtTaskListPageContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<CostTask | null>(null);
  const [name, setName] = useState("");
  const [phaseId, setPhaseId] = useState("");
  const [workCode, setWorkCode] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<CostTask | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmingBulkDelete, setConfirmingBulkDelete] = useState(false);

  const {
    data: values = [],
    isLoading,
    error,
  } = useQuery({
    queryKey: queryKeys.ptCosting.tasks(),
    queryFn: fetchTasks,
  });
  const { data: phases = [] } = useQuery({
    queryKey: queryKeys.ptCosting.phases(),
    queryFn: fetchPhases,
    staleTime: 5 * 60 * 1000,
  });
  const phaseName = (id: string) => phases.find((p) => p.id === id)?.name ?? "—";

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.ptCosting.tasks() });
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
      const payload = {
        name: name.trim(),
        phase_id: phaseId,
        work_code: workCode.trim() || null,
        is_default: isDefault,
      };
      return editing ? updateTask(editing.id, payload) : createTask(payload);
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteTask(id),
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
    mutationFn: () => bulkDeleteTasks([...selected]),
    onSuccess: () => {
      resetSelection();
      setConfirmingBulkDelete(false);
      invalidate();
    },
  });

  function openCreate() {
    setEditing(null);
    setName("");
    setPhaseId(phases[0]?.id ?? "");
    setWorkCode("");
    setIsDefault(false);
    setShowForm(true);
  }

  function openEdit(value: CostTask) {
    setEditing(value);
    setName(value.name);
    setPhaseId(value.phase_id);
    setWorkCode(value.work_code ?? "");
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

  const deleteLabel = selected.size === 1 ? "this task" : `these ${selected.size} tasks`;
  const ready = name.trim() !== "" && phaseId !== "";

  return (
    <ListPage
      title="Tasks"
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
              New Task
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
                <Th>Sub Task</Th>
                <Th>Phase</Th>
                <Th>Work Code</Th>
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
                    aria-label={`Select ${value.name}`}
                    checked={selected.has(value.id)}
                    onChange={() => toggleOne(value.id)}
                  />
                </Td>
                <Td>{value.name}</Td>
                <Td>{phaseName(value.phase_id)}</Td>
                <Td>
                  <span className="text-xs text-muted-foreground">{value.work_code ?? "—"}</span>
                </Td>
                <Td>
                  {value.is_default && <StatusPill tone="info">Default</StatusPill>}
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

      <Modal open={showForm} onClose={closeForm} title={editing ? "Edit Task" : "New Task"}>
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Sub Task</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoFocus
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Phase</label>
            <select
              value={phaseId}
              onChange={(e) => setPhaseId(e.target.value)}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
            >
              <option value="">—</option>
              {phases.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Work Code</label>
            <input
              value={workCode}
              onChange={(e) => setWorkCode(e.target.value)}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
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
        title="Delete Task"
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
        title="Delete tasks"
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
