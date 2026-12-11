"use client";

import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, FileSpreadsheet, Upload, XCircle } from "lucide-react";

import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchWeightImportTemplate,
  importWeights,
  type ImportOutcome,
  type WeightUnit,
} from "@/lib/test-management";
import { DateText, ErrorState, PageHeader } from "./shared";

export function WeightImportContent() {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [matchBy, setMatchBy] = useState<"chip_id" | "number">("chip_id");
  const [unit, setUnit] = useState<WeightUnit>("kilograms");
  const [preview, setPreview] = useState<ImportOutcome | null>(null);
  const [applied, setApplied] = useState<ImportOutcome | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (isPreview: boolean) => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const outcome = await importWeights(file, { matchBy, unit, preview: isPreview });
      if (isPreview) {
        setPreview(outcome);
        setApplied(null);
      } else {
        setApplied(outcome);
        setPreview(null);
        qc.invalidateQueries({ queryKey: queryKeys.testManagement.all() });
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "That file could not be read.");
      setPreview(null);
    } finally {
      setBusy(false);
    }
  };

  // The template, so nobody builds the sheet from the line of text below
  // and guesses the headings and the date format (QA, 2026-10-12).
  const [fetchingTemplate, setFetchingTemplate] = useState(false);
  const downloadTemplate = async () => {
    setFetchingTemplate(true);
    setError(null);
    try {
      const blob = await fetchWeightImportTemplate();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "weight-import-template.xlsx";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "The template could not be downloaded.");
    } finally {
      setFetchingTemplate(false);
    }
  };

  const outcome = applied ?? preview;
  const fileRef = useRef<HTMLInputElement>(null);

  return (
    <div className="p-6 max-w-5xl mx-auto">
      <PageHeader
        title="Import Weights"
        subtitle="A .xlsx or .csv sheet with a weight, a date and an identifier per row."
        actions={
          <button
            type="button"
            onClick={downloadTemplate}
            disabled={fetchingTemplate}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-sm font-medium hover:bg-muted disabled:opacity-50"
          >
            <Download className="size-4" />
            {fetchingTemplate ? "Preparing…" : "Download template"}
          </button>
        }
      />

      <div className="mb-5 rounded-xl border border-border bg-card p-4">
        <div className="flex flex-wrap items-end gap-4">
          <div className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">File</span>
            <div className="flex items-center gap-3">
              <input
                ref={fileRef}
                id="weight-import-file"
                type="file"
                accept=".xlsx,.xlsm,.csv"
                onChange={(e) => {
                  setFile(e.target.files?.[0] ?? null);
                  setPreview(null);
                  setApplied(null);
                  setError(null);
                }}
                className="sr-only"
              />
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-background px-3 py-2 text-sm font-medium hover:bg-muted"
              >
                <Upload className="size-4" />
                {file ? "Choose another file" : "Choose file"}
              </button>
              <span className="text-sm text-muted-foreground">{file ? file.name : ".xlsx or .csv"}</span>
            </div>
          </div>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Match rows by</span>
            <select
              value={matchBy}
              onChange={(e) => setMatchBy(e.target.value as "chip_id" | "number")}
              className="rounded-lg border border-border bg-background px-3 py-2"
            >
              <option value="chip_id">Chip ID</option>
              <option value="number">ID number</option>
            </select>
          </label>

          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Weights are in</span>
            <select
              value={unit}
              onChange={(e) => setUnit(e.target.value as WeightUnit)}
              className="rounded-lg border border-border bg-background px-3 py-2"
            >
              <option value="kilograms">Kilograms</option>
              <option value="grams">Grams</option>
            </select>
          </label>
        </div>

        <p className="mt-3 text-xs text-muted-foreground">
          Columns: <code>id</code> or <code>number</code>, <code>weight</code>,{" "}
          <code>Weighing Date</code>. Dates are read in the company&apos;s date
          format (Settings → General). A row already recorded for the same animal
          and date is updated rather than duplicated, so running the same sheet
          twice changes nothing.
        </p>

        <div className="mt-4 flex items-center gap-2">
          <button
            type="button"
            onClick={() => run(true)}
            disabled={!file || busy}
            className="rounded-lg border border-border px-3 py-1.5 text-sm font-medium hover:bg-muted disabled:opacity-50"
          >
            {busy && !applied ? "Reading…" : "Preview"}
          </button>

          {/*
            The button names its consequence and carries the figures, so the
            most likely misclick is not the one that writes. It only appears
            once a preview has said what will happen.
          */}
          {preview ? (
            <button
              type="button"
              onClick={() => run(false)}
              disabled={busy || preview.to_create + preview.to_update === 0}
              className="rounded-lg bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground disabled:opacity-50"
            >
              {preview.to_update > 0
                ? `Add ${preview.to_create}, update ${preview.to_update}`
                : `Add ${preview.to_create} weighing${preview.to_create === 1 ? "" : "s"}`}
            </button>
          ) : null}
        </div>
      </div>

      {error ? <ErrorState message={error} /> : null}

      {applied ? (
        <div className="mb-4 flex items-center gap-2 rounded-xl border border-emerald-500/40 bg-emerald-50 px-4 py-3 text-sm text-emerald-800 dark:bg-emerald-900/20 dark:text-emerald-300">
          <CheckCircle2 className="size-4 shrink-0" />
          Imported. {applied.to_create} added, {applied.to_update} updated
          {applied.errors > 0 ? `, ${applied.errors} skipped` : ""}.
        </div>
      ) : null}

      {outcome ? <Outcome outcome={outcome} /> : null}
    </div>
  );
}

function Outcome({ outcome }: { outcome: ImportOutcome }) {
  const errors = outcome.rows.filter((r) => r.action === "error");
  const ok = outcome.rows.filter((r) => r.action !== "error");

  return (
    <div className="space-y-4">
      <div className="flex gap-3">
        <Figure label="Rows" value={outcome.total_rows} />
        <Figure label="To add" value={outcome.to_create} />
        <Figure label="To update" value={outcome.to_update} />
        <Figure label="Problems" value={outcome.errors} alert />
      </div>

      {/*
        The rows that failed are listed beside the ones that landed, rather
        than summarised into a count. A row that cannot be imported is a row
        somebody has to go and fix, and they need to know which.
      */}
      {errors.length > 0 ? (
        <section>
          <h2 className="mb-2 flex items-center gap-1.5 text-sm font-medium text-destructive">
            <XCircle className="size-4" />
            {errors.length} row{errors.length === 1 ? "" : "s"} could not be
            imported
          </h2>
          <RowTable rows={errors} showError />
        </section>
      ) : null}

      {ok.length > 0 ? (
        <section>
          <h2 className="mb-2 flex items-center gap-1.5 text-sm font-medium text-foreground">
            <FileSpreadsheet className="size-4" />
            {ok.length} row{ok.length === 1 ? "" : "s"} matched
          </h2>
          <RowTable rows={ok} />
        </section>
      ) : null}
    </div>
  );
}

function RowTable({
  rows,
  showError,
}: {
  rows: ImportOutcome["rows"];
  showError?: boolean;
}) {
  return (
    <div className="overflow-x-auto rounded-xl border border-border">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border bg-muted/40 text-left text-xs uppercase tracking-wide text-muted-foreground">
            <th className="px-3 py-2 font-medium">Row</th>
            <th className="px-3 py-2 font-medium">Identifier</th>
            <th className="px-3 py-2 font-medium">Test system</th>
            <th className="px-3 py-2 font-medium">Date</th>
            <th className="px-3 py-2 font-medium">{showError ? "Problem" : "Action"}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.row_number} className="border-b border-border last:border-0">
              <td className="px-3 py-2 tabular-nums text-muted-foreground">
                {row.row_number}
              </td>
              <td className="px-3 py-2">{row.match_value ?? "—"}</td>
              <td className="px-3 py-2">{row.test_system_name ?? "—"}</td>
              {/* In the company's date format, as every other date here:
                  2026-10-05 read as a different shape from the sheet's own. */}
              <td className="px-3 py-2">
                <DateText value={row.weighed_on} />
              </td>
              <td className={cn("px-3 py-2", showError && "text-destructive")}>
                {showError ? row.error : row.action === "update" ? "Update" : "Add"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Figure({
  label,
  value,
  alert,
}: {
  label: string;
  value: number;
  alert?: boolean;
}) {
  return (
    <div
      className={cn(
        "rounded-xl border px-4 py-2.5",
        alert && value > 0
          ? "border-destructive/40 bg-destructive/5"
          : "border-border bg-card",
      )}
    >
      <span
        className={cn(
          "block text-lg font-semibold",
          alert && value > 0 ? "text-destructive" : "text-foreground",
        )}
      >
        {value}
      </span>
      <span className="block text-[10px] uppercase tracking-wide text-muted-foreground">
        {label}
      </span>
    </div>
  );
}
