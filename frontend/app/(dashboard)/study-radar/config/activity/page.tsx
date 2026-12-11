"use client";

/**
 * Study activity types — the catalogue milestone templates draw their lines
 * from. Each activity carries the status it represents on the ladder
 * (`status_id`), which is why the form needs the status list loaded too.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Pencil, Trash2, Loader2, AlertCircle } from "lucide-react";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { queryKeys } from "@/lib/query-keys";
import {
  createActivity,
  deleteActivity,
  fetchActivities,
  fetchStatuses,
  updateActivity,
  type StudyActivity,
} from "@/lib/study-radar";

type FormState = {
  code: string;
  name: string;
  status_id: string;
  sequence: string;
  is_default: boolean;
  is_core_milestone: boolean;
  include_on_email: boolean;
  is_active: boolean;
};

const EMPTY_FORM: FormState = {
  code: "",
  name: "",
  status_id: "",
  sequence: "10",
  is_default: false,
  is_core_milestone: false,
  include_on_email: false,
  is_active: true,
};

function ActivityContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<StudyActivity | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<StudyActivity | null>(null);

  const { data: activities = [], isLoading, error } = useQuery({
    queryKey: queryKeys.studyRadar.config.activities({ include_inactive: true }),
    queryFn: () => fetchActivities({ include_inactive: true }),
  });

  const { data: statuses = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.statuses(),
    queryFn: () => fetchStatuses(),
  });

  const statusName = (id: string) => statuses.find((s) => s.id === id)?.name ?? "—";

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: ["study-radar", "config", "activities"] });

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: () => {
      const payload = {
        name: form.name,
        status_id: form.status_id,
        sequence: Number(form.sequence),
        is_default: form.is_default,
        is_core_milestone: form.is_core_milestone,
        include_on_email: form.include_on_email,
        is_active: form.is_active,
      };
      return editing
        ? updateActivity(editing.id, payload)
        : createActivity({ ...payload, code: form.code });
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteActivity(id),
    onSuccess: () => {
      invalidate();
      setDeleteTarget(null);
    },
  });

  function openCreate() {
    setEditing(null);
    setForm({ ...EMPTY_FORM, status_id: statuses[0]?.id ?? "" });
    setShowForm(true);
  }

  function openEdit(activity: StudyActivity) {
    setEditing(activity);
    setForm({
      code: activity.code,
      name: activity.name,
      status_id: activity.status_id,
      sequence: String(activity.sequence),
      is_default: activity.is_default,
      is_core_milestone: activity.is_core_milestone,
      include_on_email: activity.include_on_email,
      is_active: activity.is_active,
    });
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
          <p className="text-[11px] text-muted-foreground">Projects / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Activity</h1>
          <p className="text-xs text-muted-foreground mt-0.5">Manage study activity types and definitions</p>
        </div>
        <PermissionGate appId="study_radar" action="configure">
          <button
            onClick={openCreate}
            disabled={statuses.length === 0}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors disabled:opacity-60"
          >
            <Plus className="size-3.5" />
            New Activity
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
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Activity</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Code</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Status</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Core Milestone</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Active</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-muted-foreground text-sm">Loading…</td>
                </tr>
              ) : activities.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center text-muted-foreground text-sm">No activities yet.</td>
                </tr>
              ) : (
                activities.map((activity) => (
                  <tr key={activity.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3 text-foreground">{activity.name}</td>
                    <td className="px-4 py-3">
                      <span className="font-mono text-xs text-muted-foreground">{activity.code}</span>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">{statusName(activity.status_id)}</td>
                    <td className="px-4 py-3 text-muted-foreground">{activity.is_core_milestone ? "Yes" : "No"}</td>
                    <td className="px-4 py-3">
                      <span
                        className={
                          activity.is_active
                            ? "inline-flex items-center rounded-full bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-600 dark:text-emerald-400"
                            : "inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground"
                        }
                      >
                        {activity.is_active ? "Yes" : "No"}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <PermissionGate appId="study_radar" action="configure">
                        <div className="flex items-center justify-end gap-1">
                          <button
                            onClick={() => openEdit(activity)}
                            className="flex items-center justify-center size-7 rounded-md hover:bg-muted/50 transition-colors text-muted-foreground"
                          >
                            <Pencil className="size-3.5" />
                          </button>
                          <button
                            onClick={() => setDeleteTarget(activity)}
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

      <Modal open={showForm} onClose={closeForm} title={editing ? "Edit Activity" : "New Activity"}>
        <div className="flex flex-col gap-3">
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
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Status</label>
            <select
              value={form.status_id}
              onChange={(e) => setForm((f) => ({ ...f, status_id: e.target.value }))}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              {statuses.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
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
          <div className="flex flex-col gap-2">
            <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
              <input
                type="checkbox"
                checked={form.is_core_milestone}
                onChange={(e) => setForm((f) => ({ ...f, is_core_milestone: e.target.checked }))}
                className="rounded border-border"
              />
              Core milestone
            </label>
            <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
              <input
                type="checkbox"
                checked={form.is_default}
                onChange={(e) => setForm((f) => ({ ...f, is_default: e.target.checked }))}
                className="rounded border-border"
              />
              Default on new templates
            </label>
            <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
              <input
                type="checkbox"
                checked={form.include_on_email}
                onChange={(e) => setForm((f) => ({ ...f, include_on_email: e.target.checked }))}
                className="rounded border-border"
              />
              Include on notification emails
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
              onClick={() => form.name.trim() && form.code.trim() && form.status_id && save()}
              disabled={saving || !form.name.trim() || !form.code.trim() || !form.status_id}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </div>
      </Modal>

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title="Delete Activity">
        <p className="text-sm text-muted-foreground">
          Delete activity <strong>{deleteTarget?.name}</strong>? This cannot be undone.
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

export default function ActivityPage() {
  return (
    <PermissionGate appId="study_radar" action="read" fallback={<AccessDenied />}>
      <ActivityContent />
    </PermissionGate>
  );
}
