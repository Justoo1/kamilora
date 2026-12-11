"use client";

/**
 * Export buttons on the records the documents are made from (Nii,
 * 2026-10-16): the study page in Projects and the deviation page in the
 * Deviation Tracker, where Odoo drew "Formulation Sheet" and "Export CO To
 * Word" on the study form and "Export Deviation To Word" on the deviation
 * form. The Exports page stays.
 *
 * A button shows only on the record picked as the template's Record (Nii,
 * 2026-10-17: "because a specific study or deviation is picked, that study
 * or deviation record is what gets the export button"), only when that
 * template is ready (uploaded, every variable matched or mapped), and only
 * to someone holding that export's Documents right. Every other record
 * exports from the Exports page.
 *
 * Each button opens a small dialog with the Word and PDF downloads; the
 * Change Order's also takes the Date of MSA, as on the Exports page.
 */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { FileOutput } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { ErpInput, Field } from "@/components/erp";
import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  exportChangeOrder,
  exportDeviationReport,
  exportFormulationSheet,
  fetchDeviationExportSummary,
  fetchStudyExportSummary,
} from "@/lib/document-management";
import { ExportButtons } from "./ExportButtons";

/** Sized by the host page, so the button sits in its action bar like the
 *  buttons already there. */
function RecordButton({
  label,
  className,
  onClick,
}: {
  label: string;
  className?: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 border border-primary/50 text-xs font-medium text-primary transition-colors hover:bg-primary/5",
        className,
      )}
    >
      <FileOutput className="h-3.5 w-3.5" />
      {label}
    </button>
  );
}

export function StudyRecordExports({
  studyId,
  buttonClassName = "h-7 rounded px-2.5",
}: {
  studyId: string;
  buttonClassName?: string;
}) {
  const perms = useAppPermissions("document_management");
  const canChangeOrder = perms.has("export_change_order");
  const canFormulation = perms.has("export_formulation");
  const summary = useQuery({
    queryKey: queryKeys.documentManagement.studySummary(studyId),
    queryFn: () => fetchStudyExportSummary(studyId),
    enabled: canChangeOrder || canFormulation,
    retry: false,
  });
  const [open, setOpen] = useState<"formulation" | "change_order" | null>(null);
  const [msaDate, setMsaDate] = useState("");

  const data = summary.data;
  const onRecord = (code: string) =>
    data?.templates.some((t) => t.discriminator === code && t.on_record) ?? false;
  const showFormulation = canFormulation && onRecord("formulation_sheet");
  const showChangeOrder = canChangeOrder && onRecord("change_order");
  if (!data || (!showFormulation && !showChangeOrder)) return null;

  return (
    <>
      {showFormulation && (
        <RecordButton label="Formulation Sheet" className={buttonClassName} onClick={() => setOpen("formulation")} />
      )}
      {showChangeOrder && (
        <RecordButton label="Export CO To Word" className={buttonClassName} onClick={() => setOpen("change_order")} />
      )}

      <Modal open={open === "formulation"} onClose={() => setOpen(null)} title="Formulation Sheet">
        <div className="flex flex-col gap-3 text-[13px]">
          <p className="text-muted-foreground">
            {`${data.study_number ?? "Unnumbered"} · ${data.test_articles} test article${
              data.test_articles === 1 ? "" : "s"
            } · ${data.reagents} reagent${data.reagents === 1 ? "" : "s"}`}
          </p>
          <ExportButtons
            label="Formulation Sheet"
            stem={data.study_number}
            kind="Formulation Sheet"
            fetchDocument={(format) => exportFormulationSheet(studyId, format)}
          />
        </div>
      </Modal>

      <Modal open={open === "change_order"} onClose={() => setOpen(null)} title="Change Order">
        <div className="flex flex-col gap-3 text-[13px]">
          <p className="text-muted-foreground">
            {`${data.study_number ?? "Unnumbered"} · ${data.approved_change_orders} approved${
              data.draft_change_orders ? ` · ${data.draft_change_orders} draft (printed too)` : ""
            }`}
          </p>
          <Field
            label="Date of MSA"
            htmlFor="dm-record-msa"
            help="Printed on the Change Order; blank prints a line to fill in by hand."
          >
            <ErpInput
              id="dm-record-msa"
              type="date"
              value={msaDate}
              onChange={(e) => setMsaDate(e.target.value)}
              className="w-44"
            />
          </Field>
          <ExportButtons
            label="Change Order"
            stem={data.study_number}
            kind="Change Order"
            fetchDocument={(format) => exportChangeOrder(studyId, msaDate || undefined, format)}
          />
        </div>
      </Modal>
    </>
  );
}

export function DeviationRecordExports({
  deviationId,
  buttonClassName = "rounded-lg px-3 py-1.5",
}: {
  deviationId: string;
  buttonClassName?: string;
}) {
  const perms = useAppPermissions("document_management");
  const canExport = perms.has("export_deviation");
  const summary = useQuery({
    queryKey: queryKeys.documentManagement.deviationSummary(deviationId),
    queryFn: () => fetchDeviationExportSummary(deviationId),
    enabled: canExport,
    retry: false,
  });
  const [open, setOpen] = useState(false);

  const data = summary.data;
  if (!canExport || !data || !data.discriminator || !data.template_on_record) return null;

  return (
    <>
      <RecordButton label="Export Deviation To Word" className={buttonClassName} onClick={() => setOpen(true)} />
      <Modal open={open} onClose={() => setOpen(false)} title="Deviation report">
        <div className="flex flex-col gap-3 text-[13px]">
          <p className="text-muted-foreground">{`${data.deviation_number} · ${data.label ?? ""}`}</p>
          <ExportButtons
            label="Deviation report"
            stem={data.deviation_number}
            kind={data.label ?? "Deviation report"}
            fetchDocument={(format) => exportDeviationReport(deviationId, format)}
          />
        </div>
      </Modal>
    </>
  );
}
