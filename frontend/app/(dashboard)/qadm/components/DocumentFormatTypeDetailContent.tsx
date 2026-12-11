"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Plus } from "lucide-react";

import {
  getDocumentFormatType,
  updateDocumentFormatType,
  createDocumentFormatTaskTemplate,
  updateDocumentFormatTaskTemplate,
  type DocumentFormatTypeResponse,
  type DocumentFormatTaskTemplateResponse,
  QADM_LIMITS,
  DOCUMENT_FORMAT_TYPE_PAGER_SCOPE,
} from "@/lib/qadm";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { timeFrameError } from "./DocumentFormatTypeForm";
import { QadmDetailHeader } from "./QadmDetailHeader";

function SectionCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
          {title}
        </h2>
      </div>
      <div className="px-4">{children}</div>
    </div>
  );
}


export function DocumentFormatTypeDetailContent({ formatTypeId }: { formatTypeId: string }) {
  const { data: formatType, isLoading, error } = useQuery({
    queryKey: queryKeys.qadm.documentFormatTypes.detail(formatTypeId),
    queryFn: () => getDocumentFormatType(formatTypeId),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (isNotFound(error)) {
    return (
      <RecordNotFound
        listHref="/qadm/document-formats/format-types"
        listLabel="Document Format Types"
        what="document format type"
      />
    );
  }
  if (isLoading || !formatType) {
    return <p className="p-6 text-sm text-muted-foreground">Loading format type…</p>;
  }

  // Keyed by id so the editable fields re-initialize from a freshly loaded
  // format type rather than carrying over state from a previous one.
  return (
    <FormatTypeEditor
      key={`${formatType.id}-${formatType.name}-${formatType.standard_time_frame_days}`}
      formatTypeId={formatTypeId}
      formatType={formatType}
    />
  );
}

function FormatTypeEditor({
  formatTypeId,
  formatType,
}: {
  formatTypeId: string;
  formatType: DocumentFormatTypeResponse;
}) {
  const qc = useQueryClient();

  const [name, setName] = useState(formatType.name);
  const [standardDays, setStandardDays] = useState(String(formatType.standard_time_frame_days));
  const [saveError, setSaveError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [confirmToggle, setConfirmToggle] = useState(false);

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormatTypes.detail(formatTypeId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormatTypes.all() });
  }

  const save = useMutation({
    mutationFn: () =>
      updateDocumentFormatType(formatTypeId, {
        name: name.trim(),
        standard_time_frame_days: Number(standardDays),
      }),
    onSuccess: () => {
      setSaveError(null);
      setFieldErrors({});
      invalidate();
      toast("Saved");
    },
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setSaveError(formErrorFrom(err));
    },
  });

  const toggleActive = useMutation({
    mutationFn: () => updateDocumentFormatType(formatTypeId, { is_active: !formatType.is_active }),
    onSuccess: (saved) => {
      setConfirmToggle(false);
      invalidate();
      toast(saved.is_active ? "Activated" : "Deactivated");
    },
  });

  const dirty =
    name !== formatType.name || standardDays !== String(formatType.standard_time_frame_days);
  const { dialog: unsavedDialog } = useUnsavedChanges(dirty && !save.isPending);

  function submit() {
    const errors: FieldErrors = {};
    if (!name.trim()) errors.name = "Name is required.";
    const daysError = timeFrameError(standardDays);
    if (daysError) errors.standard_time_frame_days = daysError;
    setFieldErrors(errors);
    if (Object.keys(errors).length === 0) save.mutate();
  }

  return (
    <div className="flex flex-col h-full">
      <QadmDetailHeader
        pager={
          <RecordPager
            scope={DOCUMENT_FORMAT_TYPE_PAGER_SCOPE}
            id={formatTypeId}
            hrefFor={(tid) => `/qadm/document-formats/format-types/${tid}`}
          />
        }
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "Configuration" },
          { label: "Document Format Types", href: "/qadm/document-formats/format-types" },
        ]}
        title={formatType.name}
        badges={
          !formatType.is_active ? (
            <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
              Inactive
            </span>
          ) : undefined
        }
        actions={
          <button
            onClick={() => setConfirmToggle(true)}
            className={cn(
              "rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-60",
              formatType.is_active
                ? "border-destructive/40 text-destructive hover:bg-destructive/5"
                : "border-border text-foreground hover:bg-muted/50",
            )}
          >
            {formatType.is_active ? "Deactivate" : "Activate"}
          </button>
        }
      />

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {saveError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {saveError}
          </div>
        )}

        <SectionCard title="Format Type">
          <div className="py-4 flex flex-wrap items-end gap-4">
            <div className="flex flex-col gap-1">
              <label htmlFor="ft-name" className="text-xs font-medium text-muted-foreground">
                Name
              </label>
              <input
                id="ft-name"
                type="text"
                value={name}
                maxLength={QADM_LIMITS.catalogName}
                onChange={(e) => {
                  setName(e.target.value);
                  setFieldErrors((er) => clearField(er, "name"));
                }}
                className="w-56 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
              />
              {fieldErrors.name && <p className="w-56 text-xs text-destructive">{fieldErrors.name}</p>}
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="ft-days" className="text-xs font-medium text-muted-foreground">
                Standard Time Frame (days)
              </label>
              <input
                id="ft-days"
                type="number"
                inputMode="numeric"
                min={1}
                max={QADM_LIMITS.maxTimeFrameDays}
                step={1}
                value={standardDays}
                onChange={(e) => {
                  setStandardDays(e.target.value);
                  setFieldErrors((er) => clearField(er, "standard_time_frame_days"));
                }}
                className="w-36 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
              />
              {fieldErrors.standard_time_frame_days && (
                <p className="w-56 text-xs text-destructive">{fieldErrors.standard_time_frame_days}</p>
              )}
            </div>
            <button
              type="button"
              disabled={!dirty || save.isPending}
              title={!dirty ? "Nothing to save — no changes yet." : undefined}
              onClick={submit}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40 transition-colors h-9"
            >
              {save.isPending && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </SectionCard>

        <SectionCard title="Checklist Tasks">
          <TaskTemplateManager formatTypeId={formatTypeId} tasks={formatType.tasks} />
        </SectionCard>
      </div>

      <ConfirmDialog
        open={confirmToggle}
        title={formatType.is_active ? `Deactivate ${formatType.name}?` : `Activate ${formatType.name}?`}
        message={
          formatType.is_active
            ? "It will no longer be offered for new document formats. Existing records keep it."
            : "It will be offered again for new document formats."
        }
        confirmLabel={formatType.is_active ? "Deactivate" : "Activate"}
        destructive={formatType.is_active}
        pending={toggleActive.isPending}
        error={toggleActive.error}
        onConfirm={() => toggleActive.mutate()}
        onCancel={() => {
          toggleActive.reset();
          setConfirmToggle(false);
        }}
      />
      {unsavedDialog}
    </div>
  );
}

function TaskTemplateManager({
  formatTypeId,
  tasks,
}: {
  formatTypeId: string;
  tasks: DocumentFormatTaskTemplateResponse[];
}) {
  const qc = useQueryClient();
  const [newName, setNewName] = useState("");
  const [newRequired, setNewRequired] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormatTypes.detail(formatTypeId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormatTypes.all() });
    // Open documents follow their format type's checklist, so their tasks and
    // review gates may have changed too.
    qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormats.all() });
  }
  const nextSequence = tasks.reduce((max, t) => Math.max(max, t.sequence), -1) + 1;

  const addTask = useMutation({
    mutationFn: () =>
      createDocumentFormatTaskTemplate(formatTypeId, {
        name: newName.trim(),
        sequence: nextSequence,
        is_required: newRequired,
      }),
    onSuccess: () => {
      setError(null);
      setNameError(null);
      setNewName("");
      setNewRequired(true);
      invalidate();
      toast("Task added");
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setNameError(fields.name ?? null);
      setError(formErrorFrom(err));
    },
  });

  const toggleRequired = useMutation({
    mutationFn: (task: DocumentFormatTaskTemplateResponse) =>
      updateDocumentFormatTaskTemplate(task.id, { is_required: !task.is_required }),
    onSuccess: () => {
      invalidate();
      toast("Saved");
    },
    onError: (err) => setError(formErrorFrom(err)),
  });

  const toggleActive = useMutation({
    mutationFn: (task: DocumentFormatTaskTemplateResponse) =>
      updateDocumentFormatTaskTemplate(task.id, { is_active: !task.is_active }),
    onSuccess: () => {
      invalidate();
      toast("Saved");
    },
    onError: (err) => setError(formErrorFrom(err)),
  });

  return (
    <div className="py-4 flex flex-col gap-4">
      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="size-3.5 shrink-0" />
          {error}
        </div>
      )}

      {tasks.length === 0 ? (
        <p className="text-sm text-muted-foreground">No checklist tasks yet.</p>
      ) : (
        <div className="flex flex-col divide-y divide-border">
          {[...tasks]
            .sort((a, b) => a.sequence - b.sequence)
            .map((task) => (
              <div key={task.id} className="flex items-center gap-3 py-2.5">
                <span className="text-xs text-muted-foreground w-6 shrink-0">
                  {task.sequence}
                </span>
                <span
                  title={task.name}
                  className={cn(
                    "flex-1 min-w-0 truncate text-sm",
                    task.is_active ? "text-foreground" : "text-muted-foreground line-through",
                  )}
                >
                  {task.name}
                </span>
                <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <input
                    type="checkbox"
                    aria-label={`Required: ${task.name}`}
                    checked={task.is_required}
                    onChange={() => toggleRequired.mutate(task)}
                  />
                  Required
                </label>
                <button
                  type="button"
                  onClick={() => toggleActive.mutate(task)}
                  className={cn(
                    "rounded-md border px-2 py-1 text-xs font-medium transition-colors",
                    task.is_active
                      ? "border-border text-muted-foreground hover:bg-muted/50"
                      : "border-border text-foreground hover:bg-muted/50",
                  )}
                >
                  {task.is_active ? "Deactivate" : "Activate"}
                </button>
              </div>
            ))}
        </div>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!newName.trim()) {
            setNameError("Task name is required.");
            return;
          }
          addTask.mutate();
        }}
        className="flex flex-wrap items-end gap-2"
      >
        <div className="flex flex-col gap-1 flex-1 min-w-48">
          <label htmlFor="new-task-name" className="text-xs font-medium text-muted-foreground">
            New task name
          </label>
          <input
            id="new-task-name"
            type="text"
            value={newName}
            maxLength={QADM_LIMITS.taskName}
            onChange={(e) => {
              setNewName(e.target.value);
              setNameError(null);
            }}
            placeholder="e.g. Draft report written"
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground h-9"
          />
          {nameError && <p className="text-xs text-destructive">{nameError}</p>}
        </div>
        <label className="flex items-center gap-1.5 text-xs text-muted-foreground pb-2.5">
          <input
            type="checkbox"
            checked={newRequired}
            onChange={(e) => setNewRequired(e.target.checked)}
          />
          Required
        </label>
        <button
          type="submit"
          disabled={!newName.trim() || addTask.isPending}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40 transition-colors h-9"
        >
          {addTask.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Plus className="size-3.5" />}
          Add
        </button>
      </form>
    </div>
  );
}
