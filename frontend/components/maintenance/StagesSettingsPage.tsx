"use client";

/** Request stages (New Request / In Progress / Repaired / Scrap). `done`
 * marks a terminal stage — a request lands `close_date` on entering one. */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Pencil, Trash2, Loader2, AlertCircle } from "lucide-react";

import {
  createStage,
  deleteStage,
  fetchStages,
  updateStage,
  type Stage,
} from "@/lib/maintenance";
import { queryKeys } from "@/lib/query-keys";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

export function StagesSettingsPage() {
  return (
    <PermissionGate appId="maintenance" action="read" fallback={<AccessDenied />}>
      <StagesSettingsContent />
    </PermissionGate>
  );
}

function StagesSettingsContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<Stage | null>(null);
  const [name, setName] = useState("");
  const [sequence, setSequence] = useState("20");
  const [fold, setFold] = useState(false);
  const [done, setDone] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Stage | null>(null);

  const { data: stages = [], isLoading, error } = useQuery({
    queryKey: queryKeys.maintenance.stages(),
    queryFn: fetchStages,
  });

  const sorted = [...stages].sort((a, b) => a.sequence - b.sequence);

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: queryKeys.maintenance.stages() });

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: () => {
      const data = { name, sequence: Number(sequence) || 0, fold, done };
      return editing ? updateStage(editing.id, data) : createStage(data);
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting, error: deleteError } = useMutation({
    mutationFn: (id: string) => deleteStage(id),
    onSuccess: () => {
      invalidate();
      setDeleteTarget(null);
    },
  });

  function openCreate() {
    setEditing(null);
    setName("");
    setSequence("20");
    setFold(false);
    setDone(false);
    setShowForm(true);
  }

  function openEdit(stage: Stage) {
    setEditing(stage);
    setName(stage.name);
    setSequence(String(stage.sequence));
    setFold(stage.fold);
    setDone(stage.done);
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
    setEditing(null);
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Maintenance / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">
            Request Stages
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            A &quot;Done&quot; stage closes the request and recomputes next
            preventive-maintenance due dates.
          </p>
        </div>
        <PermissionGate appId="maintenance" action="configure">
          <button
            onClick={openCreate}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New Stage
          </button>
        </PermissionGate>
      </div>

      <div className="flex-1 overflow-auto px-4 py-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive mb-4">
            <AlertCircle className="size-4 shrink-0" />
            {messageFor(error)}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  Stage
                </th>
                <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  Order
                </th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  Folded
                </th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  Done
                </th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr>
                  <td colSpan={5} className="px-4 py-8 text-center text-muted-foreground text-sm">
                    Loading…
                  </td>
                </tr>
              ) : sorted.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-12 text-center text-muted-foreground text-sm">
                    No stages yet.
                  </td>
                </tr>
              ) : (
                sorted.map((stage) => (
                  <tr key={stage.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3 text-foreground">{stage.name}</td>
                    <td className="px-4 py-3 text-right tabular-nums text-muted-foreground">
                      {stage.sequence}
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {stage.fold ? "Yes" : "No"}
                    </td>
                    <td className="px-4 py-3">
                      {stage.done ? (
                        <span className="inline-flex items-center rounded-full bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-600 dark:text-emerald-400">
                          Done
                        </span>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-1">
                        <PermissionGate appId="maintenance" action="configure">
                          <button
                            onClick={() => openEdit(stage)}
                            className="flex items-center justify-center size-7 rounded-md hover:bg-muted/50 transition-colors text-muted-foreground"
                          >
                            <Pencil className="size-3.5" />
                          </button>
                          <button
                            onClick={() => setDeleteTarget(stage)}
                            className="flex items-center justify-center size-7 rounded-md hover:bg-destructive/10 transition-colors text-destructive"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </PermissionGate>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <Modal open={showForm} onClose={closeForm} title={editing ? `Edit ${editing.name}` : "New Stage"}>
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Name</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Order</label>
            <input
              type="number"
              value={sequence}
              onChange={(e) => setSequence(e.target.value)}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            <input
              type="checkbox"
              checked={fold}
              onChange={(e) => setFold(e.target.checked)}
              className="rounded border-border"
            />
            Folded in kanban when empty
          </label>
          <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            <input
              type="checkbox"
              checked={done}
              onChange={(e) => setDone(e.target.checked)}
              className="rounded border-border"
            />
            Request Done (closes the request, sets close date)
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

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title="Delete Stage">
        <p className="text-sm text-muted-foreground">
          Delete <strong>{deleteTarget?.name}</strong>? This cannot be undone.
        </p>
        {deleteError && <p className="mt-2 text-xs text-destructive">{messageFor(deleteError)}</p>}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setDeleteTarget(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={() => deleteTarget && remove(deleteTarget.id)}
            disabled={deleting}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {deleting && <Loader2 className="size-3.5 animate-spin" />}
            Delete
          </button>
        </div>
      </Modal>
    </div>
  );
}
