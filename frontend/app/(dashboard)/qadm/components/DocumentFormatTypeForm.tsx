"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";

import { createDocumentFormatType, QADM_LIMITS } from "@/lib/qadm";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { QadmDetailHeader } from "./QadmDetailHeader";

/** Client mirror of the API rule: 1 … 3650 whole days (QADM-BUG-11). */
export function timeFrameError(raw: string): string | undefined {
  const value = raw.trim();
  if (!value) return "Standard time frame is required.";
  if (!/^-?\d+$/.test(value)) return "Standard time frame must be a whole number of days.";
  const days = Number(value);
  if (days <= 0) return "Standard time frame must be greater than zero.";
  if (days > QADM_LIMITS.maxTimeFrameDays)
    return `Standard time frame must be ${QADM_LIMITS.maxTimeFrameDays} days or less.`;
  return undefined;
}

export function DocumentFormatTypeForm() {
  const router = useRouter();
  const qc = useQueryClient();

  const [name, setName] = useState("");
  const [standardDays, setStandardDays] = useState("30");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () =>
      createDocumentFormatType({
        name: name.trim(),
        standard_time_frame_days: Number(standardDays),
      }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormatTypes.all() });
      toast("Saved");
      router.push(`/qadm/document-formats/format-types/${created.id}`);
    },
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    },
  });

  const dirty = name.trim() !== "" || standardDays !== "30";
  const { guard, dialog } = useUnsavedChanges(dirty && !save.isPending && !save.isSuccess);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const errors: FieldErrors = {};
    if (!name.trim()) errors.name = "Name is required.";
    const daysError = timeFrameError(standardDays);
    if (daysError) errors.standard_time_frame_days = daysError;
    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length === 0) save.mutate();
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full" noValidate>
      <QadmDetailHeader
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "Configuration" },
          { label: "Document Format Types", href: "/qadm/document-formats/format-types" },
        ]}
        title="New Document Format Type"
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

        <div className="rounded-xl border border-border bg-card">
          <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
            <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Document Format Type
            </h2>
          </div>
          <div className="px-4 py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="flex flex-col gap-1">
              <label htmlFor="ft-name" className="text-xs font-medium text-muted-foreground">
                Name <span className="text-destructive">*</span>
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
                placeholder="e.g. TK, DFA, ECG"
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary h-9"
              />
              {fieldErrors.name && <p className="text-xs text-destructive">{fieldErrors.name}</p>}
            </div>

            <div className="flex flex-col gap-1">
              <label htmlFor="ft-days" className="text-xs font-medium text-muted-foreground">
                Standard Time Frame (days) <span className="text-destructive">*</span>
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
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
              />
              {fieldErrors.standard_time_frame_days && (
                <p className="text-xs text-destructive">{fieldErrors.standard_time_frame_days}</p>
              )}
            </div>
          </div>
        </div>

        <p className="text-xs text-muted-foreground">
          Add checklist tasks once it is saved — a document format needs at least one task.
        </p>
      </div>
      {dialog}
    </form>
  );
}
