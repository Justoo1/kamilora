"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FolderX,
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
  fetchProductImportTemplate,
  importProducts,
  previewProductImport,
  type ProductImportResult,
  type ProductImportRow,
} from "@/lib/products";
import { INVENTORY_CRUMB, PRODUCTS_CRUMB } from "@/lib/inventory-crumbs";

const PAGE_SIZE = 50;

type RowTab = "error" | "skip" | "create";

const TAB_LABELS: Record<RowTab, { preview: string; done: string }> = {
  error: { preview: "Errors", done: "Not imported" },
  skip: { preview: "Will be skipped", done: "Skipped" },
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
function problemsCsv(rows: ProductImportRow[]): Blob {
  const quote = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const lines = [
    ["Row", "Name", "Internal Reference", "Status", "Reason"].map(quote).join(","),
    ...rows.map((r) =>
      [r.row, r.name, r.default_code, r.action === "skip" ? "Skipped" : "Error", r.messages.join(" ")]
        .map(quote)
        .join(","),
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
 * Bulk product import: template, file, preview, import.
 *
 * Nothing is written until the last button. The preview is the server's own
 * check of the file — the import runs it again and then does exactly what it
 * said — so the numbers on this screen are the numbers the import will reach.
 */
export function ProductImportContent() {
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<ProductImportResult | null>(null);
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
      saveBlob(await fetchProductImportTemplate(), "product-import-template.xlsx");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not download the template.");
    } finally {
      setBusy(null);
    }
  }

  function show(next: ProductImportResult) {
    setResult(next);
    setPage(1);
    // Open on what needs attention; otherwise on what will be (or was) made.
    setTab(next.errors > 0 ? "error" : next.to_create > 0 ? "create" : "skip");
  }

  async function check() {
    if (!file) return;
    setBusy("check");
    setError(null);
    try {
      show(await previewProductImport(file));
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
      show(await importProducts(file));
      // Every product list and count is out of date now.
      void queryClient.invalidateQueries({ queryKey: ["products"] });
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
  const problems = result ? result.rows.filter((r) => r.action !== "create") : [];
  const done = result?.imported === true;
  const counts: Record<RowTab, number> = {
    error: result?.errors ?? 0,
    skip: result?.to_skip ?? 0,
    create: result?.to_create ?? 0,
  };

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        crumbs={[INVENTORY_CRUMB, PRODUCTS_CRUMB]}
        title="Import Products"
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
                One product per row; only Name is required. A row whose
                Internal Reference already exists is skipped, and a product
                whose category is not found goes into Default. Imported
                products start with no stock; it arrives through a receipt.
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
                  Up to 2,000 products and 10 MB per file
                </span>
                <input
                  type="file"
                  accept=".xlsx,.xlsm,.csv"
                  aria-label="Product file"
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
                {result.to_create.toLocaleString()} product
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
                value={result.to_skip}
                label={done ? "Skipped — already exist" : "Will be skipped — already exist"}
                tone="neutral"
              />
              <Count
                value={result.errors}
                label={done ? "Not imported — errors" : "Have errors — will be left out"}
                tone="bad"
              />
            </div>

            {result.unknown_categories.length > 0 && (
              <div className="mt-3 flex items-start gap-2 rounded-md bg-muted/50 px-3 py-2 text-[13px] text-foreground">
                <FolderX className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                <span>
                  {result.unknown_categories.length === 1
                    ? "1 category was not found"
                    : `${result.unknown_categories.length} categories were not found`}
                  , so those products {done ? "went" : "go"} into Default:{" "}
                  {result.unknown_categories.join(", ")}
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
                    <span className="ml-1.5 tabular-nums text-muted-foreground">
                      {counts[key]}
                    </span>
                  </button>
                ))}
              </div>
              {problems.length > 0 && (
                <button
                  onClick={() => saveBlob(problemsCsv(problems), "product-import-problems.csv")}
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
                <p className="px-4 py-8 text-center text-sm text-muted-foreground">
                  Nothing here.
                </p>
              ) : (
                <ListTable
                  head={
                    <>
                      <Th className="w-16">Row</Th>
                      <Th>Name</Th>
                      <Th>Internal Reference</Th>
                      <Th>Category</Th>
                      <Th>{tab === "create" ? "Notes" : "Reason"}</Th>
                    </>
                  }
                >
                  {pageRows.map((r) => (
                    <Tr key={r.row}>
                      <Td className="tabular-nums text-muted-foreground">{r.row}</Td>
                      <Td className="font-medium text-foreground">
                        {r.product_id ? (
                          <Link
                            href={`/products/${r.product_id}`}
                            className="underline-offset-2 hover:underline"
                          >
                            {r.name}
                          </Link>
                        ) : (
                          (r.name ?? "—")
                        )}
                      </Td>
                      <Td className="text-muted-foreground">{r.default_code ?? "—"}</Td>
                      <Td className="text-muted-foreground">{r.category ?? "—"}</Td>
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
                    href="/products"
                    className="inline-flex h-8 items-center rounded-md bg-primary px-3 text-[13px] font-medium text-primary-foreground hover:bg-primary/90"
                  >
                    View products
                  </Link>
                  <GhostButton
                    onClick={() => {
                      choose(null);
                    }}
                  >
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
                      : `Import ${result.to_create.toLocaleString()} product${result.to_create === 1 ? "" : "s"}`}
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
