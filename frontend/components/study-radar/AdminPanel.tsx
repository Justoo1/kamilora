"use client";

/**
 * Admin: study-level settings a Study Admin configures once and rarely
 * revisits again.
 *
 * Ported from the legacy "Admin" tab's genuinely portable fields only. Left
 * out on purpose:
 *  - `status_id` — this app derives status from milestones
 *    (`domain/status_derivation.py`), and `StudyUpdate` explicitly refuses to
 *    let a PATCH set it directly. Exposing it here would let someone quietly
 *    break that invariant.
 *  - `trigger_date` — existed purely to fire the legacy
 *    `populate_default_milestone_dates()`; this app's equivalent is the
 *    Milestones tab's own "generate" action, which already takes a start
 *    date and does the same job.
 *  - `is_updated`, `sequential_number` — legacy technical debt: a manual
 *    dirty-flag forcing stale computed fields to refresh, and a raw counter
 *    superseded by this app's own sequence system. Neither has anything real
 *    to port.
 *  - `company_id` — Odoo's multi-company model lets one record move between
 *    companies sharing a database; here the tenant boundary is not a
 *    per-record setting.
 *  - `is_glp` — already a real, editable field in this page's header, not
 *    the read-only computed one the legacy screen carried for visibility.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle } from "lucide-react";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { fetchMilestoneTemplates, updateStudy, type Study } from "@/lib/study-radar";
import { useAppPermissions } from "@/lib/use-app-permissions";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

export function AdminPanel({ study }: { study: Study }) {
  const qc = useQueryClient();
  const permissions = useAppPermissions("study_radar");
  const canManage = permissions.canUpdate;

  const { data: templates = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.milestoneTemplates({}),
    queryFn: () => fetchMilestoneTemplates(),
    staleTime: 5 * 60 * 1000,
  });

  const [error, setError] = useState<string | null>(null);

  const { mutate: save, isPending } = useMutation({
    mutationFn: (payload: {
      schedule?: { milestone_template_id?: string | null; is_exclude_from_mss?: boolean };
      financials?: { is_accounting_information_verified?: boolean };
    }) => updateStudy(study.id, { ...payload, expected_version: study.version }),
    onSuccess: () => {
      setError(null);
      qc.invalidateQueries({ queryKey: queryKeys.studyRadar.studies.detail(study.id) });
    },
    onError: (err) => setError(messageFor(err)),
  });

  return (
    <div className="max-w-xl space-y-6 p-6">
      {error && (
        <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
          <span className="flex-1">{error}</span>
        </div>
      )}

      <div>
        <label
          htmlFor="admin-template"
          className="mb-1 block text-xs font-medium text-muted-foreground"
        >
          Default Milestone Template
        </label>
        <select
          id="admin-template"
          disabled={!canManage || isPending}
          value={study.schedule?.milestone_template_id ?? ""}
          onChange={(e) =>
            save({ schedule: { milestone_template_id: e.target.value || null } })
          }
          className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm disabled:opacity-60"
        >
          <option value="">Not set</option>
          {templates.map((t) => (
            <option key={t.id} value={t.id}>
              {t.name}
            </option>
          ))}
        </select>
        <p className="mt-1 text-xs text-muted-foreground">
          What the Milestones tab&rsquo;s &ldquo;Generate&rdquo; action defaults to for this
          study.
        </p>
      </div>

      <label className="flex items-start gap-2 text-sm text-foreground">
        <input
          type="checkbox"
          disabled={!canManage || isPending}
          checked={study.schedule?.is_exclude_from_mss ?? false}
          onChange={(e) => save({ schedule: { is_exclude_from_mss: e.target.checked } })}
          className="mt-0.5"
        />
        <span>
          Exclude from Master Study Schedule
          <span className="block text-xs text-muted-foreground">
            Keeps this study off the cross-study schedule report — for studies that are
            cancelled, a duplicate, or otherwise shouldn&rsquo;t count.
          </span>
        </span>
      </label>

      {study.financials && (
        <label className="flex items-start gap-2 text-sm text-foreground">
          <input
            type="checkbox"
            disabled={!canManage || isPending}
            checked={study.financials.is_accounting_information_verified}
            onChange={(e) =>
              save({
                financials: { is_accounting_information_verified: e.target.checked },
              })
            }
            className="mt-0.5"
          />
          <span>
            Accounting Information Verified
            <span className="block text-xs text-muted-foreground">
              Finance&rsquo;s sign-off that the study&rsquo;s value and billing setup are
              correct.
            </span>
          </span>
        </label>
      )}
    </div>
  );
}
