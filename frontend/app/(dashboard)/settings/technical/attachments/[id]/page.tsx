"use client";

/**
 * Settings → Technical → Attachments → form view.
 *
 * Every column on the row (`GET /attachments/admin/{id}`, platform-admin
 * only) — read-only: an attachment is never edited in place, only uploaded
 * or removed, so this is a detail view rather than an editable form.
 */

import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Loader2, Trash2 } from "lucide-react";

import { Field, FormSection, GhostButton, PageHeader, PrimaryButton } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { isNotFound } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import {
  attachmentErrorMessage,
  deleteAttachment,
  downloadAttachment,
  fetchAttachmentDetail,
  formatAttachmentSize,
} from "@/lib/attachments";

/** Read-only value, same visual language as an input: label above, a
 *  borderless filled block below. */
function ReadField({
  label,
  children,
  mono,
}: {
  label: string;
  children: React.ReactNode;
  mono?: boolean;
}) {
  return (
    <Field label={label}>
      <div
        className={`flex min-h-9 w-full items-center truncate rounded-md bg-muted/70 px-3 text-sm text-foreground ${mono ? "font-mono text-xs" : ""}`}
        title={typeof children === "string" ? children : undefined}
      >
        {children}
      </div>
    </Field>
  );
}

export default function AttachmentDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { state } = useAuth();
  const { formatDateTime } = useSettings();
  const qc = useQueryClient();

  const isAdmin = state.status === "authenticated" && state.user.is_admin;

  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.attachments.adminDetail(id),
    queryFn: () => fetchAttachmentDetail(id),
    enabled: isAdmin,
    retry: (failureCount, err) => !isNotFound(err) && failureCount < 2,
  });

  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  async function handleDownload() {
    if (!data) return;
    setDownloadError(null);
    setDownloading(true);
    try {
      const blob = await downloadAttachment(data.id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = data.file_name;
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      setDownloadError(attachmentErrorMessage(err, "download that file"));
    } finally {
      setDownloading(false);
    }
  }

  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<unknown>(null);
  async function confirmDelete() {
    if (!data) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteAttachment(data.id);
      toast("File removed");
      qc.invalidateQueries({ queryKey: ["attachments", "admin"] });
      router.replace("/settings/technical/attachments");
    } catch (err) {
      setDeleteError(err);
    } finally {
      setDeleting(false);
    }
  }

  if (state.status === "loading" || state.status !== "authenticated" || !isAdmin) {
    return null;
  }

  if (isNotFound(error)) {
    return (
      <RecordNotFound
        listHref="/settings/technical/attachments"
        listLabel="Attachments"
        what="attachment"
      />
    );
  }

  return (
    <div className="flex flex-col h-full">
      <PageHeader
        title={data?.file_name ?? "Attachment"}
        crumbs={[
          { label: "Settings", href: "/settings" },
          { label: "Attachments", href: "/settings/technical/attachments" },
        ]}
        actions={
          data && (
            <>
              <GhostButton onClick={() => void handleDownload()} disabled={downloading}>
                {downloading ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Download className="size-3.5" />
                )}
                Download
              </GhostButton>
              <PrimaryButton onClick={() => setConfirmOpen(true)}>
                <Trash2 className="size-3.5" />
                Remove
              </PrimaryButton>
            </>
          )
        }
      />

      <div className="flex-1 overflow-auto">
        {isLoading ? (
          <div className="flex items-center justify-center py-20 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        ) : error ? (
          <div className="py-10 text-center text-sm text-destructive">
            {attachmentErrorMessage(error)}
          </div>
        ) : data ? (
          <>
            {downloadError && (
              <div className="px-6 pt-4 text-sm text-destructive lg:pl-[12%] xl:pl-[16%]">
                {downloadError}
              </div>
            )}
            <FormSection heading="File">
              <ReadField label="File name">{data.file_name}</ReadField>
              <ReadField label="MIME type" mono>
                {data.mime_type}
              </ReadField>
              <ReadField label="Size">
                {formatAttachmentSize(data.size_bytes)} ({data.size_bytes.toLocaleString()} bytes)
              </ReadField>
              <ReadField label="Uploaded by">
                {data.uploaded_by?.full_name || data.uploaded_by?.email || "System"}
              </ReadField>
              <ReadField label="Uploaded at">{formatDateTime(data.created_at)}</ReadField>
              <ReadField label="Last updated">{formatDateTime(data.updated_at)}</ReadField>
            </FormSection>

            <FormSection heading="Attached record">
              <ReadField label="Record title">
                {data.res_name ?? <span className="italic text-muted-foreground">Untitled</span>}
              </ReadField>
              <ReadField label="Record type (res_model)" mono>
                {data.res_model}
              </ReadField>
              <ReadField label="Record id (res_id)" mono>
                {data.res_id}
              </ReadField>
            </FormSection>

            <FormSection heading="Storage">
              <ReadField label="Attachment id" mono>
                {data.id}
              </ReadField>
              <ReadField label="Storage backend">{data.storage_backend}</ReadField>
              <ReadField label="Storage key" mono>
                {data.storage_key}
              </ReadField>
              <ReadField label="Checksum (SHA-256)" mono>
                {data.checksum_sha256}
              </ReadField>
            </FormSection>
          </>
        ) : null}
      </div>

      <ConfirmDialog
        open={confirmOpen}
        title="Remove attachment"
        message={
          data ? (
            <>
              Remove <span className="font-medium text-foreground">{data.file_name}</span> from{" "}
              {data.res_name ?? data.res_model}? This can&apos;t be undone.
            </>
          ) : (
            ""
          )
        }
        confirmLabel="Remove"
        destructive
        pending={deleting}
        error={deleteError}
        onConfirm={() => void confirmDelete()}
        onCancel={() => setConfirmOpen(false)}
      />
    </div>
  );
}
