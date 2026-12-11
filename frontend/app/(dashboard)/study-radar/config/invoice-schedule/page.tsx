"use client";

/**
 * Invoice schedule templates — the billing stages a study's schedule is
 * generated from. Like the status ladder, the percentages across templates
 * sharing a study type should sum to 100 (spec 9.10), so the ladder check
 * from the backend is surfaced the same way.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Plus, Pencil, Trash2, Loader2, AlertCircle } from "lucide-react";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { Modal } from "@/components/shared/Modal";
import { queryKeys } from "@/lib/query-keys";
import {
  createInvoiceScheduleTemplate,
  deleteInvoiceScheduleTemplate,
  fetchInvoiceLadderCheck,
  fetchInvoiceScheduleTemplates,
  fetchReferenceValues,
  fetchStatuses,
  updateInvoiceScheduleTemplate,
  type InvoiceScheduleTemplate,
} from "@/lib/study-radar";

type FormState = {
  code: string;
  name: string;
  percentage: string;
  sequence: string;
  status_to_invoice_at_id: string;
  study_type_ids: string[];
  is_default: boolean;
  is_active: boolean;
};

const EMPTY_FORM: FormState = {
  code: "",
  name: "",
  percentage: "0",
  sequence: "10",
  status_to_invoice_at_id: "",
  study_type_ids: [],
  is_default: false,
  is_active: true,
};

function InvoiceScheduleContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<InvoiceScheduleTemplate | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<InvoiceScheduleTemplate | null>(null);

  const { data: templates = [], isLoading, error } = useQuery({
    queryKey: queryKeys.studyRadar.config.invoiceTemplates({ include_inactive: true }),
    queryFn: () => fetchInvoiceScheduleTemplates({ include_inactive: true }),
  });

  const { data: ladder } = useQuery({
    queryKey: queryKeys.studyRadar.config.invoiceLadderCheck({}),
    queryFn: () => fetchInvoiceLadderCheck(),
  });

  const { data: studyTypes = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.referenceValues("study_type"),
    queryFn: () => fetchReferenceValues({ domain: "study_type" }),
  });

  const { data: statuses = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.statuses(),
    queryFn: () => fetchStatuses(),
  });

  const studyTypeLabel = (ids: string[]) =>
    ids.length === 0
      ? "All study types"
      : ids.map((id) => studyTypes.find((t) => t.id === id)?.label ?? "?").join(", ");

  const statusName = (id: string | null) =>
    id ? statuses.find((s) => s.id === id)?.name ?? "—" : "—";

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["study-radar", "config", "invoice-templates"] });
    qc.invalidateQueries({ queryKey: ["study-radar", "config", "invoice-ladder"] });
  };

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: () => {
      const payload = {
        name: form.name,
        percentage: form.percentage,
        sequence: Number(form.sequence),
        status_to_invoice_at_id: form.status_to_invoice_at_id || null,
        study_type_ids: form.study_type_ids,
        is_default: form.is_default,
        is_active: form.is_active,
      };
      return editing
        ? updateInvoiceScheduleTemplate(editing.id, payload)
        : createInvoiceScheduleTemplate({ ...payload, code: form.code });
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteInvoiceScheduleTemplate(id),
    onSuccess: () => {
      invalidate();
      setDeleteTarget(null);
    },
  });

  function openCreate() {
    setEditing(null);
    setForm(EMPTY_FORM);
    setShowForm(true);
  }

  function openEdit(template: InvoiceScheduleTemplate) {
    setEditing(template);
    setForm({
      code: template.code,
      name: template.name,
      percentage: template.percentage,
      sequence: String(template.sequence),
      status_to_invoice_at_id: template.status_to_invoice_at_id ?? "",
      study_type_ids: template.study_type_ids,
      is_default: template.is_default,
      is_active: template.is_active,
    });
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
    setEditing(null);
  }

  function toggleStudyType(id: string) {
    setForm((f) => ({
      ...f,
      study_type_ids: f.study_type_ids.includes(id)
        ? f.study_type_ids.filter((x) => x !== id)
        : [...f.study_type_ids, id],
    }));
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Projects / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Invoice Schedule Config</h1>
          <p className="text-xs text-muted-foreground mt-0.5">Configure invoice schedule templates for study billing</p>
          {ladder && (
            <span
              className={
                ladder.is_balanced
                  ? "inline-flex items-center gap-1.5 text-xs text-emerald-600 dark:text-emerald-400 mt-1"
                  : "inline-flex items-center gap-1.5 text-xs text-amber-600 dark:text-amber-400 mt-1"
              }
            >
              {ladder.is_balanced ? (
                <CheckCircle2 className="h-3.5 w-3.5" />
              ) : (
                <AlertTriangle className="h-3.5 w-3.5" />
              )}
              {ladder.message}
            </span>
          )}
        </div>
        <PermissionGate appId="study_radar" action="configure">
          <button
            onClick={openCreate}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New Template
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
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Template Name</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Trigger</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">% of Total</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Study Types</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Active</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-muted-foreground text-sm">Loading…</td>
                </tr>
              ) : templates.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center text-muted-foreground text-sm">No templates yet.</td>
                </tr>
              ) : (
                templates.map((template) => (
                  <tr key={template.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3 text-foreground">{template.name}</td>
                    <td className="px-4 py-3 text-muted-foreground">{statusName(template.status_to_invoice_at_id)}</td>
                    <td className="px-4 py-3 text-muted-foreground">{Number(template.percentage).toFixed(2)}%</td>
                    <td className="px-4 py-3 text-muted-foreground">{studyTypeLabel(template.study_type_ids)}</td>
                    <td className="px-4 py-3">
                      <span
                        className={
                          template.is_active
                            ? "inline-flex items-center rounded-full bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-600 dark:text-emerald-400"
                            : "inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground"
                        }
                      >
                        {template.is_active ? "Yes" : "No"}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <PermissionGate appId="study_radar" action="configure">
                        <div className="flex items-center justify-end gap-1">
                          <button
                            onClick={() => openEdit(template)}
                            className="flex items-center justify-center size-7 rounded-md hover:bg-muted/50 transition-colors text-muted-foreground"
                          >
                            <Pencil className="size-3.5" />
                          </button>
                          <button
                            onClick={() => setDeleteTarget(template)}
                            className="flex items-center justify-center size-7 rounded-md hover:bg-destructive/10 transition-colors text-destructive"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </div>
                      </PermissionGate>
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
        title={editing ? "Edit Template" : "New Template"}
        maxWidth="max-w-lg"
      >
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Name</label>
              <input
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Code</label>
              <input
                value={form.code}
                onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))}
                disabled={!!editing}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Percentage</label>
              <DecimalInput
                value={form.percentage}
                onChange={(value) => setForm((f) => ({ ...f, percentage: value }))}
                decimalPlaces={2}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Sequence</label>
              <input
                type="number"
                value={form.sequence}
                onChange={(e) => setForm((f) => ({ ...f, sequence: e.target.value }))}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Trigger status</label>
            <select
              value={form.status_to_invoice_at_id}
              onChange={(e) => setForm((f) => ({ ...f, status_to_invoice_at_id: e.target.value }))}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              <option value="">— None —</option>
              {statuses.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Study types</label>
            <div className="flex flex-wrap gap-2 rounded-lg border border-border bg-background p-2">
              {studyTypes.length === 0 && (
                <span className="text-xs text-muted-foreground px-1 py-1">No study types configured yet.</span>
              )}
              {studyTypes.map((t) => (
                <label
                  key={t.id}
                  className="flex items-center gap-1.5 rounded-md border border-border px-2 py-1 text-xs cursor-pointer hover:bg-muted/50"
                >
                  <input
                    type="checkbox"
                    checked={form.study_type_ids.includes(t.id)}
                    onChange={() => toggleStudyType(t.id)}
                    className="rounded border-border"
                  />
                  {t.label}
                </label>
              ))}
            </div>
            <p className="text-[11px] text-muted-foreground">Leave all unchecked to apply to every study type.</p>
          </div>

          <div className="flex items-center gap-4">
            <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
              <input
                type="checkbox"
                checked={form.is_default}
                onChange={(e) => setForm((f) => ({ ...f, is_default: e.target.checked }))}
                className="rounded border-border"
              />
              Default
            </label>
            <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
              <input
                type="checkbox"
                checked={form.is_active}
                onChange={(e) => setForm((f) => ({ ...f, is_active: e.target.checked }))}
                className="rounded border-border"
              />
              Active
            </label>
          </div>

          {saveError && <p className="text-xs text-destructive">{saveError.message}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <button
              onClick={closeForm}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={() => form.name.trim() && form.code.trim() && save()}
              disabled={saving || !form.name.trim() || !form.code.trim()}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </div>
      </Modal>

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title="Delete Template">
        <p className="text-sm text-muted-foreground">
          Delete template <strong>{deleteTarget?.name}</strong>? This cannot be undone.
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

export default function InvoiceSchedulePage() {
  return (
    <PermissionGate appId="study_radar" action="read" fallback={<AccessDenied />}>
      <InvoiceScheduleContent />
    </PermissionGate>
  );
}
