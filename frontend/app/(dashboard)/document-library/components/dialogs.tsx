"use client";

import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, CheckCircle2, FileUp, Loader2, X } from "lucide-react";

import {
  FOLDER_NAME_MAX,
  LONG_TEXT_MAX,
  OFFICE_PREVIEW,
  UPLOAD_ACCEPT,
  bulkMove,
  bulkTag,
  bulkTrash,
  createFolder,
  fetchVersion,
  formatSize,
  moveDocument,
  trashDocument,
  typeProblem,
  uploadDocument,
  uploadVersion,
  type DocumentVersion,
  type FolderDetail,
  type FolderNode,
} from "@/lib/document-library";
import { queryKeys } from "@/lib/query-keys";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";

import { ErpInput, ErpTextarea, Field } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";

import { FolderPicker, TagPicker, plural, useLimits, useTagCategories } from "./library-ui";

// ── Shared bits ──────────────────────────────────────────────────────────────

function FormError({ message }: { message: string | null | undefined }) {
  if (!message) return null;
  return (
    <div className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
      <AlertCircle className="mt-0.5 size-4 shrink-0" />
      <span>{message}</span>
    </div>
  );
}

function FieldMessage({ message }: { message?: string }) {
  if (!message) return null;
  return <p className="text-[13px] text-destructive">{message}</p>;
}

function Actions({
  onCancel,
  confirmLabel,
  pending,
  disabled,
  disabledReason,
}: {
  onCancel: () => void;
  confirmLabel: string;
  pending: boolean;
  disabled?: boolean;
  disabledReason?: string;
}) {
  return (
    <div className="flex justify-end gap-2 pt-2">
      <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>
        Cancel
      </Button>
      <Button type="submit" disabled={pending || disabled} title={disabled ? disabledReason : undefined}>
        {pending && <Loader2 className="size-3.5 animate-spin" />}
        {confirmLabel}
      </Button>
    </div>
  );
}

function useInvalidateDocuments() {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: queryKeys.documentLibrary.documents.all() });
    void qc.invalidateQueries({ queryKey: queryKeys.documentLibrary.folders.all() });
  };
}

/** A file input styled as a drop zone; also accepts files dropped on it. */
function FileDrop({
  multiple,
  onFiles,
  hint,
}: {
  multiple?: boolean;
  onFiles: (files: File[]) => void;
  hint?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        const dropped = Array.from(e.dataTransfer.files);
        if (dropped.length) onFiles(multiple ? dropped : dropped.slice(0, 1));
      }}
      className={
        "flex flex-col items-center gap-2 rounded-lg border border-dashed px-4 py-6 text-center " +
        (over ? "border-primary bg-primary/5" : "border-border")
      }
    >
      <FileUp className="size-6 text-muted-foreground" aria-hidden="true" />
      <p className="text-sm text-foreground">
        Drop {multiple ? "files" : "a file"} here or{" "}
        <button
          type="button"
          onClick={() => input.current?.click()}
          className="font-medium text-primary hover:underline"
        >
          browse
        </button>
      </p>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      <input
        ref={input}
        type="file"
        accept={UPLOAD_ACCEPT}
        multiple={multiple}
        className="hidden"
        onChange={(e) => {
          const picked = Array.from(e.target.files ?? []);
          if (picked.length) onFiles(picked);
          e.target.value = "";
        }}
      />
    </div>
  );
}

/** Client-side size checks, every file at once (CB-18); the type is the
 *  server's call — it reads the file's bytes, not its name. */
function sizeProblems(files: File[], maxBytes: number | undefined, maxLabel: string): string[] {
  const problems: string[] = [];
  for (const file of files) {
    const wrongType = typeProblem(file);
    if (wrongType) problems.push(wrongType);
    else if (file.size === 0) problems.push(`${file.name} is empty.`);
    else if (maxBytes && file.size > maxBytes) problems.push(`${file.name} is larger than ${maxLabel}.`);
  }
  return problems;
}

function maxLabel(bytes: number | undefined): string {
  return bytes ? formatSize(bytes).replace(".0 MB", " MB") : "the limit";
}

// ── Upload (one or many) ─────────────────────────────────────────────────────

type UploadResult = { file: File; ok: boolean; message?: string };

export function UploadDialog(props: {
  open: boolean;
  folder: { id: string; name: string };
  initialFiles?: File[];
  onClose: () => void;
}) {
  if (!props.open) return null;
  return <UploadDialogInner {...props} />;
}

function UploadDialogInner({
  folder,
  initialFiles,
  onClose,
}: {
  folder: { id: string; name: string };
  initialFiles?: File[];
  onClose: () => void;
}) {
  const invalidate = useInvalidateDocuments();
  const { data: limits } = useLimits();
  const { data: categories = [] } = useTagCategories();
  const [files, setFiles] = useState<File[]>(initialFiles ?? []);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [tagIds, setTagIds] = useState<string[]>([]);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [results, setResults] = useState<UploadResult[] | null>(null);
  const [busy, setBusy] = useState(false);

  const single = files.length === 1;
  const limitLabel = maxLabel(limits?.max_file_bytes);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (files.length === 0) {
      setErrors({ file: "Choose at least one file." });
      return;
    }
    const problems = sizeProblems(files, limits?.max_file_bytes, limitLabel);
    if (problems.length) {
      setErrors({ file: problems.join(" ") });
      return;
    }
    setBusy(true);
    setErrors({});
    const out: UploadResult[] = [];
    for (const file of files) {
      try {
        await uploadDocument({
          folder_id: folder.id,
          file,
          name: single ? name.trim() || undefined : undefined,
          description: description.trim() || undefined,
          tag_ids: tagIds,
        });
        out.push({ file, ok: true });
      } catch (err) {
        const fields = fieldErrorsFrom(err);
        if (single && fields.name) {
          setErrors(fields);
          setBusy(false);
          return;
        }
        out.push({
          file,
          ok: false,
          message: Object.values(fields)[0] ?? formErrorFrom(err, "Couldn't upload it.") ?? undefined,
        });
      }
    }
    setBusy(false);
    invalidate();
    const uploaded = out.filter((r) => r.ok).length;
    if (uploaded) toast(`${plural(uploaded, "document")} uploaded`);
    if (out.every((r) => r.ok)) onClose();
    else setResults(out);
  }

  if (results) {
    return (
      <Modal
        open
        onClose={onClose}
        title={results.some((r) => r.ok) ? "Some files were not uploaded" : "Nothing was uploaded"}
        maxWidth="max-w-lg"
      >
        <ul className="max-h-72 space-y-1.5 overflow-auto text-sm">
          {results.map((r) => (
            <li key={r.file.name} className="flex items-start gap-2">
              {r.ok ? (
                <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-600" />
              ) : (
                <AlertCircle className="mt-0.5 size-4 shrink-0 text-destructive" />
              )}
              <span className="min-w-0">
                <span className="font-medium text-foreground">{r.file.name}</span>
                {r.message && <span className="text-muted-foreground"> — {r.message}</span>}
              </span>
            </li>
          ))}
        </ul>
        <div className="flex justify-end pt-4">
          <Button type="button" onClick={onClose}>
            Close
          </Button>
        </div>
      </Modal>
    );
  }

  return (
    <Modal open onClose={busy ? () => undefined : onClose} title={`Upload to ${folder.name}`} maxWidth="max-w-lg">
      <form onSubmit={submit} className="space-y-4">
        <FileDrop
          multiple
          hint={limits ? `Up to ${limitLabel} each. ${limits.allowed_types}.` : undefined}
          onFiles={(picked) => {
            setFiles((prev) => [...prev, ...picked]);
            setErrors((prev) => clearField(prev, "file"));
          }}
        />
        {files.length > 0 && (
          <ul className="max-h-40 space-y-1 overflow-auto text-sm">
            {files.map((file, index) => (
              <li key={`${file.name}-${index}`} className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate" title={file.name}>
                  {file.name}
                </span>
                <span className="shrink-0 text-xs text-muted-foreground">{formatSize(file.size)}</span>
                <button
                  type="button"
                  aria-label={`Remove ${file.name}`}
                  title={`Remove ${file.name}`}
                  onClick={() => setFiles((prev) => prev.filter((_, i) => i !== index))}
                  className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                >
                  <X className="size-3.5" />
                </button>
              </li>
            ))}
          </ul>
        )}
        <FieldMessage message={errors.file} />

        {single && (
          <Field label="Name" help="Leave empty to use the file name.">
            <ErpInput
              value={name}
              maxLength={FOLDER_NAME_MAX}
              placeholder={files[0]?.name}
              onChange={(e) => {
                setName(e.target.value);
                setErrors((prev) => clearField(prev, "name"));
              }}
            />
            <FieldMessage message={errors.name} />
          </Field>
        )}
        <Field label="Description">
          <ErpTextarea
            rows={2}
            maxLength={LONG_TEXT_MAX}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
        <Field label="Tags">
          <TagPicker categories={categories} value={tagIds} onChange={setTagIds} />
        </Field>
        <Actions
          onCancel={onClose}
          pending={busy}
          confirmLabel={files.length > 1 ? `Upload ${files.length} files` : "Upload"}
        />
      </form>
    </Modal>
  );
}

// ── New version ──────────────────────────────────────────────────────────────

export function NewVersionDialog(props: {
  open: boolean;
  documentId: string;
  nextVersion: number;
  onClose: () => void;
}) {
  if (!props.open) return null;
  return <NewVersionDialogInner {...props} />;
}

function NewVersionDialogInner({
  documentId,
  nextVersion,
  onClose,
}: {
  documentId: string;
  nextVersion: number;
  onClose: () => void;
}) {
  const invalidate = useInvalidateDocuments();
  const { data: limits } = useLimits();
  const [file, setFile] = useState<File | null>(null);
  const [note, setNote] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const limitLabel = maxLabel(limits?.max_file_bytes);

  const mutation = useMutation({
    mutationFn: () => uploadVersion(documentId, { file: file as File, change_note: note.trim() }),
    onSuccess: () => {
      invalidate();
      toast(`Version ${nextVersion} uploaded`);
      onClose();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const found: FieldErrors = {};
    if (!file) found.file = "Choose the new file.";
    else {
      const problems = sizeProblems([file], limits?.max_file_bytes, limitLabel);
      if (problems.length) found.file = problems[0];
    }
    if (!note.trim()) found.change_note = "Change note is required for a new version.";
    setErrors(found);
    if (Object.keys(found).length === 0) mutation.mutate();
  }

  return (
    <Modal open onClose={onClose} title={`Upload version ${nextVersion}`} maxWidth="max-w-lg">
      <form onSubmit={submit} className="space-y-4">
        <FileDrop
          hint={limits ? `Up to ${limitLabel}. Earlier versions are kept.` : undefined}
          onFiles={(picked) => {
            setFile(picked[0] ?? null);
            setErrors((prev) => clearField(prev, "file"));
          }}
        />
        {file && (
          <p className="truncate text-sm" title={file.name}>
            {file.name} <span className="text-xs text-muted-foreground">({formatSize(file.size)})</span>
          </p>
        )}
        <FieldMessage message={errors.file} />
        <Field label="Change note" required help="What changed, and why. Shown in the version history.">
          <ErpTextarea
            rows={3}
            maxLength={LONG_TEXT_MAX}
            value={note}
            onChange={(e) => {
              setNote(e.target.value);
              setErrors((prev) => clearField(prev, "change_note"));
            }}
          />
          <FieldMessage message={errors.change_note} />
        </Field>
        <FormError message={formErrorFrom(mutation.error)} />
        <Actions onCancel={onClose} pending={mutation.isPending} confirmLabel="Upload version" />
      </form>
    </Modal>
  );
}

// ── New folder ───────────────────────────────────────────────────────────────

export function NewFolderDialog(props: {
  open: boolean;
  parent: { id: string; name: string } | null;
  onClose: () => void;
  onCreated: (folder: FolderDetail) => void;
}) {
  if (!props.open) return null;
  return <NewFolderDialogInner {...props} />;
}

function NewFolderDialogInner({
  parent,
  onClose,
  onCreated,
}: {
  parent: { id: string; name: string } | null;
  onClose: () => void;
  onCreated: (folder: FolderDetail) => void;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});

  const mutation = useMutation({
    mutationFn: () =>
      createFolder({
        parent_id: parent?.id ?? null,
        name: name.trim(),
        description: description.trim() || null,
      }),
    onSuccess: (folder) => {
      void qc.invalidateQueries({ queryKey: queryKeys.documentLibrary.tree() });
      toast("Folder created");
      onCreated(folder);
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) {
      setErrors({ name: "Name is required." });
      return;
    }
    mutation.mutate();
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={parent ? `New folder in ${parent.name}` : "New top-level folder"}
      maxWidth="max-w-md"
    >
      <form onSubmit={submit} className="space-y-4">
        <Field
          label="Name"
          required
          help={
            parent
              ? "It takes the access of the folder it sits in."
              : "Only Document Managers see it until you give groups access in its settings."
          }
        >
          <ErpInput
            autoFocus
            value={name}
            maxLength={FOLDER_NAME_MAX}
            onChange={(e) => {
              setName(e.target.value);
              setErrors((prev) => clearField(prev, "name"));
            }}
          />
          <FieldMessage message={errors.name} />
        </Field>
        <Field label="Description">
          <ErpTextarea
            rows={2}
            maxLength={LONG_TEXT_MAX}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
        <FormError message={formErrorFrom(mutation.error)} />
        <Actions onCancel={onClose} pending={mutation.isPending} confirmLabel="Create folder" />
      </form>
    </Modal>
  );
}

// ── Move ─────────────────────────────────────────────────────────────────────

export function MoveDialog(props: {
  open: boolean;
  ids: string[];
  currentFolderId?: string;
  folders: FolderNode[];
  paths: Map<string, string>;
  onClose: () => void;
  onMoved: () => void;
}) {
  if (!props.open) return null;
  return <MoveDialogInner {...props} />;
}

function MoveDialogInner({
  ids,
  currentFolderId,
  folders,
  paths,
  onClose,
  onMoved,
}: {
  ids: string[];
  currentFolderId?: string;
  folders: FolderNode[];
  paths: Map<string, string>;
  onClose: () => void;
  onMoved: () => void;
}) {
  const invalidate = useInvalidateDocuments();
  const [target, setTarget] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});

  const mutation = useMutation({
    mutationFn: async (): Promise<void> => {
      if (ids.length === 1) await moveDocument(ids[0], target);
      else await bulkMove(ids, target);
    },
    onSuccess: () => {
      invalidate();
      toast(ids.length === 1 ? "Document moved" : `${plural(ids.length, "document")} moved`);
      onMoved();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  return (
    <Modal
      open
      onClose={onClose}
      title={ids.length === 1 ? "Move document" : `Move ${plural(ids.length, "document")}`}
      maxWidth="max-w-md"
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!target) setErrors({ folder_id: "Choose a folder." });
          else mutation.mutate();
        }}
        className="space-y-4"
      >
        <Field label="To folder" required help="Only folders you can upload to are listed.">
          <FolderPicker
            folders={folders}
            paths={paths}
            value={target}
            excludeId={currentFolderId}
            onChange={(v) => {
              setTarget(v);
              setErrors((prev) => clearField(prev, "folder_id"));
            }}
          />
          <FieldMessage message={errors.folder_id} />
        </Field>
        <FormError message={formErrorFrom(mutation.error)} />
        <Actions onCancel={onClose} pending={mutation.isPending} confirmLabel="Move" />
      </form>
    </Modal>
  );
}

// ── Trash ────────────────────────────────────────────────────────────────────

export function TrashDialog(props: {
  open: boolean;
  ids: string[];
  /** Shown in the title for one document. */
  name?: string;
  onClose: () => void;
  onTrashed: () => void;
}) {
  if (!props.open) return null;
  return <TrashDialogInner {...props} />;
}

function TrashDialogInner({
  ids,
  name,
  onClose,
  onTrashed,
}: {
  ids: string[];
  name?: string;
  onClose: () => void;
  onTrashed: () => void;
}) {
  const invalidate = useInvalidateDocuments();
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});

  const mutation = useMutation({
    mutationFn: async (): Promise<void> => {
      if (ids.length === 1) await trashDocument(ids[0], reason.trim());
      else await bulkTrash(ids, reason.trim());
    },
    onSuccess: () => {
      invalidate();
      toast(ids.length === 1 ? "Moved to trash" : `${plural(ids.length, "document")} moved to trash`);
      onTrashed();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  return (
    <Modal
      open
      onClose={onClose}
      title={ids.length === 1 ? `Move ${name ?? "document"} to trash?` : `Move ${plural(ids.length, "document")} to trash?`}
      maxWidth="max-w-md"
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!reason.trim()) setErrors({ reason: "Reason is required." });
          else mutation.mutate();
        }}
        className="space-y-4"
      >
        <p className="text-sm text-muted-foreground">
          A folder manager can restore it. Its files are removed for good only after its retention
          period, and every step is kept in its history.
        </p>
        <Field label="Reason" required>
          <ErpTextarea
            autoFocus
            rows={3}
            maxLength={LONG_TEXT_MAX}
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              setErrors((prev) => clearField(prev, "reason"));
            }}
          />
          <FieldMessage message={errors.reason} />
        </Field>
        <FormError message={formErrorFrom(mutation.error)} />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </Button>
          <Button type="submit" variant="destructive" disabled={mutation.isPending}>
            {mutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
            Move to trash
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ── Bulk tag ─────────────────────────────────────────────────────────────────

export function BulkTagDialog(props: {
  open: boolean;
  ids: string[];
  onClose: () => void;
  onDone: () => void;
}) {
  if (!props.open) return null;
  return <BulkTagDialogInner {...props} />;
}

function BulkTagDialogInner({
  ids,
  onClose,
  onDone,
}: {
  ids: string[];
  onClose: () => void;
  onDone: () => void;
}) {
  const invalidate = useInvalidateDocuments();
  const { data: categories = [] } = useTagCategories();
  const [add, setAdd] = useState<string[]>([]);
  const [remove, setRemove] = useState<string[]>([]);

  const mutation = useMutation({
    mutationFn: () => bulkTag(ids, add, remove),
    onSuccess: (result) => {
      invalidate();
      toast(`Tags changed on ${plural(result.count, "document")}`);
      onDone();
    },
  });

  const nothing = add.length === 0 && remove.length === 0;
  return (
    <Modal open onClose={onClose} title={`Tag ${plural(ids.length, "document")}`} maxWidth="max-w-lg">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          mutation.mutate();
        }}
        className="space-y-4"
      >
        <Field label="Add">
          <TagPicker categories={categories} value={add} onChange={setAdd} />
        </Field>
        <Field label="Remove">
          <TagPicker categories={categories} value={remove} onChange={setRemove} />
        </Field>
        <FormError message={formErrorFrom(mutation.error)} />
        <Actions
          onCancel={onClose}
          pending={mutation.isPending}
          confirmLabel="Apply"
          disabled={nothing}
          disabledReason="Choose a tag to add or remove first."
        />
      </form>
    </Modal>
  );
}

// ── Preview ──────────────────────────────────────────────────────────────────

export function PreviewDialog({
  documentId,
  version,
  onClose,
}: {
  documentId: string;
  version: DocumentVersion | null;
  onClose: () => void;
}) {
  if (!version) return null;
  return <PreviewDialogInner documentId={documentId} version={version} onClose={onClose} />;
}

function PreviewDialogInner({
  documentId,
  version,
  onClose,
}: {
  documentId: string;
  version: DocumentVersion;
  onClose: () => void;
}) {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let objectUrl: string | null = null;
    let cancelled = false;
    fetchVersion(documentId, version.id, "preview")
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
  }, [documentId, version.id]);

  const isImage = version.mime_type.startsWith("image/");
  return (
    <Modal
      open
      onClose={onClose}
      title={`${version.file_name} — version ${version.version_no}`}
      maxWidth="max-w-5xl"
    >
      {error ? (
        <FormError message={formErrorFrom(error, "Couldn't open the preview.")} />
      ) : !url ? (
        <div className="flex h-[60vh] items-center justify-center text-sm text-muted-foreground">
          <Loader2 className="mr-2 size-4 animate-spin" />
          {OFFICE_PREVIEW.has(version.mime_type) ? "Preparing a preview of this file…" : "Loading preview…"}
        </div>
      ) : isImage ? (
        // eslint-disable-next-line @next/next/no-img-element -- a blob URL, not an optimisable asset
        <img src={url} alt={version.file_name} className="mx-auto max-h-[75vh] object-contain" />
      ) : (
        // No viewer toolbar: its own download/print would hand out the preview
        // PDF unlogged; Kamilora's Download (logged) gives the original file.
        <iframe title={version.file_name} src={`${url}#toolbar=0&view=FitH`} className="h-[75vh] w-full rounded border border-border" />
      )}
    </Modal>
  );
}
