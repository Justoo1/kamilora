"use client";

/**
 * Bulk substance import: template, file, preview, import. Structurally
 * mirrors `products/components/ProductImportContent.tsx` — same four-step
 * shape, same "nothing is written until the last button" guarantee — with
 * one difference: a substance's number and barcode are server-assigned, so
 * there is no "skip, reference already exists" case, only create or error.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Loader2,
  TriangleAlert,
  Upload,
} from "lucide-react";
import { cn } from "@/lib/utils";
import {
  GhostButton,
  ListTable,
  PageHeader,
  Pager,
  PrimaryButton,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchSubstanceImportTemplate,
  importSubstances,
  previewSubstanceImport,
  SUBSTANCE_KIND_LABELS,
  type SubstanceImportResult,
  type SubstanceImportRow,
  type SubstanceKind,
} from "@/lib/substance-tracker";

const PAGE_SIZE = 50;

type RowTab = "error" | "create";

const TAB_LABELS: Record<RowTab, { preview: string; done: string }> = {
  error: { preview: "Errors", done: "Not imported" },
  create: { preview: "To create", done: "Imported" },
};

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

/** The rows that were not imported, as a CSV to fix and upload again. */
function problemsCsv(rows: SubstanceImportRow[]): Blob {
  const quote = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const lines = [
    ["Row", "Register", "Name", "Status", "Reason"].map(quote).join(","),
    ...rows.map((r) =>
      [r.row, r.kind, r.name, "Error", r.messages.join(" ")].map(quote).join(","),
    ),
  ];
  return new Blob([lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
}

function Step({
  number,
  title,
  children,
}: {
  number: number;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-lg border border-border bg-card p-4">
      <h2 className="mb-2 flex items-center gap-2 text-sm font-semibold text-foreground">
        <span className="flex size-5 items-center justify-center rounded-full bg-primary/10 text-[11px] font-semibold text-primary">
          {number}
        </span>
        {title}
      </h2>
      {children}
    </section>
  );
}

function Count({
  value,
  label,
  tone,
}: {
  value: number;
  label: string;
  tone: "good" | "bad";
}) {
  return (
    <div
      className={cn(
        "flex-1 rounded-lg border px-4 py-3",
        tone === "good" && "border-emerald-500/30 bg-emerald-500/5",
        tone === "bad" && value > 0 && "border-destructive/30 bg-destructive/5",
        tone === "bad" && value === 0 && "border-border bg-card",
      )}
    >
      <div className="text-xl font-semibold tabular-nums text-foreground">
        {value.toLocaleString()}
      </div>
      <div className="text-xs text-muted-foreground">{label}</div>
    </div>
  );
}

export function SubstanceImportContent() {
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<SubstanceImportResult | null>(null);
  const [busy, setBusy] = useState<"template" | "check" | "import" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [tab, setTab] = useState<RowTab>("create");
  const [page, setPage] = useState(1);

  function choose(next: File | null) {
    setFile(next);
    setResult(null);
    setError(null);
  }

  async function downloadTemplate() {
    setBusy("template");
    setError(null);
    try {
      saveBlob(await fetchSubstanceImportTemplate(), "substance-import-template.xlsx");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not download the template.");
    } finally {
      setBusy(null);
    }
  }

  function show(next: SubstanceImportResult) {
    setResult(next);
    setPage(1);
    setTab(next.errors > 0 ? "error" : "create");
  }

  async function check() {
    if (!file) return;
    setBusy("check");
    setError(null);
    try {
      show(await previewSubstanceImport(file));
    } catch (err) {
      setResult(null);
      setError(err instanceof Error ? err.message : "Could not read that file.");
    } finally {
      setBusy(null);
    }
  }

  async function runImport() {
    if (!file) return;
    setBusy("import");
    setError(null);
    try {
      show(await importSubstances(file));
      void queryClient.invalidateQueries({
        queryKey: queryKeys.substanceTracker.substances.all(),
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "The import failed.");
    } finally {
      setBusy(null);
    }
  }

  const rowsOnTab = useMemo(
    () => (result ? result.rows.filter((r) => r.action === tab) : []),
    [result, tab],
  );
  const pageRows = rowsOnTab.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const problems = result ? result.rows.filter((r) => r.action === "error") : [];
  const done = result?.imported === true;
  const counts: Record<RowTab, number> = {
    error: result?.errors ?? 0,
    create: result?.to_create ?? 0,
  };

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        crumbs={[{ label: "Substance Tracker", href: "/substance-tracker/substances" }]}
        title="Import Substances"
      />

      <div className="flex max-w-5xl flex-col gap-4 px-6 py-5">
        {error && (
          <div className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 size-4 shrink-0" />
            {error}
          </div>
        )}

        {!done && (
          <>
            <Step number={1} title="Get the template">
              <p className="mb-3 text-[13px] text-muted-foreground">
                One substance per row. The register number and barcode are
                never in the sheet — they are assigned on import, the same way
                they are for a hand-entered substance. A controlled row needs
                its name from the curated Controlled Substance Names list and
                a DEA schedule; every other register just needs a name.
              </p>
              <GhostButton onClick={() => void downloadTemplate()} disabled={busy !== null}>
                {busy === "template" ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Download className="size-3.5" />
                )}
                Download template
              </GhostButton>
            </Step>

            <Step number={2} title="Upload your file">
              <label
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  choose(e.dataTransfer.files?.[0] ?? null);
                }}
                className={cn(
                  "relative flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-4 py-8 text-center transition-colors",
                  dragging ? "border-primary bg-primary/5" : "border-border hover:bg-muted/40",
                )}
              >
                <FileSpreadsheet className="size-7 text-muted-foreground" />
                {file ? (
                  <span className="text-sm font-medium text-foreground">
                    {file.name}
                    <span className="ml-2 text-xs font-normal text-muted-foreground">
                      {(file.size / 1024).toFixed(0)} KB
                    </span>
                  </span>
                ) : (
                  <span className="text-sm text-foreground">
                    Drop an .xlsx or .csv file here, or click to choose one
                  </span>
                )}
                <span className="text-xs text-muted-foreground">
                  Up to 2,000 substances and 10 MB per file
                </span>
                <input
                  type="file"
                  accept=".xlsx,.xlsm,.csv"
                  aria-label="Substance file"
                  className="sr-only"
                  onChange={(e) => {
                    choose(e.target.files?.[0] ?? null);
                    e.target.value = "";
                  }}
                />
              </label>
              <div className="mt-3 flex items-center gap-2">
                <PrimaryButton onClick={() => void check()} disabled={!file || busy !== null}>
                  {busy === "check" ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <Upload className="size-3.5" />
                  )}
                  {busy === "check" ? "Checking…" : "Check file"}
                </PrimaryButton>
                <span className="text-xs text-muted-foreground">
                  Nothing is saved until you press Import.
                </span>
              </div>
            </Step>
          </>
        )}

        {result && (
          <Step number={done ? 1 : 3} title={done ? "Done" : "Check, then import"}>
            {done && (
              <div className="mb-3 flex items-center gap-2 text-sm text-emerald-700 dark:text-emerald-400">
                <CheckCircle2 className="size-4" />
                {result.to_create.toLocaleString()} substance
                {result.to_create === 1 ? "" : "s"} imported.
              </div>
            )}
            <div className="flex flex-col gap-3 sm:flex-row">
              <Count
                value={result.to_create}
                label={done ? "Imported" : "Will be created"}
                tone="good"
              />
              <Count
                value={result.errors}
                label={done ? "Not imported — errors" : "Have errors — will be left out"}
                tone="bad"
              />
            </div>

            {result.unknown_reference_values.length > 0 && (
              <div className="mt-3 flex items-start gap-2 rounded-md bg-muted/50 px-3 py-2 text-[13px] text-foreground">
                <TriangleAlert className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                <span>
                  {result.unknown_reference_values.length === 1
                    ? "1 storage/container/unit value was not found"
                    : `${result.unknown_reference_values.length} storage/container/unit values were not found`}
                  , so that field {done ? "was" : "will be"} left blank on those
                  rows: {result.unknown_reference_values.join(", ")}
                </span>
              </div>
            )}
            {result.ignored_columns.length > 0 && (
              <p className="mt-2 text-xs text-muted-foreground">
                Not recognised, so ignored: {result.ignored_columns.join(", ")}.
              </p>
            )}

            <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-0.5 rounded-md bg-muted p-0.5" role="tablist">
                {(["error", "create"] as RowTab[]).map((key) => (
                  <button
                    key={key}
                    role="tab"
                    aria-selected={tab === key}
                    onClick={() => {
                      setTab(key);
                      setPage(1);
                    }}
                    className={cn(
                      "rounded px-2.5 py-1 text-xs transition-colors",
                      tab === key
                        ? "bg-card font-medium text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground",
                    )}
                  >
                    {done ? TAB_LABELS[key].done : TAB_LABELS[key].preview}
                    <span className="ml-1.5 tabular-nums text-muted-foreground">
                      {counts[key]}
                    </span>
                  </button>
                ))}
              </div>
              {problems.length > 0 && (
                <button
                  onClick={() => saveBlob(problemsCsv(problems), "substance-import-problems.csv")}
                  className="text-xs font-medium text-primary underline-offset-2 hover:underline"
                >
                  {done
                    ? "Download the rows that were not imported"
                    : "Download the rows with errors"}
                </button>
              )}
            </div>

            <div className="mt-2 overflow-x-auto rounded-md border border-border">
              {rowsOnTab.length === 0 ? (
                <p className="px-4 py-8 text-center text-sm text-muted-foreground">
                  Nothing here.
                </p>
              ) : (
                <ListTable
                  head={
                    <>
                      <Th className="w-16">Row</Th>
                      <Th>Register</Th>
                      <Th>Name</Th>
                      <Th>{tab === "create" ? "Notes" : "Reason"}</Th>
                    </>
                  }
                >
                  {pageRows.map((r) => (
                    <Tr key={r.row}>
                      <Td className="tabular-nums text-muted-foreground">{r.row}</Td>
                      <Td className="text-muted-foreground">
                        {r.kind ? SUBSTANCE_KIND_LABELS[r.kind as SubstanceKind] : "—"}
                      </Td>
                      <Td className="font-medium text-foreground">
                        {r.substance_id ? (
                          <Link
                            href={`/substance-tracker/substances/${r.substance_id}`}
                            className="underline-offset-2 hover:underline"
                          >
                            {r.name ?? "—"}
                          </Link>
                        ) : (
                          (r.name ?? "—")
                        )}
                      </Td>
                      <Td
                        className={cn(
                          "text-[13px]",
                          r.action === "error" ? "text-destructive" : "text-muted-foreground",
                        )}
                      >
                        {r.messages.join(" ") || "—"}
                      </Td>
                    </Tr>
                  ))}
                </ListTable>
              )}
            </div>
            {rowsOnTab.length > PAGE_SIZE && (
              <div className="mt-2">
                <Pager
                  page={page}
                  pages={Math.ceil(rowsOnTab.length / PAGE_SIZE)}
                  size={PAGE_SIZE}
                  total={rowsOnTab.length}
                  onPage={setPage}
                  noun="rows"
                />
              </div>
            )}

            <div className="mt-4 flex flex-wrap items-center gap-2">
              {done ? (
                <>
                  <Link
                    href="/substance-tracker/substances"
                    className="inline-flex h-8 items-center rounded-md bg-primary px-3 text-[13px] font-medium text-primary-foreground hover:bg-primary/90"
                  >
                    View substances
                  </Link>
                  <GhostButton onClick={() => choose(null)}>
                    Import another file
                  </GhostButton>
                </>
              ) : (
                <>
                  <PrimaryButton
                    onClick={() => void runImport()}
                    disabled={busy !== null || result.to_create === 0}
                  >
                    {busy === "import" && <Loader2 className="size-3.5 animate-spin" />}
                    {busy === "import"
                      ? `Importing ${result.to_create.toLocaleString()}…`
                      : `Import ${result.to_create.toLocaleString()} substance${result.to_create === 1 ? "" : "s"}`}
                  </PrimaryButton>
                  {busy === "import" && result.to_create > 500 && (
                    <span className="text-xs text-muted-foreground">
                      A large file can take up to a minute. Keep this page open.
                    </span>
                  )}
                  {result.errors > 0 && busy !== "import" && (
                    <span className="text-xs text-muted-foreground">
                      The {result.errors} row{result.errors === 1 ? "" : "s"} with
                      errors will be left out — fix and import {result.errors === 1 ? "it" : "them"} afterwards.
                    </span>
                  )}
                </>
              )}
            </div>
          </Step>
        )}
      </div>
    </div>
  );
}
