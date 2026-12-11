"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Loader2 } from "lucide-react";

import {
  STUDY_YEARS_MAX,
  TRASH_DAYS_MAX,
  getRetentionSettings,
  personName,
  updateRetentionSettings,
  type RetentionSettings,
} from "@/lib/document-library";
import { queryKeys } from "@/lib/query-keys";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useSettings } from "@/context/settings-context";

import { ErpInput, Field, GhostButton, PageHeader, PrimaryButton } from "@/components/erp";
import { Chatter } from "@/components/shared/Chatter/Chatter";

import { cn } from "@/lib/utils";

/**
 * Configuration → Retention: how long trashed documents are kept before a
 * Document Admin may purge them. The company's to set (team decision
 * 2026-11-17); every change is written to this page's audit trail.
 */
export function RetentionSettingsContent() {
  const query = useQuery({
    queryKey: queryKeys.documentLibrary.settings(),
    queryFn: getRetentionSettings,
  });

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader crumbs={[{ label: "Document Library", href: "/document-library" }]} title="Retention" />
      <div className="min-h-0 flex-1 overflow-auto">
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-5 sm:px-6">
          {query.isLoading ? (
            <p className="text-sm text-muted-foreground">Loading…</p>
          ) : query.data ? (
            // Keyed on the saved values, so a save starts the form clean.
            <RetentionForm
              key={`${query.data.trash_retention_days}-${query.data.study_retention_years}`}
              settings={query.data}
            />
          ) : (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {formErrorFrom(query.error, "Couldn't load the retention settings.")}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function wholeNumber(text: string): number | null {
  const trimmed = text.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  return Number(trimmed);
}

function RetentionForm({ settings }: { settings: RetentionSettings }) {
  const qc = useQueryClient();
  const { formatDateTime } = useSettings();
  const editable = settings.can_edit;
  const [days, setDays] = useState(String(settings.trash_retention_days));
  const [mode, setMode] = useState<"release" | "years">(
    settings.study_retention_years === null ? "release" : "years",
  );
  const [years, setYears] = useState(String(settings.study_retention_years ?? 10));
  const [errors, setErrors] = useState<FieldErrors>({});

  const savedYears = settings.study_retention_years;
  const dirty =
    days.trim() !== String(settings.trash_retention_days) ||
    (mode === "release" ? savedYears !== null : years.trim() !== String(savedYears ?? ""));
  const { guard, dialog } = useUnsavedChanges(dirty);

  const mutation = useMutation({
    mutationFn: (body: { trash_retention_days: number; study_retention_years: number | null }) =>
      updateRetentionSettings(body),
    onSuccess: (saved) => {
      qc.setQueryData(queryKeys.documentLibrary.settings(), saved);
      void qc.invalidateQueries({ queryKey: queryKeys.documentLibrary.documents.all() });
      setErrors({});
      toast("Saved");
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const found: FieldErrors = {};
    const dayValue = wholeNumber(days);
    if (dayValue === null) found.trash_retention_days = "Days must be a whole number.";
    else if (dayValue < 1 || dayValue > TRASH_DAYS_MAX)
      found.trash_retention_days = `Days must be between 1 and ${TRASH_DAYS_MAX}.`;
    let yearValue: number | null = null;
    if (mode === "years") {
      yearValue = wholeNumber(years);
      if (yearValue === null) found.study_retention_years = "Years must be a whole number.";
      else if (yearValue < 1 || yearValue > STUDY_YEARS_MAX)
        found.study_retention_years = `Years must be between 1 and ${STUDY_YEARS_MAX}.`;
    }
    setErrors(found);
    if (Object.keys(found).length === 0 && dayValue !== null) {
      mutation.mutate({ trash_retention_days: dayValue, study_retention_years: yearValue });
    }
  }

  function discard() {
    setDays(String(settings.trash_retention_days));
    setMode(settings.study_retention_years === null ? "release" : "years");
    setYears(String(settings.study_retention_years ?? 10));
    setErrors({});
  }

  return (
    <>
      {/* noValidate: the page's own messages ("Days must be between 1 and
          3650."), not the browser's, as on every other form (CB-18). */}
      <form noValidate onSubmit={submit} className="flex flex-col gap-6">
        <p className="text-sm text-muted-foreground">
          How long a document stays in the trash before a Document Admin may purge it — remove its files
          for good. Nothing is ever purged automatically, and a document that is pinned to a signed record
          or linked to a closed one can&apos;t be trashed at all.
          {!editable && " Only a Document Admin can change these."}
        </p>

        <section className="flex flex-col gap-3">
          <h2 className="text-sm font-semibold text-foreground">Documents not linked to a study</h2>
          <Field
            label="Days in the trash"
            required
            help="Counted from the day the document was moved to the trash."
          >
            <ErpInput
              type="number"
              inputMode="numeric"
              min={1}
              max={TRASH_DAYS_MAX}
              step={1}
              value={days}
              disabled={!editable}
              className="sm:w-40"
              onChange={(e) => {
                setDays(e.target.value);
                setErrors((prev) => clearField(prev, "trash_retention_days"));
              }}
            />
            {errors.trash_retention_days && (
              <p className="text-[13px] text-destructive">{errors.trash_retention_days}</p>
            )}
          </Field>
        </section>

        <section className="flex flex-col gap-3">
          <h2 className="text-sm font-semibold text-foreground">Study records</h2>
          <p className="text-[13px] text-muted-foreground">
            A document in a study&apos;s folder, or linked to a record of a study. Counted from the study&apos;s
            completion date in Projects, and never earlier than the day it was trashed.
          </p>
          <div role="radiogroup" aria-label="Study records" className="flex flex-col gap-2">
            <label className={cn("flex items-start gap-2.5 text-sm", !editable && "opacity-70")}>
              <input
                type="radio"
                name="study-mode"
                className="mt-1 accent-[hsl(var(--foreground))]"
                checked={mode === "release"}
                disabled={!editable}
                onChange={() => {
                  setMode("release");
                  setErrors((prev) => clearField(prev, "study_retention_years"));
                }}
              />
              <span>
                Keep until the study is released for destruction
                <span className="block text-[13px] text-muted-foreground">No timer: kept for as long as nobody releases the study.</span>
              </span>
            </label>
            <label className={cn("flex flex-wrap items-center gap-2.5 text-sm", !editable && "opacity-70")}>
              <input
                type="radio"
                name="study-mode"
                className="accent-[hsl(var(--foreground))]"
                checked={mode === "years"}
                disabled={!editable}
                onChange={() => setMode("years")}
              />
              <span>Keep for</span>
              <ErpInput
                type="number"
                inputMode="numeric"
                aria-label="Years after the study is completed"
                min={1}
                max={STUDY_YEARS_MAX}
                step={1}
                value={years}
                disabled={!editable || mode !== "years"}
                className="w-24"
                onChange={(e) => {
                  setYears(e.target.value);
                  setErrors((prev) => clearField(prev, "study_retention_years"));
                }}
              />
              <span>years after the study is completed</span>
            </label>
            {errors.study_retention_years && (
              <p className="text-[13px] text-destructive">{errors.study_retention_years}</p>
            )}
          </div>
        </section>

        {formErrorFrom(mutation.error) && (
          <p className="text-sm text-destructive">{formErrorFrom(mutation.error)}</p>
        )}
        {editable && (
          <div className="flex gap-2">
            <span title={dirty ? undefined : "Nothing has changed yet."}>
              <PrimaryButton type="submit" disabled={!dirty || mutation.isPending}>
                {mutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                Save
              </PrimaryButton>
            </span>
            {dirty && <GhostButton onClick={() => guard(discard)}>Discard</GhostButton>}
          </div>
        )}
        {settings.updated_at && (
          <p className="text-[13px] text-muted-foreground">
            Last changed {formatDateTime(settings.updated_at)} by {personName(settings.updated_by)}.
          </p>
        )}
        {dialog}
      </form>
      {settings.id && <Chatter key={settings.updated_at ?? ""} resModel="dl_settings" resId={settings.id} />}
    </>
  );
}
