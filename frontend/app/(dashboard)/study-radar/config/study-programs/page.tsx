"use client";

/**
 * Client study programs — named packages of studies agreed with a client up
 * front. `studies_included` is entered here, not derived from a live count:
 * a program is set up before any of its studies necessarily exist yet.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Pencil, Trash2, Loader2, AlertCircle } from "lucide-react";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { queryKeys } from "@/lib/query-keys";
import { getPartners } from "@/lib/partners";
import {
  createStudyProgram,
  deleteStudyProgram,
  fetchStudyPrograms,
  updateStudyProgram,
  type StudyProgram,
} from "@/lib/study-radar";

type FormState = {
  code: string;
  name: string;
  client_partner_id: string;
  studies_included: string;
  is_active: boolean;
};

const EMPTY_FORM: FormState = {
  code: "",
  name: "",
  client_partner_id: "",
  studies_included: "0",
  is_active: true,
};

function StudyProgramsContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<StudyProgram | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<StudyProgram | null>(null);

  const { data: programs = [], isLoading, error } = useQuery({
    queryKey: queryKeys.studyRadar.config.studyPrograms({ include_inactive: true }),
    queryFn: () => fetchStudyPrograms({ include_inactive: true }),
  });

  const { data: partnerPage } = useQuery({
    queryKey: queryKeys.partners.list({ is_customer: true, size: 100 }),
    queryFn: () => getPartners({ is_customer: true, size: 100 }),
  });
  const partners = partnerPage?.items ?? [];

  const clientName = (id: string) => partners.find((p) => p.id === id)?.name ?? "—";

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: ["study-radar", "config", "study-programs"] });

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: () => {
      const payload = {
        name: form.name,
        client_partner_id: form.client_partner_id,
        studies_included: Number(form.studies_included) || 0,
        is_active: form.is_active,
      };
      return editing
        ? updateStudyProgram(editing.id, payload)
        : createStudyProgram({ ...payload, code: form.code });
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const { mutate: remove, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteStudyProgram(id),
    onSuccess: () => {
      invalidate();
      setDeleteTarget(null);
    },
  });

  function openCreate() {
    setEditing(null);
    setForm({ ...EMPTY_FORM, client_partner_id: partners[0]?.id ?? "" });
    setShowForm(true);
  }

  function openEdit(program: StudyProgram) {
    setEditing(program);
    setForm({
      code: program.code,
      name: program.name,
      client_partner_id: program.client_partner_id,
      studies_included: String(program.studies_included),
      is_active: program.is_active,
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
          <h1 className="text-base font-semibold text-foreground leading-tight">Study Programs</h1>
          <p className="text-xs text-muted-foreground mt-0.5">Manage client study programs and packages</p>
        </div>
        <PermissionGate appId="study_radar" action="configure">
          <button
            onClick={openCreate}
            disabled={partners.length === 0}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors disabled:opacity-60"
          >
            <Plus className="size-3.5" />
            New Program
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
        {partners.length === 0 && !error && (
          <div className="flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-xs text-amber-600 dark:text-amber-400 mb-4">
            <AlertCircle className="size-3.5 shrink-0" />
            No customer contacts yet — add one under Partners before creating a program.
          </div>
        )}

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Program Name</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Code</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Client</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Studies Included</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Active</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-muted-foreground text-sm">Loading…</td>
                </tr>
              ) : programs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center text-muted-foreground text-sm">No programs yet.</td>
                </tr>
              ) : (
                programs.map((program) => (
                  <tr key={program.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3 text-foreground">{program.name}</td>
                    <td className="px-4 py-3">
                      <span className="font-mono text-xs text-muted-foreground">{program.code}</span>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">{clientName(program.client_partner_id)}</td>
                    <td className="px-4 py-3 text-muted-foreground">{program.studies_included}</td>
                    <td className="px-4 py-3">
                      <span
                        className={
                          program.is_active
                            ? "inline-flex items-center rounded-full bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-600 dark:text-emerald-400"
                            : "inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground"
                        }
                      >
                        {program.is_active ? "Yes" : "No"}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <PermissionGate appId="study_radar" action="configure">
                        <div className="flex items-center justify-end gap-1">
                          <button
                            onClick={() => openEdit(program)}
                            className="flex items-center justify-center size-7 rounded-md hover:bg-muted/50 transition-colors text-muted-foreground"
                          >
                            <Pencil className="size-3.5" />
                          </button>
                          <button
                            onClick={() => setDeleteTarget(program)}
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

      <Modal open={showForm} onClose={closeForm} title={editing ? "Edit Program" : "New Program"}>
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Program Name</label>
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
            <label className="text-xs font-medium text-muted-foreground">Client</label>
            <select
              value={form.client_partner_id}
              onChange={(e) => setForm((f) => ({ ...f, client_partner_id: e.target.value }))}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              {partners.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Studies Included</label>
            <input
              type="number"
              min={0}
              value={form.studies_included}
              onChange={(e) => setForm((f) => ({ ...f, studies_included: e.target.value }))}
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
              onClick={() => form.name.trim() && form.code.trim() && form.client_partner_id && save()}
              disabled={saving || !form.name.trim() || !form.code.trim() || !form.client_partner_id}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </div>
      </Modal>

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title="Delete Program">
        <p className="text-sm text-muted-foreground">
          Delete program <strong>{deleteTarget?.name}</strong>? This cannot be undone.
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

export default function StudyProgramsPage() {
  return (
    <PermissionGate appId="study_radar" action="read" fallback={<AccessDenied />}>
      <StudyProgramsContent />
    </PermissionGate>
  );
}
