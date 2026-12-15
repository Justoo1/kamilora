"use client";

/**
 * The media library (`/website/media`): every picture and document the site
 * can use. Search, kind, sort, view and page live in the URL (CB-16). Files
 * are uploaded several at a time, by button or by dropping them on the page;
 * each is checked first and every refused file is listed with its reason.
 * A file in use on the site can't be deleted: the API says where it is used.
 */

import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, LayoutGrid, List, Loader2, Upload } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SortHeader } from "@/components/shared/SortHeader";
import {
  FilterInput,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  FilterCheck,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { MediaThumb } from "@/components/website/MediaPicker";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import { MediaDetailPanel } from "@/components/website/media/MediaDetailPanel";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";
import {
  MEDIA_ACCEPT,
  MEDIA_KIND_LABELS,
  WEB_LIMITS,
  bulkDeleteMedia,
  listMedia,
  uploadMedia,
  uploadProblem,
  type BulkDeleteResult,
  type MediaItem,
  type MediaKind,
} from "@/lib/website";
import { formatBytes } from "@/lib/website-blocks";

const PAGE_SIZE = 24;

const FILTER_DEFAULTS = {
  q: "",
  kind: "",
  undescribed: "",
  view: "grid",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const KINDS = Object.keys(MEDIA_KIND_LABELS) as MediaKind[];

const plural = (n: number) => `${n} file${n === 1 ? "" : "s"}`;

/** True for a picture nobody has described yet. */
const needsDescription = (file: MediaItem) => file.kind === "image" && !file.alt_text?.trim();

function dimensions(file: MediaItem): string {
  return file.width && file.height ? `${file.width} × ${file.height}` : "";
}

interface UploadReport {
  uploaded: number;
  /** One sentence per file that was refused or failed. */
  problems: string[];
}

function MediaInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { formatDateTime } = useSettings();
  const queryClient = useQueryClient();
  const perms = useAppPermissions("website");
  const input = useRef<HTMLInputElement>(null);
  const dragDepth = useRef(0);

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkOpen, setBulkOpen] = useState(false);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);
  const [openFile, setOpenFile] = useState<MediaItem | null>(null);
  const [progress, setProgress] = useState<{ current: number; total: number } | null>(null);
  const [report, setReport] = useState<UploadReport | null>(null);
  const [dragging, setDragging] = useState(false);

  const kind = KINDS.includes(filters.kind as MediaKind) ? (filters.kind as MediaKind) : undefined;
  const view = filters.view === "table" ? "table" : "grid";
  const params = {
    q: filters.q.trim() || undefined,
    kind,
    missing_alt: filters.undescribed === "1" ? true : undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.website.media.list(params),
    queryFn: () => listMedia(params),
    placeholderData: (prev) => prev,
  });
  const rows = data?.items ?? [];
  const uploading = progress !== null;

  const invalidate = () => queryClient.invalidateQueries({ queryKey: queryKeys.website.media.all() });

  /** Checks every file, uploads the ones that pass one after another, and
   *  reports each that was refused or failed: one failure never stops the rest. */
  async function uploadFiles(files: File[]) {
    if (files.length === 0 || uploading) return;
    const problems: string[] = [];
    const accepted: File[] = [];
    for (const file of files) {
      const problem = uploadProblem(file);
      if (problem) problems.push(problem);
      else accepted.push(file);
    }
    setReport(null);
    let uploaded = 0;
    for (const [index, file] of accepted.entries()) {
      setProgress({ current: index + 1, total: accepted.length });
      try {
        await uploadMedia(file);
        uploaded += 1;
      } catch (err) {
        const reason = fieldErrorsFrom(err).file ?? formErrorFrom(err, "Couldn't upload this file.");
        problems.push(`${file.name}: ${reason}`);
      }
    }
    setProgress(null);
    if (input.current) input.current.value = "";
    if (uploaded > 0) {
      toast(`Uploaded ${plural(uploaded)}`);
      await invalidate();
    }
    setReport(problems.length > 0 ? { uploaded, problems } : null);
  }

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteMedia([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setBulkOpen(false);
      if (result.failed.length > 0) setDeleteResult(result);
      else {
        setDeleteResult(null);
        toast(`Deleted ${plural(result.deleted)}`);
      }
      invalidate();
    },
  });

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters({ page: 1, ...patch });
  };
  const onSort = (field: string) => changeFilters(nextSort(sortState, field));

  const allOnPageSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));
  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) rows.forEach((r) => next.delete(r.id));
      else rows.forEach((r) => next.add(r.id));
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const filtered = Boolean(filters.q.trim() || kind || filters.undescribed === "1");
  const noun = `${filtered ? "matching " : ""}files`;
  const emptyText =
    data === undefined && !error
      ? "Loading files…"
      : filtered
        ? "No file matches these filters."
        : perms.canCreate
          ? "The media library is empty: 0 files. Upload pictures and documents to use on your pages."
          : "The media library is empty: 0 files.";
  const colCount = perms.canDelete ? 8 : 7;

  const dropProps = perms.canCreate
    ? {
        onDragEnter: (e: React.DragEvent) => {
          if (!e.dataTransfer?.types?.includes("Files")) return;
          e.preventDefault();
          dragDepth.current += 1;
          setDragging(true);
        },
        onDragOver: (e: React.DragEvent) => {
          if (e.dataTransfer?.types?.includes("Files")) e.preventDefault();
        },
        onDragLeave: () => {
          dragDepth.current = Math.max(0, dragDepth.current - 1);
          if (dragDepth.current === 0) setDragging(false);
        },
        onDrop: (e: React.DragEvent) => {
          if (!e.dataTransfer?.files?.length) return;
          e.preventDefault();
          dragDepth.current = 0;
          setDragging(false);
          void uploadFiles(Array.from(e.dataTransfer.files));
        },
      }
    : {};

  const viewButton = (value: "grid" | "table", label: string, Icon: typeof List) => (
    <button
      type="button"
      aria-label={label}
      title={label}
      aria-pressed={view === value}
      onClick={() => setFilters({ view: value })}
      className={cn(
        "flex size-7 items-center justify-center rounded",
        view === value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
      )}
    >
      <Icon className="size-4" aria-hidden="true" />
    </button>
  );

  return (
    <div className="relative h-full min-h-0" data-testid="media-drop-zone" {...dropProps}>
      <ListPage
        title="Media"
        crumbs={[{ label: "Website", href: "/website" }]}
        scrollKey={filters.page}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {perms.canDelete && selected.size > 0 && (
              <GhostButton
                onClick={() => {
                  bulkMutation.reset();
                  setBulkOpen(true);
                }}
              >
                Delete ({selected.size})
              </GhostButton>
            )}
            {perms.canCreate && (
              <>
                <input
                  ref={input}
                  type="file"
                  multiple
                  accept={MEDIA_ACCEPT}
                  aria-label="Choose files to upload"
                  className="hidden"
                  onChange={(e) => void uploadFiles(Array.from(e.target.files ?? []))}
                />
                <PrimaryButton
                  disabled={uploading}
                  title={uploading ? "Wait for the current upload to finish" : "JPEG and PNG up to 10 MB, PDF up to 20 MB"}
                  onClick={() => input.current?.click()}
                >
                  {uploading ? (
                    <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <Upload className="size-3.5" aria-hidden="true" />
                  )}
                  {progress ? `Uploading ${progress.current} of ${progress.total}` : "Upload"}
                </PrimaryButton>
              </>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search by file name or description…"
              aria-label="Search the media library"
              maxLength={WEB_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value })}
              className="sm:w-72"
            />
            <FilterSelect
              aria-label="Kind of file"
              value={kind ?? ""}
              onChange={(e) => changeFilters({ kind: e.target.value })}
            >
              <option value="">All files</option>
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {MEDIA_KIND_LABELS[k]}s
                </option>
              ))}
            </FilterSelect>
            <FilterCheck
              label="Pictures with no description"
              checked={filters.undescribed === "1"}
              onChange={(on) => changeFilters({ undescribed: on ? "1" : "" })}
            />
            <div className="flex items-center gap-0.5 rounded-md bg-muted p-0.5" role="group" aria-label="View">
              {viewButton("grid", "Grid view", LayoutGrid)}
              {viewButton("table", "Table view", List)}
            </div>
          </>
        }
        footer={
          <Pager
            page={filters.page}
            pages={data?.pages ?? 1}
            size={PAGE_SIZE}
            total={data?.total ?? 0}
            busy={isFetching}
            noun={noun}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
          />
        }
      >
        {error && (
          <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the media library.")}
          </div>
        )}

        {progress && (
          <p role="status" className="border-b border-border bg-muted/40 px-6 py-2.5 text-sm">
            Uploading {progress.current} of {progress.total}…
          </p>
        )}

        {report && (
          <div role="alert" className="flex items-start justify-between gap-4 border-b border-amber-500/30 bg-amber-500/5 px-6 py-3 text-sm">
            <div className="min-w-0">
              <p className="font-medium text-foreground">
                {plural(report.uploaded)} uploaded. {report.problems.length} could not be uploaded:
              </p>
              <ul className="mt-1 list-disc space-y-0.5 break-words pl-5 text-muted-foreground">
                {report.problems.map((problem, i) => (
                  <li key={i}>{problem}</li>
                ))}
              </ul>
            </div>
            <button type="button" onClick={() => setReport(null)} className="shrink-0 text-xs text-muted-foreground hover:text-foreground">
              Dismiss
            </button>
          </div>
        )}

        {deleteResult && (
          <div role="alert" className="flex items-start justify-between gap-4 border-b border-amber-500/30 bg-amber-500/5 px-6 py-3 text-sm">
            <div className="min-w-0">
              <p className="font-medium text-foreground">
                {plural(deleteResult.deleted)} deleted. {deleteResult.failed.length} could not be deleted:
              </p>
              <ul className="mt-1 list-disc space-y-0.5 break-words pl-5 text-muted-foreground">
                {deleteResult.failed.map((f) => (
                  <li key={f.id}>
                    <span className="font-medium text-foreground">{f.label}</span>: {f.reason}
                  </li>
                ))}
              </ul>
            </div>
            <button type="button" onClick={() => setDeleteResult(null)} className="shrink-0 text-xs text-muted-foreground hover:text-foreground">
              Dismiss
            </button>
          </div>
        )}

        {view === "table" ? (
          <ListTable
            minWidth="min-w-[960px]"
            head={
              <>
                {perms.canDelete && (
                  <Th className="w-0">
                    <input
                      type="checkbox"
                      aria-label="Select every file on this page"
                      checked={allOnPageSelected}
                      onChange={toggleAll}
                      className="size-3.5"
                    />
                  </Th>
                )}
                <SortableTh field="file_name" state={sortState} onSort={onSort}>File name</SortableTh>
                <SortableTh field="kind" state={sortState} onSort={onSort}>Kind</SortableTh>
                <SortableTh field="size_bytes" state={sortState} onSort={onSort} align="right">Size</SortableTh>
                <Th>Dimensions</Th>
                <SortableTh field="uploaded_by" state={sortState} onSort={onSort}>Uploaded by</SortableTh>
                <SortableTh field="created_at" state={sortState} onSort={onSort}>Uploaded</SortableTh>
                <Th>Used in</Th>
              </>
            }
          >
            {rows.map((file) => (
              <Tr key={file.id} highlight={selected.has(file.id)}>
                {perms.canDelete && (
                  <Td>
                    <input
                      type="checkbox"
                      aria-label={`Select ${file.file_name}`}
                      checked={selected.has(file.id)}
                      onChange={() => toggleOne(file.id)}
                      className="size-3.5"
                    />
                  </Td>
                )}
                <Td className="max-w-[22rem]">
                  <button
                    type="button"
                    onClick={() => setOpenFile(file)}
                    className="flex w-full min-w-0 items-center gap-3 text-left hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <MediaThumb file={file} className="size-10 shrink-0" />
                    <span className="min-w-0">
                      <span className="block truncate font-medium" title={file.file_name}>
                        {file.file_name}
                      </span>
                      {needsDescription(file) && <StatusPill tone="warn">No description</StatusPill>}
                    </span>
                  </button>
                </Td>
                <Td>{MEDIA_KIND_LABELS[file.kind]}</Td>
                <Td align="right" className="whitespace-nowrap tabular-nums">{formatBytes(file.size_bytes)}</Td>
                <Td className="whitespace-nowrap tabular-nums">{dimensions(file)}</Td>
                <Td className="max-w-[12rem] truncate" title={file.uploaded_by?.name}>
                  {file.uploaded_by?.name ?? ""}
                </Td>
                <Td className="whitespace-nowrap">{formatDateTime(file.created_at)}</Td>
                <Td className="max-w-[16rem] truncate text-muted-foreground" title={file.used_in.join(", ") || undefined}>
                  {file.used_in.length > 0 ? file.used_in.join(", ") : "Not used"}
                </Td>
              </Tr>
            ))}
            {rows.length === 0 && (
              <Tr>
                <Td colSpan={colCount} align="center">
                  <span className="text-muted-foreground">{emptyText}</span>
                </Td>
              </Tr>
            )}
          </ListTable>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border px-6 py-2 text-[13px] text-muted-foreground">
              {perms.canDelete && (
                <label className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    aria-label="Select every file on this page"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    className="size-3.5"
                  />
                  Select all
                </label>
              )}
              <span>Sort by</span>
              <SortHeader field="file_name" state={sortState} onSort={onSort}>File name</SortHeader>
              <SortHeader field="kind" state={sortState} onSort={onSort}>Kind</SortHeader>
              <SortHeader field="size_bytes" state={sortState} onSort={onSort}>Size</SortHeader>
              <SortHeader field="created_at" state={sortState} onSort={onSort}>Uploaded</SortHeader>
            </div>
            {rows.length === 0 ? (
              <p className="px-6 py-16 text-center text-sm text-muted-foreground">{emptyText}</p>
            ) : (
              <ul className="grid grid-cols-2 gap-4 p-6 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6">
                {rows.map((file) => (
                  <li
                    key={file.id}
                    className={cn(
                      "relative rounded-lg border p-2",
                      selected.has(file.id) ? "border-primary bg-primary/5" : "border-border",
                    )}
                  >
                    {perms.canDelete && (
                      <input
                        type="checkbox"
                        aria-label={`Select ${file.file_name}`}
                        checked={selected.has(file.id)}
                        onChange={() => toggleOne(file.id)}
                        className="absolute left-3.5 top-3.5 z-10 size-4"
                      />
                    )}
                    <button
                      type="button"
                      aria-label={`Open ${file.file_name}`}
                      onClick={() => setOpenFile(file)}
                      className="flex w-full flex-col gap-1.5 rounded-md text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      {file.kind === "image" ? (
                        <MediaThumb file={file} className="aspect-[4/3] w-full" />
                      ) : (
                        <span className="flex aspect-[4/3] w-full items-center justify-center rounded-md border border-border bg-muted text-muted-foreground">
                          <FileText className="size-8" aria-hidden="true" />
                        </span>
                      )}
                      <span className="block truncate text-xs font-medium" title={file.file_name}>
                        {file.file_name}
                      </span>
                      <span className="block truncate text-[11px] text-muted-foreground">
                        {dimensions(file) ? `${dimensions(file)} · ` : ""}
                        {formatBytes(file.size_bytes)}
                      </span>
                    </button>
                    {needsDescription(file) && (
                      <p className="mt-1.5">
                        <StatusPill tone="warn">No description</StatusPill>
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </ListPage>

      {dragging && (
        <div className="pointer-events-none absolute inset-0 z-30 flex items-center justify-center border-2 border-dashed border-primary bg-primary/10">
          <p className="rounded-md bg-card px-4 py-2 text-sm font-medium shadow">
            Drop files to upload: JPEG and PNG up to 10 MB, PDF up to 20 MB
          </p>
        </div>
      )}

      <MediaDetailPanel
        file={openFile && (rows.find((r) => r.id === openFile.id) ?? openFile)}
        onClose={() => setOpenFile(null)}
        onDeleted={(id) => {
          setOpenFile(null);
          setSelected((prev) => {
            const next = new Set(prev);
            next.delete(id);
            return next;
          });
        }}
      />

      <ConfirmDialog
        open={bulkOpen}
        title={`Delete ${plural(selected.size)}?`}
        message="The files are removed for good. A file that is used on the site is kept, and you are told where it is used."
        confirmLabel="Delete"
        destructive
        pending={bulkMutation.isPending}
        error={bulkMutation.error ? formErrorFrom(bulkMutation.error, "Couldn't delete the files.") : undefined}
        onConfirm={() => bulkMutation.mutate()}
        onCancel={() => setBulkOpen(false)}
      />
    </div>
  );
}

export function MediaLibrary() {
  return <WebsiteGate>{() => <MediaInner />}</WebsiteGate>;
}
