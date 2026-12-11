"use client";

/**
 * Import a score sheet from Excel: choose the file (the sheet's own export,
 * filled in), check it (nothing is saved), read the preview, then import.
 * The check and the import run the same evaluation on the server, so what
 * the preview says is what the import does; rows with errors are left out.
 */

import { useState } from "react";
import { FileSpreadsheet, Loader2 } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { GhostButton, ListTable, PrimaryButton, StatusPill, Td, Th, Tr } from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import { checkSheetImport, importSheet, type ImportOutcome, type ImportRow, type SheetKey } from "@/lib/exams";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

const ACTION_LABELS: Record<ImportRow["action"], string> = {
  update: "Changes",
  unchanged: "No change",
  error: "Error",
};

const ACTION_TONE: Record<ImportRow["action"], "good" | "neutral" | "warn"> = {
  update: "good",
  unchanged: "neutral",
  error: "warn",
};

export function ScoreImportDialog({
  sheetKey,
  title,
  onClose,
  onImported,
}: {
  sheetKey: SheetKey;
  /** "Primary 3A · Mathematics · Term 1", to say which sheet this is. */
  title: string;
  onClose: () => void;
  onImported: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<ImportOutcome | null>(null);
  const [busy, setBusy] = useState<"check" | "import" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const choose = (next: File | null) => {
    setFile(next);
    setResult(null);
    setError(null);
  };

  const check = async () => {
    if (!file) return;
    setBusy("check");
    setError(null);
    try {
      setResult(await checkSheetImport(sheetKey, file));
    } catch (err) {
      setResult(null);
      setError(formErrorFrom(err, "Could not read that file."));
    } finally {
      setBusy(null);
    }
  };

  const runImport = async () => {
    if (!file) return;
    setBusy("import");
    setError(null);
    try {
      const done = await importSheet(sheetKey, file);
      toast(
        done.updated === 0
          ? "Nothing to import: no scores changed"
          : `Imported scores for ${done.updated} student${done.updated === 1 ? "" : "s"}`,
      );
      onImported();
    } catch (err) {
      setError(formErrorFrom(err, "The import failed."));
    } finally {
      setBusy(null);
    }
  };

  const blocked = result !== null && result.file_errors.length > 0;
  const importTitle = !result
    ? "Check the file first"
    : blocked
      ? "Fix the problems with the file first"
      : result.updated === 0
        ? "No row changes any score"
        : undefined;

  return (
    <Modal open onClose={busy ? () => undefined : onClose} title="Import scores" maxWidth="max-w-3xl">
      <div className="space-y-4">
        <p className="text-[13px] text-muted-foreground">
          For <span className="font-medium text-foreground">{title}</span>. Start from this sheet&apos;s
          Export XLSX: a mark, ABS for absent or EX for exempt in each cell. A blank cell keeps what is
          saved. Nothing is saved until you press Import.
        </p>

        {error && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {error}
          </div>
        )}

        <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border px-4 py-6 text-center hover:bg-muted/40">
          <FileSpreadsheet className="size-6 text-muted-foreground" aria-hidden="true" />
          {file ? (
            <span className="text-sm font-medium text-foreground">{file.name}</span>
          ) : (
            <span className="text-sm text-foreground">Click to choose an .xlsx file</span>
          )}
          <input
            type="file"
            accept=".xlsx"
            aria-label="Score file"
            className="sr-only"
            onChange={(e) => {
              choose(e.target.files?.[0] ?? null);
              e.target.value = "";
            }}
          />
        </label>

        {result && (
          <div className="space-y-3">
            {result.file_errors.length > 0 && (
              <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
                <p className="font-medium">This file can&apos;t be imported:</p>
                <ul className="mt-1 list-disc space-y-0.5 pl-5">
                  {result.file_errors.map((e) => (
                    <li key={e}>{e}</li>
                  ))}
                </ul>
              </div>
            )}
            <p className="text-sm text-foreground" data-testid="import-summary">
              {result.total_rows} row{result.total_rows === 1 ? "" : "s"}: {result.updated} with changes,{" "}
              {result.unchanged} unchanged, {result.error_count} with errors
              {result.error_count > 0 ? " (left out)" : ""}.
            </p>
            {result.rows.length > 0 && (
              <div className="max-h-80 overflow-auto rounded-md border border-border">
                <ListTable
                  head={
                    <>
                      <Th className="w-14">Row</Th>
                      <Th>Student</Th>
                      <Th>Result</Th>
                      <Th>Details</Th>
                    </>
                  }
                >
                  {result.rows.map((r) => (
                    <Tr key={r.row_number}>
                      <Td className="tabular-nums text-muted-foreground">{r.row_number}</Td>
                      <Td className="max-w-[14rem]">
                        <span className="block truncate font-medium" title={r.label}>
                          {r.label || "—"}
                        </span>
                        {r.student_number && (
                          <span className="font-mono text-[11px] text-muted-foreground">{r.student_number}</span>
                        )}
                      </Td>
                      <Td>
                        <StatusPill tone={ACTION_TONE[r.action]}>{ACTION_LABELS[r.action]}</StatusPill>
                      </Td>
                      <Td
                        className={cn(
                          "text-[13px]",
                          r.action === "error" ? "text-destructive" : "text-muted-foreground",
                        )}
                      >
                        {r.action === "error" ? r.errors.join(" ") : r.changes.join("; ") || "—"}
                      </Td>
                    </Tr>
                  ))}
                </ListTable>
              </div>
            )}
          </div>
        )}

        <div className="flex flex-wrap justify-end gap-2">
          <GhostButton onClick={onClose} disabled={busy !== null}>
            Cancel
          </GhostButton>
          <GhostButton onClick={() => void check()} disabled={!file || busy !== null} title={!file ? "Choose a file first" : undefined}>
            {busy === "check" && <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />}
            {busy === "check" ? "Checking…" : "Check file"}
          </GhostButton>
          <PrimaryButton
            onClick={() => void runImport()}
            disabled={importTitle !== undefined || busy !== null}
            title={importTitle}
          >
            {busy === "import" && <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />}
            {busy === "import" ? "Importing…" : "Import"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}
