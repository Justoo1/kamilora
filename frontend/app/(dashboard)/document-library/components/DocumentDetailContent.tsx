"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  AlertCircle,
  Download,
  Eye,
  FolderInput,
  Loader2,
  Lock,
  RotateCcw,
  ShieldCheck,
  Trash2,
  Unlock,
  Upload,
  XCircle,
} from "lucide-react";

import {
  ACCESS_ACTION_LABELS,
  DOCUMENT_STATE_LABELS,
  LONG_TEXT_MAX,
  FOLDER_NAME_MAX,
  PREVIEWABLE,
  atLeast,
  downloadVersion,
  fileKind,
  formatSize,
  getAccessLog,
  getDocument,
  lockDocument,
  personName,
  purgeDocument,
  restoreDocument,
  unlockDocument,
  updateDocument,
  type DocumentDetail,
  type DocumentVersion,
} from "@/lib/document-library";
import { queryKeys } from "@/lib/query-keys";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";

import {
  ErpInput,
  ErpTextarea,
  Field,
  GhostButton,
  ListTable,
  PageHeader,
  Pager,
  PrimaryButton,
  StatusPill,
  TabRow,
  Td,
  Th,
  Tr,
  type Crumb,
} from "@/components/erp";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";

import { MoveDialog, NewVersionDialog, PreviewDialog, TrashDialog } from "./dialogs";
import {
  LockedBadge,
  TagChip,
  TagPicker,
  libraryCrumbs,
  useFolderTree,
  useTagCategories,
} from "./library-ui";

type TabKey = "details" | "versions" | "links" | "log";

export function DocumentDetailContent({ id }: { id: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const perms = useAppPermissions("document_library");
  const { state } = useAuth();
  const me = state.status === "authenticated" ? state.user.id : null;

  const query = useQuery({
    queryKey: queryKeys.documentLibrary.documents.detail(id),
    queryFn: () => getDocument(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });
  const doc = query.data;

  if (query.isLoading) {
    return <div className="p-6 text-sm text-muted-foreground">Loading…</div>;
  }
  if (isNotFound(query.error)) {
    return <RecordNotFound listHref="/document-library" listLabel="Document Library" what="document" />;
  }
  if (!doc) {
    return (
      <div className="m-6 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        <AlertCircle className="size-4 shrink-0" />
        {formErrorFrom(query.error, "Couldn't load this document.")}
      </div>
    );
  }

  return (
    <DocumentView
      key={doc.id}
      doc={doc}
      me={me}
      canPurge={perms.has("purge")}
      canSeeLog={perms.has("view_access_log") || atLeast(doc.level, "manage")}
      onChanged={(updated) => {
        if (updated) qc.setQueryData(queryKeys.documentLibrary.documents.detail(id), updated);
        void qc.invalidateQueries({ queryKey: queryKeys.documentLibrary.documents.all() });
      }}
      onGone={() => router.push(`/document-library?folder=${doc.folder_id}`)}
    />
  );
}

function DocumentView({
  doc,
  me,
  canPurge,
  canSeeLog,
  onChanged,
  onGone,
}: {
  doc: DocumentDetail;
  me: string | null;
  canPurge: boolean;
  canSeeLog: boolean;
  onChanged: (updated?: DocumentDetail) => void;
  onGone: () => void;
}) {
  const { formatDateTime } = useSettings();
  const tree = useFolderTree();
  const [tab, setTab] = useState<TabKey>("details");
  const [dialog, setDialog] = useState<"version" | "move" | "trash" | "restore" | "purge" | null>(null);
  const [preview, setPreview] = useState<DocumentVersion | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);

  const active = doc.state === "active";
  const canWrite = atLeast(doc.level, "write");
  const canManage = atLeast(doc.level, "manage");
  const lockedByOther = !!doc.locked_by && doc.locked_by.id !== me;
  const lockedByMe = !!doc.locked_by && doc.locked_by.id === me;
  const editable = active && canWrite && !lockedByOther;
  const current = doc.current_version;
  const purgeDue = doc.purgeable_at ? new Date(doc.purgeable_at) <= new Date() : false;

  const notEditableReason = !active
    ? "This document is in the trash."
    : !canWrite
      ? "You can only read this document."
      : lockedByOther
        ? `Locked by ${personName(doc.locked_by)}.`
        : undefined;

  const lockMutation = useMutation({
    mutationFn: () => (doc.locked_by ? unlockDocument(doc.id) : lockDocument(doc.id)),
    onSuccess: (updated) => {
      onChanged(updated);
      toast(updated.locked_by ? "Locked" : "Unlocked");
    },
  });
  const restoreMutation = useMutation({
    mutationFn: () => restoreDocument(doc.id),
    onSuccess: (updated) => {
      onChanged(updated);
      setDialog(null);
      toast("Restored");
    },
  });
  const purgeMutation = useMutation({
    mutationFn: () => purgeDocument(doc.id),
    onSuccess: () => {
      onChanged();
      toast("Purged");
      onGone();
    },
  });

  async function download(version: DocumentVersion) {
    setDownloadError(null);
    setDownloading(version.id);
    try {
      await downloadVersion(doc.id, version);
      onChanged();
    } catch (err) {
      setDownloadError(formErrorFrom(err, "Couldn't download that file."));
    } finally {
      setDownloading(null);
    }
  }

  const crumbs: Crumb[] = libraryCrumbs(doc.path);

  const tabs: { key: TabKey; label: string }[] = [
    { key: "details", label: "Details" },
    { key: "versions", label: `Versions (${doc.versions.length})` },
    { key: "links", label: `Used by (${doc.links.length})` },
    ...(canSeeLog ? [{ key: "log" as TabKey, label: "Access log" }] : []),
  ];

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={crumbs}
        title={doc.name}
        status={
          <span className="flex shrink-0 items-center gap-1.5">
            {!active && <StatusPill tone="warn">{DOCUMENT_STATE_LABELS[doc.state]}</StatusPill>}
            {doc.legal_hold && <StatusPill tone="info">Legal hold</StatusPill>}
            {doc.locked_by && <LockedBadge name={personName(doc.locked_by)} />}
          </span>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {current && !current.purged && (
              <>
                {PREVIEWABLE.has(current.mime_type) && (
                  <GhostButton onClick={() => setPreview(current)}>
                    <Eye className="size-3.5" /> Preview
                  </GhostButton>
                )}
                <GhostButton onClick={() => void download(current)} disabled={downloading === current.id}>
                  {downloading === current.id ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <Download className="size-3.5" />
                  )}
                  Download
                </GhostButton>
              </>
            )}
            {active && canWrite && (
              <>
                <GhostButton
                  onClick={() => lockMutation.mutate()}
                  disabled={lockMutation.isPending || (lockedByOther && !canManage)}
                  title={
                    lockedByOther && !canManage
                      ? `Locked by ${personName(doc.locked_by)}; only they or a folder manager can unlock it.`
                      : doc.locked_by
                        ? "Let others change it again"
                        : "Stop others changing it while you work on it"
                  }
                >
                  {doc.locked_by ? <Unlock className="size-3.5" /> : <Lock className="size-3.5" />}
                  {doc.locked_by ? "Unlock" : "Lock"}
                </GhostButton>
                <GhostButton
                  onClick={() => setDialog("move")}
                  disabled={lockedByOther}
                  title={lockedByOther ? notEditableReason : undefined}
                >
                  <FolderInput className="size-3.5" /> Move
                </GhostButton>
                <GhostButton
                  onClick={() => setDialog("trash")}
                  disabled={lockedByOther || doc.legal_hold}
                  title={
                    doc.legal_hold
                      ? "On legal hold: a signed record pins one of its versions."
                      : lockedByOther
                        ? notEditableReason
                        : undefined
                  }
                >
                  <Trash2 className="size-3.5" /> Trash
                </GhostButton>
                <span title={lockedByOther ? notEditableReason : undefined}>
                  <PrimaryButton onClick={() => setDialog("version")} disabled={lockedByOther}>
                    <Upload className="size-3.5" /> New version
                  </PrimaryButton>
                </span>
              </>
            )}
            {doc.state === "trashed" && (
              <>
                <span title={canManage ? undefined : "Only a manager of this folder can restore it."}>
                  <GhostButton onClick={() => setDialog("restore")} disabled={!canManage}>
                    <RotateCcw className="size-3.5" /> Restore
                  </GhostButton>
                </span>
                {canPurge && (
                  <span
                    title={
                      purgeDue
                        ? undefined
                        : doc.purgeable_at
                          ? `Its retention ends ${formatDateTime(doc.purgeable_at)}.`
                          : `${doc.retention_rule}.`
                    }
                  >
                    <GhostButton onClick={() => setDialog("purge")} disabled={!purgeDue}>
                      <XCircle className="size-3.5" /> Purge
                    </GhostButton>
                  </span>
                )}
              </>
            )}
          </div>
        }
      />
      <TabRow tabs={tabs} value={tab} onChange={setTab} />

      <div className="min-h-0 flex-1 overflow-auto">
        <div className="mx-auto flex w-full max-w-5xl flex-col gap-6 px-4 py-5 sm:px-6">
          {(downloadError || lockMutation.error) && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {downloadError ?? formErrorFrom(lockMutation.error)}
            </div>
          )}

          {tab === "details" && (
            <DetailsTab doc={doc} editable={editable} notEditableReason={notEditableReason} onSaved={onChanged} />
          )}
          {tab === "versions" && (
            <VersionsTab
              doc={doc}
              downloading={downloading}
              onDownload={(v) => void download(v)}
              onPreview={setPreview}
            />
          )}
          {tab === "links" && <LinksTab doc={doc} />}
          {tab === "log" && canSeeLog && <AccessLogTab documentId={doc.id} />}

          {/* Keyed on what changes with every action, so the trail shows the
              new entry without a reload (CB-25). */}
          <Chatter
            key={`${doc.updated_at}-${doc.versions.length}-${doc.links.length}-${doc.state}`}
            resModel="dl_document"
            resId={doc.id}
          />
        </div>
      </div>

      <NewVersionDialog
        open={dialog === "version"}
        documentId={doc.id}
        nextVersion={(doc.versions[0]?.version_no ?? 0) + 1}
        onClose={() => {
          setDialog(null);
          onChanged();
        }}
      />
      <MoveDialog
        open={dialog === "move"}
        ids={[doc.id]}
        currentFolderId={doc.folder_id}
        folders={tree.folders}
        paths={tree.paths}
        onClose={() => setDialog(null)}
        onMoved={() => {
          setDialog(null);
          onChanged();
        }}
      />
      <TrashDialog
        open={dialog === "trash"}
        ids={[doc.id]}
        name={doc.name}
        onClose={() => setDialog(null)}
        onTrashed={() => {
          setDialog(null);
          onChanged();
        }}
      />
      <ConfirmDialog
        open={dialog === "restore"}
        title={`Restore ${doc.name}?`}
        message="It goes back into its folder as it was."
        confirmLabel="Restore"
        destructive={false}
        pending={restoreMutation.isPending}
        error={restoreMutation.error ? formErrorFrom(restoreMutation.error) : null}
        onConfirm={() => restoreMutation.mutate()}
        onCancel={() => setDialog(null)}
      />
      <ConfirmDialog
        open={dialog === "purge"}
        title={`Purge ${doc.name}?`}
        message="Its files are removed for good and can't be recovered. The record of the document and its history are kept."
        confirmLabel="Purge"
        pending={purgeMutation.isPending}
        error={purgeMutation.error ? formErrorFrom(purgeMutation.error) : null}
        onConfirm={() => purgeMutation.mutate()}
        onCancel={() => setDialog(null)}
      />
      <PreviewDialog
        documentId={doc.id}
        version={preview}
        onClose={() => {
          setPreview(null);
          onChanged();
        }}
      />
      {lockedByMe && <span className="sr-only">You hold the lock on this document.</span>}
    </div>
  );
}

// ── Details ──────────────────────────────────────────────────────────────────

function InfoRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[9rem_1fr] gap-3 py-1.5 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words text-foreground">{children}</dd>
    </div>
  );
}

function DetailsTab({
  doc,
  editable,
  notEditableReason,
  onSaved,
}: {
  doc: DocumentDetail;
  editable: boolean;
  notEditableReason?: string;
  onSaved: (updated: DocumentDetail) => void;
}) {
  const { formatDateTime } = useSettings();
  const { data: categories = [] } = useTagCategories();
  const initialTags = doc.tags.map((t) => t.id);
  const [name, setName] = useState(doc.name);
  const [description, setDescription] = useState(doc.description ?? "");
  const [tagIds, setTagIds] = useState<string[]>(initialTags);
  const [errors, setErrors] = useState<FieldErrors>({});

  const dirty =
    name !== doc.name ||
    description !== (doc.description ?? "") ||
    [...tagIds].sort().join() !== [...initialTags].sort().join();
  const { guard, dialog } = useUnsavedChanges(dirty);

  const mutation = useMutation({
    mutationFn: () =>
      updateDocument(doc.id, {
        name: name.trim(),
        description: description.trim() || null,
        tag_ids: tagIds,
      }),
    onSuccess: (updated) => {
      setErrors({});
      setName(updated.name);
      setDescription(updated.description ?? "");
      setTagIds(updated.tags.map((t) => t.id));
      onSaved(updated);
      toast("Saved");
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  function discard() {
    setName(doc.name);
    setDescription(doc.description ?? "");
    setTagIds(initialTags);
    setErrors({});
  }

  const current = doc.current_version;
  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
      <form
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!name.trim()) {
            setErrors({ name: "Name is required." });
            return;
          }
          mutation.mutate();
        }}
      >
        {!editable && notEditableReason && (
          <p className="text-[13px] text-muted-foreground">{notEditableReason}</p>
        )}
        <Field label="Name" required>
          <ErpInput
            value={name}
            disabled={!editable}
            maxLength={FOLDER_NAME_MAX}
            onChange={(e) => {
              setName(e.target.value);
              setErrors((prev) => clearField(prev, "name"));
            }}
          />
          {errors.name && <p className="text-[13px] text-destructive">{errors.name}</p>}
        </Field>
        <Field label="Description">
          <ErpTextarea
            rows={3}
            value={description}
            disabled={!editable}
            maxLength={LONG_TEXT_MAX}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
        <Field label="Tags">
          {editable ? (
            <TagPicker categories={categories} value={tagIds} onChange={setTagIds} />
          ) : doc.tags.length ? (
            <span className="flex flex-wrap gap-1">
              {doc.tags.map((t) => (
                <TagChip key={t.id} tag={t} />
              ))}
            </span>
          ) : (
            <span className="text-sm text-muted-foreground">—</span>
          )}
        </Field>
        {formErrorFrom(mutation.error) && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {formErrorFrom(mutation.error)}
          </div>
        )}
        {editable && (
          <div className="flex gap-2">
            <span title={dirty ? undefined : "Nothing has changed yet."}>
              <PrimaryButton type="submit" disabled={!dirty || mutation.isPending}>
                {mutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
                Save
              </PrimaryButton>
            </span>
            {dirty && <GhostButton onClick={() => guard(discard)}>Discard</GhostButton>}
          </div>
        )}
        {dialog}
      </form>

      <dl className="rounded-lg border border-border bg-card px-4 py-3">
        <InfoRow label="Folder">
          {doc.path.length ? doc.path.map((f) => f.name).join(" / ") : doc.folder_name}
        </InfoRow>
        <InfoRow label="Owner">{personName(doc.owner)}</InfoRow>
        <InfoRow label="Your access">{doc.level === "read" ? "Read" : doc.level === "write" ? "Write" : "Manage"}</InfoRow>
        {current && (
          <>
            <InfoRow label="Current file">
              <span className="block truncate" title={current.file_name}>
                {current.file_name}
              </span>
            </InfoRow>
            <InfoRow label="Type / size">
              {fileKind(current.mime_type)} · {formatSize(current.size_bytes)}
            </InfoRow>
            <InfoRow label="Version">{current.version_no}</InfoRow>
            <InfoRow label="SHA-256">
              <span className="font-mono text-[11px] break-all text-muted-foreground">{current.checksum_sha256}</span>
            </InfoRow>
          </>
        )}
        <InfoRow label="Created">{doc.created_at ? formatDateTime(doc.created_at) : "—"}</InfoRow>
        <InfoRow label="Retention">
          {doc.study_related ? (
            <span className="inline-flex items-start gap-1">
              <ShieldCheck className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" /> {doc.retention_rule}
            </span>
          ) : (
            doc.retention_rule
          )}
        </InfoRow>
        {doc.state === "trashed" && (
          <>
            <InfoRow label="Trashed">
              {doc.trashed_at ? formatDateTime(doc.trashed_at) : "—"} by {personName(doc.trashed_by)}
            </InfoRow>
            <InfoRow label="Reason">{doc.trash_reason ?? "—"}</InfoRow>
            <InfoRow label="Purgeable">
              {doc.purgeable_at ? formatDateTime(doc.purgeable_at) : "Not yet known — see Retention above"}
            </InfoRow>
          </>
        )}
      </dl>
    </div>
  );
}

// ── Versions ─────────────────────────────────────────────────────────────────

function VersionsTab({
  doc,
  downloading,
  onDownload,
  onPreview,
}: {
  doc: DocumentDetail;
  downloading: string | null;
  onDownload: (v: DocumentVersion) => void;
  onPreview: (v: DocumentVersion) => void;
}) {
  const { formatDateTime } = useSettings();
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <ListTable
        head={
          <>
            <Th align="right">Version</Th>
            <Th>File</Th>
            <Th align="right">Size</Th>
            <Th>Change note</Th>
            <Th>Uploaded by</Th>
            <Th>Uploaded</Th>
            <Th className="w-24" />
          </>
        }
      >
        {doc.versions.map((v) => (
          <Tr key={v.id} highlight={v.id === doc.current_version?.id}>
            <Td align="right" className="tabular-nums">
              {v.version_no}
            </Td>
            <Td className="max-w-[14rem]">
              <span className="block truncate" title={v.file_name}>
                {v.file_name}
              </span>
            </Td>
            <Td align="right" className="whitespace-nowrap tabular-nums text-muted-foreground">
              {formatSize(v.size_bytes)}
            </Td>
            <Td className="max-w-[18rem]">
              <span className="block truncate" title={v.change_note ?? ""}>
                {v.change_note ?? (v.version_no === 1 ? "First version" : "—")}
              </span>
            </Td>
            <Td>{personName(v.uploaded_by)}</Td>
            <Td className="whitespace-nowrap text-muted-foreground">{formatDateTime(v.uploaded_at)}</Td>
            <Td>
              {v.purged ? (
                <span className="text-xs text-muted-foreground">Purged</span>
              ) : (
                <span className="flex justify-end gap-1">
                  {PREVIEWABLE.has(v.mime_type) && (
                    <button
                      type="button"
                      aria-label={`Preview version ${v.version_no}`}
                      title={`Preview version ${v.version_no}`}
                      onClick={() => onPreview(v)}
                      className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <Eye className="size-4" />
                    </button>
                  )}
                  <button
                    type="button"
                    aria-label={`Download version ${v.version_no}`}
                    title={`Download version ${v.version_no}`}
                    disabled={downloading === v.id}
                    onClick={() => onDownload(v)}
                    className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
                  >
                    {downloading === v.id ? <Loader2 className="size-4 animate-spin" /> : <Download className="size-4" />}
                  </button>
                </span>
              )}
            </Td>
          </Tr>
        ))}
      </ListTable>
    </div>
  );
}

// ── Used by ──────────────────────────────────────────────────────────────────

function LinksTab({ doc }: { doc: DocumentDetail }) {
  const { formatDateTime } = useSettings();
  if (doc.links.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        Not linked to any record yet. Records link documents from their own &quot;Linked documents&quot; panel.
      </p>
    );
  }
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <ListTable
        head={
          <>
            <Th>Record type</Th>
            <Th>Record</Th>
            <Th>Version shown</Th>
            <Th>Linked by</Th>
            <Th>Linked</Th>
          </>
        }
      >
        {doc.links.map((link) => (
          <Tr key={link.id}>
            <Td>{link.res_label}</Td>
            <Td className="max-w-[16rem]">
              <span className="block truncate" title={link.res_name ?? ""}>
                {link.res_name ?? "—"}
              </span>
            </Td>
            <Td>{link.pinned_version_no ? `Version ${link.pinned_version_no} (pinned at signature)` : "Latest"}</Td>
            <Td>{personName(link.linked_by)}</Td>
            <Td className="whitespace-nowrap text-muted-foreground">{formatDateTime(link.linked_at)}</Td>
          </Tr>
        ))}
      </ListTable>
    </div>
  );
}

// ── Access log ───────────────────────────────────────────────────────────────

function AccessLogTab({ documentId }: { documentId: string }) {
  const { formatDateTime } = useSettings();
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: queryKeys.documentLibrary.documents.accessLog(documentId, page),
    queryFn: () => getAccessLog(documentId, page),
  });
  const rows = query.data?.items ?? [];
  if (query.error) {
    return (
      <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        <AlertCircle className="size-4 shrink-0" /> {formErrorFrom(query.error, "Couldn't load the access log.")}
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-2">
      <div className="overflow-x-auto rounded-lg border border-border">
        <ListTable
          head={
            <>
              <Th>When</Th>
              <Th>Who</Th>
              <Th>Action</Th>
              <Th align="right">Version</Th>
              <Th>Opened from</Th>
              <Th>IP address</Th>
            </>
          }
        >
          {query.isLoading ? (
            <Tr>
              <Td colSpan={6} className="text-muted-foreground">
                Loading…
              </Td>
            </Tr>
          ) : rows.length === 0 ? (
            <Tr>
              <Td colSpan={6} className="text-muted-foreground">
                Nobody has downloaded or previewed it yet.
              </Td>
            </Tr>
          ) : (
            rows.map((r) => (
              <Tr key={r.id}>
                <Td className="whitespace-nowrap">{formatDateTime(r.occurred_at)}</Td>
                <Td>{personName(r.user)}</Td>
                <Td>{ACCESS_ACTION_LABELS[r.action] ?? r.action}</Td>
                <Td align="right" className="tabular-nums">
                  {r.version_no}
                </Td>
                <Td className="max-w-[14rem] text-muted-foreground">
                  <span className="block truncate" title={r.via_label ?? "The library"}>
                    {r.via_label ?? "The library"}
                  </span>
                </Td>
                <Td className="font-mono text-xs text-muted-foreground">{r.ip_address ?? "—"}</Td>
              </Tr>
            ))
          )}
        </ListTable>
      </div>
      {(query.data?.pages ?? 1) > 1 && (
        <div className="flex items-center justify-between">
          <Pager
            page={page}
            pages={query.data?.pages ?? 1}
            size={query.data?.size ?? 25}
            total={query.data?.total ?? 0}
            onPage={setPage}
            busy={query.isFetching}
            noun="entries"
          />
        </div>
      )}
    </div>
  );
}
