"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";

import {
  createFinding,
  getAudit,
  refreshHistory,
  QADM_LIMITS,
  FINDING_SEVERITY_LABELS,
  FINDING_CLASSIFICATION_LABELS,
  type FindingSeverity,
  type FindingClassification,
} from "@/lib/qadm";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useSettings } from "@/context/settings-context";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { QadmDetailHeader } from "./QadmDetailHeader";
import { useQadmUsers } from "./qadm-hooks";

function Field({
  label,
  htmlFor,
  required,
  error,
  children,
}: {
  label: string;
  htmlFor: string;
  required?: boolean;
  error?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={htmlFor} className="text-xs font-medium text-muted-foreground">
        {label}
        {required && <span className="text-destructive ml-0.5">*</span>}
      </label>
      {children}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}

const SEVERITIES = Object.entries(FINDING_SEVERITY_LABELS) as [FindingSeverity, string][];
const CLASSIFICATIONS = Object.entries(FINDING_CLASSIFICATION_LABELS) as [
  FindingClassification,
  string,
][];

const inputClass =
  "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

export function FindingForm({ auditId }: { auditId: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const { settings } = useSettings();
  const today = todayIsoInZone(settings.timezone);
  const { options: userOptions } = useQadmUsers();

  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [severity, setSeverity] = useState<FindingSeverity>("minor");
  const [classification, setClassification] = useState<FindingClassification>("documentation");
  const [assigneeId, setAssigneeId] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [confirmPastDue, setConfirmPastDue] = useState(false);

  const { data: audit } = useQuery({
    queryKey: queryKeys.qadm.audits.detail(auditId),
    queryFn: () => getAudit(auditId),
  });

  const save = useMutation({
    mutationFn: () =>
      createFinding(auditId, {
        title: title.trim(),
        description: description.trim(),
        severity,
        classification,
        assignee_id: assigneeId || null,
        due_date: dueDate || null,
      }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: queryKeys.qadm.audits.findings(auditId) });
      qc.invalidateQueries({ queryKey: queryKeys.qadm.audits.transitions(auditId) });
      refreshHistory("qadm_audit", auditId);
      toast("Finding raised");
      router.push(`/qadm/audits/${created.audit_id}/findings/${created.id}`);
    },
    onError: (err) => {
      setConfirmPastDue(false);
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    },
  });

  const dirty =
    title.trim() !== "" || description.trim() !== "" || assigneeId !== "" || dueDate !== "";
  const { guard, dialog } = useUnsavedChanges(dirty && !save.isPending && !save.isSuccess);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    // Every missing field at once (CB-18).
    const errors: FieldErrors = {};
    if (!title.trim()) errors.title = "Title is required.";
    if (!description.trim()) errors.description = "Description is required.";
    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length > 0) return;
    // A due date already in the past is allowed, but asked about (CB-03).
    if (dueDate && dueDate < today) {
      setConfirmPastDue(true);
      return;
    }
    save.mutate();
  }

  const change =
    (setter: (v: string) => void, field: string) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      setter(e.target.value);
      setFieldErrors((er) => clearField(er, field));
    };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full" noValidate>
      <QadmDetailHeader
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "Audits", href: "/qadm/audits" },
          { label: audit?.audit_number ?? "Audit", href: `/qadm/audits/${auditId}` },
        ]}
        title="New Finding"
        actions={
          <>
            <button
              type="button"
              onClick={() => guard(() => router.push(`/qadm/audits/${auditId}`))}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={save.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
            >
              {save.isPending && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </>
        }
      />

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {formError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card">
          <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
            <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Finding
            </h2>
          </div>
          <div className="px-4 py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="sm:col-span-2">
              <Field label="Title" htmlFor="finding-title" required error={fieldErrors.title}>
                <input
                  id="finding-title"
                  type="text"
                  value={title}
                  maxLength={QADM_LIMITS.title}
                  onChange={change(setTitle, "title")}
                  placeholder="Short summary of the finding"
                  className={`${inputClass} w-full`}
                />
              </Field>
            </div>

            <div className="sm:col-span-2">
              <Field
                label="Description"
                htmlFor="finding-description"
                required
                error={fieldErrors.description}
              >
                <textarea
                  id="finding-description"
                  value={description}
                  maxLength={QADM_LIMITS.longText}
                  onChange={change(setDescription, "description")}
                  rows={4}
                  placeholder="What was observed…"
                  className={`${inputClass} w-full`}
                />
              </Field>
            </div>

            <Field label="Severity" htmlFor="finding-severity" required error={fieldErrors.severity}>
              <select
                id="finding-severity"
                value={severity}
                onChange={(e) => setSeverity(e.target.value as FindingSeverity)}
                className={`${inputClass} h-9`}
              >
                {SEVERITIES.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </Field>

            <Field
              label="Classification"
              htmlFor="finding-classification"
              required
              error={fieldErrors.classification}
            >
              <SearchableSelect
                id="finding-classification"
                value={classification}
                onChange={(v) => setClassification(v as FindingClassification)}
                options={CLASSIFICATIONS.map(([value, label]) => ({ value, label }))}
              />
            </Field>

            <Field label="Assignee" htmlFor="finding-assignee" error={fieldErrors.assignee_id}>
              <SearchableSelect
                id="finding-assignee"
                value={assigneeId}
                onChange={(v) => {
                  setAssigneeId(v);
                  setFieldErrors((er) => clearField(er, "assignee_id"));
                }}
                options={userOptions(assigneeId)}
                placeholder="Unassigned"
              />
            </Field>

            <Field label="Due Date" htmlFor="finding-due" error={fieldErrors.due_date}>
              <input
                id="finding-due"
                type="date"
                value={dueDate}
                onChange={change(setDueDate, "due_date")}
                className={`${inputClass} h-9`}
              />
              {dueDate && dueDate < today && (
                <p className="text-xs text-amber-600 dark:text-amber-400">
                  This date is in the past — the finding will show as overdue.
                </p>
              )}
            </Field>
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={confirmPastDue}
        title="Due date is in the past"
        message="This finding will be overdue as soon as it is raised. Save it anyway?"
        confirmLabel="Save anyway"
        destructive={false}
        pending={save.isPending}
        onConfirm={() => save.mutate()}
        onCancel={() => setConfirmPastDue(false)}
      />
      {dialog}
    </form>
  );
}
