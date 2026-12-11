"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { useState, useEffect, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChevronRight, Plus, Pencil, Trash2, AlertCircle, Loader2,
  ClipboardList, GripVertical, Star, StarOff,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import {
  getOnboardingTemplates,
  getOnboardingTemplate,
  createOnboardingTemplate,
  updateOnboardingTemplate,
  deleteOnboardingTemplate,
  addTemplateTask,
  updateTemplateTask,
  deleteTemplateTask,
  PHASE_LABELS,
  PHASE_ORDER,
  type OnboardingTemplateSummary,
  type OnboardingTemplate,
  type OnboardingTemplateTask,
  type OnboardingPhase,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";

// ── Template Modal ────────────────────────────────────────────────────────────

function TemplateModal({
  open,
  onClose,
  initial,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  initial?: OnboardingTemplateSummary | null;
  onSaved: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState("");
  const [isDefault, setIsDefault] = useState(initial?.is_default ?? false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(initial?.name ?? "");
      setIsDefault(initial?.is_default ?? false);
      setError(null);
    }
  }, [open, initial]);

  async function handleSubmit() {
    if (!name.trim()) { setError("Template name is required."); return; }
    setSubmitting(true);
    setError(null);
    try {
      const payload = { name: name.trim(), description: description.trim() || null, is_default: isDefault };
      await (initial
        ? updateOnboardingTemplate(initial.id, payload)
        : createOnboardingTemplate(payload));
      onSaved();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to save template.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} maxWidth="max-w-md" title={initial ? "Edit Template" : "New Onboarding Template"}>
      <div className="space-y-3">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" /> {error}
          </div>
        )}
        <div>
          <label className="text-xs font-medium text-muted-foreground mb-1 block">
            Name <span className="text-destructive">*</span>
          </label>
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Standard Onboarding"
            className="h-9 text-sm"
            disabled={submitting}
            autoFocus
          />
        </div>
        <div>
          <label className="text-xs font-medium text-muted-foreground mb-1 block">Description</label>
          <Input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional description"
            className="h-9 text-sm"
            disabled={submitting}
          />
        </div>
        <label className="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            checked={isDefault}
            onChange={(e) => setIsDefault(e.target.checked)}
            disabled={submitting}
            className="rounded border-border"
          />
          <span className="text-sm text-foreground">Set as default template</span>
        </label>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={onClose} disabled={submitting}>Cancel</Button>
          <Button size="sm" onClick={handleSubmit} disabled={submitting}>
            {submitting && <Loader2 className="size-3 mr-1.5 animate-spin" />}
            {initial ? "Save Changes" : "Create Template"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ── Task Modal ────────────────────────────────────────────────────────────────

function TaskModal({
  open,
  onClose,
  initial,
  templateId,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  initial?: OnboardingTemplateTask | null;
  templateId: string;
  onSaved: (task: OnboardingTemplateTask) => void;
}) {
  const [title, setTitle] = useState(initial?.title ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [phase, setPhase] = useState<OnboardingPhase>(initial?.phase ?? "day_one");
  const [assignedTo, setAssignedTo] = useState<"hr" | "employee" | "any">(initial?.assigned_to ?? "any");
  const [sortOrder, setSortOrder] = useState(String(initial?.sort_order ?? 0));
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setTitle(initial?.title ?? "");
      setDescription(initial?.description ?? "");
      setPhase(initial?.phase ?? "day_one");
      setAssignedTo(initial?.assigned_to ?? "any");
      setSortOrder(String(initial?.sort_order ?? 0));
      setError(null);
    }
  }, [open, initial]);

  async function handleSubmit() {
    if (!title.trim()) { setError("Task title is required."); return; }
    setSubmitting(true);
    setError(null);
    try {
      const payload = {
        title: title.trim(),
        description: description.trim() || null,
        phase,
        assigned_to: assignedTo,
        sort_order: parseInt(sortOrder, 10) || 0,
      };
      const saved = initial
        ? await updateTemplateTask(templateId, initial.id, payload)
        : await addTemplateTask(templateId, payload);
      onSaved(saved);
      onClose();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to save task.");
    } finally {
      setSubmitting(false);
    }
  }

  const selectClass = "w-full h-9 rounded-md border border-input bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50";

  return (
    <Modal open={open} onClose={onClose} maxWidth="max-w-md" title={initial ? "Edit Task" : "Add Task"}>
      <div className="space-y-3">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" /> {error}
          </div>
        )}
        <div>
          <label className="text-xs font-medium text-muted-foreground mb-1 block">
            Title <span className="text-destructive">*</span>
          </label>
          <Input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. Set up email account"
            className="h-9 text-sm"
            disabled={submitting}
            autoFocus
          />
        </div>
        <div>
          <label className="text-xs font-medium text-muted-foreground mb-1 block">Description</label>
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional instructions or notes"
            disabled={submitting}
            rows={2}
            className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground resize-none focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50 placeholder:text-muted-foreground/50"
          />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-xs font-medium text-muted-foreground mb-1 block">Phase</label>
            <select value={phase} onChange={(e) => setPhase(e.target.value as OnboardingPhase)} disabled={submitting} className={selectClass}>
              {PHASE_ORDER.map((p) => (
                <option key={p} value={p}>{PHASE_LABELS[p]}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-xs font-medium text-muted-foreground mb-1 block">Assigned To</label>
            <select value={assignedTo} onChange={(e) => setAssignedTo(e.target.value as typeof assignedTo)} disabled={submitting} className={selectClass}>
              <option value="any">Anyone</option>
              <option value="hr">HR</option>
              <option value="employee">Employee</option>
            </select>
          </div>
        </div>
        <div>
          <label className="text-xs font-medium text-muted-foreground mb-1 block">Sort Order</label>
          <Input
            type="number"
            value={sortOrder}
            onChange={(e) => setSortOrder(e.target.value)}
            className="h-9 text-sm w-24"
            disabled={submitting}
          />
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={onClose} disabled={submitting}>Cancel</Button>
          <Button size="sm" onClick={handleSubmit} disabled={submitting}>
            {submitting && <Loader2 className="size-3 mr-1.5 animate-spin" />}
            {initial ? "Save Changes" : "Add Task"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ── Template Row ──────────────────────────────────────────────────────────────

function TemplateRow({
  summary,
  onEdit,
  onDelete,
  onSetDefault,
  canCreate,
}: {
  summary: OnboardingTemplateSummary;
  onEdit: () => void;
  onDelete: () => void;
  onSetDefault: () => void;
  canCreate: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [detail, setDetail] = useState<OnboardingTemplate | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const [editingTask, setEditingTask] = useState<OnboardingTemplateTask | null | false>(false);
  const [deletingTaskId, setDeletingTaskId] = useState<string | null>(null);

  async function loadDetail() {
    if (detail) return;
    setDetailLoading(true);
    try {
      const d = await getOnboardingTemplate(summary.id);
      setDetail(d);
    } finally {
      setDetailLoading(false);
    }
  }

  function toggle() {
    setExpanded((v) => !v);
    if (!expanded) loadDetail();
  }

  async function handleDeleteTask(taskId: string) {
    setDeletingTaskId(taskId);
    try {
      await deleteTemplateTask(summary.id, taskId);
      setDetail((prev) =>
        prev ? { ...prev, tasks: prev.tasks.filter((t) => t.id !== taskId) } : prev,
      );
    } finally {
      setDeletingTaskId(null);
    }
  }

  const tasksByPhase = useMemo(() => {
    if (!detail) return {} as Record<OnboardingPhase, OnboardingTemplateTask[]>;
    return PHASE_ORDER.reduce((acc, phase) => {
      acc[phase] = detail.tasks.filter((t) => t.phase === phase).sort((a, b) => a.sort_order - b.sort_order);
      return acc;
    }, {} as Record<OnboardingPhase, OnboardingTemplateTask[]>);
  }, [detail]);

  return (
    <>
      {editingTask !== false && (
        <TaskModal
          open
          onClose={() => setEditingTask(false)}
          initial={editingTask}
          templateId={summary.id}
          onSaved={(task) => {
            setDetail((prev) => {
              if (!prev) return prev;
              const exists = prev.tasks.some((t) => t.id === task.id);
              return {
                ...prev,
                tasks: exists
                  ? prev.tasks.map((t) => (t.id === task.id ? task : t))
                  : [...prev.tasks, task],
              };
            });
          }}
        />
      )}

      <div className="rounded-xl border border-border bg-card overflow-hidden">
        {/* Template header */}
        <div className="flex items-center gap-3 px-4 py-3.5">
          <button onClick={toggle} className="flex items-center gap-2 flex-1 min-w-0 text-left">
            <ChevronRight className={cn("size-4 text-muted-foreground shrink-0 transition-transform", expanded && "rotate-90")} />
            <ClipboardList className="size-4 text-primary shrink-0" />
            <span className="text-sm font-semibold text-foreground truncate">{summary.name}</span>
            {summary.is_default && (
              <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-amber-700 bg-amber-500/10 border border-amber-500/20 px-2 py-0.5 rounded-full shrink-0">
                <Star className="size-2.5" />
                Default
              </span>
            )}
            <span className="text-xs text-muted-foreground shrink-0">
              {summary.task_count} task{summary.task_count !== 1 ? "s" : ""}
            </span>
          </button>

          <div className="flex items-center gap-1 shrink-0">
            {!summary.is_default && (
              <Button
                variant="ghost" size="sm"
                className="h-7 w-7 p-0 text-muted-foreground hover:text-amber-600"
                onClick={onSetDefault}
                title="Set as default"
              >
                <StarOff className="size-3.5" />
              </Button>
            )}
            <Button variant="ghost" size="sm" className="h-7 w-7 p-0 text-muted-foreground hover:text-foreground" onClick={onEdit}>
              <Pencil className="size-3.5" />
            </Button>
            <Button variant="ghost" size="sm" className="h-7 w-7 p-0 text-muted-foreground hover:text-destructive" onClick={onDelete}>
              <Trash2 className="size-3.5" />
            </Button>
          </div>
        </div>

        {/* Expanded tasks */}
        {expanded && (
          <div className="border-t border-border">
            {detailLoading ? (
              <div className="flex items-center justify-center py-6">
                <Loader2 className="size-4 animate-spin text-muted-foreground" />
              </div>
            ) : (
              <div className="p-4 space-y-4">
                {PHASE_ORDER.map((phase) => {
                  const tasks = tasksByPhase[phase] ?? [];
                  return (
                    <div key={phase}>
                      <div className="flex items-center justify-between mb-2">
                        <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                          {PHASE_LABELS[phase]}
                        </p>
                      </div>
                      {tasks.length === 0 ? (
                        <p className="text-xs text-muted-foreground/50 italic pl-1">No tasks in this phase.</p>
                      ) : (
                        <div className="space-y-1">
                          {tasks.map((task) => (
                            <div key={task.id} className="flex items-center gap-2 rounded-lg border border-border bg-muted/20 px-3 py-2 group">
                              <GripVertical className="size-3.5 text-muted-foreground/30 shrink-0" />
                              <div className="flex-1 min-w-0">
                                <p className="text-sm text-foreground truncate">{task.title}</p>
                                {task.description && (
                                  <p className="text-xs text-muted-foreground truncate">{task.description}</p>
                                )}
                              </div>
                              <span className={cn(
                                "text-[10px] font-medium px-2 py-0.5 rounded-full shrink-0",
                                task.assigned_to === "hr"
                                  ? "bg-blue-500/10 text-blue-700"
                                  : task.assigned_to === "employee"
                                    ? "bg-violet-500/10 text-violet-700"
                                    : "bg-muted text-muted-foreground",
                              )}>
                                {task.assigned_to === "hr" ? "HR" : task.assigned_to === "employee" ? "Employee" : "Anyone"}
                              </span>
                              <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity">
                                <Button
                                  variant="ghost" size="sm"
                                  className="h-6 w-6 p-0 text-muted-foreground hover:text-foreground"
                                  onClick={() => setEditingTask(task)}
                                >
                                  <Pencil className="size-3" />
                                </Button>
                                <Button
                                  variant="ghost" size="sm"
                                  className="h-6 w-6 p-0 text-muted-foreground hover:text-destructive"
                                  onClick={() => handleDeleteTask(task.id)}
                                  disabled={deletingTaskId === task.id}
                                >
                                  {deletingTaskId === task.id
                                    ? <Loader2 className="size-3 animate-spin" />
                                    : <Trash2 className="size-3" />
                                  }
                                </Button>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}

                {canCreate && (
                  <Button
                    variant="outline" size="sm"
                    className="w-full h-8 text-xs border-dashed"
                    onClick={() => setEditingTask(null)}
                  >
                    <Plus className="size-3.5 mr-1.5" />
                    Add Task
                  </Button>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </>
  );
}

// ── Page ───────────────────────────────────────────────────────────────────────

export default function OnboardingTemplatesPage() {
  return (
    <PermissionGate appId="hr_configuration" action="read" fallback={<AccessDenied />}>
      <OnboardingTemplatesPageContent />
    </PermissionGate>
  );
}

function OnboardingTemplatesPageContent() {
  const { canCreate } = useAppPermissions("hr_configuration");
  const qc = useQueryClient();

  const [showCreate, setShowCreate] = useState(false);
  const [editTarget, setEditTarget] = useState<OnboardingTemplateSummary | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<OnboardingTemplateSummary | null>(null);
  const [deleting, setDeleting] = useState(false);

  const { data: templates = [], isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.hr.onboardingTemplates(),
    queryFn: () => getOnboardingTemplates(),
    staleTime: 5 * 60 * 1000,
  });

  const error = queryError ? (queryError instanceof Error ? queryError.message : "Failed to load templates.") : null;

  async function handleDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await deleteOnboardingTemplate(deleteTarget.id);
      qc.invalidateQueries({ queryKey: queryKeys.hr.onboardingTemplates() });
      setDeleteTarget(null);
    } catch {
      // ignore
    } finally {
      setDeleting(false);
    }
  }

  async function handleSetDefault(templateId: string) {
    try {
      await updateOnboardingTemplate(templateId, { is_default: true });
      qc.invalidateQueries({ queryKey: queryKeys.hr.onboardingTemplates() });
    } catch {
      // ignore
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="size-6 text-muted-foreground animate-spin" />
      </div>
    );
  }

  return (
    <>
      {/* Create modal */}
      <TemplateModal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        onSaved={() => {
          qc.invalidateQueries({ queryKey: queryKeys.hr.onboardingTemplates() });
          setShowCreate(false);
        }}
      />

      {/* Edit modal */}
      {editTarget && (
        <TemplateModal
          open
          onClose={() => setEditTarget(null)}
          initial={editTarget}
          onSaved={() => {
            qc.invalidateQueries({ queryKey: queryKeys.hr.onboardingTemplates() });
            setEditTarget(null);
          }}
        />
      )}

      {/* Delete confirmation */}
      {deleteTarget && (
        <Modal open onClose={() => setDeleteTarget(null)} maxWidth="max-w-sm" title="Delete Template?">
          <p className="text-sm text-muted-foreground mb-4">
            &ldquo;{deleteTarget.name}&rdquo; will be permanently deleted. Existing employee checklists will not be affected.
          </p>
          <div className="flex gap-2 justify-end">
            <Button variant="outline" size="sm" onClick={() => setDeleteTarget(null)} disabled={deleting}>
              Cancel
            </Button>
            <Button
              size="sm"
              className="bg-destructive hover:bg-destructive/90 text-destructive-foreground"
              onClick={handleDelete}
              disabled={deleting}
            >
              {deleting && <Loader2 className="size-3 mr-1.5 animate-spin" />}
              Delete
            </Button>
          </div>
        </Modal>
      )}

      <div className="flex flex-col h-full overflow-hidden">
        {/* Header */}
        <div className="px-6 py-4 border-b border-border bg-card/50 shrink-0">
          <div className="flex items-center justify-between gap-4">
            <div>
              <h1 className="text-lg font-bold text-foreground">Onboarding Templates</h1>
              <p className="text-xs text-muted-foreground mt-0.5">
                Define reusable task checklists for new hire onboarding
              </p>
            </div>
            {canCreate && (
              <Button size="sm" onClick={() => setShowCreate(true)}>
                <Plus className="size-3.5 mr-1.5" />
                New Template
              </Button>
            )}
          </div>
        </div>

        <div className="flex-1 overflow-auto">
          <div className="max-w-3xl mx-auto px-6 py-5">
            {error && (
              <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-4 text-sm text-destructive">
                <AlertCircle className="size-4 shrink-0" /> {error}
              </div>
            )}

            {templates.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-20 gap-4">
                <div className="size-16 rounded-full bg-muted flex items-center justify-center">
                  <ClipboardList className="size-7 text-muted-foreground/30" />
                </div>
                <div className="text-center">
                  <p className="text-sm font-medium text-foreground">No templates yet</p>
                  <p className="text-xs text-muted-foreground mt-1">
                    Create a template to define the tasks new hires should complete.
                  </p>
                </div>
                {canCreate && (
                  <Button size="sm" variant="outline" onClick={() => setShowCreate(true)}>
                    <Plus className="size-3.5 mr-1.5" />
                    Create First Template
                  </Button>
                )}
              </div>
            ) : (
              <div className="space-y-3">
                {templates.map((t) => (
                  <TemplateRow
                    key={t.id}
                    summary={t}
                    onEdit={() => setEditTarget(t)}
                    onDelete={() => setDeleteTarget(t)}
                    onSetDefault={() => handleSetDefault(t.id)}
                    canCreate={canCreate}
                  />
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
