"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Loader2, RotateCcw } from "lucide-react";

import { useSettings } from "@/context/settings-context";
import {
  type Attachment,
  type AttachmentVersion,
  type ChangeBlock,
  fetchAttachmentVersions,
  fetchVersionChanges,
  restoreAttachmentVersion,
} from "@/lib/synapse";
import { queryKeys } from "@/lib/query-keys";
import { formErrorFrom } from "@/lib/api-errors";

import { Modal } from "@/components/shared/Modal";

const versionName = (no: number) => (no === 0 ? "Original" : `Version ${no}`);

/** Who made a version, in a few words. */
function madeBy(version: AttachmentVersion): string {
  const names = version.editors.map((e) => e.full_name).join(", ") || "Former member";
  if (version.version_no === 0) return `Uploaded by ${names}`;
  if (version.restored_from != null) {
    return `${versionName(version.restored_from)} restored by ${names}`;
  }
  return names;
}

/** The text one version removed (struck through) and added. */
function Changes({ blocks }: { blocks: ChangeBlock[] }) {
  return (
    <ul className="space-y-2">
      {blocks.map((block, i) => (
        <li key={i} className="rounded-lg border border-border px-3 py-2">
          {block.label && (
            <div className="mb-1 text-xs font-medium text-muted-foreground">{block.label}</div>
          )}
          <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-foreground">
            {block.parts.map((part, j) =>
              part.op === "removed" ? (
                <del
                  key={j}
                  className="rounded-sm bg-red-500/10 text-red-700 line-through dark:text-red-400"
                >
                  {part.text}
                </del>
              ) : part.op === "added" ? (
                <ins
                  key={j}
                  className="rounded-sm bg-emerald-500/10 text-emerald-700 no-underline dark:text-emerald-400"
                >
                  {part.text}
                </ins>
              ) : (
                <span key={j}>{part.text}</span>
              ),
            )}
          </p>
        </li>
      ))}
    </ul>
  );
}

/** Every saved copy of a Word or Excel attachment: who made it, what it
 *  changed from the one before, and a way to bring an earlier one back.
 *  Restoring adds a version; none is removed. */
export function AttachmentVersions({
  attachment,
  onClose,
}: {
  attachment: Attachment;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const { formatDateTime } = useSettings();
  const [picked, setPicked] = useState<number | null>(null);
  const [confirming, setConfirming] = useState(false);

  const history = useQuery({
    queryKey: queryKeys.synapse.versions(attachment.id),
    queryFn: () => fetchAttachmentVersions(attachment.id),
  });
  const versions = history.data?.versions ?? [];
  const selected = versions.find((v) => v.version_no === picked) ?? versions[0] ?? null;
  const selectedNo = selected?.version_no ?? 0;

  const changes = useQuery({
    queryKey: queryKeys.synapse.versionChanges(attachment.id, selectedNo),
    queryFn: () => fetchVersionChanges(attachment.id, selectedNo),
    enabled: selectedNo > 0,
    retry: false,
  });

  const restore = useMutation({
    mutationFn: (versionNo: number) => restoreAttachmentVersion(attachment.id, versionNo),
    onSuccess: (data) => {
      qc.setQueryData(queryKeys.synapse.versions(attachment.id), data);
      // The channel shows the size of the newest copy.
      qc.invalidateQueries({ queryKey: ["synapse", "files"] });
      setPicked(null);
      setConfirming(false);
    },
  });

  const pick = (versionNo: number) => {
    setPicked(versionNo);
    setConfirming(false);
    restore.reset();
  };

  const canRestore = !!history.data?.can_restore && !!selected && !selected.is_current;
  const loadError = history.error ? formErrorFrom(history.error, "Couldn't load the versions.") : null;
  const restoreError = restore.error ? formErrorFrom(restore.error, "Couldn't restore.") : null;
  const hidden = changes.data ? changes.data.total - changes.data.blocks.length : 0;

  return (
    <Modal open onClose={onClose} title={`Versions · ${attachment.file_name}`} maxWidth="max-w-4xl">
      {history.isLoading ? (
        <div className="flex h-40 items-center justify-center text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : loadError || !selected ? (
        <p className="flex items-center gap-2 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {loadError ?? "Couldn't load the versions."}
        </p>
      ) : (
        <div className="flex flex-col gap-4 md:flex-row md:gap-0">
          <ul className="shrink-0 space-y-1 md:w-64 md:border-r md:border-border md:pr-4">
            {versions.map((v) => (
              <li key={v.version_no}>
                <button
                  type="button"
                  onClick={() => pick(v.version_no)}
                  aria-current={v.version_no === selectedNo}
                  className={`w-full rounded-lg px-3 py-2 text-left ${
                    v.version_no === selectedNo ? "bg-muted" : "hover:bg-muted/60"
                  }`}
                >
                  <span className="flex items-center gap-2 text-sm font-medium text-foreground">
                    {versionName(v.version_no)}
                    {v.is_current && (
                      <span className="rounded-full bg-primary/10 px-2 py-0.5 text-[10px] font-medium text-primary">
                        Current
                      </span>
                    )}
                  </span>
                  <span className="block text-xs text-muted-foreground">
                    {v.saved_at ? formatDateTime(v.saved_at) : ""}
                  </span>
                  <span className="block truncate text-xs text-muted-foreground" title={madeBy(v)}>
                    {madeBy(v)}
                  </span>
                </button>
              </li>
            ))}
          </ul>

          <div className="min-w-0 flex-1 md:pl-4">
            <div className="mb-3 flex min-h-8 flex-wrap items-center gap-2">
              <h3 className="mr-auto text-sm font-medium text-foreground">
                {selectedNo === 0
                  ? "Original"
                  : `${versionName(selectedNo)}, changes since ${versionName(selectedNo - 1).toLowerCase()}`}
              </h3>
              {canRestore && !confirming && (
                <button
                  type="button"
                  onClick={() => setConfirming(true)}
                  className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-xs font-medium hover:bg-muted"
                >
                  <RotateCcw className="size-3.5" /> Restore
                </button>
              )}
              {canRestore && confirming && (
                <>
                  <span className="text-xs text-muted-foreground">
                    Make {versionName(selectedNo).toLowerCase()} the current one?
                  </span>
                  <button
                    type="button"
                    onClick={() => restore.mutate(selectedNo)}
                    disabled={restore.isPending}
                    className="flex items-center gap-1.5 rounded-lg bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
                  >
                    {restore.isPending && <Loader2 className="size-3.5 animate-spin" />} Restore
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirming(false)}
                    disabled={restore.isPending}
                    className="rounded-lg border border-border px-2.5 py-1 text-xs font-medium hover:bg-muted"
                  >
                    Cancel
                  </button>
                </>
              )}
            </div>

            {restoreError && (
              <p className="mb-3 flex items-center gap-2 text-sm text-destructive">
                <AlertCircle className="size-4 shrink-0" /> {restoreError}
              </p>
            )}

            {selectedNo === 0 ? (
              <p className="text-sm text-muted-foreground">The file as it was uploaded.</p>
            ) : changes.isLoading ? (
              <div className="flex h-24 items-center justify-center text-muted-foreground">
                <Loader2 className="size-5 animate-spin" />
              </div>
            ) : changes.error || !changes.data ? (
              <p className="flex items-center gap-2 text-sm text-destructive">
                <AlertCircle className="size-4 shrink-0" />
                {formErrorFrom(changes.error, "Couldn't load the changes.") ?? "Couldn't load the changes."}
              </p>
            ) : changes.data.total === 0 ? (
              <p className="text-sm text-muted-foreground">No text was changed.</p>
            ) : (
              <>
                <Changes blocks={changes.data.blocks} />
                {hidden > 0 && (
                  <p className="mt-3 text-xs text-muted-foreground">
                    {hidden} more {hidden === 1 ? "change" : "changes"} not shown.
                  </p>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}
