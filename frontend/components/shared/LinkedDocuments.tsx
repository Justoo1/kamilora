"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  AlertCircle,
  CheckCircle2,
  Download,
  Eye,
  FileText,
  Link2,
  Loader2,
  Lock,
  Search,
  Unlink,
  Upload,
} from "lucide-react";

import {
  OFFICE_PREVIEW,
  PREVIEWABLE,
  UPLOAD_ACCEPT,
  downloadVersion,
  fetchVersion,
  formatSize,
  getRecordDocuments,
  linkDocument,
  listDocuments,
  personName,
  unlinkDocument,
  typeProblem,
  uploadToRecord,
  type LinkedDocument,
} from "@/lib/document-library";
import { queryKeys } from "@/lib/query-keys";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";
import { useSettings } from "@/context/settings-context";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";

import { cn } from "@/lib/utils";

/**
 * A record's documents, kept in the Document Library (the files themselves
 * live in the record's own folder there). Upload adds a file to the record's
 * folder and links it; "Link existing" links a document already in the
 * library. Who may do either is the record's own permission — the backend
 * says so in `can_edit`/`can_upload` — and a closed or signed record's
 * documents are fixed at the versions it was signed with.
 *
 * `<LinkedDocuments resModel="qadm_capa" resId={capa.id} />`
 */
export function LinkedDocuments({
  resModel,
  resId,
  onChange,
}: {
  resModel: string;
  resId: string;
  /** Called after a link, unlink or upload — e.g. to reload the record's
   *  audit trail, which notes each one. */
  onChange?: () => void;
}) {
  const qc = useQueryClient();
  const { formatDateTime } = useSettings();
  const key = queryKeys.documentLibrary.record(resModel, resId);
  const query = useQuery({ queryKey: key, queryFn: () => getRecordDocuments(resModel, resId) });
  const panel = query.data;
  const via = { resModel, resId };

  const [uploading, setUploading] = useState(false);
  const [uploadErrors, setUploadErrors] = useState<string[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [linking, setLinking] = useState(false);
  const [unlinkTarget, setUnlinkTarget] = useState<LinkedDocument | null>(null);
  const [preview, setPreview] = useState<LinkedDocument | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const changed = () => {
    void qc.invalidateQueries({ queryKey: key });
    void qc.invalidateQueries({ queryKey: queryKeys.documentLibrary.documents.all() });
    // Each link/unlink/upload is noted on the record's audit trail; the same
    // event the live stream sends makes its <Chatter> reload (CB-25).
    window.dispatchEvent(
      new CustomEvent(SYNAPSE_CHATTER_EVENT, { detail: { res_model: resModel, res_id: resId } }),
    );
    onChange?.();
  };

  async function upload(files: File[]) {
    if (!files.length) return;
    setUploading(true);
    setUploadErrors([]);
    const problems: string[] = [];
    let done = 0;
    for (const file of files) {
      const wrongType = typeProblem(file);
      if (wrongType) {
        problems.push(wrongType);
        continue;
      }
      try {
        await uploadToRecord(resModel, resId, file);
        done += 1;
      } catch (err) {
        const fields = fieldErrorsFrom(err);
        problems.push(`${file.name}: ${Object.values(fields)[0] ?? formErrorFrom(err, "Couldn't upload it.")}`);
      }
    }
    setUploading(false);
    setUploadErrors(problems);
    if (done) {
      toast(done === 1 ? "Document uploaded" : `${done} documents uploaded`);
      changed();
    }
  }

  const unlinkMutation = useMutation({
    mutationFn: (row: LinkedDocument) => unlinkDocument(row.link_id),
    onSuccess: () => {
      setUnlinkTarget(null);
      toast("Document unlinked");
      changed();
    },
  });

  async function download(row: LinkedDocument) {
    if (!row.version_id || !row.file_name) return;
    setActionError(null);
    setBusyId(row.link_id);
    try {
      await downloadVersion(row.document_id, { id: row.version_id, file_name: row.file_name }, via);
    } catch (err) {
      setActionError(formErrorFrom(err, "Couldn't download that file."));
    } finally {
      setBusyId(null);
    }
  }

  const frozen = !!panel?.locked_reason;
  const canLink = !!panel?.can_edit && !frozen;
  const rows = panel?.documents ?? [];

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-medium text-foreground">
          Linked documents <span className="text-muted-foreground">· {rows.length}</span>
        </p>
        <div className="flex flex-wrap items-center gap-2">
          {canLink && (
            <Button type="button" variant="outline" size="sm" onClick={() => setLinking(true)}>
              <Link2 className="size-3.5" /> Link existing
            </Button>
          )}
          {panel?.can_upload && (
            <Button type="button" size="sm" disabled={uploading} onClick={() => fileInput.current?.click()}>
              {uploading ? <Loader2 className="size-3.5 animate-spin" /> : <Upload className="size-3.5" />}
              Upload
            </Button>
          )}
          <input
            ref={fileInput}
            type="file"
            accept={UPLOAD_ACCEPT}
            multiple
            className="hidden"
            aria-label="Upload documents"
            onChange={(e) => {
              void upload(Array.from(e.target.files ?? []));
              e.target.value = "";
            }}
          />
        </div>
      </div>

      {frozen && (
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Lock className="size-3.5" aria-hidden="true" />
          This record is {panel?.locked_reason}: its documents stay as they are.
          {rows.some((r) => r.pinned) && " Pinned documents show the version it was signed with."}
        </p>
      )}

      {query.error && (
        <p className="flex items-center gap-1.5 text-sm text-destructive">
          <AlertCircle className="size-4" /> {formErrorFrom(query.error, "Couldn't load the documents.")}
        </p>
      )}
      {(actionError || uploadErrors.length > 0) && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {actionError && <p>{actionError}</p>}
          {uploadErrors.map((e) => (
            <p key={e}>{e}</p>
          ))}
        </div>
      )}

      <div
        className={cn(
          "rounded-lg border border-border",
          panel?.can_upload && "border-dashed",
          dragOver && "border-primary bg-primary/5",
        )}
        onDragOver={(e) => {
          if (!panel?.can_upload || !e.dataTransfer.types.includes("Files")) return;
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          if (!panel?.can_upload) return;
          e.preventDefault();
          setDragOver(false);
          void upload(Array.from(e.dataTransfer.files));
        }}
      >
        {query.isLoading ? (
          <p className="px-3 py-4 text-sm text-muted-foreground">Loading…</p>
        ) : rows.length === 0 ? (
          <p className="px-3 py-4 text-center text-sm text-muted-foreground">
            {panel?.can_upload ? "No documents yet — upload one or drop files here." : "No documents linked."}
          </p>
        ) : (
          <ul className="divide-y divide-border">
            {rows.map((row) => (
              <li key={row.link_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5 text-sm">
                <FileText className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                <div className="min-w-0 flex-1">
                  <Link
                    href={`/document-library/documents/${row.document_id}`}
                    className="block truncate font-medium text-foreground hover:underline"
                    title={row.name}
                  >
                    {row.name}
                  </Link>
                  <p className="truncate text-xs text-muted-foreground">
                    {row.version_no ? `Version ${row.version_no}` : "No file"}
                    {row.pinned && row.latest_version_no !== row.version_no
                      ? ` (pinned · latest is ${row.latest_version_no})`
                      : row.pinned
                        ? " (pinned)"
                        : ""}
                    {" · "}
                    {formatSize(row.size_bytes)}
                    {" · "}
                    {personName(row.uploaded_by)}
                    {row.uploaded_at ? `, ${formatDateTime(row.uploaded_at)}` : ""}
                    {row.state !== "active" ? " · in trash" : ""}
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-0.5">
                  {row.pinned && <CheckCircle2 className="size-4 text-emerald-600" aria-label="Pinned at signature" />}
                  {row.mime_type && PREVIEWABLE.has(row.mime_type) && row.version_id && (
                    <button
                      type="button"
                      aria-label={`Preview ${row.name}`}
                      title="Preview"
                      onClick={() => setPreview(row)}
                      className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <Eye className="size-4" />
                    </button>
                  )}
                  {row.version_id && (
                    <button
                      type="button"
                      aria-label={`Download ${row.name}`}
                      title="Download"
                      disabled={busyId === row.link_id}
                      onClick={() => void download(row)}
                      className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
                    >
                      {busyId === row.link_id ? <Loader2 className="size-4 animate-spin" /> : <Download className="size-4" />}
                    </button>
                  )}
                  {canLink && (
                    <button
                      type="button"
                      aria-label={`Unlink ${row.name}`}
                      title={row.pinned ? "Pinned at signature — it can't be unlinked" : "Unlink from this record"}
                      disabled={row.pinned}
                      onClick={() => setUnlinkTarget(row)}
                      className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40"
                    >
                      <Unlink className="size-4" />
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      <ConfirmDialog
        open={!!unlinkTarget}
        title={`Unlink ${unlinkTarget?.name ?? ""}?`}
        message="The document stays in the library; it is only removed from this record. Both histories record it."
        confirmLabel="Unlink"
        pending={unlinkMutation.isPending}
        error={unlinkMutation.error ? formErrorFrom(unlinkMutation.error) : null}
        onConfirm={() => unlinkTarget && unlinkMutation.mutate(unlinkTarget)}
        onCancel={() => {
          setUnlinkTarget(null);
          unlinkMutation.reset();
        }}
      />
      {linking && (
        <LinkExistingDialog
          resModel={resModel}
          resId={resId}
          linkedIds={new Set(rows.map((r) => r.document_id))}
          onClose={() => setLinking(false)}
          onLinked={() => {
            setLinking(false);
            toast("Document linked");
            changed();
          }}
        />
      )}
      {preview && <PreviewModal row={preview} via={via} onClose={() => setPreview(null)} />}
    </div>
  );
}

function LinkExistingDialog({
  resModel,
  resId,
  linkedIds,
  onClose,
  onLinked,
}: {
  resModel: string;
  resId: string;
  linkedIds: Set<string>;
  onClose: () => void;
  onLinked: () => void;
}) {
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setTerm(q.trim()), 250);
    return () => clearTimeout(t);
  }, [q]);
  const results = useQuery({
    queryKey: queryKeys.documentLibrary.documents.list({ q: term, size: 20, picker: true }),
    queryFn: () => listDocuments({ q: term || undefined, size: 20, sort: "-updated_at" }),
  });
  const mutation = useMutation({
    mutationFn: (documentId: string) => linkDocument(documentId, resModel, resId),
    onSuccess: onLinked,
  });
  const rows = (results.data?.items ?? []).filter((d) => !linkedIds.has(d.id));

  return (
    <Modal open onClose={onClose} title="Link a document from the library" maxWidth="max-w-xl">
      <div className="space-y-3">
        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            autoFocus
            type="search"
            aria-label="Search the library"
            placeholder="Search name, file or tag…"
            value={q}
            maxLength={200}
            onChange={(e) => setQ(e.target.value)}
            className="h-9 w-full rounded-md border border-border bg-background pl-8 pr-3 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <ul className="max-h-80 divide-y divide-border overflow-auto rounded-md border border-border">
          {results.isLoading ? (
            <li className="px-3 py-3 text-sm text-muted-foreground">Searching…</li>
          ) : rows.length === 0 ? (
            <li className="px-3 py-3 text-sm text-muted-foreground">No documents found in folders you can open.</li>
          ) : (
            rows.map((doc) => (
              <li key={doc.id} className="flex items-center gap-3 px-3 py-2 text-sm">
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium" title={doc.name}>
                    {doc.name}
                  </p>
                  <p className="truncate text-xs text-muted-foreground">
                    {doc.folder_name} · version {doc.version_no ?? "—"} · {formatSize(doc.size_bytes)}
                  </p>
                </div>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={mutation.isPending}
                  onClick={() => mutation.mutate(doc.id)}
                >
                  Link
                </Button>
              </li>
            ))
          )}
        </ul>
        {mutation.error && <p className="text-sm text-destructive">{formErrorFrom(mutation.error)}</p>}
        <div className="flex justify-end">
          <Button type="button" variant="outline" onClick={onClose}>
            Close
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function PreviewModal({
  row,
  via,
  onClose,
}: {
  row: LinkedDocument;
  via: { resModel: string; resId: string };
  onClose: () => void;
}) {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    if (!row.version_id) return;
    let objectUrl: string | null = null;
    let cancelled = false;
    fetchVersion(row.document_id, row.version_id, "preview", via)
      .then((blob) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch((err) => !cancelled && setError(err));
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
    // `via` is rebuilt every render; the record it names is fixed per panel.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [row.document_id, row.version_id]);

  return (
    <Modal open onClose={onClose} title={`${row.name} — version ${row.version_no ?? ""}`} maxWidth="max-w-5xl">
      {error ? (
        <p className="text-sm text-destructive">{formErrorFrom(error, "Couldn't open the preview.")}</p>
      ) : !url ? (
        <div className="flex h-[60vh] items-center justify-center text-sm text-muted-foreground">
          <Loader2 className="mr-2 size-4 animate-spin" />
          {row.mime_type && OFFICE_PREVIEW.has(row.mime_type) ? "Preparing a preview of this file…" : "Loading preview…"}
        </div>
      ) : row.mime_type?.startsWith("image/") ? (
        // eslint-disable-next-line @next/next/no-img-element -- a blob URL, not an optimisable asset
        <img src={url} alt={row.name} className="mx-auto max-h-[75vh] object-contain" />
      ) : (
        // No viewer toolbar: its own download/print would hand out the preview
        // PDF unlogged; Kamilora's Download (logged) gives the original file.
        <iframe title={row.name} src={`${url}#toolbar=0&view=FitH`} className="h-[75vh] w-full rounded border border-border" />
      )}
    </Modal>
  );
}
