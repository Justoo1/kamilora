"use client";

/**
 * Choosing a file from the media library, or uploading one on the spot.
 * `MediaPicker` is the dialog; `MediaField` is the form control built on it
 * (a thumbnail with Choose / Change / Remove).
 */

import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, ImageIcon, Loader2, Upload } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { FilterInput, GhostButton, Pager, PrimaryButton } from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { resolveUploadUrl } from "@/lib/uploads";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  IMAGE_ACCEPT,
  MEDIA_ACCEPT,
  WEB_LIMITS,
  listMedia,
  uploadMedia,
  uploadProblem,
  type MediaFile,
  type MediaKind,
} from "@/lib/website";
import { formatBytes } from "@/lib/website-blocks";

const PAGE_SIZE = 24;

/** The smallest stored copy of an image, for thumbnails. */
export function thumbUrl(file: Pick<MediaFile, "url" | "sizes" | "kind">): string | null {
  if (file.kind !== "image") return null;
  const widths = Object.keys(file.sizes ?? {})
    .map(Number)
    .filter(Number.isFinite)
    .sort((a, b) => a - b);
  return resolveUploadUrl(widths.length ? file.sizes[String(widths[0])] : file.url);
}

export function MediaThumb({ file, className = "size-16" }: { file: MediaFile; className?: string }) {
  const src = thumbUrl(file);
  return src ? (
    // eslint-disable-next-line @next/next/no-img-element -- stored file, own renditions
    <img src={src} alt={file.alt_text ?? ""} className={`${className} rounded-md border border-border object-cover bg-muted`} />
  ) : (
    <span className={`${className} flex items-center justify-center rounded-md border border-border bg-muted text-muted-foreground`}>
      <FileText className="size-5" aria-hidden="true" />
    </span>
  );
}

export function MediaPicker({
  open,
  kind,
  title,
  onClose,
  onPick,
}: {
  open: boolean;
  /** Only pictures, or only documents; both when left out. */
  kind?: MediaKind;
  title?: string;
  onClose: () => void;
  onPick: (file: MediaFile) => void;
}) {
  return (
    <Modal open={open} onClose={onClose} title={title ?? (kind === "document" ? "Choose a document" : kind === "image" ? "Choose a picture" : "Choose a file")} maxWidth="max-w-3xl">
      {/* Mounted only while open, so search and errors start fresh each time (CB-20). */}
      {open && <PickerBody kind={kind} onPick={onPick} />}
    </Modal>
  );
}

function PickerBody({ kind, onPick }: { kind?: MediaKind; onPick: (file: MediaFile) => void }) {
  const perms = useAppPermissions("website");
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const params = { q: q.trim() || undefined, kind, page, size: PAGE_SIZE };
  const { data, isFetching, error: loadError } = useQuery({
    queryKey: queryKeys.website.media.list(params),
    queryFn: () => listMedia(params),
  });
  const rows = data?.items ?? [];

  async function onFiles(files: FileList | null) {
    if (!files || files.length === 0) return;
    setError(null);
    const list = Array.from(files);
    const problems = list.map((f) => uploadProblem(f, kind)).filter(Boolean) as string[];
    if (problems.length > 0) {
      setError(problems.join(" "));
      return;
    }
    setUploading(true);
    try {
      let last: MediaFile | null = null;
      for (const file of list) last = await uploadMedia(file);
      await queryClient.invalidateQueries({ queryKey: queryKeys.website.media.all() });
      // One file uploaded from here is the one that was wanted.
      if (list.length === 1 && last) onPick(last);
    } catch (err) {
      setError(formErrorFrom(err, "Couldn't upload the file."));
    } finally {
      setUploading(false);
      if (input.current) input.current.value = "";
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <FilterInput
          type="search"
          placeholder="Search by file name or description…"
          aria-label="Search the media library"
          maxLength={WEB_LIMITS.search}
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setPage(1);
          }}
        />
        {perms.canCreate && (
          <>
            <input
              ref={input}
              type="file"
              multiple
              accept={kind === "image" ? IMAGE_ACCEPT : kind === "document" ? "application/pdf" : MEDIA_ACCEPT}
              className="hidden"
              onChange={(e) => onFiles(e.target.files)}
            />
            <PrimaryButton type="button" disabled={uploading} onClick={() => input.current?.click()}>
              {uploading ? <Loader2 className="size-3.5 animate-spin" aria-hidden="true" /> : <Upload className="size-3.5" aria-hidden="true" />}
              {uploading ? "Uploading…" : "Upload"}
            </PrimaryButton>
          </>
        )}
      </div>

      {(error || loadError) && (
        <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {error ?? formErrorFrom(loadError, "Couldn't load the media library.")}
        </p>
      )}

      {rows.length === 0 ? (
        <p className="py-10 text-center text-sm text-muted-foreground">
          {data === undefined ? "Loading…" : q.trim() ? "No files match this search." : "The media library is empty. Upload a file to start."}
        </p>
      ) : (
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4">
          {rows.map((file) => (
            <li key={file.id}>
              <button
                type="button"
                onClick={() => onPick(file)}
                className="group flex w-full flex-col gap-1.5 rounded-lg border border-border p-2 text-left hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <MediaThumb file={file} className="aspect-[4/3] w-full" />
                <span className="block truncate text-xs font-medium" title={file.file_name}>
                  {file.file_name}
                </span>
                <span className="block truncate text-[11px] text-muted-foreground">
                  {file.kind === "image" && file.width && file.height ? `${file.width} × ${file.height} · ` : ""}
                  {formatBytes(file.size_bytes)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {data && data.pages > 1 && (
        <Pager page={data.page} pages={data.pages} size={data.size} total={data.total} onPage={setPage} busy={isFetching} noun="files" />
      )}
    </div>
  );
}

/** A form control for one file: what is chosen, and Choose / Change / Remove. */
export function MediaField({
  file,
  kind = "image",
  onChange,
  disabled,
  missingNote,
}: {
  file: MediaFile | null | undefined;
  kind?: MediaKind;
  onChange: (file: MediaFile | null) => void;
  disabled?: boolean;
  /** Shown when nothing is chosen ("The company's logo is used"). */
  missingNote?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex items-center gap-3">
      {file ? (
        <MediaThumb file={file} />
      ) : (
        <span className="flex size-16 items-center justify-center rounded-md border border-dashed border-border text-muted-foreground">
          {kind === "document" ? <FileText className="size-5" aria-hidden="true" /> : <ImageIcon className="size-5" aria-hidden="true" />}
        </span>
      )}
      <div className="min-w-0 space-y-1">
        {file ? (
          <p className="truncate text-xs text-muted-foreground" title={file.file_name}>
            {file.file_name}
          </p>
        ) : (
          missingNote && <p className="text-xs text-muted-foreground">{missingNote}</p>
        )}
        <div className="flex flex-wrap gap-2">
          <GhostButton type="button" disabled={disabled} onClick={() => setOpen(true)}>
            {file ? "Change" : kind === "document" ? "Choose a document" : "Choose a picture"}
          </GhostButton>
          {file && (
            <GhostButton type="button" disabled={disabled} onClick={() => onChange(null)}>
              Remove
            </GhostButton>
          )}
        </div>
        {file && file.kind === "image" && !file.alt_text && (
          <p className="text-[11px] text-amber-700 dark:text-amber-400">
            This picture has no description for people who can&apos;t see it. Add one in Media.
          </p>
        )}
      </div>
      <MediaPicker
        open={open}
        kind={kind}
        onClose={() => setOpen(false)}
        onPick={(picked) => {
          onChange(picked);
          setOpen(false);
        }}
      />
    </div>
  );
}
