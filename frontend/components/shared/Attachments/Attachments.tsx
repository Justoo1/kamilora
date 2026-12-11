"use client";

/**
 * Drop-in "attach a file" panel. Embed on any detail page of a record whose
 * `res_model` is registered with Chatter (`<Attachments resModel="employees"
 * resId={id} />`) — the backend delegates every permission check to that
 * same registry (`api/v1/attachments`), so nothing else needs wiring up.
 *
 * Mirrors `components/sop-tracker/VersionAttachments.tsx`'s shape (react
 * query, the same upload/download/delete flow, the same Synapse
 * chatter-reload ping after a change) generalised to any record instead of
 * one SOP revision's files.
 */

import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChevronDown,
  ChevronRight,
  Download,
  FileText,
  Loader2,
  Paperclip,
  Trash2,
  Upload,
} from "lucide-react";

import { queryKeys } from "@/lib/query-keys";
import {
  attachmentErrorMessage,
  deleteAttachment,
  downloadAttachment,
  formatAttachmentSize,
  listAttachments,
  uploadAttachment,
  type Attachment,
} from "@/lib/attachments";
import { DEFAULT_SETTINGS, formatDateTime as formatDateTimeWith } from "@/lib/format";
import { toast } from "@/lib/toast";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";
import { useOptionalSettings } from "@/context/settings-context";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { UserAvatar } from "@/components/shared/UserAvatar";
import { Button } from "@/components/ui/button";

function authorName(a: Attachment): string {
  return a.uploaded_by?.full_name || a.uploaded_by?.email || "System";
}

export function Attachments({
  resModel,
  resId,
  title = "Attachments",
  startFolded = true,
}: {
  resModel: string;
  resId: string;
  title?: string;
  /** Start with the list folded behind the header, matching Chatter's own
   *  default on a record page. */
  startFolded?: boolean;
}) {
  const qc = useQueryClient();
  const settings = useOptionalSettings();
  const formatDateTime = (iso: string) =>
    settings ? settings.formatDateTime(iso) : formatDateTimeWith(iso, DEFAULT_SETTINGS);

  const [open, setOpen] = useState(!startFolded);
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<Attachment | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);

  const listKey = queryKeys.attachments.list(resModel, resId);
  const {
    data: items = [],
    isLoading,
    error: loadError,
  } = useQuery({
    queryKey: listKey,
    queryFn: () => listAttachments(resModel, resId),
  });

  function afterChange() {
    qc.invalidateQueries({ queryKey: listKey });
    // CB-25: a page that also shows this record's Chatter thread sees the
    // "Attached: ..."/"Removed attachment: ..." note without a reload.
    window.dispatchEvent(
      new CustomEvent(SYNAPSE_CHATTER_EVENT, { detail: { res_model: resModel, res_id: resId } }),
    );
  }

  async function handlePicked(list: FileList | null) {
    const picked = Array.from(list ?? []);
    if (inputRef.current) inputRef.current.value = "";
    if (picked.length === 0) return;

    setUploadError(null);
    let attached = 0;
    const errors: string[] = [];
    for (const file of picked) {
      setUploading(file.name);
      try {
        await uploadAttachment(resModel, resId, file);
        attached += 1;
      } catch (err) {
        errors.push(`${file.name}: ${attachmentErrorMessage(err, "upload that file")}`);
      }
    }
    setUploading(null);
    if (errors.length > 0) setUploadError(errors.join("\n"));
    if (attached > 0) {
      toast(attached === 1 ? "File attached" : `${attached} files attached`);
      afterChange();
    }
  }

  const removeMutation = useMutation({
    mutationFn: (a: Attachment) => deleteAttachment(a.id),
    onSuccess: () => {
      setPendingDelete(null);
      toast("File removed");
      afterChange();
    },
  });

  async function handleDownload(a: Attachment) {
    setDownloadError(null);
    setDownloadingId(a.id);
    try {
      const blob = await downloadAttachment(a.id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = a.file_name;
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      setDownloadError(attachmentErrorMessage(err, "download that file"));
    } finally {
      setDownloadingId(null);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className="flex items-center gap-2 text-sm font-semibold text-foreground hover:text-primary"
        >
          {open ? (
            <ChevronDown className="size-4 text-muted-foreground" />
          ) : (
            <ChevronRight className="size-4 text-muted-foreground" />
          )}
          <Paperclip className="size-4 text-muted-foreground" />
          <span>{title}</span>
          {items.length > 0 && (
            <span className="font-normal text-muted-foreground">{" · "}{items.length}</span>
          )}
        </button>
        {open && (
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={uploading !== null}
            onClick={() => inputRef.current?.click()}
          >
            {uploading !== null ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Upload className="size-3.5" />
            )}
            Attach
          </Button>
        )}
        <input
          ref={inputRef}
          type="file"
          multiple
          className="hidden"
          onChange={(e) => void handlePicked(e.target.files)}
        />
      </div>

      {open && (
        <div className="flex flex-col gap-2">
          {uploadError && (
            <div className="whitespace-pre-wrap rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
              {uploadError}
            </div>
          )}
          {downloadError && (
            <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
              {downloadError}
            </div>
          )}

          {isLoading ? (
            <div className="flex items-center justify-center py-6 text-muted-foreground">
              <Loader2 className="size-5 animate-spin" />
            </div>
          ) : loadError ? (
            <div className="py-4 text-center text-sm text-destructive">
              {attachmentErrorMessage(loadError)}
            </div>
          ) : items.length === 0 ? (
            <div className="py-6 text-center text-sm text-muted-foreground">
              No files attached yet.
            </div>
          ) : (
            <ul className="divide-y rounded-lg border border-border">
              {items.map((a) => (
                <li key={a.id} className="group flex items-center gap-3 px-3 py-2">
                  <FileText className="size-4 shrink-0 text-muted-foreground" />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium" title={a.file_name}>
                      {a.file_name}
                    </div>
                    <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                      {a.uploaded_by && <UserAvatar user={a.uploaded_by} size="sm" />}
                      <span>{authorName(a)}</span>
                      <span>·</span>
                      <span>{formatAttachmentSize(a.size_bytes)}</span>
                      <span>·</span>
                      <span>{formatDateTime(a.created_at)}</span>
                    </div>
                  </div>
                  <button
                    type="button"
                    aria-label={`Download ${a.file_name}`}
                    title="Download"
                    disabled={downloadingId === a.id}
                    onClick={() => void handleDownload(a)}
                    className="shrink-0 opacity-0 transition group-hover:opacity-100"
                  >
                    {downloadingId === a.id ? (
                      <Loader2 className="size-3.5 animate-spin text-muted-foreground" />
                    ) : (
                      <Download className="size-3.5 text-muted-foreground hover:text-foreground" />
                    )}
                  </button>
                  <button
                    type="button"
                    aria-label={`Remove ${a.file_name}`}
                    title="Remove"
                    onClick={() => setPendingDelete(a)}
                    className="shrink-0 opacity-0 transition group-hover:opacity-100"
                  >
                    <Trash2 className="size-3.5 text-muted-foreground hover:text-destructive" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <ConfirmDialog
        open={pendingDelete !== null}
        title="Remove attachment"
        message={
          pendingDelete ? (
            <>
              Remove <span className="font-medium text-foreground">{pendingDelete.file_name}</span>
              ? This can&apos;t be undone.
            </>
          ) : (
            ""
          )
        }
        confirmLabel="Remove"
        destructive
        pending={removeMutation.isPending}
        error={removeMutation.error}
        onConfirm={() => pendingDelete && removeMutation.mutate(pendingDelete)}
        onCancel={() => setPendingDelete(null)}
      />
    </div>
  );
}
