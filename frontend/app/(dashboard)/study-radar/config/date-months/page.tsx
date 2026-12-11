"use client";

/**
 * Calendar month definitions for study scheduling. A flat table of explicit
 * rows rather than a computed calendar: business-day counts vary by site
 * holiday calendar, so the number here is one someone actually verified.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Pencil, Trash2, Loader2, AlertCircle } from "lucide-react";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { queryKeys } from "@/lib/query-keys";
import {
  createDateMonth,
  deleteDateMonth,
  fetchDateMonths,
  updateDateMonth,
  type DateMonth,
} from "@/lib/study-radar";

type FormState = {
  name: string;
  start_date: string;
  end_date: string;
  business_days: string;
  is_active: boolean;
};

const EMPTY_FORM: FormState = {
  name: "",
  start_date: "",
  end_date: "",
  business_days: "0",
  is_active: true,
};

function DateMonthsContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<DateMonth | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<DateMonth | null>(null);

  const { data: months = [], isLoading, error } = useQuery({
    queryKey: queryKeys.studyRadar.config.dateMonths({ include_inactive: true }),
    queryFn: () => fetchDateMonths({ include_inactive: true }),
  });

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: ["study-radar", "config", "date-months"] });

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: () => {
      const payload = {
        name: form.name,
        start_date: form.start_date,
        end_date: form.end_date,
        business_days: Number(form.business_days) || 0,
        is_active: form.is_active,
      };
      return editing ? updateDateMonth(editing.id, payload) : createDateMonth(payload);
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteDateMonth(id),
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

  function openEdit(month: DateMonth) {
    setEditing(month);
    setForm({
      name: month.name,
      start_date: month.start_date,
      end_date: month.end_date,
      business_days: String(month.business_days),
      is_active: month.is_active,
    });
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
    setEditing(null);
  }

  const rangeInvalid = form.start_date && form.end_date && form.end_date < form.start_date;

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Projects / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Date Months</h1>
          <p className="text-xs text-muted-foreground mt-0.5">Configure calendar month definitions for study scheduling</p>
        </div>
        <PermissionGate appId="study_radar" action="configure">
          <button
            onClick={openCreate}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New Month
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
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Month</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Start Date</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">End Date</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Business Days</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Active</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-muted-foreground text-sm">Loading…</td>
                </tr>
              ) : months.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center text-muted-foreground text-sm">No months yet.</td>
                </tr>
              ) : (
                months.map((month) => (
                  <tr key={month.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3 text-foreground">{month.name}</td>
                    <td className="px-4 py-3 text-muted-foreground">{month.start_date}</td>
                    <td className="px-4 py-3 text-muted-foreground">{month.end_date}</td>
                    <td className="px-4 py-3 text-muted-foreground">{month.business_days}</td>
                    <td className="px-4 py-3">
                      <span
                        className={
                          month.is_active
                            ? "inline-flex items-center rounded-full bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-600 dark:text-emerald-400"
                            : "inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground"
                        }
                      >
                        {month.is_active ? "Yes" : "No"}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <PermissionGate appId="study_radar" action="configure">
                        <div className="flex items-center justify-end gap-1">
                          <button
                            onClick={() => openEdit(month)}
                            className="flex items-center justify-center size-7 rounded-md hover:bg-muted/50 transition-colors text-muted-foreground"
                          >
                            <Pencil className="size-3.5" />
                          </button>
                          <button
                            onClick={() => setDeleteTarget(month)}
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

      <Modal open={showForm} onClose={closeForm} title={editing ? "Edit Month" : "New Month"}>
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Month</label>
            <input
              value={form.name}
              onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
              placeholder="e.g. January 2026"
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Start Date</label>
              <input
                type="date"
                value={form.start_date}
                onChange={(e) => setForm((f) => ({ ...f, start_date: e.target.value }))}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">End Date</label>
              <input
                type="date"
                value={form.end_date}
                onChange={(e) => setForm((f) => ({ ...f, end_date: e.target.value }))}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
          </div>
          {rangeInvalid && (
            <p className="text-xs text-destructive">End date can&apos;t be before the start date.</p>
          )}
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Business Days</label>
            <input
              type="number"
              min={0}
              value={form.business_days}
              onChange={(e) => setForm((f) => ({ ...f, business_days: e.target.value }))}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            <input
              type="checkbox"
              checked={form.is_active}
              onChange={(e) => setForm((f) => ({ ...f, is_active: e.target.checked }))}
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
              onClick={() =>
                form.name.trim() && form.start_date && form.end_date && !rangeInvalid && save()
              }
              disabled={saving || !form.name.trim() || !form.start_date || !form.end_date || !!rangeInvalid}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </div>
      </Modal>

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title="Delete Month">
        <p className="text-sm text-muted-foreground">
          Delete <strong>{deleteTarget?.name}</strong>? This cannot be undone.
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

export default function DateMonthsPage() {
  return (
    <PermissionGate appId="study_radar" action="read" fallback={<AccessDenied />}>
      <DateMonthsContent />
    </PermissionGate>
  );
}
