"use client";

/**
 * Study documents.
 *
 * The point of the screen is that uploading a replacement **supersedes** the
 * previous version rather than overwriting it. In a GLP setting the superseded
 * copy is part of the record — "what did the protocol say in March" has to have
 * an answer — so the history is one click away and the old file still
 * downloads.
 *
 * Only current versions are listed by default. Showing five protocols side by
 * side is how somebody opens the wrong one.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Download,
  FileText,
  History,
  Trash2,
  Upload,
} from "lucide-react";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  deleteAttachment,
  downloadAttachment,
  fetchAttachmentHistory,
  fetchAttachments,
  formatMoney,
  reviewAttachment,
  uploadAttachment,
  type Study,
  type StudyAttachment,
} from "@/lib/study-radar";
import { useAppPermissions } from "@/lib/use-app-permissions";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/** The document kinds a study normally carries. Codes, not display names. */
const DOCUMENT_TYPES = [
  { code: "protocol", label: "Protocol" },
  { code: "report", label: "Report" },
  { code: "costing", label: "Costing / quotation" },
  { code: "amendment", label: "Amendment" },
  { code: "correspondence", label: "Correspondence" },
  { code: "other", label: "Other" },
];

function typeLabel(code: string): string {
  return DOCUMENT_TYPES.find((t) => t.code === code)?.label ?? code;
}

function ErrorBox({ error }: { error: unknown }) {
  if (error == null) return null;
  return (
    <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{messageFor(error)}</span>
    </div>
  );
}

function UploadDialog({
  existingTypes,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  existingTypes: Set<string>;
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (data: {
    file: File;
    document_type_code: string;
    name?: string;
  }) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [typeCode, setTypeCode] = useState("protocol");
  const [name, setName] = useState("");

  const willSupersede = existingTypes.has(typeCode);
  const ready = file !== null;

  return (
    <Modal open onClose={onCancel} title="Upload a document" maxWidth="max-w-lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ready || pending || !file) return;
          onSubmit({
            file,
            document_type_code: typeCode,
            name: name.trim() || undefined,
          });
        }}
      >
        <div className="space-y-1.5">
          <label
            htmlFor="sr-doc-type"
            className="text-xs font-medium text-muted-foreground"
          >
            Document type <span className="text-destructive">*</span>
          </label>
          <select
            id="sr-doc-type"
            value={typeCode}
            onChange={(e) => setTypeCode(e.target.value)}
            className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
          >
            {DOCUMENT_TYPES.map((type) => (
              <option key={type.code} value={type.code}>
                {type.label}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="sr-doc-file"
            className="text-xs font-medium text-muted-foreground"
          >
            File <span className="text-destructive">*</span>
          </label>
          <Input
            id="sr-doc-file"
            type="file"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="h-9"
          />
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="sr-doc-name"
            className="text-xs font-medium text-muted-foreground"
          >
            Name
          </label>
          <Input
            id="sr-doc-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Defaults to the filename"
            className="h-9"
          />
        </div>

        {/* Said before the upload, not after: somebody expecting to add a
            second protocol should know this replaces the current one. */}
        {willSupersede && (
          <div className="rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm text-amber-700 dark:text-amber-300">
            This becomes the current {typeLabel(typeCode).toLowerCase()}. The
            version it replaces is kept and stays downloadable — it simply stops
            being the current one.
          </div>
        )}

        <ErrorBox error={error} />

        <div className="flex justify-end gap-2 pt-2">
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={pending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={!ready || pending}>
            {pending ? "Uploading…" : willSupersede ? "Upload new version" : "Upload"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function HistoryDialog({
  attachment,
  onClose,
  onDownload,
}: {
  attachment: StudyAttachment;
  onClose: () => void;
  onDownload: (row: StudyAttachment) => void;
}) {
  const { data: versions = [], isLoading } = useQuery({
    queryKey: queryKeys.studyRadar.attachmentHistory(attachment.id),
    queryFn: () => fetchAttachmentHistory(attachment.id),
  });

  return (
    <Modal
      open
      onClose={onClose}
      title={`${typeLabel(attachment.document_type_code)} history`}
      maxWidth="max-w-lg"
    >
      <div className="space-y-3">
        <p className="text-sm text-muted-foreground">
          Every version is kept. Superseded ones still download — being able to
          read what the document used to say is why they are here.
        </p>

        {isLoading ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : (
          <ul className="space-y-2">
            {versions.map((version) => (
              <li
                key={version.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border px-3 py-2"
              >
                <div className="min-w-0">
                  <p className="text-sm text-foreground">
                    v{version.version_no} — {version.name}
                    {version.is_current && (
                      <span className="ml-2 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-700 dark:text-emerald-400">
                        current
                      </span>
                    )}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {formatBytes(version.size_bytes)}
                    {version.created_at &&
                      ` · ${new Date(version.created_at).toLocaleString()}`}
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => onDownload(version)}
                >
                  <Download className="mr-1 h-3 w-3" />
                  Download
                </Button>
              </li>
            ))}
          </ul>
        )}

        <div className="flex justify-end pt-2">
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function ReviewDialog({
  attachment,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  attachment: StudyAttachment;
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (data: {
    outcome_of_review: string;
    costing_value: string | null;
  }) => void;
}) {
  const [outcome, setOutcome] = useState(attachment.outcome_of_review ?? "");
  const [value, setValue] = useState(attachment.costing_value ?? "");

  return (
    <Modal open onClose={onCancel} title="Record a costing review" maxWidth="max-w-md">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (pending || !outcome.trim()) return;
          onSubmit({
            outcome_of_review: outcome.trim(),
            costing_value: value.trim() || null,
          });
        }}
      >
        <div className="space-y-1.5">
          <label
            htmlFor="sr-review-outcome"
            className="text-xs font-medium text-muted-foreground"
          >
            Outcome <span className="text-destructive">*</span>
          </label>
          <textarea
            id="sr-review-outcome"
            value={outcome}
            onChange={(e) => setOutcome(e.target.value)}
            rows={3}
            autoFocus
            className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
          />
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="sr-review-value"
            className="text-xs font-medium text-muted-foreground"
          >
            Costing value
          </label>
          <DecimalInput
            id="sr-review-value"
            value={value}
            onChange={setValue}
            decimalPlaces={2}
            placeholder="0.00"
            className="h-9"
          />
          <p className="text-xs text-muted-foreground">
            Your name and today&apos;s date are recorded with the review — a
            review with no reviewer is a claim nobody made.
          </p>
        </div>

        <ErrorBox error={error} />

        <div className="flex justify-end gap-2 pt-2">
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={pending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={!outcome.trim() || pending}>
            {pending ? "Saving…" : "Record review"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

type Dialog =
  | { kind: "upload" }
  | { kind: "history"; attachment: StudyAttachment }
  | { kind: "review"; attachment: StudyAttachment }
  | null;

export function AttachmentsPanel({ study }: { study: Study }) {
  const queryClient = useQueryClient();
  const permissions = useAppPermissions("study_radar");
  const [dialog, setDialog] = useState<Dialog>(null);
  const [banner, setBanner] = useState<string | null>(null);

  const { data: attachments = [], isLoading } = useQuery({
    queryKey: queryKeys.studyRadar.attachments(study.id, {}),
    queryFn: () => fetchAttachments(study.id),
  });

  function invalidate() {
    queryClient.invalidateQueries({
      queryKey: queryKeys.studyRadar.attachments(study.id, {}),
    });
  }

  const upload = useMutation({
    mutationFn: (data: Parameters<typeof uploadAttachment>[1]) =>
      uploadAttachment(study.id, data),
    onSuccess: (created) => {
      setDialog(null);
      setBanner(
        created.version_no > 1
          ? `Uploaded as version ${created.version_no}; version ${created.version_no - 1} is kept.`
          : "Uploaded.",
      );
      invalidate();
    },
  });

  const review = useMutation({
    mutationFn: ({
      attachment,
      data,
    }: {
      attachment: StudyAttachment;
      data: { outcome_of_review: string; costing_value: string | null };
    }) => reviewAttachment(attachment.id, data),
    onSuccess: () => {
      setDialog(null);
      invalidate();
    },
  });

  const remove = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) =>
      deleteAttachment(id, reason),
    onSuccess: invalidate,
    onError: (err) => setBanner(messageFor(err)),
  });

  const download = useMutation({
    mutationFn: async (attachment: StudyAttachment) => {
      const blob = await downloadAttachment(attachment.id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = attachment.name;
      anchor.click();
      URL.revokeObjectURL(url);
    },
    onError: (err) => setBanner(messageFor(err)),
  });

  const canManage = permissions.has("manage_attachments");
  const canCost = permissions.has("manage_costing");
  const existingTypes = new Set(attachments.map((a) => a.document_type_code));

  return (
    <div className="space-y-4 p-6">
      {banner && (
        <div className="flex items-start justify-between gap-3 rounded-md border border-border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
          <span>{banner}</span>
          <button
            type="button"
            onClick={() => setBanner(null)}
            className="text-xs underline"
          >
            Dismiss
          </button>
        </div>
      )}

      <PermissionGate appId="study_radar" action="manage_attachments">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="outline"
            onClick={() => setDialog({ kind: "upload" })}
          >
            <Upload className="mr-1.5 h-3.5 w-3.5" />
            Upload a document
          </Button>
          <span className="text-xs text-muted-foreground">
            Uploading the same type again adds a version; it does not replace
            what is there.
          </span>
        </div>
      </PermissionGate>

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading documents…</p>
      ) : attachments.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-1 py-16 text-center">
          <FileText className="mb-1 h-6 w-6 text-muted-foreground" />
          <p className="text-sm text-foreground">No documents yet</p>
          <p className="text-xs text-muted-foreground">
            Protocols, reports and costings live here, with every version kept.
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full">
            <thead className="bg-muted/40">
              <tr className="border-b border-border">
                {["Type", "Name", "Version", "Size", "Review", ""].map((h, i) => (
                  <th
                    key={h || `spacer-${i}`}
                    scope="col"
                    className="px-3 py-2 text-left text-xs font-semibold text-muted-foreground"
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {attachments.map((attachment) => (
                <tr
                  key={attachment.id}
                  className="border-b border-border align-top last:border-0"
                >
                  <td className="px-3 py-2 text-sm text-muted-foreground">
                    {typeLabel(attachment.document_type_code)}
                  </td>
                  <td className="px-3 py-2 text-sm text-foreground">
                    {attachment.name}
                  </td>
                  <td className="px-3 py-2 text-sm tabular-nums text-muted-foreground">
                    v{attachment.version_no}
                  </td>
                  <td className="px-3 py-2 text-sm tabular-nums text-muted-foreground">
                    {formatBytes(attachment.size_bytes)}
                  </td>
                  <td className="px-3 py-2 text-sm">
                    {attachment.is_reviewed ? (
                      <span className="text-emerald-600 dark:text-emerald-400">
                        {attachment.costing_value
                          ? formatMoney(attachment.costing_value)
                          : "Reviewed"}
                      </span>
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap justify-end gap-1.5">
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={download.isPending}
                        onClick={() => download.mutate(attachment)}
                      >
                        <Download className="mr-1 h-3 w-3" />
                        Download
                      </Button>
                      {attachment.version_no > 1 && (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() =>
                            setDialog({ kind: "history", attachment })
                          }
                        >
                          <History className="mr-1 h-3 w-3" />
                          History
                        </Button>
                      )}
                      {canCost && !attachment.is_reviewed && (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() =>
                            setDialog({ kind: "review", attachment })
                          }
                        >
                          Review
                        </Button>
                      )}
                      {canManage && !attachment.is_reviewed && (
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={remove.isPending}
                          onClick={() =>
                            remove.mutate({
                              id: attachment.id,
                              reason: "No reason provided.",
                            })
                          }
                        >
                          <Trash2 className="h-3 w-3 text-destructive" />
                          <span className="sr-only">Delete document</span>
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {dialog?.kind === "upload" && (
        <UploadDialog
          existingTypes={existingTypes}
          pending={upload.isPending}
          error={upload.error}
          onCancel={() => {
            upload.reset();
            setDialog(null);
          }}
          onSubmit={(data) => upload.mutate(data)}
        />
      )}

      {dialog?.kind === "history" && (
        <HistoryDialog
          key={dialog.attachment.id}
          attachment={dialog.attachment}
          onClose={() => setDialog(null)}
          onDownload={(row) => download.mutate(row)}
        />
      )}

      {dialog?.kind === "review" && (
        <ReviewDialog
          key={dialog.attachment.id}
          attachment={dialog.attachment}
          pending={review.isPending}
          error={review.error}
          onCancel={() => {
            review.reset();
            setDialog(null);
          }}
          onSubmit={(data) =>
            review.mutate({ attachment: dialog.attachment, data })
          }
        />
      )}
    </div>
  );
}
