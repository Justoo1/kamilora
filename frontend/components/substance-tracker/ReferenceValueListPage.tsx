"use client";

/**
 * CRUD for one domain of `st_reference_value` — the six shared pick-lists
 * (Fate, Storage Condition, Storage Option, Storage Location, Container,
 * Receipt Condition) plus Controlled Substance Names, all `{code, label,
 * sequence, is_active}` against the same three endpoints, distinguished only
 * by `domain`. Mirrors `components/study-radar/ReferenceValueListPage.tsx`'s
 * shape, with `ConfirmDialog` for the delete step instead of a bespoke Modal
 * (the convention this app settled on after that one was built).
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Pencil, Trash2, Loader2, AlertCircle } from "lucide-react";

import {
  createReferenceValue,
  deleteReferenceValue,
  fetchReferenceValues,
  updateReferenceValue,
  type ReferenceDomain,
  type ReferenceValue,
} from "@/lib/substance-tracker";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

type Props = {
  domain: ReferenceDomain;
  title: string;
  description: string;
  /** Matches the backend's domain-aware gate on the write endpoints: every
   *  domain but `controlled_substance_name` needs `configure`; that one
   *  needs `manage_controlled` instead. */
  requiredAction?: "configure" | "manage_controlled";
  /** Only `container` uses this today: a free-text description maintained
   *  once here and copied onto a substance's own `container_description`
   *  when that container is picked. Off for every other domain so their
   *  forms stay exactly as plain as they are. */
  showValueDescription?: boolean;
};

export function ReferenceValueListPage({
  domain,
  title,
  description,
  requiredAction = "configure",
  showValueDescription = false,
}: Props) {
  return (
    <PermissionGate appId="substance_tracker" action="read" fallback={<AccessDenied />}>
      <ReferenceValueListPageContent
        domain={domain}
        title={title}
        description={description}
        requiredAction={requiredAction}
        showValueDescription={showValueDescription}
      />
    </PermissionGate>
  );
}

function ReferenceValueListPageContent({
  domain,
  title,
  description,
  requiredAction,
  showValueDescription,
}: Required<Props>) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<ReferenceValue | null>(null);
  const [code, setCode] = useState("");
  const [label, setLabel] = useState("");
  const [valueDescription, setValueDescription] = useState("");
  const [isActive, setIsActive] = useState(true);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<ReferenceValue | null>(null);

  const { data: values = [], isLoading, error } = useQuery({
    queryKey: queryKeys.substanceTracker.referenceValues(domain),
    queryFn: () => fetchReferenceValues({ domain, include_inactive: true }),
  });

  const invalidate = () =>
    qc.invalidateQueries({
      queryKey: queryKeys.substanceTracker.referenceValues(domain),
    });

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: () => {
      const descriptionField = showValueDescription
        ? { description: valueDescription.trim() || null }
        : {};
      return editing
        ? updateReferenceValue(editing.id, {
            label,
            is_active: isActive,
            ...descriptionField,
          })
        : createReferenceValue({
            domain,
            code,
            label,
            is_active: isActive,
            ...descriptionField,
          });
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting, error: deleteError } = useMutation({
    mutationFn: (id: string) => deleteReferenceValue(id),
    onSuccess: () => {
      invalidate();
      setDeleteTarget(null);
    },
  });

  function openCreate() {
    setEditing(null);
    setCode("");
    setLabel("");
    setValueDescription("");
    setIsActive(true);
    setShowForm(true);
  }

  function openEdit(value: ReferenceValue) {
    setEditing(value);
    setCode(value.code);
    setLabel(value.label);
    setValueDescription(value.description ?? "");
    setIsActive(value.is_active);
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
    setEditing(null);
  }

  const columnCount = showValueDescription ? 5 : 4;

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">
            Substance Tracker / Configuration
          </p>
          <h1 className="text-base font-semibold text-foreground leading-tight">
            {title}
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">{description}</p>
        </div>
        <PermissionGate appId="substance_tracker" action={requiredAction}>
          <button
            onClick={openCreate}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New {title}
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
                  {title}
                </th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  Code
                </th>
                {showValueDescription && (
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                    Description
                  </th>
                )}
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  Active
                </th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr>
                  <td colSpan={columnCount} className="px-4 py-8 text-center text-muted-foreground text-sm">
                    Loading…
                  </td>
                </tr>
              ) : values.length === 0 ? (
                <tr>
                  <td colSpan={columnCount} className="px-4 py-12 text-center text-muted-foreground text-sm">
                    Nothing here yet.
                  </td>
                </tr>
              ) : (
                values.map((value) => (
                  <tr key={value.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3 text-foreground">{value.label}</td>
                    <td className="px-4 py-3">
                      <span className="font-mono text-xs text-muted-foreground">
                        {value.code}
                      </span>
                    </td>
                    {showValueDescription && (
                      <td className="px-4 py-3 max-w-80 truncate text-muted-foreground" title={value.description ?? ""}>
                        {value.description || <span className="text-muted-foreground/50">—</span>}
                      </td>
                    )}
                    <td className="px-4 py-3">
                      <span
                        className={
                          value.is_active
                            ? "inline-flex items-center rounded-full bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-600 dark:text-emerald-400"
                            : "inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground"
                        }
                      >
                        {value.is_active ? "Yes" : "No"}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-1">
                        <PermissionGate appId="substance_tracker" action={requiredAction}>
                          <button
                            onClick={() => openEdit(value)}
                            className="flex items-center justify-center size-7 rounded-md hover:bg-muted/50 transition-colors text-muted-foreground"
                          >
                            <Pencil className="size-3.5" />
                          </button>
                          <button
                            onClick={() => setDeleteTarget(value)}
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
        title={editing ? `Edit ${title}` : `New ${title}`}
      >
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">{title}</label>
            <input
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Code</label>
            <input
              value={code}
              onChange={(e) => setCode(e.target.value)}
              disabled={!!editing}
              placeholder="e.g. frozen"
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60"
            />
            {editing && (
              <p className="text-[11px] text-muted-foreground">
                The code is the stable identifier business logic keys on — it
                can&apos;t be changed once created.
              </p>
            )}
          </div>
          {showValueDescription && (
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">
                Description
              </label>
              <textarea
                value={valueDescription}
                onChange={(e) => setValueDescription(e.target.value)}
                maxLength={255}
                rows={2}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
              <p className="text-[11px] text-muted-foreground">
                Copied onto a substance&apos;s own description when this {title.toLowerCase()} is picked — still editable per substance afterward.
              </p>
            </div>
          )}
          <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
              className="rounded border-border"
            />
            Active
          </label>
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
              onClick={() => label.trim() && code.trim() && save()}
              disabled={saving || !label.trim() || !code.trim()}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={deleteTarget !== null}
        title={`Delete ${title.toLowerCase()}`}
        message={`Delete "${deleteTarget?.label}"? This cannot be undone.`}
        confirmLabel="Delete"
        pending={deleting}
        error={deleteError ? messageFor(deleteError) : null}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && remove(deleteTarget.id)}
      />
    </div>
  );
}
