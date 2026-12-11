"use client";

/**
 * Exports — pick a study or a deviation, see what the document will carry,
 * download it as Word.
 *
 * In Odoo these were buttons on the study and deviation forms. Projects
 * and the Deviation Tracker are not changed by this module, so the buttons
 * live here, behind the module's own pickers; no Documents group needs a
 * Projects role to find a study. Study documents show only to a role that
 * can export one: Odoo drew the User neither study button. The summary under each picker says
 * what the button will produce — "2 approved change orders", "no template
 * uploaded yet", which signatures are on the deviation — so a blank
 * document is never a surprise. Flush left, like the other Documents screens.
 */

import { useCallback, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Check, Minus } from "lucide-react";
import { ErpInput, Field, FormSection, PageHeader } from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useSettings } from "@/context/settings-context";
import {
  exportChangeOrder,
  exportDeviationReport,
  exportFormulationSheet,
  fetchDeviationExportSummary,
  deviationStateLabel,
  fetchStudyExportSummary,
  lookupDeviations,
  lookupStudies,
  type StudyExportSummary,
  type DeviationExportSummary,
} from "@/lib/document-management";
import { ExportButtons } from "./ExportButtons";
import { LookupPicker, type LookupOption } from "./LookupPicker";

const CRUMBS = [{ label: "Documents", href: "/documents/templates" }];

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function Stat({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex flex-col">
      <span className="text-[11px] uppercase tracking-wide text-muted-foreground">{label}</span>
      <span className="text-sm text-foreground">{value}</span>
    </div>
  );
}

function TemplateMissing({ label, canConfigure }: { label: string; canConfigure: boolean }) {
  return (
    <>
      No {label} template uploaded yet.{" "}
      {canConfigure ? (
        <Link href="/documents/templates" className="underline">
          Upload one
        </Link>
      ) : (
        "Ask a Document Management Manager to upload one."
      )}
    </>
  );
}

// ── Study documents ───────────────────────────────────────────────────────────

function StudySection({ canConfigure }: { canConfigure: boolean }) {
  const perms = useAppPermissions("document_management");
  const [study, setStudy] = useState<LookupOption | null>(null);
  const [msaDate, setMsaDate] = useState("");

  const search = useCallback(async (q: string): Promise<LookupOption[]> => {
    const rows = await lookupStudies(q);
    return rows.map((s) => ({ id: s.id, label: s.study_number ?? "(no number)", detail: s.title }));
  }, []);

  const summary = useQuery<StudyExportSummary>({
    queryKey: queryKeys.documentManagement.studySummary(study?.id ?? ""),
    queryFn: () => fetchStudyExportSummary(study!.id),
    enabled: study !== null,
  });
  const data = summary.data;
  const uploaded = new Set(data?.templates.filter((t) => t.uploaded).map((t) => t.discriminator));
  const canChangeOrder = perms.has("export_change_order");
  const canFormulation = perms.has("export_formulation");

  return (
    <FormSection heading="Study documents" columns={1} gutter={false}>
      <Field label="Study" htmlFor="dm-study" help="Search by study number or title.">
        <LookupPicker
          inputId="dm-study"
          value={study}
          onChange={setStudy}
          search={search}
          placeholder="Find a study…"
          minChars={0}
        />
      </Field>

      {study && summary.isLoading && (
        <p className="text-[13px] text-muted-foreground">Reading the study…</p>
      )}
      {study && summary.isError && (
        <p className="text-[13px] text-destructive">{messageFor(summary.error)}</p>
      )}
      {data && (
        <div className="flex flex-col gap-4 rounded-md border border-border p-4">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Stat label="Study" value={`${data.study_number ?? "—"} · ${data.title}`} />
            <Stat label="Sponsor" value={data.sponsor_name ?? "—"} />
            <Stat label="Sales order" value={data.order_number ?? "—"} />
            <Stat
              label="Change orders"
              value={`${data.approved_change_orders} approved${
                data.draft_change_orders ? ` · ${data.draft_change_orders} draft (printed too)` : ""
              }`}
            />
          </div>

          {canChangeOrder && (
            <div className="flex flex-wrap items-end gap-3 border-t border-border pt-3">
              <Field label="Date of MSA" htmlFor="dm-msa" help="Printed on the Change Order; blank prints a line to fill in by hand.">
                <ErpInput
                  id="dm-msa"
                  type="date"
                  value={msaDate}
                  onChange={(e) => setMsaDate(e.target.value)}
                  className="w-44"
                />
              </Field>
              {uploaded.has("change_order") ? (
                <ExportButtons
                  label="Change Order"
                  stem={data.study_number}
                  kind="Change Order"
                  fetchDocument={(format) => exportChangeOrder(data.study_id, msaDate || undefined, format)}
                />
              ) : (
                <p className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                  <TemplateMissing label="Change Order" canConfigure={canConfigure} />
                </p>
              )}
              {uploaded.has("change_order") && data.approved_change_orders + data.draft_change_orders === 0 && (
                <p className="text-[13px] text-muted-foreground">
                  No change orders yet: the document will list none.
                </p>
              )}
            </div>
          )}

          {canFormulation && (
            <div className="flex flex-wrap items-end gap-3 border-t border-border pt-3">
              <Stat
                label="Substances on this study"
                value={`${data.test_articles} test article${data.test_articles === 1 ? "" : "s"} · ${
                  data.reagents
                } reagent${data.reagents === 1 ? "" : "s"}`}
              />
              {uploaded.has("formulation_sheet") ? (
                <ExportButtons
                  label="Formulation Sheet"
                  stem={data.study_number}
                  kind="Formulation Sheet"
                  fetchDocument={(format) => exportFormulationSheet(data.study_id, format)}
                />
              ) : (
                <p className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                  <TemplateMissing label="Formulation Sheet" canConfigure={canConfigure} />
                </p>
              )}
              {uploaded.has("formulation_sheet") && data.test_articles + data.reagents === 0 && (
                <p className="text-[13px] text-muted-foreground">
                  No test articles or reagents are linked to this study in the Substance Tracker.
                </p>
              )}
            </div>
          )}

        </div>
      )}
    </FormSection>
  );
}

// ── Deviation reports ─────────────────────────────────────────────────────────

function DeviationSection({ canConfigure }: { canConfigure: boolean }) {
  const perms = useAppPermissions("document_management");
  const { formatDate } = useSettings();
  const [deviation, setDeviation] = useState<LookupOption | null>(null);

  const search = useCallback(async (q: string): Promise<LookupOption[]> => {
    const rows = await lookupDeviations(q);
    return rows.map((d) => ({
      id: d.id,
      label: d.deviation_number,
      detail: d.label ?? "unclassified",
    }));
  }, []);

  const summary = useQuery<DeviationExportSummary>({
    queryKey: queryKeys.documentManagement.deviationSummary(deviation?.id ?? ""),
    queryFn: () => fetchDeviationExportSummary(deviation!.id),
    enabled: deviation !== null,
  });
  const data = summary.data;
  const canExport = perms.has("export_deviation");

  return (
    <FormSection heading="Deviation reports" columns={1} gutter={false}>
      <Field label="Deviation" htmlFor="dm-deviation" help="Search by deviation number or description.">
        <LookupPicker
          inputId="dm-deviation"
          value={deviation}
          onChange={setDeviation}
          search={search}
          placeholder="Find a deviation…"
          minChars={0}
        />
      </Field>

      {deviation && summary.isLoading && (
        <p className="text-[13px] text-muted-foreground">Reading the deviation…</p>
      )}
      {deviation && summary.isError && (
        <p className="text-[13px] text-destructive">{messageFor(summary.error)}</p>
      )}
      {data && (
        <div className="flex flex-col gap-4 rounded-md border border-border p-4">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <Stat label="Deviation" value={data.deviation_number} />
            <Stat label="Report" value={data.label ?? "Unclassified"} />
            <Stat label="State" value={deviationStateLabel(data.state)} />
          </div>
          <ul className="flex flex-col gap-1 text-[13px]" aria-label="Signatures">
            {data.signatures.map((s) => (
              <li key={s.meaning} className="flex items-center gap-2">
                {s.signed ? (
                  <Check className="h-3.5 w-3.5 text-emerald-600" aria-label="signed" />
                ) : (
                  <Minus className="h-3.5 w-3.5 text-muted-foreground" aria-label="not signed" />
                )}
                <span>{s.label}</span>{" "}
                {s.signed && (
                  <span className="text-muted-foreground">
                    {s.signer_name ?? "—"}
                    {s.signed_at ? ` · ${formatDate(s.signed_at)}` : ""}
                    {!s.has_image && " · no drawn signature"}
                  </span>
                )}
              </li>
            ))}
          </ul>
          {!canExport ? (
            <p className="text-[13px] text-muted-foreground">
              Your role can see a deviation&apos;s signatures but not export its report.
            </p>
          ) : data.discriminator === null ? (
            <ExportButtons
              label="Deviation report"
              stem={data.deviation_number}
              kind="Deviation report"
              fetchDocument={(format) => exportDeviationReport(data.deviation_id, format)}
              disabledReason="This deviation needs a classification and a secondary classification before a report can be exported."
            />
          ) : !data.template_uploaded ? (
            <p className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-600" />
              <TemplateMissing label={data.label ?? "deviation"} canConfigure={canConfigure} />
            </p>
          ) : (
            <ExportButtons
              label="Deviation report"
              stem={data.deviation_number}
              kind={data.label ?? "Deviation report"}
              fetchDocument={(format) => exportDeviationReport(data.deviation_id, format)}
            />
          )}
        </div>
      )}
    </FormSection>
  );
}

export function ExportsContent() {
  const perms = useAppPermissions("document_management");
  const canConfigure = perms.has("configure");
  const canExportStudy = perms.has("export_change_order") || perms.has("export_formulation");
  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader crumbs={CRUMBS} title="Exports" />
      <div className="min-h-0 flex-1 overflow-auto bg-card">
        {canExportStudy && <StudySection canConfigure={canConfigure} />}
        <DeviationSection canConfigure={canConfigure} />
      </div>
    </div>
  );
}
