"use client";

/**
 * One document's two downloads: the Word file as Odoo made it, and the same
 * file as a PDF (SPEC q3). Each button has its own pending state; an error
 * from either is said under the pair.
 */

import { useState } from "react";
import { AlertTriangle, FileOutput, Loader2 } from "lucide-react";
import { GhostButton, PrimaryButton } from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { documentFileName, saveBlob, type ExportFormat } from "@/lib/document-management";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

export function ExportButtons({
  label,
  stem,
  kind,
  fetchDocument,
  disabledReason,
}: {
  /** "Change Order", "Formulation Sheet", "Deviation report", "Export To Word". */
  label: string;
  /** Study or deviation number, or the record's name: the file name's start. */
  stem: string | null | undefined;
  /** The file name's end: "Change Order", "Study – SOP deviation". */
  kind: string;
  fetchDocument: (format: ExportFormat) => Promise<Blob>;
  /** When set, no buttons: this is said instead. A button that cannot
   *  succeed invites a click. */
  disabledReason?: string | null;
}) {
  const [pending, setPending] = useState<ExportFormat | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (disabledReason) {
    return (
      <p className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-600" />
        {disabledReason}
      </p>
    );
  }

  async function run(format: ExportFormat) {
    setPending(format);
    setError(null);
    try {
      saveBlob(await fetchDocument(format), documentFileName(stem, kind, format));
    } catch (err) {
      setError(messageFor(err));
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-2">
        <PrimaryButton type="button" onClick={() => run("docx")} disabled={pending !== null}>
          {pending === "docx" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileOutput className="h-3.5 w-3.5" />}
          {label} (.docx)
        </PrimaryButton>
        <GhostButton onClick={() => run("pdf")} disabled={pending !== null}>
          {pending === "pdf" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileOutput className="h-3.5 w-3.5" />}
          {label} (.pdf)
        </GhostButton>
      </div>
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}
