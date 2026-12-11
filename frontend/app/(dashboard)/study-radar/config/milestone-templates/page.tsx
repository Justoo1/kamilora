"use client";

/**
 * Milestone template headers. Editing the line sequence itself (which
 * activities, in what order, with what offsets) is a bigger surface than a
 * pick-list — this page manages the template record: its name, code, the
 * study type it applies to, and whether it's the default for that type.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Pencil, Trash2, Loader2, AlertCircle } from "lucide-react";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { queryKeys } from "@/lib/query-keys";
import {
  addMilestoneTemplateLine,
  createMilestoneTemplate,
  deleteMilestoneTemplate,
  deleteMilestoneTemplateLine,
  fetchActivities,
  fetchMilestoneTemplates,
  fetchReferenceValues,
  updateMilestoneTemplate,
  updateMilestoneTemplateLine,
  type MilestoneTemplate,
  type MilestoneTemplateLine,
  type MilestoneTemplateLineInput,
} from "@/lib/study-radar";

type FormState = {
  code: string;
  name: string;
  study_type_id: string;
  is_default_for_type: boolean;
  is_active: boolean;
};

const EMPTY_FORM: FormState = {
  code: "",
  name: "",
  study_type_id: "",
  is_default_for_type: false,
  is_active: true,
};

/** One row in the lines editor. Local-only until saved — `id` is null for a
 *  line the user has added in this session but not yet persisted, so the
 *  save step knows to create it rather than patch it. */
type LineDraft = {
  key: string;
  id: string | null;
  activity_id: string;
  previous_activity_id: string;
  sequence: string;
  offset_days_from_previous: string;
  duration_days: string;
  is_core_milestone: boolean;
};

let lineKeySeq = 0;
function newLineKey(): string {
  lineKeySeq += 1;
  return `new-${lineKeySeq}`;
}

function emptyLine(sequenceHint: number): LineDraft {
  return {
    key: newLineKey(),
    id: null,
    activity_id: "",
    previous_activity_id: "",
    sequence: String(sequenceHint),
    offset_days_from_previous: "0",
    duration_days: "0",
    is_core_milestone: false,
  };
}

function lineFromServer(line: MilestoneTemplateLine): LineDraft {
  return {
    key: line.id,
    id: line.id,
    activity_id: line.activity_id,
    previous_activity_id: line.previous_activity_id ?? "",
    sequence: String(line.sequence),
    offset_days_from_previous: String(line.offset_days_from_previous),
    duration_days: String(line.duration_days),
    is_core_milestone: line.is_core_milestone,
  };
}

function toLineInput(line: LineDraft): MilestoneTemplateLineInput {
  return {
    activity_id: line.activity_id,
    previous_activity_id: line.previous_activity_id || null,
    sequence: Number(line.sequence) || 10,
    offset_days_from_previous: Number(line.offset_days_from_previous) || 0,
    duration_days: Number(line.duration_days) || 0,
    is_core_milestone: line.is_core_milestone,
  };
}

/** What actually changed on an existing line, or `null` if nothing did —
 *  resending an unchanged field would manufacture an audit entry for an edit
 *  nobody made. `activity_id` is deliberately absent: the API does not let a
 *  line's activity be patched, so a change there is handled as a
 *  delete-and-recreate instead (see the save step). */
function diffLine(
  current: LineDraft,
  original: MilestoneTemplateLine,
): Partial<Omit<MilestoneTemplateLineInput, "activity_id">> | null {
  const patch: Partial<Omit<MilestoneTemplateLineInput, "activity_id">> = {};
  const prevActivity = current.previous_activity_id || null;
  if (prevActivity !== (original.previous_activity_id ?? null)) {
    patch.previous_activity_id = prevActivity;
  }
  const sequence = Number(current.sequence) || 10;
  if (sequence !== original.sequence) patch.sequence = sequence;
  const offset = Number(current.offset_days_from_previous) || 0;
  if (offset !== original.offset_days_from_previous) patch.offset_days_from_previous = offset;
  const duration = Number(current.duration_days) || 0;
  if (duration !== original.duration_days) patch.duration_days = duration;
  if (current.is_core_milestone !== original.is_core_milestone) {
    patch.is_core_milestone = current.is_core_milestone;
  }
  return Object.keys(patch).length > 0 ? patch : null;
}

function MilestoneTemplatesContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<MilestoneTemplate | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [lines, setLines] = useState<LineDraft[]>([]);
  const [originalLines, setOriginalLines] = useState<MilestoneTemplateLine[]>([]);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<MilestoneTemplate | null>(null);

  const { data: templates = [], isLoading, error } = useQuery({
    queryKey: queryKeys.studyRadar.config.milestoneTemplates({ include_inactive: true }),
    queryFn: () => fetchMilestoneTemplates({ include_inactive: true }),
  });

  const { data: studyTypes = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.referenceValues("study_type"),
    queryFn: () => fetchReferenceValues({ domain: "study_type" }),
  });

  const { data: activities = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.activities({}),
    queryFn: () => fetchActivities(),
  });

  const studyTypeName = (id: string | null) =>
    studyTypes.find((t) => t.id === id)?.label ?? "Any study type";

  const activityLabel = (id: string) => {
    const activity = activities.find((a) => a.id === id);
    return activity ? activity.name : "Unknown activity";
  };

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: ["study-radar", "config", "templates"] });

  function addLine() {
    setLines((ls) => [...ls, emptyLine((ls.length + 1) * 10)]);
  }
  function removeLine(key: string) {
    setLines((ls) => ls.filter((l) => l.key !== key));
  }
  function patchLine(key: string, patch: Partial<LineDraft>) {
    setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)));
  }

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: async () => {
      const headerPayload = {
        name: form.name,
        study_type_id: form.study_type_id || null,
        is_default_for_type: form.is_default_for_type,
        is_active: form.is_active,
      };
      const validLines = lines.filter((l) => l.activity_id);

      // Caught here as a clear message rather than after the round trip —
      // the API rejects both, but there is no reason to wait for it.
      const seen = new Set<string>();
      for (const line of validLines) {
        if (seen.has(line.activity_id)) {
          throw new Error("Each activity may appear at most once in a template.");
        }
        seen.add(line.activity_id);
        if (line.previous_activity_id && line.previous_activity_id === line.activity_id) {
          throw new Error("A line cannot depend on its own activity.");
        }
      }

      if (!editing) {
        return createMilestoneTemplate({
          ...headerPayload,
          code: form.code,
          lines: validLines.map(toLineInput),
        });
      }

      const template = await updateMilestoneTemplate(editing.id, headerPayload);

      // Activity isn't a patchable field — a line whose activity changed is
      // handled as removing the old one and adding a new one.
      const activityChanged = (l: LineDraft) => {
        const original = originalLines.find((o) => o.id === l.id);
        return original !== undefined && original.activity_id !== l.activity_id;
      };
      const currentIds = new Set(validLines.filter((l) => l.id).map((l) => l.id as string));
      const toDelete = originalLines.filter(
        (o) => !currentIds.has(o.id) || activityChanged(validLines.find((l) => l.id === o.id)!),
      );
      const deletedIds = new Set(toDelete.map((l) => l.id));
      const toCreate = validLines.filter((l) => !l.id || deletedIds.has(l.id));
      const toUpdate = validLines
        .filter((l) => l.id && !deletedIds.has(l.id))
        .map((l) => ({ line: l, patch: diffLine(l, originalLines.find((o) => o.id === l.id)!) }))
        .filter((x): x is { line: LineDraft; patch: NonNullable<typeof x.patch> } => x.patch !== null);

      const ops = [
        ...toDelete.map((l) => ({
          label: `remove ${activityLabel(l.activity_id)}`,
          run: () => deleteMilestoneTemplateLine(editing.id, l.id),
        })),
        ...toCreate.map((l) => ({
          label: `add ${activityLabel(l.activity_id)}`,
          run: () => addMilestoneTemplateLine(editing.id, toLineInput(l)),
        })),
        ...toUpdate.map(({ line, patch }) => ({
          label: `update ${activityLabel(line.activity_id)}`,
          run: () => updateMilestoneTemplateLine(editing.id, line.id as string, patch),
        })),
      ];

      const results = await Promise.allSettled(ops.map((op) => op.run()));
      const failed = results
        .map((r, i) => ({ r, op: ops[i] }))
        .filter(({ r }) => r.status === "rejected");
      if (failed.length > 0) {
        // Some line changes may have gone through before the failure — the
        // list is refreshed either way (see onError) rather than left
        // showing what was true before this save. Reopening Edit afterward
        // starts from that fresh state instead of this stale draft.
        throw new Error(
          `Saved the template, but ${failed.length} line change(s) failed: ` +
            failed.map(({ op }) => op.label).join(", "),
        );
      }

      return template;
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
    onError: () => {
      if (editing) invalidate();
    },
  });

  const { mutate: remove, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteMilestoneTemplate(id),
    onSuccess: () => {
      invalidate();
      setDeleteTarget(null);
    },
  });

  function openCreate() {
    setEditing(null);
    setForm(EMPTY_FORM);
    setLines([]);
    setOriginalLines([]);
    setShowForm(true);
  }

  function openEdit(template: MilestoneTemplate) {
    setEditing(template);
    setForm({
      code: template.code,
      name: template.name,
      study_type_id: template.study_type_id ?? "",
      is_default_for_type: template.is_default_for_type,
      is_active: template.is_active,
    });
    setLines(template.lines.map(lineFromServer));
    setOriginalLines(template.lines);
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
    setEditing(null);
    setLines([]);
    setOriginalLines([]);
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Projects / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Milestone Templates</h1>
          <p className="text-xs text-muted-foreground mt-0.5">Reusable milestone templates for study types</p>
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
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Code</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Study Type</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Milestone Count</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Default</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Active</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-muted-foreground text-sm">Loading…</td>
                </tr>
              ) : templates.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-12 text-center text-muted-foreground text-sm">No templates yet.</td>
                </tr>
              ) : (
                templates.map((template) => (
                  <tr key={template.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3 text-foreground">{template.name}</td>
                    <td className="px-4 py-3">
                      <span className="font-mono text-xs text-muted-foreground">{template.code}</span>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">{studyTypeName(template.study_type_id)}</td>
                    <td className="px-4 py-3 text-muted-foreground">{template.lines.length}</td>
                    <td className="px-4 py-3 text-muted-foreground">{template.is_default_for_type ? "Yes" : "No"}</td>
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
        maxWidth="max-w-3xl"
      >
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <label htmlFor="mt-name" className="text-xs font-medium text-muted-foreground">Name</label>
              <input
                id="mt-name"
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="mt-code" className="text-xs font-medium text-muted-foreground">Code</label>
              <input
                id="mt-code"
                value={form.code}
                onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))}
                disabled={!!editing}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60"
              />
            </div>
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="mt-study-type" className="text-xs font-medium text-muted-foreground">Study Type</label>
            <select
              id="mt-study-type"
              value={form.study_type_id}
              onChange={(e) => setForm((f) => ({ ...f, study_type_id: e.target.value }))}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
            >
              <option value="">Any study type</option>
              {studyTypes.map((t) => (
                <option key={t.id} value={t.id}>{t.label}</option>
              ))}
            </select>
          </div>
          <div className="flex flex-wrap gap-4">
            <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
              <input
                type="checkbox"
                checked={form.is_default_for_type}
                onChange={(e) => setForm((f) => ({ ...f, is_default_for_type: e.target.checked }))}
                className="rounded border-border"
              />
              Default for this study type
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

          <div className="flex flex-col gap-2 border-t border-border pt-3">
            <div className="flex items-center justify-between">
              <label className="text-xs font-medium text-muted-foreground">
                Milestone Lines
              </label>
              <button
                type="button"
                onClick={addLine}
                className="flex items-center gap-1 text-xs font-medium text-primary hover:underline"
              >
                <Plus className="size-3.5" />
                Add line
              </button>
            </div>

            {lines.length === 0 ? (
              <p className="text-xs italic text-muted-foreground py-1">
                No milestone lines yet — a template with none generates no milestones.
              </p>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-border">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-border bg-muted/30">
                      <th className="px-2 py-1.5 text-left font-medium text-muted-foreground">
                        Activity
                      </th>
                      <th className="w-16 px-2 py-1.5 text-left font-medium text-muted-foreground">
                        Seq
                      </th>
                      <th className="w-20 px-2 py-1.5 text-left font-medium text-muted-foreground">
                        Offset (d)
                      </th>
                      <th className="w-20 px-2 py-1.5 text-left font-medium text-muted-foreground">
                        Duration (d)
                      </th>
                      <th className="px-2 py-1.5 text-left font-medium text-muted-foreground">
                        Depends On
                      </th>
                      <th className="w-12 px-2 py-1.5 text-center font-medium text-muted-foreground">
                        Core?
                      </th>
                      <th className="w-8 px-2 py-1.5" />
                    </tr>
                  </thead>
                  <tbody>
                    {lines.map((line) => (
                      <tr key={line.key} className="border-b border-border last:border-0">
                        <td className="px-2 py-1.5">
                          <select
                            value={line.activity_id}
                            onChange={(e) => patchLine(line.key, { activity_id: e.target.value })}
                            className="w-full rounded border border-border bg-background px-1.5 py-1 text-xs"
                          >
                            <option value="">Select activity…</option>
                            {activities.map((a) => (
                              <option key={a.id} value={a.id}>{a.name}</option>
                            ))}
                          </select>
                        </td>
                        <td className="px-2 py-1.5">
                          <input
                            type="number"
                            value={line.sequence}
                            onChange={(e) => patchLine(line.key, { sequence: e.target.value })}
                            className="w-full rounded border border-border bg-background px-1.5 py-1 text-xs"
                          />
                        </td>
                        <td className="px-2 py-1.5">
                          <input
                            type="number"
                            min={0}
                            value={line.offset_days_from_previous}
                            onChange={(e) =>
                              patchLine(line.key, { offset_days_from_previous: e.target.value })
                            }
                            className="w-full rounded border border-border bg-background px-1.5 py-1 text-xs"
                          />
                        </td>
                        <td className="px-2 py-1.5">
                          <input
                            type="number"
                            min={0}
                            value={line.duration_days}
                            onChange={(e) => patchLine(line.key, { duration_days: e.target.value })}
                            className="w-full rounded border border-border bg-background px-1.5 py-1 text-xs"
                          />
                        </td>
                        <td className="px-2 py-1.5">
                          <select
                            value={line.previous_activity_id}
                            onChange={(e) =>
                              patchLine(line.key, { previous_activity_id: e.target.value })
                            }
                            className="w-full rounded border border-border bg-background px-1.5 py-1 text-xs"
                          >
                            <option value="">None</option>
                            {lines
                              .filter((other) => other.key !== line.key && other.activity_id)
                              .map((other) => (
                                <option key={other.key} value={other.activity_id}>
                                  {activityLabel(other.activity_id)}
                                </option>
                              ))}
                          </select>
                        </td>
                        <td className="px-2 py-1.5 text-center">
                          <input
                            type="checkbox"
                            checked={line.is_core_milestone}
                            onChange={(e) =>
                              patchLine(line.key, { is_core_milestone: e.target.checked })
                            }
                            className="rounded border-border"
                          />
                        </td>
                        <td className="px-2 py-1.5">
                          <button
                            type="button"
                            onClick={() => removeLine(line.key)}
                            title="Remove line"
                            className="flex size-6 items-center justify-center rounded text-destructive hover:bg-destructive/10"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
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

export default function MilestoneTemplatesPage() {
  return (
    <PermissionGate appId="study_radar" action="read" fallback={<AccessDenied />}>
      <MilestoneTemplatesContent />
    </PermissionGate>
  );
}
