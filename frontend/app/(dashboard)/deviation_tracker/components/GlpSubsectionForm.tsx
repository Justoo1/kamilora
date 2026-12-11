"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";

import { createGlpSubsection, DVT_MAX, DVT_MAX_INT, DVT_TEXT_MAX } from "@/lib/deviation-tracker";
import { queryKeys } from "@/lib/query-keys";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

function Field({
  label,
  required,
  error,
  children,
}: {
  label: string;
  required?: boolean;
  error?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-xs font-medium text-muted-foreground">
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

export function GlpSubsectionForm() {
  const router = useRouter();
  const qc = useQueryClient();

  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [sequence, setSequence] = useState("10");
  const [description, setDescription] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const dirty = !!(code.trim() || name.trim() || description.trim() || sequence !== "10");

  const { mutate: save, isPending: saving } = useMutation({
    mutationFn: () =>
      createGlpSubsection({
        code: code.trim(),
        name: name.trim(),
        sequence: Number(sequence),
        description: description.trim() || null,
      }),
    onSuccess: (created) => {
      setFieldErrors({});
      setFormError(null);
      toast("Saved");
      qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.glpSubsections.all() });
      router.push(`/deviation_tracker/configuration/glp-subsections/${created.id}`);
    },
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    },
  });
  const { guard, dialog } = useUnsavedChanges(dirty && !saving);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    // Report every problem at once (CB-18), mirroring the backend's rules.
    const errors: FieldErrors = {};
    if (!code.trim()) errors.code = "Code is required.";
    else if (!/^[A-Za-z0-9._-]+$/.test(code.trim()))
      errors.code = "Code can only contain letters, digits, dots, underscores and hyphens.";
    if (!name.trim()) errors.name = "Name is required.";
    const seq = Number(sequence);
    if (sequence.trim() === "" || !Number.isInteger(seq)) errors.sequence = "Sequence must be a whole number.";
    else if (seq < 0) errors.sequence = "Sequence can't be negative.";
    else if (seq > DVT_MAX_INT) errors.sequence = `Sequence must be ${DVT_MAX_INT} or less.`;
    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length > 0) return;
    save();
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">
            Deviation Tracker / Configuration / GLP Subsections / New
          </p>
          <h1 className="text-base font-semibold text-foreground leading-tight">
            New GLP Subsection
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => guard(() => router.back())}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={saving || !dirty}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {saving && <Loader2 className="size-3.5 animate-spin" />}
            Save
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {formError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError}
          </div>
        )}

        <SectionCard title="GLP Subsection">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Code" required error={fieldErrors.code}>
              <input
                type="text"
                value={code}
                maxLength={DVT_MAX.code}
                onChange={(e) => {
                  setCode(e.target.value);
                  setFieldErrors(clearField(fieldErrors, "code"));
                }}
                placeholder="e.g. 58.33"
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary h-9"
              />
            </Field>

            <Field label="Name" required error={fieldErrors.name}>
              <input
                type="text"
                value={name}
                maxLength={DVT_MAX.name}
                onChange={(e) => {
                  setName(e.target.value);
                  setFieldErrors(clearField(fieldErrors, "name"));
                }}
                placeholder="e.g. Study director"
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary h-9"
              />
            </Field>

            <Field label="Sequence" error={fieldErrors.sequence}>
              <input
                type="number"
                min={0}
                max={DVT_MAX_INT}
                step={1}
                value={sequence}
                onChange={(e) => {
                  setSequence(e.target.value);
                  setFieldErrors(clearField(fieldErrors, "sequence"));
                }}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
              />
            </Field>

            <div className="sm:col-span-2">
              <Field label="Description" error={fieldErrors.description}>
                <textarea
                  value={description}
                  maxLength={DVT_TEXT_MAX}
                  onChange={(e) => {
                    setDescription(e.target.value);
                    setFieldErrors(clearField(fieldErrors, "description"));
                  }}
                  rows={3}
                  placeholder="What this GLP subsection covers…"
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary w-full"
                />
              </Field>
            </div>
          </div>
        </SectionCard>
      </div>
      {dialog}
    </form>
  );
}
