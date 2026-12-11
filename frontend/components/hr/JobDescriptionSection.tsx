"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Save } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { PrintMenu, SignOffPanel } from "@/components/hr/document-signoff";
import { ArchivedNotice } from "@/components/hr/TrainingTab";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import {
  JOB_DESCRIPTION_SECTIONS,
  getJobDescription,
  saveJobDescription,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";

export function JobDescriptionSection({
  employeeId,
  isOwnRecord = false,
  archived = false,
}: {
  employeeId: string;
  isOwnRecord?: boolean;
  /** Inactive employee: read-only (the API refuses the save). */
  archived?: boolean;
}) {
  const perms = useAppPermissions("hr_training");
  const configPerms = useAppPermissions("hr_configuration");

  const qc = useQueryClient();
  const queryKey = queryKeys.hr.employees.jobDescription(employeeId);
  const { data, error: loadError, dataUpdatedAt } = useQuery({
    queryKey,
    queryFn: () => getJobDescription(employeeId),
    staleTime: 0,
  });
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);

  // Take the server's text whenever it is (re)loaded — e.g. after the profile
  // save changed the job title — unless the user has unsaved edits.
  useEffect(() => {
    if (data && !dirty) setText(data.job_description ?? "");
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only on new data
  }, [data]);

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const saved = await saveJobDescription(employeeId, {
        job_description: text || null,
      });
      qc.setQueryData(queryKey, saved);
      setText(saved.job_description ?? "");
      setDirty(false);
      toast("Saved");
    } catch (e) {
      setError(
        fieldErrorsFrom(e).job_description ??
          formErrorFrom(e, "Couldn't save the job description."),
      );
    } finally {
      setSaving(false);
    }
  }

  if (loadError && !data) {
    return (
      <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-5 text-sm text-destructive">
        {formErrorFrom(loadError, "Failed to load job description")}
      </div>
    );
  }

  if (!data) {
    return (
      <div className="flex items-center justify-center py-10">
        <Loader2 className="size-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  const positionLabel = data.job_position?.name ?? data.job_title ?? "—";
  // A job title with a standard job description owns the text; the employee's
  // own text is only used (and editable) when there isn't one.
  const fromTitle = data.from_job_title;
  // Nobody edits the job description on their own record — HR does (the
  // API refuses it too).
  const canEdit = perms.canUpdate && !archived && !fromTitle && !isOwnRecord;

  return (
    <div className="space-y-4 rounded-xl border border-border bg-card p-4">
      {archived && <ArchivedNotice />}
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Job Description</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Position: <span className="text-foreground">{positionLabel}</span>
          </p>
        </div>
        <div className="flex items-center gap-2">
          <PrintMenu employeeId={employeeId} documentType="job_description" />
          {canEdit && (
            <Button size="sm" onClick={save} disabled={saving || !dirty}>
              {saving ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Save className="size-3.5" />
              )}
              Save
            </Button>
          )}
        </div>
      </div>

      {fromTitle ? (
        <div className="space-y-4">
          <p className="rounded-lg border border-border bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
            This is the standard job description for the job title{" "}
            <span className="font-medium text-foreground">{fromTitle.name}</span>. It&apos;s edited under{" "}
            {configPerms.canRead ? (
              <Link
                href={`/hr/config/job-titles?q=${encodeURIComponent(fromTitle.name)}`}
                className="font-medium text-primary hover:underline"
              >
                HR Configuration › Job Titles
              </Link>
            ) : (
              "HR Configuration › Job Titles"
            )}{" "}
            and applies to everyone with this title.
          </p>
          {JOB_DESCRIPTION_SECTIONS.filter(
            ({ key }) => key !== "equal_opportunity_statement" && fromTitle[key],
          ).map(({ key, label }) => (
            <div key={key}>
              <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {label}
              </h4>
              <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-foreground">
                {fromTitle[key]}
              </p>
            </div>
          ))}
        </div>
      ) : canEdit ? (
        <textarea
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            setDirty(true);
          }}
          rows={8}
          placeholder="Describe the role's duties, responsibilities and requirements…"
          className="w-full resize-y rounded-lg border border-input bg-background px-3 py-2.5 text-sm text-foreground placeholder:text-muted-foreground/50 focus:outline-none focus:ring-2 focus:ring-ring"
        />
      ) : data.job_description ? (
        <p className="whitespace-pre-wrap text-sm leading-relaxed text-foreground">
          {data.job_description}
        </p>
      ) : (
        <p className="text-sm italic text-muted-foreground">No job description yet.</p>
      )}

      {data.equal_opportunity_statement && (
        <div className="border-t border-border pt-4">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Equal Opportunity Statement
          </h4>
          <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-foreground">
            {data.equal_opportunity_statement}
          </p>
          <p className="mt-1 text-[11px] text-muted-foreground">
            {data.equal_opportunity_statement_source === "job_title"
              ? `From the job title ${data.job_title ?? ""}.`
              : "The company-wide statement, set under HR Configuration › Job Titles."}
          </p>
        </div>
      )}

      {error && <p className="text-xs text-destructive">{error}</p>}

      <SignOffPanel
        documentType="job_description"
        employeeId={employeeId}
        perms={perms}
        // Every (re)load of the job description re-reads its sign-off: a
        // job-title change or a save may have voided the signatures.
        reloadKey={dataUpdatedAt}
        isOwnRecord={isOwnRecord}
      />
    </div>
  );
}
