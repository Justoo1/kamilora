"use client";

import { useState } from "react";
import { Plus, Pencil, Trash2, Loader2, X, Check } from "lucide-react";
import { cn } from "@/lib/utils";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";

export interface CvFieldConfig {
  key: string;
  label: string;
  type?: "text" | "textarea" | "date" | "number";
  min?: number;
  max?: number;
  /** Column length — the input refuses more (CB-10). */
  maxLength?: number;
  required?: boolean;
}

/**
 * One generic add/edit/delete list editor, reused for every CV section
 * (experience, education, professional orgs, publications, courses) by
 * varying `fields` and `summary` — replaces the old module's five
 * near-identical hand-written CV tables with a single component.
 */
export function CvSectionEditor<T extends { id: string }>({
  title,
  items,
  fields,
  summary,
  onAdd,
  onUpdate,
  onDelete,
  onChanged,
  canEdit,
  validate,
}: {
  title: string;
  items: T[];
  fields: CvFieldConfig[];
  summary: (item: T) => { primary: string; secondary?: string };
  onAdd: (data: Record<string, string | null>) => Promise<unknown>;
  onUpdate: (id: string, data: Record<string, string | null>) => Promise<unknown>;
  onDelete: (id: string) => Promise<unknown>;
  onChanged: () => void;
  canEdit: boolean;
  /** Extra client-side rules mirroring the API (e.g. To ≥ From). */
  validate?: (values: Record<string, string>) => FieldErrors;
}) {
  const [editingId, setEditingId] = useState<string | "new" | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [deleteTarget, setDeleteTarget] = useState<T | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  function startAdd() {
    setEditingId("new");
    setValues(Object.fromEntries(fields.map((f) => [f.key, ""])));
    setError(null);
    setFieldErrors({});
  }

  function startEdit(item: T) {
    setEditingId(item.id);
    setValues(
      Object.fromEntries(fields.map((f) => [f.key, String((item as Record<string, unknown>)[f.key] ?? "")])),
    );
    setError(null);
    setFieldErrors({});
  }

  function cancelEdit() {
    setEditingId(null);
    setValues({});
    setError(null);
    setFieldErrors({});
  }

  function setValue(key: string, value: string) {
    setValues((v) => ({ ...v, [key]: value }));
    setFieldErrors((errs) => clearField(errs, key));
  }

  async function handleSave() {
    // Every missing/invalid field at once, under its input (CB-18).
    const errs: FieldErrors = {};
    for (const f of fields) {
      if (f.required && !(values[f.key] ?? "").trim()) errs[f.key] = `${f.label} is required.`;
    }
    Object.assign(errs, validate?.(values) ?? {});
    setFieldErrors(errs);
    if (Object.keys(errs).length > 0) return;

    // Trim; blank optional fields go as null rather than "" or spaces.
    const payload = Object.fromEntries(
      fields.map((f) => [f.key, (values[f.key] ?? "").trim() || null]),
    );
    setBusy(true);
    setError(null);
    try {
      if (editingId === "new") {
        await onAdd(payload);
      } else if (editingId) {
        await onUpdate(editingId, payload);
      }
      toast("Saved");
      onChanged();
      cancelEdit();
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setError(formErrorFrom(err, "Failed to save."));
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteConfirm() {
    if (!deleteTarget) return;
    setBusy(true);
    setDeleteError(null);
    try {
      await onDelete(deleteTarget.id);
      setDeleteTarget(null);
      onChanged();
    } catch (err) {
      setDeleteError(formErrorFrom(err, "Failed to delete."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl flex items-center justify-between">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">{title}</h2>
        {canEdit && editingId === null && (
          <button
            onClick={startAdd}
            className="flex items-center gap-1 text-xs text-primary hover:underline"
          >
            <Plus className="size-3.5" />
            Add
          </button>
        )}
      </div>

      <div className="divide-y divide-border">
        {items.length === 0 && editingId === null && (
          <p className="px-4 py-4 text-sm text-muted-foreground">Nothing added yet.</p>
        )}

        {items.map((item) => {
          const { primary, secondary } = summary(item);
          if (editingId === item.id) {
            return (
              <div key={item.id} className="px-4 py-3">
                <EditForm
                  fields={fields}
                  values={values}
                  setValue={setValue}
                  onSave={handleSave}
                  onCancel={cancelEdit}
                  busy={busy}
                  error={error}
                  fieldErrors={fieldErrors}
                />
              </div>
            );
          }
          return (
            <div key={item.id} className="px-4 py-3 flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-sm text-foreground break-words">{primary}</p>
                {secondary && (
                  <p className="text-xs text-muted-foreground whitespace-pre-wrap break-words">
                    {secondary}
                  </p>
                )}
              </div>
              {canEdit && (
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    onClick={() => startEdit(item)}
                    aria-label={`Edit ${title} entry`}
                    title="Edit"
                    className="flex items-center justify-center size-7 rounded-md hover:bg-muted/50 transition-colors text-muted-foreground"
                  >
                    <Pencil className="size-3.5" />
                  </button>
                  <button
                    onClick={() => {
                      setDeleteError(null);
                      setDeleteTarget(item);
                    }}
                    disabled={busy}
                    aria-label={`Delete ${title} entry`}
                    title="Delete"
                    className="flex items-center justify-center size-7 rounded-md hover:bg-destructive/10 transition-colors text-destructive"
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                </div>
              )}
            </div>
          );
        })}

        {editingId === "new" && (
          <div className="px-4 py-3">
            <EditForm
              fields={fields}
              values={values}
              setValue={setValue}
              onSave={handleSave}
              onCancel={cancelEdit}
              busy={busy}
              error={error}
              fieldErrors={fieldErrors}
            />
          </div>
        )}
      </div>

      <ConfirmDialog
        open={deleteTarget !== null}
        title={`Delete ${title} entry`}
        message={
          deleteTarget
            ? `Delete "${summary(deleteTarget).primary || "this entry"}"? This can't be undone.`
            : ""
        }
        confirmLabel="Delete"
        destructive
        pending={busy}
        error={deleteError}
        onConfirm={handleDeleteConfirm}
        onCancel={() => {
          setDeleteTarget(null);
          setDeleteError(null);
        }}
      />
    </div>
  );
}

function EditForm({
  fields,
  values,
  setValue,
  onSave,
  onCancel,
  busy,
  error,
  fieldErrors,
}: {
  fields: CvFieldConfig[];
  values: Record<string, string>;
  setValue: (key: string, value: string) => void;
  onSave: () => void;
  onCancel: () => void;
  busy: boolean;
  error: string | null;
  fieldErrors: FieldErrors;
}) {
  return (
    <div className="flex flex-col gap-2.5">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        {fields.map((f) => {
          const id = `cv-${f.key}`;
          return (
            <div key={f.key} className={cn("flex flex-col gap-1", f.type === "textarea" && "sm:col-span-2")}>
              <label htmlFor={id} className="text-[11px] font-medium text-muted-foreground">
                {f.label}
                {f.required && <span className="text-destructive ml-0.5">*</span>}
              </label>
              {f.type === "textarea" ? (
                <textarea
                  id={id}
                  value={values[f.key] ?? ""}
                  onChange={(e) => setValue(f.key, e.target.value)}
                  maxLength={f.maxLength}
                  rows={3}
                  className="rounded-lg border border-border bg-background px-2.5 py-1.5 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary resize-none"
                />
              ) : (
                <input
                  id={id}
                  type={f.type === "date" ? "date" : f.type === "number" ? "number" : "text"}
                  min={f.type === "number" ? f.min : undefined}
                  max={f.type === "number" ? f.max : undefined}
                  step={f.type === "number" ? 1 : undefined}
                  maxLength={f.maxLength}
                  value={values[f.key] ?? ""}
                  onChange={(e) => setValue(f.key, e.target.value)}
                  aria-invalid={!!fieldErrors[f.key]}
                  className="rounded-lg border border-border bg-background px-2.5 py-1.5 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                />
              )}
              {fieldErrors[f.key] && <p className="text-xs text-destructive">{fieldErrors[f.key]}</p>}
            </div>
          );
        })}
      </div>
      {error && <p className="text-xs text-destructive">{error}</p>}
      <div className="flex items-center gap-2">
        <button
          onClick={onSave}
          disabled={busy}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
        >
          {busy ? <Loader2 className="size-3.5 animate-spin" /> : <Check className="size-3.5" />}
          Save
        </button>
        <button
          onClick={onCancel}
          disabled={busy}
          className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-xs font-medium hover:bg-muted/50 transition-colors"
        >
          <X className="size-3.5" />
          Cancel
        </button>
      </div>
    </div>
  );
}
