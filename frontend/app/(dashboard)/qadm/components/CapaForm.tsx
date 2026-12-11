"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";

import {
  createCapa,
  QADM_LIMITS,
  CAPA_SOURCE_TYPE_LABELS,
  type CapaSourceType,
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

// Direct creation only — a CAPA raised from an audit finding or a deviation
// is created by that record's own "Convert to CAPA" action instead, so the
// source_type/source_id linkage can never be dropped by an abandoned form.
const DIRECT_SOURCE_TYPES: CapaSourceType[] = [
  "management_review",
  "customer_complaint",
  "trend_analysis",
  "other",
];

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

export function CapaForm() {
  const router = useRouter();
  const qc = useQueryClient();
  const { settings } = useSettings();
  const today = todayIsoInZone(settings.timezone);
  const { options: userOptions } = useQadmUsers();

  const [sourceType, setSourceType] = useState<CapaSourceType>("management_review");
  const [problemDescription, setProblemDescription] = useState("");
  const [ownerId, setOwnerId] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [confirmPastDue, setConfirmPastDue] = useState(false);

  const save = useMutation({
    mutationFn: () =>
      createCapa({
        source_type: sourceType,
        problem_description: problemDescription.trim(),
        owner_id: ownerId || null,
        due_date: dueDate || null,
      }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: queryKeys.qadm.capas.all() });
      toast(`CAPA ${created.capa_number} created`);
      router.push(`/qadm/capas/${created.id}`);
    },
    onError: (err) => {
      setConfirmPastDue(false);
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    },
  });

  const dirty = problemDescription.trim() !== "" || ownerId !== "" || dueDate !== "";
  const { guard, dialog } = useUnsavedChanges(dirty && !save.isPending && !save.isSuccess);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const errors: FieldErrors = {};
    if (!problemDescription.trim()) errors.problem_description = "Problem description is required.";
    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length > 0) return;
    if (dueDate && dueDate < today) {
      setConfirmPastDue(true);
      return;
    }
    save.mutate();
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full" noValidate>
      <QadmDetailHeader
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "CAPA", href: "/qadm/capas" },
        ]}
        title="New CAPA"
        actions={
          <>
            <button
              type="button"
              onClick={() => guard(() => router.back())}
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

        <SectionCard title="Source">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Source Type" htmlFor="capa-source" required error={fieldErrors.source_type}>
              <select
                id="capa-source"
                value={sourceType}
                onChange={(e) => setSourceType(e.target.value as CapaSourceType)}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
              >
                {DIRECT_SOURCE_TYPES.map((type) => (
                  <option key={type} value={type}>
                    {CAPA_SOURCE_TYPE_LABELS[type]}
                  </option>
                ))}
              </select>
              <p className="text-xs text-muted-foreground">
                A CAPA raised from an audit finding or a deviation is created from that
                record&rsquo;s own &ldquo;Convert to CAPA&rdquo; action instead.
              </p>
            </Field>
          </div>
        </SectionCard>

        <SectionCard title="Problem">
          <div className="py-4 grid grid-cols-1 gap-4">
            <Field
              label="Problem Description"
              htmlFor="capa-problem"
              required
              error={fieldErrors.problem_description}
            >
              <textarea
                id="capa-problem"
                value={problemDescription}
                maxLength={QADM_LIMITS.longText}
                onChange={(e) => {
                  setProblemDescription(e.target.value);
                  setFieldErrors((er) => clearField(er, "problem_description"));
                }}
                rows={4}
                placeholder="Describe the problem this CAPA addresses…"
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </Field>
          </div>
        </SectionCard>

        <SectionCard title="Ownership">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Owner" htmlFor="capa-owner" error={fieldErrors.owner_id}>
              <SearchableSelect
                id="capa-owner"
                value={ownerId}
                onChange={setOwnerId}
                options={userOptions(ownerId)}
                placeholder="Unassigned"
              />
            </Field>

            <Field label="Due Date" htmlFor="capa-due" error={fieldErrors.due_date}>
              <input
                id="capa-due"
                type="date"
                value={dueDate}
                onChange={(e) => {
                  setDueDate(e.target.value);
                  setFieldErrors((er) => clearField(er, "due_date"));
                }}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
              />
              {dueDate && dueDate < today && (
                <p className="text-xs text-amber-600 dark:text-amber-400">
                  This date is in the past — the CAPA will show as overdue.
                </p>
              )}
            </Field>
          </div>
        </SectionCard>
      </div>

      <ConfirmDialog
        open={confirmPastDue}
        title="Due date is in the past"
        message="This CAPA will be overdue as soon as it is created. Save it anyway?"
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
