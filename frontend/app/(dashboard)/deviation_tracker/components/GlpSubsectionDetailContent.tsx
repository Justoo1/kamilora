"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";

import {
  getGlpSubsection,
  updateGlpSubsection,
  DVT_MAX,
  DVT_MAX_INT,
  DVT_TEXT_MAX,
  DVT_GLP_SUBSECTION_PAGER_SCOPE,
  type GlpSubsectionResponse,
} from "@/lib/deviation-tracker";
import { queryKeys } from "@/lib/query-keys";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { cn } from "@/lib/utils";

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

const LIST_HREF = "/deviation_tracker/configuration/glp-subsections";

export function GlpSubsectionDetailContent({ subsectionId }: { subsectionId: string }) {
  const { data: category, isLoading, error } = useQuery({
    queryKey: queryKeys.deviationTracker.glpSubsections.detail(subsectionId),
    queryFn: () => getGlpSubsection(subsectionId),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="GLP Subsections" what="GLP subsection" />;
  }
  if (error) {
    return (
      <p className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this GLP subsection.")}
      </p>
    );
  }
  if (isLoading || !category) {
    return <p className="p-6 text-sm text-muted-foreground">Loading GLP subsection…</p>;
  }

  return (
    <GlpSubsectionEditor
      key={`${category.id}-${category.name}-${category.sequence}-${category.description ?? ""}`}
      categoryId={subsectionId}
      category={category}
    />
  );
}

function GlpSubsectionEditor({
  categoryId,
  category,
}: {
  categoryId: string;
  category: GlpSubsectionResponse;
}) {
  const qc = useQueryClient();

  const [name, setName] = useState(category.name);
  const [sequence, setSequence] = useState(String(category.sequence));
  const [description, setDescription] = useState(category.description ?? "");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [saveError, setSaveError] = useState<string | null>(null);
  const [confirmToggle, setConfirmToggle] = useState(false);

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.glpSubsections.detail(categoryId) });
    qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.glpSubsections.all() });
  }

  const save = useMutation({
    mutationFn: () =>
      updateGlpSubsection(categoryId, {
        name: name.trim(),
        sequence: Number(sequence),
        description: description.trim() || null,
      }),
    onSuccess: () => {
      setFieldErrors({});
      setSaveError(null);
      toast("Saved");
      invalidate();
    },
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setSaveError(formErrorFrom(err));
    },
  });

  const toggleActive = useMutation({
    mutationFn: () => updateGlpSubsection(categoryId, { is_active: !category.is_active }),
    onSuccess: () => {
      setConfirmToggle(false);
      toast(category.is_active ? "Deactivated" : "Activated");
      invalidate();
    },
  });

  const dirty =
    name.trim() !== category.name ||
    sequence !== String(category.sequence) ||
    description.trim() !== (category.description ?? "");
  const { dialog } = useUnsavedChanges(dirty && !save.isPending);

  function handleSave() {
    const errors: FieldErrors = {};
    if (!name.trim()) errors.name = "Name is required.";
    const seq = Number(sequence);
    if (sequence.trim() === "" || !Number.isInteger(seq)) errors.sequence = "Sequence must be a whole number.";
    else if (seq < 0) errors.sequence = "Sequence can't be negative.";
    else if (seq > DVT_MAX_INT) errors.sequence = `Sequence must be ${DVT_MAX_INT} or less.`;
    setFieldErrors(errors);
    setSaveError(null);
    if (Object.keys(errors).length === 0) save.mutate();
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground truncate" title={category.name}>
            Deviation Tracker / Configuration / GLP Subsections / {category.name}
          </p>
          <h1
            className="text-base font-semibold text-foreground leading-tight truncate"
            title={category.name}
          >
            {category.name}
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => setConfirmToggle(true)}
            disabled={toggleActive.isPending}
            className={cn(
              "rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-60",
              category.is_active
                ? "border-destructive/40 text-destructive hover:bg-destructive/5"
                : "border-border text-foreground hover:bg-muted/50",
            )}
          >
            {category.is_active ? "Deactivate" : "Activate"}
          </button>
          <RecordPager
            scope={DVT_GLP_SUBSECTION_PAGER_SCOPE}
            id={categoryId}
            hrefFor={(rid) => `/deviation_tracker/configuration/glp-subsections/${rid}`}
          />
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {saveError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {saveError}
          </div>
        )}

        <SectionCard title="GLP Subsection">
          <div className="py-4 flex flex-col gap-4">
            <div className="flex flex-wrap items-start gap-4">
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Code</label>
                <input
                  type="text"
                  value={category.code}
                  disabled
                  title="A code can't be changed — deviations refer to it."
                  className="w-48 rounded-lg border border-border bg-muted/30 px-3 py-2 text-sm text-muted-foreground h-9"
                />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">
                  Name<span className="text-destructive ml-0.5">*</span>
                </label>
                <input
                  type="text"
                  value={name}
                  maxLength={DVT_MAX.name}
                  onChange={(e) => {
                    setName(e.target.value);
                    setFieldErrors(clearField(fieldErrors, "name"));
                  }}
                  className="w-56 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
                />
                {fieldErrors.name && <p className="w-56 text-xs text-destructive">{fieldErrors.name}</p>}
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Sequence</label>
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
                  className="w-24 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
                />
                {fieldErrors.sequence && (
                  <p className="w-40 text-xs text-destructive">{fieldErrors.sequence}</p>
                )}
              </div>
              <button
                type="button"
                disabled={!dirty || save.isPending}
                title={!dirty ? "Nothing has changed" : undefined}
                onClick={handleSave}
                className="mt-5 flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40 transition-colors h-9"
              >
                {save.isPending && <Loader2 className="size-3.5 animate-spin" />}
                Save
              </button>
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Description</label>
              <textarea
                value={description}
                maxLength={DVT_TEXT_MAX}
                onChange={(e) => {
                  setDescription(e.target.value);
                  setFieldErrors(clearField(fieldErrors, "description"));
                }}
                rows={3}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground w-full"
              />
              {fieldErrors.description && (
                <p className="text-xs text-destructive">{fieldErrors.description}</p>
              )}
            </div>
          </div>
        </SectionCard>
      </div>

      <ConfirmDialog
        open={confirmToggle}
        title={category.is_active ? "Deactivate GLP subsection" : "Activate GLP subsection"}
        message={
          category.is_active
            ? `"${category.name}" will no longer be offered when recording a deviation. Existing deviations keep it.`
            : `"${category.name}" will be offered again when recording a deviation.`
        }
        confirmLabel={category.is_active ? "Deactivate" : "Activate"}
        destructive={category.is_active}
        pending={toggleActive.isPending}
        error={toggleActive.error}
        onConfirm={() => toggleActive.mutate()}
        onCancel={() => {
          toggleActive.reset();
          setConfirmToggle(false);
        }}
      />
      {dialog}
    </div>
  );
}
