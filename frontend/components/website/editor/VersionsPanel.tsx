"use client";

/**
 * Every publish keeps a copy of the page. This lists them, shows one as
 * visitors saw it, and can make one the draft again (which changes nothing
 * on the public site until it is published).
 */

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { SlideOver } from "@/components/shared/SlideOver";
import { GhostButton } from "@/components/erp";
import { BlockList } from "@/components/website/blocks/Blocks";
import { SiteFrame } from "@/components/website/blocks/SiteChrome";
import { previewContext } from "@/components/website/blocks/context";
import { useSettings } from "@/context/settings-context";
import { API_BASE } from "@/lib/api-client";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { asBlocks } from "@/lib/website-blocks";
import {
  PAGE_RES_MODEL,
  fetchPageVersion,
  listPageVersions,
  restorePageVersion,
  type PageVersionItem,
  type PreviewData,
  type WebPage,
} from "@/lib/website";

function VersionView({ page, version, preview }: { page: WebPage; version: PageVersionItem; preview: PreviewData | null }) {
  const { data, error } = useQuery({
    queryKey: queryKeys.website.pages.version(page.id, version.id),
    queryFn: () => fetchPageVersion(page.id, version.id),
  });
  if (error) {
    return (
      <p role="alert" className="px-6 pb-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this version.")}
      </p>
    );
  }
  if (!data || !preview) return <p className="px-6 pb-6 text-sm text-muted-foreground">Loading…</p>;
  const blocks = asBlocks(data.content);
  const ctx = previewContext(blocks, preview, data.media ?? {}, API_BASE, page.path);
  return (
    <div
      className="mx-6 mb-6 overflow-hidden rounded-md border border-border"
      onClickCapture={(e) => {
        if ((e.target as HTMLElement).closest("a")) e.preventDefault();
      }}
    >
      <SiteFrame site={preview.site}>
        <BlockList blocks={blocks} ctx={{ ...ctx, preview: false }} />
      </SiteFrame>
    </div>
  );
}

export function VersionsPanel({
  open,
  page,
  preview,
  canRestore,
  dirty,
  onRestored,
  onClose,
}: {
  open: boolean;
  page: WebPage;
  preview: PreviewData | null;
  canRestore: boolean;
  /** The draft has changes that are not saved yet. */
  dirty: boolean;
  onRestored: (page: WebPage) => void;
  onClose: () => void;
}) {
  const { formatDateTime } = useSettings();
  const [viewing, setViewing] = useState<PageVersionItem | null>(null);
  const [restoring, setRestoring] = useState<PageVersionItem | null>(null);

  const { data: versions, error } = useQuery({
    queryKey: [...queryKeys.website.pages.versions(page.id), page.version_count],
    queryFn: () => listPageVersions(page.id),
    enabled: open,
  });

  const restore = useMutation({
    mutationFn: (version: PageVersionItem) => restorePageVersion(page.id, version.id),
    onSuccess: (next, version) => {
      setRestoring(null);
      toast(`Version ${version.number} is now the draft`);
      refreshChatter(PAGE_RES_MODEL, page.id);
      onClose();
      onRestored(next);
    },
  });

  return (
    <>
      <SlideOver open={open} onClose={onClose} title="Versions" width="w-full sm:w-[480px]">
        <p className="mb-4 text-sm text-muted-foreground">A copy is kept each time the page is published.</p>
        {error ? (
          <p role="alert" className="text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the versions.")}
          </p>
        ) : !versions ? (
          <p className="text-sm text-muted-foreground">{open ? "Loading…" : ""}</p>
        ) : versions.length === 0 ? (
          <p className="text-sm text-muted-foreground">This page has not been published yet, so there are 0 versions.</p>
        ) : (
          <ul className="divide-y divide-border">
            {versions.map((v, i) => (
              <li key={v.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 py-3">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium" title={v.title}>
                    Version {v.number}
                    {i === 0 && page.status === "published" ? " (on the site now)" : ""}
                  </p>
                  <p className="truncate text-[13px] text-muted-foreground">
                    {formatDateTime(v.created_at)}
                    {v.published_by ? ` · ${v.published_by.name}` : ""} · {v.block_count} {v.block_count === 1 ? "block" : "blocks"}
                  </p>
                </div>
                <GhostButton onClick={() => setViewing(v)}>View</GhostButton>
                {canRestore && (
                  <GhostButton
                    onClick={() => {
                      restore.reset();
                      setRestoring(v);
                    }}
                  >
                    Restore
                  </GhostButton>
                )}
              </li>
            ))}
          </ul>
        )}
      </SlideOver>

      <Modal open={viewing !== null} onClose={() => setViewing(null)} title={viewing ? `Version ${viewing.number}: ${viewing.title}` : ""} maxWidth="max-w-5xl">
        {viewing && <VersionView page={page} version={viewing} preview={preview} />}
      </Modal>

      <ConfirmDialog
        open={restoring !== null}
        title={restoring ? `Restore version ${restoring.number}?` : ""}
        message={
          dirty || page.has_unpublished_changes
            ? "The draft is replaced by this version, and the changes made since the last publish are lost. The public site does not change until you publish."
            : "The draft is replaced by this version. The public site does not change until you publish."
        }
        confirmLabel="Restore"
        pending={restore.isPending}
        error={restore.error}
        onConfirm={() => restoring && restore.mutate(restoring)}
        onCancel={() => setRestoring(null)}
      />
    </>
  );
}
