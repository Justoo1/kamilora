"use client";

/**
 * CRUD for one domain of `sr_reference_value` (spec 4.3's collapsed pick-lists).
 *
 * Species and Study Type render through this one component rather than two
 * near-identical files — both are `{code, label, sequence, is_active}` against
 * the exact same three endpoints, distinguished only by `domain`.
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
} from "@/lib/study-radar";
import { queryKeys } from "@/lib/query-keys";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";

type ExtraFieldConfig = {
  /** Key inside the `extra` JSON blob. */
  key: string;
  label: string;
};

type Props = {
  domain: ReferenceDomain;
  title: string;
  description: string;
  /** One optional free-text field stored in `extra`, e.g. Species' Common Name. */
  extraField?: ExtraFieldConfig;
};

export function ReferenceValueListPage({
  domain,
  title,
  description,
  extraField,
}: Props) {
  return (
    <PermissionGate appId="study_radar" action="read" fallback={<AccessDenied />}>
      <ReferenceValueListPageContent
        domain={domain}
        title={title}
        description={description}
        extraField={extraField}
      />
    </PermissionGate>
  );
}

function ReferenceValueListPageContent({
  domain,
  title,
  description,
  extraField,
}: Props) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<ReferenceValue | null>(null);
  const [code, setCode] = useState("");
  const [label, setLabel] = useState("");
  const [extraValue, setExtraValue] = useState("");
  const [isActive, setIsActive] = useState(true);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<ReferenceValue | null>(null);

  const { data: values = [], isLoading, error } = useQuery({
    queryKey: queryKeys.studyRadar.config.referenceValues(domain),
    queryFn: () => fetchReferenceValues({ domain, include_inactive: true }),
  });

  const invalidate = () =>
    qc.invalidateQueries({
      queryKey: queryKeys.studyRadar.config.referenceValues(domain),
    });

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: () => {
      const extra = extraField && extraValue.trim()
        ? { [extraField.key]: extraValue.trim() }
        : {};
      return editing
        ? updateReferenceValue(editing.id, { label, is_active: isActive, extra })
        : createReferenceValue({ domain, code, label, is_active: isActive, extra });
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting } = useMutation({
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
    setExtraValue("");
    setIsActive(true);
    setShowForm(true);
  }

  function openEdit(value: ReferenceValue) {
    setEditing(value);
    setCode(value.code);
    setLabel(value.label);
    setExtraValue(extraField ? String(value.extra?.[extraField.key] ?? "") : "");
    setIsActive(value.is_active);
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
    setEditing(null);
  }

  const columnCount = 3 + (extraField ? 1 : 0) + 1;

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Projects / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">{title}</h1>
          <p className="text-xs text-muted-foreground mt-0.5">{description}</p>
        </div>
        <PermissionGate appId="study_radar" action="configure">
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
            {error.message}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">{title}</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Code</th>
                {extraField && (
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">{extraField.label}</th>
                )}
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Active</th>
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
                      <span className="font-mono text-xs text-muted-foreground">{value.code}</span>
                    </td>
                    {extraField && (
                      <td className="px-4 py-3 text-muted-foreground">
                        {String(value.extra?.[extraField.key] ?? "—")}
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
                        <PermissionGate appId="study_radar" action="configure">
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

      <Modal open={showForm} onClose={closeForm} title={editing ? `Edit ${title}` : `New ${title}`}>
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
              placeholder="e.g. DOG"
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60"
            />
            {editing && (
              <p className="text-[11px] text-muted-foreground">
                The code is the stable identifier business logic keys on — it can&apos;t be changed once created.
              </p>
            )}
          </div>
          {extraField && (
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">{extraField.label}</label>
              <input
                value={extraValue}
                onChange={(e) => setExtraValue(e.target.value)}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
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
          {saveError && <p className="text-xs text-destructive">{saveError.message}</p>}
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

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title={`Delete ${title}`}>
        <p className="text-sm text-muted-foreground">
          Delete <strong>{deleteTarget?.label}</strong>? This cannot be undone.
        </p>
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
