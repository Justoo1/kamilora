"use client";

import { useEffect, useState } from "react";

import { Download, FileText, History, ImageOff, Loader2 } from "lucide-react";

import {
  type Attachment,
  downloadAttachment,
  fetchAttachmentBlob,
  formatFileSize,
} from "@/lib/synapse";

import { Modal } from "@/components/shared/Modal";

import { AttachmentVersions } from "./AttachmentVersions";
import { LiveDocEditor } from "./LiveDocEditor";

/** An image attachment, fetched with the user's credentials (downloads are
 *  membership-checked) and shown from an object URL. */
function ImagePreview({ attachment }: { attachment: Attachment }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let objectUrl: string | null = null;
    let cancelled = false;
    fetchAttachmentBlob(attachment.id)
      .then((blob) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [attachment.id]);

  if (failed) {
    return (
      <div className="flex h-24 w-32 items-center justify-center rounded-lg border border-border text-muted-foreground">
        <ImageOff className="size-5" aria-label="Image unavailable" />
      </div>
    );
  }
  if (!url) {
    return (
      <div className="flex h-24 w-32 items-center justify-center rounded-lg bg-muted text-muted-foreground">
        <Loader2 className="size-4 animate-spin" />
      </div>
    );
  }
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="overflow-hidden rounded-lg border border-border"
        title={attachment.file_name}
      >
        {/* eslint-disable-next-line @next/next/no-img-element -- object URL, not optimisable */}
        <img src={url} alt={attachment.file_name} className="max-h-48 max-w-64 object-cover" />
      </button>
      {open && (
        <Modal open onClose={() => setOpen(false)} title={attachment.file_name} maxWidth="max-w-4xl">
          {/* eslint-disable-next-line @next/next/no-img-element -- object URL, not optimisable */}
          <img src={url} alt={attachment.file_name} className="mx-auto max-h-[75vh] max-w-full" />
          <div className="mt-3 flex justify-end">
            <a
              href={url}
              download={attachment.file_name}
              className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted"
            >
              <Download className="size-3.5" /> Download
            </a>
          </div>
        </Modal>
      )}
    </>
  );
}

/** A non-image attachment: name, size, click to download. A Word or Excel
 *  file opens in the live editor instead, when one is set up. */
export function FileChip({ attachment }: { attachment: Attachment }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [versions, setVersions] = useState(false);
  return (
    <span className="flex items-center gap-1">
      <button
        type="button"
        onClick={async () => {
          if (attachment.editable) {
            setEditing(true);
            return;
          }
          setBusy(true);
          setError(null);
          try {
            await downloadAttachment(attachment);
          } catch {
            setError("Couldn't download this file.");
          } finally {
            setBusy(false);
          }
        }}
        className="flex max-w-64 items-center gap-2 rounded-lg border border-border bg-background px-2.5 py-1.5 text-left hover:bg-muted"
        title={error ?? `${attachment.editable ? "Open" : "Download"} ${attachment.file_name}`}
      >
        {busy ? (
          <Loader2 className="size-4 shrink-0 animate-spin text-muted-foreground" />
        ) : (
          <FileText className="size-4 shrink-0 text-primary" />
        )}
        <span className="min-w-0">
          <span className="block truncate text-xs font-medium text-foreground">
            {attachment.file_name}
          </span>
          <span className={error ? "text-[10px] text-destructive" : "text-[10px] text-muted-foreground"}>
            {error ?? formatFileSize(attachment.size_bytes)}
          </span>
        </span>
      </button>
      {attachment.editable && (
        <button
          type="button"
          onClick={() => setVersions(true)}
          className="flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
          aria-label={`Versions of ${attachment.file_name}`}
          title="Versions"
        >
          <History className="size-3.5" />
        </button>
      )}
      {editing && <LiveDocEditor attachment={attachment} onClose={() => setEditing(false)} />}
      {versions && <AttachmentVersions attachment={attachment} onClose={() => setVersions(false)} />}
    </span>
  );
}

export function AttachmentList({ attachments }: { attachments: Attachment[] }) {
  if (attachments.length === 0) return null;
  return (
    <div className="mt-1.5 flex flex-wrap gap-1.5">
      {attachments.map((a) =>
        a.is_image ? <ImagePreview key={a.id} attachment={a} /> : <FileChip key={a.id} attachment={a} />,
      )}
    </div>
  );
}
