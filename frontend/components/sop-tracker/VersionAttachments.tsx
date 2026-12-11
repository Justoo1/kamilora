"use client";

/**
 * The files attached to one SOP revision (Odoo: "Attached Files").
 *
 * Not the "Attachments & Appendices" rich-text section — that one prints in
 * the SOP and only lists the attachments; this holds the files themselves.
 *
 * Read-only everywhere except a draft / in-edit revision its author (or an
 * SOP administrator) is editing — the same rule the API enforces in
 * services/attachments.py, so `editable` only decides which buttons show.
 * A new revision starts with the previous revision's files, marked
 * "carried forward"; removing one from the draft leaves it on the earlier
 * revision.
 */

import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Download, FileText, Loader2, Paperclip, Trash2, Upload } from "lucide-react";

import { ApiError } from "@/lib/api-client";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  ATTACHMENT_ACCEPT,
  MAX_ATTACHMENT_BYTES,
  attachmentTypeError,
  deleteVersionAttachment,
  downloadVersionAttachment,
  listVersionAttachments,
  uploadVersionAttachment,
  type VersionAttachment,
} from "@/lib/sop-tracker";
import { DEFAULT_SETTINGS, formatDateTime as formatDateTimeWith } from "@/lib/format";
import { toast } from "@/lib/toast";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";
import { useOptionalSettings } from "@/context/settings-context";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Button } from "@/components/ui/button";

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

const MAX_ATTACHMENT_MB = MAX_ATTACHMENT_BYTES / (1024 * 1024);
const TOO_LARGE = `File is too large. The limit is ${MAX_ATTACHMENT_MB} MB.`;

function errorText(err: unknown, fallback: string): string {
  const field = fieldErrorsFrom(err).file;
  if (field) return field;
  // A 413 from the proxy in front of the API carries no JSON message.
  if (err instanceof ApiError && err.status === 413) return TOO_LARGE;
  return formErrorFrom(err, fallback) ?? fallback;
}

/** Save a downloaded blob under the attachment's own name. */
export async function saveVersionAttachment(attachment: Pick<VersionAttachment, "id" | "name">) {
  const blob = await downloadVersionAttachment(attachment.id);
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = attachment.name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function VersionAttachments({
  versionId,
  documentId,
  editable,
  readOnlyNote,
}: {
  versionId: string;
  /** The document whose Audit Trail records each add/remove — reloaded after one. */
  documentId: string;
  editable: boolean;
  /** Shown instead of the Attach button when the files can't be changed. */
  readOnlyNote?: string;
}) {
  const qc = useQueryClient();
  // Optional: the panel also renders inside pages that tests mount without a
  // SettingsProvider; the company format still applies wherever one exists.
  const settings = useOptionalSettings();
  const formatDateTime = (iso: string) =>
    settings ? settings.formatDateTime(iso) : formatDateTimeWith(iso, DEFAULT_SETTINGS);
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploadErrors, setUploadErrors] = useState<string[]>([]);
  const [uploading, setUploading] = useState<string | null>(null);
  const [removing, setRemoving] = useState<VersionAttachment | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);

  const listKey = queryKeys.sopTracker.versions.attachments(versionId);
  const { data: files = [], isLoading, error: loadError } = useQuery({
    queryKey: listKey,
    queryFn: () => listVersionAttachments(versionId),
  });

  function afterChange() {
    qc.invalidateQueries({ queryKey: listKey });
    // CB-25: the Audit Trail on this page shows the add/remove entry.
    window.dispatchEvent(
      new CustomEvent(SYNAPSE_CHATTER_EVENT, {
        detail: { res_model: "sop_documents", res_id: documentId },
      }),
    );
  }

  async function handlePicked(list: FileList | null) {
    const picked = Array.from(list ?? []);
    if (inputRef.current) inputRef.current.value = "";
    if (picked.length === 0) return;

    const errors: string[] = [];
    let attached = 0;
    for (const file of picked) {
      // Same rules the server applies, said before the round trip.
      const typeError = attachmentTypeError(file);
      if (typeError) {
        errors.push(`${file.name}: ${typeError}`);
        continue;
      }
      if (file.size > MAX_ATTACHMENT_BYTES) {
        errors.push(`${file.name}: ${TOO_LARGE}`);
        continue;
      }
      setUploading(file.name);
      try {
        await uploadVersionAttachment(versionId, file);
        attached += 1;
      } catch (err) {
        errors.push(`${file.name}: ${errorText(err, "Couldn't attach this file.")}`);
      }
    }
    setUploading(null);
    setUploadErrors(errors);
    if (attached > 0) {
      toast(attached === 1 ? "File attached" : `${attached} files attached`);
      afterChange();
    }
  }

  const remove = useMutation({
    mutationFn: (file: VersionAttachment) => deleteVersionAttachment(file.id),
    onSuccess: () => {
      setRemoving(null);
      toast("File removed");
      afterChange();
    },
  });

  async function download(file: VersionAttachment) {
    setDownloadError(null);
    setDownloadingId(file.id);
    try {
      await saveVersionAttachment(file);
    } catch (err) {
      setDownloadError(`${file.name}: ${errorText(err, "Couldn't download this file.")}`);
    } finally {
      setDownloadingId(null);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-muted-foreground">
          {editable
            ? `Only PDF files can be attached, up to ${MAX_ATTACHMENT_MB} MB each. Files are saved as soon as they are attached — no need to press Save.`
            : readOnlyNote ?? null}
        </p>
        {editable && (
          <>
            <input
              ref={inputRef}
              type="file"
              multiple
              accept={ATTACHMENT_ACCEPT}
              className="hidden"
              onChange={(e) => handlePicked(e.target.files)}
              aria-label="Choose PDF files to attach"
            />
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                setUploadErrors([]);
                inputRef.current?.click();
              }}
              disabled={uploading !== null}
              title={uploading ? "Wait for the current upload to finish" : undefined}
            >
              {uploading ? (
                <Loader2 className="size-3.5 mr-1.5 animate-spin" />
              ) : (
                <Upload className="size-3.5 mr-1.5" />
              )}
              {uploading ? "Attaching…" : "Attach files"}
            </Button>
          </>
        )}
      </div>

      {uploading && (
        <p className="text-xs text-muted-foreground truncate" title={uploading}>
          Uploading {uploading}…
        </p>
      )}

      {[...uploadErrors, ...(downloadError ? [downloadError] : [])].length > 0 && (
        <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
          <AlertCircle className="mt-0.5 size-4 shrink-0" />
          <ul className="space-y-1 min-w-0">
            {[...uploadErrors, ...(downloadError ? [downloadError] : [])].map((msg) => (
              <li key={msg} className="break-words">{msg}</li>
            ))}
          </ul>
        </div>
      )}

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading files…</p>
      ) : loadError ? (
        <p className="text-sm text-destructive">
          {formErrorFrom(loadError, "Couldn't load the attached files.")}
        </p>
      ) : files.length === 0 ? (
        <div className="flex items-center gap-2 rounded-md border border-dashed border-border px-3 py-4 text-sm text-muted-foreground">
          <Paperclip className="size-4 shrink-0" />
          No files attached to this revision.
        </div>
      ) : (
        <ul className="divide-y divide-border rounded-md border border-border">
          {files.map((file) => (
            <li key={file.id} className="flex items-center gap-3 px-3 py-2">
              <FileText className="size-4 shrink-0 text-muted-foreground" />
              <div className="min-w-0 flex-1">
                <button
                  type="button"
                  onClick={() => download(file)}
                  className="block max-w-full truncate text-left text-sm text-foreground hover:underline"
                  title={file.name}
                >
                  {file.name}
                </button>
                <p className="truncate text-xs text-muted-foreground">
                  {formatBytes(file.size_bytes)}
                  {file.uploaded_by_name && ` · ${file.uploaded_by_name}`}
                  {` · ${formatDateTime(file.created_at)}`}
                  {file.carried_forward && " · carried forward from the previous revision"}
                </p>
              </div>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => download(file)}
                disabled={downloadingId === file.id}
                aria-label={`Download ${file.name}`}
                title="Download"
              >
                {downloadingId === file.id ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Download className="size-3.5" />
                )}
              </Button>
              {editable && (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    remove.reset();
                    setRemoving(file);
                  }}
                  aria-label={`Remove ${file.name}`}
                  title="Remove from this revision"
                  className="text-destructive hover:text-destructive"
                >
                  <Trash2 className="size-3.5" />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}

      <ConfirmDialog
        open={removing !== null}
        title="Remove file?"
        message={
          removing?.carried_forward ? (
            <>
              <span className="font-medium text-foreground">{removing.name}</span> will be removed
              from this revision. It stays attached to the earlier revision it came from.
            </>
          ) : (
            <>
              <span className="font-medium text-foreground">{removing?.name}</span> will be removed
              from this revision and deleted.
            </>
          )
        }
        confirmLabel="Remove"
        pending={remove.isPending}
        error={remove.error ? errorText(remove.error, "Couldn't remove this file.") : null}
        onConfirm={() => removing && remove.mutate(removing)}
        onCancel={() => setRemoving(null)}
      />
    </div>
  );
}
