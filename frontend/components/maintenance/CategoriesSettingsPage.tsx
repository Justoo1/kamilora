"use client";

/**
 * Equipment categories: the asset-number namespace (`AS-{code_variable}-NNN`,
 * spec §3.1). `code_variable` can't be edited once created — business logic
 * (`uq_mt_equipment_categories_code`) and existing asset numbers key on it.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Pencil, Trash2, Loader2, AlertCircle } from "lucide-react";

import {
  createCategory,
  deleteCategory,
  fetchCategories,
  updateCategory,
  type EquipmentCategory,
} from "@/lib/maintenance";
import { queryKeys } from "@/lib/query-keys";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

export function CategoriesSettingsPage() {
  return (
    <PermissionGate appId="maintenance" action="read" fallback={<AccessDenied />}>
      <CategoriesSettingsContent />
    </PermissionGate>
  );
}

function CategoriesSettingsContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<EquipmentCategory | null>(null);
  const [name, setName] = useState("");
  const [codeVariable, setCodeVariable] = useState("");
  const [usageKey, setUsageKey] = useState("");
  const [note, setNote] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<EquipmentCategory | null>(null);

  const { data: categories = [], isLoading, error } = useQuery({
    queryKey: queryKeys.maintenance.categories(),
    queryFn: fetchCategories,
  });

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: queryKeys.maintenance.categories() });

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: () =>
      editing
        ? updateCategory(editing.id, {
            name,
            usage_key: usageKey.trim() || null,
            note: note.trim() || null,
          })
        : createCategory({
            name,
            code_variable: codeVariable.trim().toUpperCase(),
            usage_key: usageKey.trim() || null,
            note: note.trim() || null,
          }),
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting, error: deleteError } = useMutation({
    mutationFn: (id: string) => deleteCategory(id),
    onSuccess: () => {
      invalidate();
      setDeleteTarget(null);
    },
  });

  function openCreate() {
    setEditing(null);
    setName("");
    setCodeVariable("");
    setUsageKey("");
    setNote("");
    setShowForm(true);
  }

  function openEdit(category: EquipmentCategory) {
    setEditing(category);
    setName(category.name);
    setCodeVariable(category.code_variable);
    setUsageKey(category.usage_key ?? "");
    setNote(category.note ?? "");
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
            Equipment Categories
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Groups equipment and issues asset numbers like AS-WGT-007.
          </p>
        </div>
        <PermissionGate appId="maintenance" action="configure">
          <button
            onClick={openCreate}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New Category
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
                  Category
                </th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  Code
                </th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  Usage Key
                </th>
                <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  Equipment
                </th>
                <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  Requests
                </th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-muted-foreground text-sm">
                    Loading…
                  </td>
                </tr>
              ) : categories.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center text-muted-foreground text-sm">
                    No categories yet.
                  </td>
                </tr>
              ) : (
                categories.map((category) => (
                  <tr key={category.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3 text-foreground">{category.name}</td>
                    <td className="px-4 py-3">
                      <span className="font-mono text-xs text-muted-foreground">
                        AS-{category.code_variable}-
                      </span>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {category.usage_key || "—"}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {category.equipment_count}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {category.maintenance_count}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-1">
                        <PermissionGate appId="maintenance" action="configure">
                          <button
                            onClick={() => openEdit(category)}
                            className="flex items-center justify-center size-7 rounded-md hover:bg-muted/50 transition-colors text-muted-foreground"
                          >
                            <Pencil className="size-3.5" />
                          </button>
                          <button
                            onClick={() => setDeleteTarget(category)}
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

      <Modal
        open={showForm}
        onClose={closeForm}
        title={editing ? `Edit ${editing.name}` : "New Category"}
      >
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
            <label className="text-xs font-medium text-muted-foreground">
              Code variable
            </label>
            <input
              value={codeVariable}
              onChange={(e) => setCodeVariable(e.target.value)}
              disabled={!!editing}
              placeholder="e.g. WGT"
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm font-mono uppercase focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60"
            />
            <p className="text-[11px] text-muted-foreground">
              {editing
                ? "Fixed once created — asset numbers already carry this code."
                : "Used in asset numbers: AS-WGT-001, AS-WGT-002…"}
            </p>
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">
              Usage key (optional)
            </label>
            <input
              value={usageKey}
              onChange={(e) => setUsageKey(e.target.value)}
              placeholder="e.g. weighing, thermometer"
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary"
            />
            <p className="text-[11px] text-muted-foreground">
              Lets other modules (Pharmacy, Test Management) pick equipment by
              role instead of by name.
            </p>
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">
              Note (optional)
            </label>
            <textarea
              value={note}
              onChange={(e) => setNote(e.target.value)}
              rows={2}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          {saveError && (
            <p className="text-xs text-destructive">{messageFor(saveError)}</p>
          )}
          <div className="flex justify-end gap-2 pt-1">
            <button
              onClick={closeForm}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={() => name.trim() && (editing || codeVariable.trim()) && save()}
              disabled={saving || !name.trim() || (!editing && !codeVariable.trim())}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </div>
      </Modal>

      <Modal
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        title="Delete Category"
      >
        <p className="text-sm text-muted-foreground">
          Delete <strong>{deleteTarget?.name}</strong>? This cannot be undone.
        </p>
        {deleteError && (
          <p className="mt-2 text-xs text-destructive">{messageFor(deleteError)}</p>
        )}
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
