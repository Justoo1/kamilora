"use client";

/**
 * Bulk photo upload (/school/students/photos): pick image files, a folder or
 * a .zip, see which student each file is for, then upload them one at a time.
 *
 * Each file's name without its extension is a student number (case and
 * spaces ignored); the server does the matching (`POST
 * /school/students/photo-matches`), so the rule lives in one place. Nothing
 * is sent until "Upload": the preview reads only file names. Uploads go one
 * by one through the single-photo route, so a failure costs one file, the
 * request stays small, and a Stop or a retry is exact.
 */

import { useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AlertCircle, FileArchive, FolderOpen, ImagePlus, Loader2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  GhostButton,
  ListTable,
  PageHeader,
  Pager,
  PrimaryButton,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  PHOTO_ACCEPT,
  STUDENT_STATUS_LABELS,
  fetchPhotoMatches,
  photoFileProblem,
  uploadStudentPhoto,
  type PhotoMatch,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";
import { ZipError, isZipFile, readZip } from "@/lib/zip-read";

import { StudentPhoto } from "./StudentPhoto";

const PAGE_SIZE = 50;
const MATCH_CHUNK = 2000;

export type PhotoResult = "new" | "replace" | "unmatched" | "duplicate" | "bad";
type UploadState = "waiting" | "uploading" | "done" | "failed";
type Tab = "all" | "ready" | "unmatched" | "problems";

export const PHOTO_RESULT_LABELS: Record<Exclude<PhotoResult, "bad">, string> = {
  new: "New photo",
  replace: "Replaces the current photo",
  unmatched: "No student with this number",
  duplicate: "Same student as another file",
};

const UPLOAD_LABELS: Record<UploadState, string> = {
  waiting: "Waiting",
  uploading: "Uploading…",
  done: "Uploaded",
  failed: "Failed",
};

interface Item {
  key: string;
  /** The path as picked: "Primary 3A/STU00042.jpg" from a folder or zip. */
  name: string;
  size: number;
  problem: string | null;
  getBlob: () => Promise<Blob>;
  /** Undefined until the server has matched it. */
  match?: PhotoMatch;
  upload?: UploadState;
  error?: string;
}

let nextKey = 0;

function fileSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function baseName(path: string): string {
  return path.split("/").pop() ?? path;
}

/** What uploading each item would do. The first file for a student wins. */
export function classify(items: Item[]): Map<string, PhotoResult> {
  const out = new Map<string, PhotoResult>();
  const seen = new Set<string>();
  for (const item of items) {
    if (item.problem) out.set(item.key, "bad");
    else if (!item.match) continue;
    else if (!item.match.student_id) out.set(item.key, "unmatched");
    else if (seen.has(item.match.student_id)) out.set(item.key, "duplicate");
    else {
      seen.add(item.match.student_id);
      out.set(item.key, item.match.has_photo ? "replace" : "new");
    }
  }
  return out;
}

function fromFile(file: File): Item {
  const rel = (file as File & { webkitRelativePath?: string }).webkitRelativePath;
  const name = rel || file.name;
  return {
    key: `f${nextKey++}`,
    name,
    size: file.size,
    problem: photoFileProblem({ name: baseName(name), type: file.type, size: file.size }),
    getBlob: () => Promise.resolve(file),
  };
}

function resultTone(result: PhotoResult | undefined): "good" | "warn" | "neutral" | "info" {
  if (result === "new") return "good";
  if (result === "replace") return "info";
  if (result === "duplicate" || result === "bad") return "warn";
  return "neutral";
}

function BulkPhotos() {
  const queryClient = useQueryClient();
  const [items, setItems] = useState<Item[]>([]);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("all");
  const [page, setPage] = useState(1);
  const [running, setRunning] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [confirm, setConfirm] = useState<string[] | null>(null);
  const stopRef = useRef(false);
  const filesInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);

  const results = useMemo(() => classify(items), [items]);
  const ready = items.filter((it) => {
    const r = results.get(it.key);
    return (r === "new" || r === "replace") && it.upload !== "done";
  });
  const failed = items.filter((it) => it.upload === "failed");
  const pending = ready.filter((it) => it.upload !== "failed");
  const counts = {
    all: items.length,
    ready: items.filter((it) => ["new", "replace"].includes(results.get(it.key) ?? "")).length,
    unmatched: items.filter((it) => results.get(it.key) === "unmatched").length,
    problems: items.filter((it) => ["bad", "duplicate"].includes(results.get(it.key) ?? "")).length,
  };

  const { guard, dialog } = useUnsavedChanges(running || ready.length > 0);

  async function add(picked: File[]) {
    if (picked.length === 0) return;
    setReading(true);
    setError(null);
    const added: Item[] = [];
    const problems: string[] = [];
    for (const file of picked) {
      if (isZipFile(file)) {
        try {
          for (const entry of await readZip(file)) {
            const name = `${file.name}/${entry.name}`;
            added.push({
              key: `z${nextKey++}`,
              name,
              size: entry.size,
              problem: photoFileProblem({ name: baseName(entry.name), type: "", size: entry.size }),
              getBlob: () => entry.read(),
            });
          }
        } catch (err) {
          problems.push(
            `${file.name}: ${err instanceof ZipError ? err.message : "couldn't be opened."}`,
          );
        }
      } else {
        added.push(fromFile(file));
      }
    }
    try {
      const names = added.filter((it) => !it.problem).map((it) => it.name);
      const matched = new Map<string, PhotoMatch>();
      for (let i = 0; i < names.length; i += MATCH_CHUNK) {
        for (const m of await fetchPhotoMatches(names.slice(i, i + MATCH_CHUNK))) {
          matched.set(m.name, m);
        }
      }
      for (const it of added) it.match = matched.get(it.name);
      setItems((prev) => [...prev, ...added]);
      setPage(1);
    } catch (err) {
      problems.push(formErrorFrom(err, "Couldn't match the files to students.") ?? "");
    } finally {
      setReading(false);
      if (problems.length) setError(problems.join(" "));
    }
  }

  function remove(key: string) {
    setItems((prev) => prev.filter((it) => it.key !== key));
  }

  function setUpload(key: string, upload: UploadState, err?: string) {
    setItems((prev) => prev.map((it) => (it.key === key ? { ...it, upload, error: err } : it)));
  }

  async function run(keys: string[]) {
    const queue = items.filter((it) => keys.includes(it.key));
    if (queue.length === 0) return;
    stopRef.current = false;
    setRunning(true);
    setProgress({ done: 0, total: queue.length });
    for (const it of queue) setUpload(it.key, "waiting");
    let uploaded = 0;
    let failures = 0;
    for (const [i, it] of queue.entries()) {
      if (stopRef.current) break;
      const studentId = it.match?.student_id;
      if (!studentId) continue;
      setUpload(it.key, "uploading");
      try {
        const blob = await it.getBlob();
        const saved = await uploadStudentPhoto(studentId, blob, baseName(it.name));
        uploaded += 1;
        // Show the photo just sent; "What happens" keeps saying what it did.
        setItems((prev) =>
          prev.map((row) =>
            row.key === it.key && row.match
              ? {
                  ...row,
                  upload: "done",
                  error: undefined,
                  match: { ...row.match, photo_version: saved.photo_version ?? null },
                }
              : row,
          ),
        );
      } catch (err) {
        failures += 1;
        setUpload(it.key, "failed", formErrorFrom(err, "The upload failed.") ?? undefined);
      }
      setProgress({ done: i + 1, total: queue.length });
    }
    // Rows left waiting after a Stop go back to not started.
    setItems((prev) =>
      prev.map((it) => (it.upload === "waiting" ? { ...it, upload: undefined } : it)),
    );
    setRunning(false);
    if (uploaded > 0) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.school.students.all() });
    }
    const stopped = stopRef.current ? " Stopped." : "";
    if (failures > 0) {
      toast(
        `${uploaded} photo${uploaded === 1 ? "" : "s"} uploaded, ${failures} failed.${stopped}`,
        "warning",
      );
    } else {
      toast(`${uploaded} photo${uploaded === 1 ? "" : "s"} uploaded.${stopped}`);
    }
  }

  function start(keys: string[]) {
    const replacing = items.filter(
      (it) => keys.includes(it.key) && results.get(it.key) === "replace",
    ).length;
    if (replacing > 0) setConfirm(keys);
    else void run(keys);
  }

  const shown = items.filter((it) => {
    const r = results.get(it.key);
    if (tab === "ready") return r === "new" || r === "replace";
    if (tab === "unmatched") return r === "unmatched";
    if (tab === "problems") return r === "bad" || r === "duplicate";
    return true;
  });
  const pages = Math.max(1, Math.ceil(shown.length / PAGE_SIZE));
  const pageRows = shown.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const replaceCount = confirm
    ? items.filter((it) => confirm.includes(it.key) && results.get(it.key) === "replace").length
    : 0;

  const uploadTitle = running
    ? "Uploading…"
    : reading
      ? "Reading the files…"
      : pending.length === 0
        ? items.length === 0
          ? "Pick photos first"
          : "No file is matched to a student yet"
        : undefined;

  const tabs: { key: Tab; label: string }[] = [
    { key: "all", label: `All (${counts.all})` },
    { key: "ready", label: `Matched (${counts.ready})` },
    { key: "unmatched", label: `Not matched (${counts.unmatched})` },
    { key: "problems", label: `Problems (${counts.problems})` },
  ];

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "School", href: "/school" },
          { label: "Students", href: "/school/students" },
        ]}
        title="Upload photos"
      />

      <div className="flex max-w-6xl flex-col gap-4 px-4 py-5 sm:px-6">
        <section className="rounded-lg border border-border bg-card p-4">
          <p className="mb-3 text-[13px] text-muted-foreground">
            Name each photo with the student&apos;s number, e.g. STU00042.jpg. JPEG, PNG or WebP,
            up to 10 MB each; a .zip of photos works too.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton
              onClick={() => filesInput.current?.click()}
              disabled={reading || running}
            >
              <ImagePlus className="size-3.5" />
              Pick photos or a .zip
            </GhostButton>
            <GhostButton
              onClick={() => folderInput.current?.click()}
              disabled={reading || running}
            >
              <FolderOpen className="size-3.5" />
              Pick a folder
            </GhostButton>
            {items.length > 0 && !running && (
              <GhostButton
                onClick={() =>
                  guard(() => {
                    setItems([]);
                    setError(null);
                    setProgress(null);
                  })
                }
              >
                Clear the list
              </GhostButton>
            )}
            {reading && (
              <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <Loader2 className="size-3.5 animate-spin" /> Reading the files…
              </span>
            )}
          </div>
          <input
            ref={filesInput}
            type="file"
            multiple
            accept={`${PHOTO_ACCEPT},.zip,application/zip`}
            className="hidden"
            data-testid="photo-files"
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              e.target.value = "";
              void add(files);
            }}
          />
          <input
            ref={(el) => {
              folderInput.current = el;
              // Not in React's input props; set as an attribute.
              if (el) el.setAttribute("webkitdirectory", "");
            }}
            type="file"
            multiple
            className="hidden"
            data-testid="photo-folder"
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              e.target.value = "";
              void add(files);
            }}
          />
        </section>

        {error && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
          >
            <AlertCircle className="mt-0.5 size-4 shrink-0" />
            {error}
          </div>
        )}

        {items.length > 0 && (
          <section className="rounded-lg border border-border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-3">
              <div role="tablist" className="flex flex-wrap gap-1">
                {tabs.map((t) => (
                  <button
                    key={t.key}
                    type="button"
                    role="tab"
                    aria-selected={tab === t.key}
                    onClick={() => {
                      setTab(t.key);
                      setPage(1);
                    }}
                    className={cn(
                      "rounded-md px-2.5 py-1 text-xs font-medium",
                      tab === t.key
                        ? "bg-primary/10 text-primary"
                        : "text-muted-foreground hover:bg-muted",
                    )}
                  >
                    {t.label}
                  </button>
                ))}
              </div>
              <div className="ml-auto flex flex-wrap items-center gap-2">
                {running ? (
                  <GhostButton onClick={() => (stopRef.current = true)}>Stop</GhostButton>
                ) : (
                  failed.length > 0 && (
                    <GhostButton onClick={() => start(failed.map((it) => it.key))}>
                      Retry failed ({failed.length})
                    </GhostButton>
                  )
                )}
                <PrimaryButton
                  onClick={() => start(pending.map((it) => it.key))}
                  disabled={Boolean(uploadTitle)}
                  title={uploadTitle}
                >
                  {running && <Loader2 className="size-3.5 animate-spin" />}
                  Upload {pending.length} photo{pending.length === 1 ? "" : "s"}
                </PrimaryButton>
              </div>
            </div>

            {progress && (
              <div className="border-b border-border px-4 py-2">
                <div className="mb-1 text-xs text-muted-foreground" aria-live="polite">
                  {progress.done} of {progress.total} sent
                </div>
                <div
                  role="progressbar"
                  aria-valuemin={0}
                  aria-valuemax={progress.total}
                  aria-valuenow={progress.done}
                  aria-label="Upload progress"
                  className="h-1.5 overflow-hidden rounded-full bg-muted"
                >
                  <div
                    className="h-full bg-primary transition-all"
                    style={{ width: `${(progress.done / Math.max(progress.total, 1)) * 100}%` }}
                  />
                </div>
              </div>
            )}

            <div className="overflow-x-auto">
              <ListTable
                minWidth="min-w-[760px]"
                head={
                  <>
                    <Th>File</Th>
                    <Th align="right">Size</Th>
                    <Th>Student</Th>
                    <Th>What happens</Th>
                    <Th>Upload</Th>
                    <Th className="w-20" />
                  </>
                }
              >
                {pageRows.map((it) => {
                  const result = results.get(it.key);
                  const m = it.match;
                  const label =
                    result === "bad"
                      ? `Can't use this file: ${it.problem}`
                      : result
                        ? PHOTO_RESULT_LABELS[result]
                        : "—";
                  return (
                    <Tr key={it.key}>
                      <Td className="max-w-[14rem] truncate font-mono text-xs" title={it.name}>
                        {it.name}
                      </Td>
                      <Td align="right" className="whitespace-nowrap tabular-nums">
                        {fileSize(it.size)}
                      </Td>
                      <Td className="max-w-[16rem]">
                        {m?.student_id ? (
                          <span className="flex min-w-0 items-center gap-2">
                            <StudentPhoto
                              studentId={m.student_id}
                              name={m.full_name ?? ""}
                              version={m.photo_version ?? null}
                              size="xs"
                            />
                            <span className="min-w-0">
                              <span className="block truncate" title={m.full_name ?? undefined}>
                                {m.full_name}
                              </span>
                              <span className="block truncate font-mono text-[11px] text-muted-foreground">
                                {m.student_number}
                                {m.status && m.status !== "active" && (
                                  <> · {STUDENT_STATUS_LABELS[m.status]}</>
                                )}
                              </span>
                            </span>
                          </span>
                        ) : (
                          <span className="text-muted-foreground">—</span>
                        )}
                      </Td>
                      <Td className="max-w-[18rem]">
                        <span className="block truncate" title={label}>
                          <StatusPill tone={resultTone(result)}>{label}</StatusPill>
                        </span>
                      </Td>
                      <Td className="max-w-[14rem]">
                        {it.upload ? (
                          <span
                            className={cn(
                              "block truncate text-xs",
                              it.upload === "failed" && "text-destructive",
                              it.upload === "done" && "text-emerald-600",
                            )}
                            title={it.error ?? UPLOAD_LABELS[it.upload]}
                          >
                            {UPLOAD_LABELS[it.upload]}
                            {it.error ? `: ${it.error}` : ""}
                          </span>
                        ) : (
                          <span className="text-xs text-muted-foreground">—</span>
                        )}
                      </Td>
                      <Td align="right">
                        <button
                          type="button"
                          onClick={() => remove(it.key)}
                          disabled={running}
                          title={running ? "Wait for the upload to finish" : "Take this file off the list"}
                          aria-label={`Remove ${it.name}`}
                          className="text-xs text-muted-foreground hover:text-destructive disabled:opacity-40"
                        >
                          Remove
                        </button>
                      </Td>
                    </Tr>
                  );
                })}
                {pageRows.length === 0 && (
                  <Tr>
                    <Td colSpan={6} className="text-center text-muted-foreground">
                      No files here.
                    </Td>
                  </Tr>
                )}
              </ListTable>
            </div>
            <div className="border-t border-border px-4 py-2">
              <Pager
                page={page}
                pages={pages}
                size={PAGE_SIZE}
                total={shown.length}
                onPage={setPage}
                noun="files"
              />
            </div>
          </section>
        )}

        {items.length === 0 && !reading && (
          <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-border px-4 py-10 text-center text-sm text-muted-foreground">
            <FileArchive className="size-7" />
            No photos picked yet.
          </div>
        )}
      </div>

      <ConfirmDialog
        open={confirm !== null}
        title="Replace photos?"
        message={`${replaceCount} student${replaceCount === 1 ? " already has a photo" : "s already have photos"}; uploading replaces ${replaceCount === 1 ? "it" : "them"}. The old photos are deleted.`}
        confirmLabel="Upload and replace"
        destructive={false}
        onConfirm={() => {
          const keys = confirm ?? [];
          setConfirm(null);
          void run(keys);
        }}
        onCancel={() => setConfirm(null)}
      />
      {dialog}
    </div>
  );
}

export function BulkPhotoUpload() {
  return (
    <PermissionGate appId="school" action="update" fallback={<AccessDenied />}>
      <BulkPhotos />
    </PermissionGate>
  );
}
