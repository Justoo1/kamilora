"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, AlertCircle, Loader2, Pencil, Trash2 } from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { Modal } from "@/components/shared/Modal";
import { ApiError } from "@/lib/api-client";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { sortRows } from "@/lib/list-sort";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

import {
  ClientPager,
  LIST_DEFAULTS,
  SearchBox,
  SortTh,
  TH_CLASS,
  pageSlice,
  useListFilters,
} from "./ListControls";

export interface LookupField {
  key: string;
  label: string;
  type: "text" | "number" | "textarea";
  required?: boolean;
  step?: string;
  /** Text: the column length (CB-10). */
  maxLength?: number;
  /** Number: bounds matching the schema (CB-06/07). */
  min?: number;
  max?: number;
  /** Pre-filled value on a new record (e.g. a floor's default sequence). */
  defaultValue?: string;
}

interface LookupItem {
  id: string;
  name: string;
  is_active: boolean;
}

const PAGE_SIZE = 50;

const INPUT_CLASS =
  "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

/** Client-side check for a number field — mirrors the schema's bounds and
 *  decimal places, and refuses rather than rounds (CB-06..09). */
function numberError(f: LookupField, raw: string): string | null {
  if (raw.trim() === "") return null;
  const n = Number(raw);
  if (!Number.isFinite(n)) return `${f.label} must be a number.`;
  if (f.min != null && n < f.min) {
    return f.min === 0 ? `${f.label} can't be negative.` : `${f.label} must be ${f.min} or more.`;
  }
  if (f.max != null && n > f.max) return `${f.label} must be ${f.max.toLocaleString()} or less.`;
  const decimals = f.step && f.step.includes(".") ? f.step.split(".")[1].length : 0;
  const [, fraction = ""] = raw.trim().split(".");
  if (fraction.length > decimals) {
    return decimals === 0
      ? `${f.label} must be a whole number.`
      : `${f.label} can have at most ${decimals} decimal places.`;
  }
  return null;
}

/** Shared list/create/edit/delete screen for Facility's near-identical
 * simple lookup entities (Floor, RoomType, Amenity, Service) — per ERP-522's
 * own subtask note that these "can share one generic table+form pattern
 * given how similar the lookup entities are." Rooms have distinct fields
 * (floor/room-type/capacity/amenities/status) and get their own page.
 *
 * The API returns each list whole, so search goes to the API (`q`) while
 * sorting and paging happen here; all three live in the URL. */
export function LookupConfigContent<T extends LookupItem>({
  title,
  entityLabel,
  queryKey,
  fetchList,
  create,
  update,
  remove,
  fields,
  extraColumns,
}: {
  title: string;
  entityLabel: string;
  queryKey: readonly unknown[];
  fetchList: (q?: string) => Promise<T[]>;
  create: (data: Record<string, unknown>) => Promise<T>;
  update: (id: string, data: Record<string, unknown>) => Promise<T>;
  remove: (id: string) => Promise<void>;
  fields: LookupField[];
  extraColumns?: {
    key: string;
    label: string;
    render: (item: T) => React.ReactNode;
    /** Value to sort this column by; omit for an unsortable column. */
    sortValue?: (item: T) => string | number | null;
    align?: "left" | "right";
  }[];
}) {
  const qc = useQueryClient();
  const { filters, setFilters, search, setSearch, sortState, onSort } = useListFilters(LIST_DEFAULTS);
  const [editing, setEditing] = useState<T | "new" | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<T | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const { data: items = [], isLoading: loading, error } = useQuery({
    queryKey: [...queryKey, { q: filters.q }],
    queryFn: () => fetchList(filters.q || undefined),
  });

  const sorted = sortRows(items, sortState, {
    name: (item) => item.name,
    is_active: (item) => (item.is_active ? 1 : 0),
    ...Object.fromEntries(
      (extraColumns ?? [])
        .filter((c) => c.sortValue)
        .map((c) => [c.key, (item: T) => c.sortValue!(item)]),
    ),
  });
  const { rows, page } = pageSlice(sorted, filters.page, PAGE_SIZE);

  function resetForm(next: Record<string, string>) {
    setValues(next);
    setFieldErrors({});
    setFormError(null);
  }

  function openCreate() {
    resetForm(Object.fromEntries(fields.map((f) => [f.key, f.defaultValue ?? ""])));
    setEditing("new");
  }

  function openEdit(item: T) {
    const record = item as unknown as Record<string, unknown>;
    resetForm(
      Object.fromEntries(fields.map((f) => [f.key, record[f.key] != null ? String(record[f.key]) : ""])),
    );
    setEditing(item);
  }

  function closeForm() {
    setEditing(null);
    setFieldErrors({});
    setFormError(null);
  }

  const { mutate: save, isPending: saving } = useMutation({
    mutationFn: () => {
      const payload: Record<string, unknown> = {};
      for (const f of fields) {
        const raw = (values[f.key] ?? "").trim();
        // Decimal fields go as the typed string so "12.50" isn't turned into
        // a float on the way; whole numbers go as numbers.
        payload[f.key] =
          f.type === "number"
            ? raw === ""
              ? null
              : f.step && f.step.includes(".")
                ? raw
                : Number(raw)
            : raw || null;
      }
      return editing !== "new" && editing ? update(editing.id, payload) : create(payload);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey });
      closeForm();
      toast("Saved");
    },
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    },
  });

  const { mutate: doDelete, isPending: deleting } = useMutation({
    mutationFn: (id: string) => remove(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey });
      setDeleteTarget(null);
      setDeleteError(null);
      toast("Deleted");
    },
    onError: (err) => {
      setDeleteError(err instanceof ApiError ? err.message : "Failed to delete.");
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    // Every problem at once, under its own field (CB-18).
    const errors: FieldErrors = {};
    for (const f of fields) {
      const raw = values[f.key] ?? "";
      if (f.required && !raw.trim()) errors[f.key] = `${f.label} is required.`;
      else if (f.type === "number") {
        const msg = numberError(f, raw);
        if (msg) errors[f.key] = msg;
      }
    }
    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length > 0) return;
    save();
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between gap-3 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">Facility / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight truncate">{title}</h1>
        </div>
        <PermissionGate appId="facility" action="manage_config">
          <button
            onClick={openCreate}
            className="flex shrink-0 items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New {entityLabel}
          </button>
        </PermissionGate>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <SearchBox
          value={search}
          onChange={setSearch}
          placeholder={`Search ${title.toLowerCase()}…`}
          label={`Search ${title.toLowerCase()}`}
        />
      </div>

      <div className="flex-1 overflow-auto p-4">
        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {error.message}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <SortTh field="name" state={sortState} onSort={onSort}>
                    Name
                  </SortTh>
                  {extraColumns?.map((c) =>
                    c.sortValue ? (
                      <SortTh key={c.key} field={c.key} state={sortState} onSort={onSort} align={c.align}>
                        {c.label}
                      </SortTh>
                    ) : (
                      <th key={c.key} className={cn(TH_CLASS, c.align === "right" && "text-right")}>
                        {c.label}
                      </th>
                    ),
                  )}
                  <SortTh field="is_active" state={sortState} onSort={onSort}>
                    Status
                  </SortTh>
                  <th className={cn(TH_CLASS, "text-right")}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {loading
                  ? Array.from({ length: 4 }).map((_, i) => (
                      <tr key={i} className="border-b border-border animate-pulse">
                        <td className="px-4 py-3">
                          <div className="h-3 bg-muted rounded w-32" />
                        </td>
                        {extraColumns?.map((c) => (
                          <td key={c.key} className="px-4 py-3">
                            <div className="h-3 bg-muted rounded w-20" />
                          </td>
                        ))}
                        <td className="px-4 py-3">
                          <div className="h-3 bg-muted rounded w-16" />
                        </td>
                        <td className="px-4 py-3" />
                      </tr>
                    ))
                  : rows.map((item) => (
                      <tr
                        key={item.id}
                        className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors"
                      >
                        <td className="px-4 py-3 text-foreground max-w-xs truncate" title={item.name}>
                          {item.name}
                        </td>
                        {extraColumns?.map((c) => (
                          <td
                            key={c.key}
                            className={cn("px-4 py-3 text-muted-foreground", c.align === "right" && "text-right tabular-nums")}
                          >
                            {c.render(item)}
                          </td>
                        ))}
                        <td className="px-4 py-3">
                          <span
                            className={cn(
                              "rounded-full px-2.5 py-0.5 text-xs font-medium",
                              item.is_active
                                ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                                : "bg-muted text-muted-foreground",
                            )}
                          >
                            {item.is_active ? "Active" : "Inactive"}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex items-center justify-end gap-1">
                            <PermissionGate appId="facility" action="manage_config">
                              <button
                                onClick={() => openEdit(item)}
                                aria-label={`Edit ${item.name}`}
                                title="Edit"
                                className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors"
                              >
                                <Pencil className="size-3.5" />
                              </button>
                            </PermissionGate>
                            <PermissionGate appId="facility" action="delete_config">
                              <button
                                onClick={() => {
                                  setDeleteError(null);
                                  setDeleteTarget(item);
                                }}
                                aria-label={`Delete ${item.name}`}
                                title="Delete"
                                className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-destructive hover:bg-destructive/5 transition-colors"
                              >
                                <Trash2 className="size-3.5" />
                              </button>
                            </PermissionGate>
                          </div>
                        </td>
                      </tr>
                    ))}
              </tbody>
            </table>
          </div>
          {!loading && items.length === 0 && (
            <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
              <p className="text-sm font-semibold text-foreground">No {title.toLowerCase()} found</p>
              <p className="text-xs text-muted-foreground">
                {filters.q ? `Nothing matches “${filters.q}”.` : "Create the first one to get started."}
              </p>
            </div>
          )}
          {!loading && (
            <ClientPager
              page={page}
              pageSize={PAGE_SIZE}
              total={sorted.length}
              onPage={(next) => setFilters({ page: next })}
            />
          )}
        </div>
      </div>

      <Modal
        open={editing !== null}
        onClose={closeForm}
        title={editing === "new" ? `New ${entityLabel}` : `Edit ${entityLabel}`}
      >
        <form onSubmit={handleSubmit} className="flex flex-col gap-4" noValidate>
          {formError && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {formError}
            </div>
          )}
          {fields.map((f) => {
            const fieldError = fieldErrors[f.key];
            const onChange = (v: string) => {
              setValues((prev) => ({ ...prev, [f.key]: v }));
              setFieldErrors((prev) => clearField(prev, f.key));
            };
            return (
              <div key={f.key} className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground" htmlFor={`lookup-${f.key}`}>
                  {f.label}
                  {f.required && <span className="text-destructive ml-0.5">*</span>}
                </label>
                {f.type === "textarea" ? (
                  <textarea
                    id={`lookup-${f.key}`}
                    value={values[f.key] ?? ""}
                    onChange={(e) => onChange(e.target.value)}
                    maxLength={f.maxLength}
                    rows={3}
                    aria-invalid={!!fieldError}
                    className={cn(INPUT_CLASS, fieldError && "border-destructive")}
                  />
                ) : (
                  <input
                    id={`lookup-${f.key}`}
                    type={f.type === "number" ? "number" : "text"}
                    step={f.step}
                    min={f.min}
                    max={f.max}
                    maxLength={f.type === "text" ? f.maxLength : undefined}
                    value={values[f.key] ?? ""}
                    onChange={(e) => onChange(e.target.value)}
                    aria-invalid={!!fieldError}
                    className={cn(INPUT_CLASS, fieldError && "border-destructive")}
                  />
                )}
                {fieldError && <p className="text-xs text-destructive">{fieldError}</p>}
              </div>
            );
          })}
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={closeForm}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </form>
      </Modal>

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title={`Delete ${entityLabel}`}>
        <p className="text-sm text-muted-foreground">
          Are you sure you want to delete <strong>{deleteTarget?.name}</strong>? This action cannot be
          undone. If it is in use, deactivate it instead.
        </p>
        {deleteError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {deleteError}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setDeleteTarget(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={() => deleteTarget && doDelete(deleteTarget.id)}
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
