"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Loader2,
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
import {
  importCatalog,
  type CatalogImportResource,
  type CatalogImportResult,
  type CatalogImportRowResult,
} from "@/lib/qadm";

const PAGE_SIZE = 50;
const MAX_ROWS = 500;

export interface ImportColumn {
  /** Field name in the create schema (also the CSV header). */
  key: string;
  type?: "string" | "int" | "bool";
  required?: boolean;
  /** One line shown in the template instructions. */
  hint: string;
  /** Value written to the template's example row. */
  example: string;
}

type RowTab = "error" | "skip" | "create";

const TAB_LABELS: Record<RowTab, { preview: string; done: string }> = {
  error: { preview: "Errors", done: "Not imported" },
  skip: { preview: "Will be skipped", done: "Skipped" },
  create: { preview: "To create", done: "Imported" },
};

// ── CSV ─────────────────────────────────────────────────────────────────

/** RFC-4180-ish parser: quoted fields, doubled quotes, CRLF, BOM. */
export function parseCsv(text: string): string[][] {
  const src = text.replace(/^﻿/, "");
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (quoted) {
      if (ch === '"') {
        if (src[i + 1] === '"') {
          field += '"';
          i++;
        } else {
          quoted = false;
        }
      } else {
        field += ch;
      }
    } else if (ch === '"') {
      quoted = true;
    } else if (ch === ",") {
      row.push(field);
      field = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && src[i + 1] === "\n") i++;
      row.push(field);
      field = "";
      rows.push(row);
      row = [];
    } else {
      field += ch;
    }
  }
  if (field !== "" || row.length > 0) {
    row.push(field);
    rows.push(row);
  }
  return rows.filter((r) => r.some((c) => c.trim() !== ""));
}

function quote(v: unknown) {
  return `"${String(v ?? "").replace(/"/g, '""')}"`;
}

function toCsvBlob(lines: string[][]): Blob {
  return new Blob([lines.map((l) => l.map(quote).join(",")).join("\r\n")], {
    type: "text/csv;charset=utf-8",
  });
}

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

function coerce(value: string, type: ImportColumn["type"]): unknown {
  const v = value.trim();
  if (type === "int") return /^-?\d+$/.test(v) ? Number(v) : v; // bad ints go up as-is so the server flags the row
  if (type === "bool") {
    if (/^(true|yes|y|1)$/i.test(v)) return true;
    if (/^(false|no|n|0)$/i.test(v)) return false;
    return v;
  }
  return v;
}

/** CSV text -> create-schema rows (empty cells omitted) + unrecognised headers. */
export function csvToRows(
  text: string,
  columns: ImportColumn[],
): { rows: Record<string, unknown>[]; ignored: string[]; missing: string[] } {
  const table = parseCsv(text);
  if (table.length === 0) return { rows: [], ignored: [], missing: [] };
  const headers = table[0].map((h) => h.trim().toLowerCase().replace(/[\s-]+/g, "_"));
  const byKey = new Map(columns.map((c) => [c.key, c]));
  const ignored = table[0].filter((_, i) => !byKey.has(headers[i])).map((h) => h.trim());
  const missing = columns.filter((c) => c.required && !headers.includes(c.key)).map((c) => c.key);
  const rows = table.slice(1).map((cells) => {
    const out: Record<string, unknown> = {};
    headers.forEach((h, i) => {
      const col = byKey.get(h);
      const raw = cells[i] ?? "";
      if (col && raw.trim() !== "") out[col.key] = coerce(raw, col.type);
    });
    return out;
  });
  return { rows, ignored, missing };
}

// ── UI ──────────────────────────────────────────────────────────────────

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
  tone: "good" | "neutral" | "bad";
}) {
  return (
    <div
      className={cn(
        "flex-1 rounded-lg border px-4 py-3",
        tone === "good" && "border-emerald-500/30 bg-emerald-500/5",
        tone === "neutral" && "border-border bg-card",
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

/**
 * CSV import for a QADM catalog (bulk create). Download template -> upload ->
 * preview (server dry run: each row tagged create / skip / error) -> confirm.
 * Nothing is written until the final button; the confirm re-sends the same rows
 * with `dry_run: false`.
 */
export function CatalogImportContent({
  resource,
  title,
  noun,
  columns,
  listPath,
  listLabel,
  invalidateKey,
  templateFilename,
}: {
  resource: CatalogImportResource;
  title: string;
  /** Singular, lower-case: "audit type". */
  noun: string;
  columns: ImportColumn[];
  listPath: string;
  listLabel: string;
  invalidateKey: readonly unknown[];
  templateFilename: string;
}) {
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [parsed, setParsed] = useState<Record<string, unknown>[] | null>(null);
  const [ignored, setIgnored] = useState<string[]>([]);
  const [result, setResult] = useState<CatalogImportResult | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState<"check" | "import" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [tab, setTab] = useState<RowTab>("create");
  const [page, setPage] = useState(1);

  function reset(next: File | null) {
    setFile(next);
    setParsed(null);
    setIgnored([]);
    setResult(null);
    setDone(false);
    setError(null);
  }

  function downloadTemplate() {
    saveBlob(
      toCsvBlob([columns.map((c) => c.key), columns.map((c) => c.example)]),
      templateFilename,
    );
  }

  function show(next: CatalogImportResult, finished: boolean) {
    setResult(next);
    setDone(finished);
    setPage(1);
    const errors = next.rows.filter((r) => r.action === "error").length;
    const creates = next.rows.filter((r) => r.action === "create").length;
    setTab(errors > 0 ? "error" : creates > 0 ? "create" : "skip");
  }

  async function check() {
    if (!file) return;
    setBusy("check");
    setError(null);
    try {
      const { rows, ignored: ign, missing } = csvToRows(await file.text(), columns);
      if (missing.length > 0) {
        throw new Error(`The file is missing required column(s): ${missing.join(", ")}.`);
      }
      if (rows.length === 0) throw new Error("The file has no data rows.");
      if (rows.length > MAX_ROWS) {
        throw new Error(`Up to ${MAX_ROWS} rows per file; this one has ${rows.length}.`);
      }
      setParsed(rows);
      setIgnored(ign);
      show(await importCatalog(resource, rows, true), false);
    } catch (err) {
      setResult(null);
      setError(err instanceof Error ? err.message : "Could not read that file.");
    } finally {
      setBusy(null);
    }
  }

  async function runImport() {
    if (!parsed) return;
    setBusy("import");
    setError(null);
    try {
      show(await importCatalog(resource, parsed, false), true);
      void queryClient.invalidateQueries({ queryKey: invalidateKey });
    } catch (err) {
      setError(err instanceof Error ? err.message : "The import failed.");
    } finally {
      setBusy(null);
    }
  }

  const counts = useMemo(() => {
    const c: Record<RowTab, number> = { error: 0, skip: 0, create: 0 };
    for (const r of result?.rows ?? []) c[r.action] += 1;
    return c;
  }, [result]);
  const rowsOnTab: CatalogImportRowResult[] = result
    ? result.rows.filter((r) => r.action === tab)
    : [];
  const pageRows = rowsOnTab.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const problems = result ? result.rows.filter((r) => r.action !== "create") : [];
  const nounPlural = `${noun}s`;
  const labelKey = columns.some((c) => c.key === "code") ? "code" : "name";

  function previewOf(rowNumber: number): string {
    const src = parsed?.[rowNumber - 1];
    const v = src?.[labelKey] ?? src?.name;
    return v == null ? "—" : String(v);
  }

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        crumbs={[{ label: "QADM", href: "/qadm" }, { label: listLabel, href: listPath }]}
        title={`Import ${title}`}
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
              <p className="mb-2 text-[13px] text-muted-foreground">
                One {noun} per row. A row that matches an existing {noun} is skipped.
              </p>
              <ul className="mb-3 space-y-0.5 text-[13px] text-muted-foreground">
                {columns.map((c) => (
                  <li key={c.key}>
                    <code className="text-foreground">{c.key}</code>
                    {c.required ? " (required)" : ""} — {c.hint}
                  </li>
                ))}
              </ul>
              <GhostButton onClick={downloadTemplate}>
                <Download className="size-3.5" />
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
                  reset(e.dataTransfer.files?.[0] ?? null);
                }}
                className={cn(
                  "relative flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-4 py-8 text-center transition-colors",
                  dragging ? "border-primary bg-primary/5" : "border-border hover:bg-muted/40",
                )}
              >
                <FileSpreadsheet className="size-7 text-muted-foreground" />
                {file ? (
                  <span className="text-sm font-medium text-foreground">{file.name}</span>
                ) : (
                  <span className="text-sm text-foreground">
                    Drop a .csv file here, or click to choose one
                  </span>
                )}
                <span className="text-xs text-muted-foreground">
                  Up to {MAX_ROWS} rows per file
                </span>
                <input
                  type="file"
                  accept=".csv,text/csv"
                  aria-label="CSV file"
                  className="sr-only"
                  onChange={(e) => {
                    reset(e.target.files?.[0] ?? null);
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
                {result.created.toLocaleString()} {result.created === 1 ? noun : nounPlural}{" "}
                imported.
              </div>
            )}
            <div className="flex flex-col gap-3 sm:flex-row">
              <Count
                value={done ? result.created : counts.create}
                label={done ? "Imported" : "Will be created"}
                tone="good"
              />
              <Count
                value={counts.skip}
                label={done ? "Skipped — already exist" : "Will be skipped — already exist"}
                tone="neutral"
              />
              <Count
                value={counts.error}
                label={done ? "Not imported — errors" : "Have errors — will be left out"}
                tone="bad"
              />
            </div>
            {ignored.length > 0 && (
              <p className="mt-2 text-xs text-muted-foreground">
                Not recognised, so ignored: {ignored.join(", ")}.
              </p>
            )}

            <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-0.5 rounded-md bg-muted p-0.5" role="tablist">
                {(["error", "skip", "create"] as RowTab[]).map((key) => (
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
                    <span className="ml-1.5 tabular-nums text-muted-foreground">{counts[key]}</span>
                  </button>
                ))}
              </div>
              {problems.length > 0 && (
                <button
                  onClick={() =>
                    saveBlob(
                      toCsvBlob([
                        ["Row", labelKey, "Status", "Reason"],
                        ...problems.map((r) => [
                          String(r.row),
                          previewOf(r.row),
                          r.action === "skip" ? "Skipped" : "Error",
                          r.message ?? "",
                        ]),
                      ]),
                      `${resource}-import-problems.csv`,
                    )
                  }
                  className="text-xs font-medium text-primary underline-offset-2 hover:underline"
                >
                  {done
                    ? "Download the rows that were not imported"
                    : "Download the rows with errors or skips"}
                </button>
              )}
            </div>

            <div className="mt-2 overflow-x-auto rounded-md border border-border">
              {rowsOnTab.length === 0 ? (
                <p className="px-4 py-8 text-center text-sm text-muted-foreground">Nothing here.</p>
              ) : (
                <ListTable
                  head={
                    <>
                      <Th className="w-16">Row</Th>
                      <Th>{labelKey}</Th>
                      <Th>{tab === "create" ? "Notes" : "Reason"}</Th>
                    </>
                  }
                >
                  {pageRows.map((r) => (
                    <Tr key={r.row}>
                      <Td className="tabular-nums text-muted-foreground">{r.row}</Td>
                      <Td className="font-medium text-foreground">{previewOf(r.row)}</Td>
                      <Td
                        className={cn(
                          "text-[13px]",
                          r.action === "error" ? "text-destructive" : "text-muted-foreground",
                        )}
                      >
                        {r.message || "—"}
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
                    href={listPath}
                    className="inline-flex h-8 items-center rounded-md bg-primary px-3 text-[13px] font-medium text-primary-foreground hover:bg-primary/90"
                  >
                    View {listLabel}
                  </Link>
                  <GhostButton onClick={() => reset(null)}>Import another file</GhostButton>
                </>
              ) : (
                <>
                  <PrimaryButton
                    onClick={() => void runImport()}
                    disabled={busy !== null || counts.create === 0}
                  >
                    {busy === "import" && <Loader2 className="size-3.5 animate-spin" />}
                    {busy === "import"
                      ? `Importing ${counts.create.toLocaleString()}…`
                      : `Import ${counts.create.toLocaleString()} ${counts.create === 1 ? noun : nounPlural}`}
                  </PrimaryButton>
                  {counts.error > 0 && busy !== "import" && (
                    <span className="text-xs text-muted-foreground">
                      The {counts.error} row{counts.error === 1 ? "" : "s"} with errors will be
                      left out — fix and import {counts.error === 1 ? "it" : "them"} afterwards.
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
