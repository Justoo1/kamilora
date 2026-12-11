"use client";

/**
 * CRUD for the four PK catalogue lists that share one `{name, active, ...}`
 * shape with one or two numeric metrics bolted on — PK Models (`cost`), PK
 * Expenses (`cost`), PK Samples (`time`), PK Productions (`labor_rate`,
 * `est_hours`). `fields` is what varies between the four call sites; the
 * list/modal/bulk-delete chrome around it is identical, so it lives here
 * once rather than four times.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { Loader2, Plus, Trash2 } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { ListPage, ListTable, PrimaryButton, StatusPill, Td, Th, Tr } from "@/components/erp";
import { ApiError } from "@/lib/api-client";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

export interface MetricField {
  key: string;
  label: string;
}

export interface MetricValue {
  id: string;
  name: string;
  active: boolean;
}

/** Reads a numeric-metric field without requiring every call site's own
 *  response type (`PkListValue`, `PkSample`, `PkProduction`, …) to carry an
 *  index signature just to satisfy this generic component. */
function metricOf(value: MetricValue, key: string): unknown {
  return (value as unknown as Record<string, unknown>)[key];
}

interface PtMetricListPageProps<T extends MetricValue> {
  title: string;
  description?: string;
  fields: MetricField[];
  queryKey: QueryKey;
  fetchAll: () => Promise<T[]>;
  createValue: (data: Record<string, unknown>) => Promise<T>;
  updateValue: (id: string, data: Record<string, unknown>) => Promise<T>;
  removeValue: (id: string) => Promise<void>;
  bulkDeleteValues: (ids: string[]) => Promise<{ deleted: number }>;
}

export function PtMetricListPage<T extends MetricValue>(props: PtMetricListPageProps<T>) {
  return (
    <PermissionGate appId="pt_costing" action="read" fallback={<AccessDenied />}>
      <PtMetricListPageContent {...props} />
    </PermissionGate>
  );
}

function PtMetricListPageContent<T extends MetricValue>({
  title,
  description,
  fields,
  queryKey,
  fetchAll,
  createValue,
  updateValue,
  removeValue,
  bulkDeleteValues,
}: PtMetricListPageProps<T>) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<T | null>(null);
  const [name, setName] = useState("");
  const [active, setActive] = useState(true);
  const [fieldValues, setFieldValues] = useState<Record<string, string>>({});
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<T | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmingBulkDelete, setConfirmingBulkDelete] = useState(false);

  const {
    data: values = [],
    isLoading,
    error,
  } = useQuery({ queryKey, queryFn: fetchAll });

  function invalidate() {
    qc.invalidateQueries({ queryKey });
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
      const payload: Record<string, unknown> = { name: name.trim(), active };
      for (const f of fields) payload[f.key] = fieldValues[f.key] ?? "0";
      return editing ? updateValue(editing.id, payload) : createValue(payload);
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting } = useMutation({
    mutationFn: (id: string) => removeValue(id),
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
    mutationFn: () => bulkDeleteValues([...selected]),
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
    setFieldValues(Object.fromEntries(fields.map((f) => [f.key, "0"])));
    setShowForm(true);
  }

  function openEdit(value: T) {
    setEditing(value);
    setName(value.name);
    setActive(value.active);
    setFieldValues(
      Object.fromEntries(fields.map((f) => [f.key, String(metricOf(value, f.key) ?? "0")])),
    );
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
    selected.size === 1 ? `this ${title.toLowerCase().slice(0, -1)}` : `these ${selected.size} ${title.toLowerCase()}`;

  return (
    <ListPage
      title={title}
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
              New {title.replace(/s$/, "")}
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
      {description && <p className="px-4 pt-3 text-xs text-muted-foreground">{description}</p>}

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
                <Th>Name</Th>
                {fields.map((f) => (
                  <Th key={f.key} align="right">
                    {f.label}
                  </Th>
                ))}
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
                {fields.map((f) => (
                  <Td key={f.key} align="right">
                    <span className="tabular-nums">
                      {Number(metricOf(value, f.key) ?? 0).toFixed(2)}
                    </span>
                  </Td>
                ))}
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

      <Modal
        open={showForm}
        onClose={closeForm}
        title={editing ? `Edit ${title.replace(/s$/, "")}` : `New ${title.replace(/s$/, "")}`}
      >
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
          {fields.map((f) => (
            <div key={f.key} className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">{f.label}</label>
              <input
                value={fieldValues[f.key] ?? ""}
                onChange={(e) =>
                  setFieldValues((prev) => ({ ...prev, [f.key]: e.target.value }))
                }
                inputMode="decimal"
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
              />
            </div>
          ))}
          <label className="flex items-center gap-2 text-sm text-foreground">
            <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
            Active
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
        title={`Delete ${title.replace(/s$/, "")}`}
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
        title={`Delete ${title.toLowerCase()}`}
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
