"use client";

/**
 * Settings → Technical → Attachments.
 *
 * Every file attached to any record, across every module — the admin-only
 * counterpart to the per-record `<Attachments>` panel (`components/shared/
 * Attachments/Attachments.tsx`). The backend endpoint it reads
 * (`GET /attachments/admin`) is gated on platform-admin rather than any one
 * app's RBAC, since one list here spans all of them.
 */

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Loader2, Paperclip, Trash2 } from "lucide-react";

import {
  EmptyState,
  FilterBar,
  FilterInput,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { useDebouncedValue } from "@/lib/use-list-state";
import { useUrlFilters } from "@/lib/use-url-filters";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import {
  attachmentErrorMessage,
  bulkDeleteAttachments,
  deleteAttachment,
  downloadAttachment,
  fetchAllAttachments,
  formatAttachmentSize,
  type Attachment,
} from "@/lib/attachments";

const FILTER_DEFAULTS = {
  q: "",
  sort: "created_at",
  dir: "desc" as SortDir,
  page: 1,
  size: 20,
};

const SIZES = [20, 50, 100];

function authorName(a: Attachment): string {
  return a.uploaded_by?.full_name || a.uploaded_by?.email || "System";
}

export default function AttachmentsAdminPage() {
  const { state } = useAuth();
  const router = useRouter();
  const { formatDateTime } = useSettings();
  const qc = useQueryClient();

  const isAdmin = state.status === "authenticated" && state.user.is_admin;
  useEffect(() => {
    if (state.status === "unauthenticated") router.replace("/login");
    else if (state.status === "authenticated" && !isAdmin) router.replace("/apps");
  }, [state, router, isAdmin]);

  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const debouncedQ = useDebouncedValue(filters.q, 300);
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) =>
    setFilters({ ...nextSort(sortState, field), page: 1 });

  const queryParams = {
    q: debouncedQ || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: filters.size,
  };
  const listKey = queryKeys.attachments.admin(queryParams);
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: listKey,
    queryFn: () => fetchAllAttachments(queryParams),
    enabled: isAdmin,
  });

  function invalidate() {
    qc.invalidateQueries({ queryKey: ["attachments", "admin"] });
  }

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const items = data?.items ?? [];
  function toggleAll() {
    setSelected((prev) =>
      prev.size === items.length ? new Set() : new Set(items.map((a) => a.id)),
    );
  }
  function toggleOne(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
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

  const [pendingDelete, setPendingDelete] = useState<Attachment | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<unknown>(null);
  async function confirmDelete() {
    if (!pendingDelete) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteAttachment(pendingDelete.id);
      toast("File removed");
      setPendingDelete(null);
      invalidate();
    } catch (err) {
      setDeleteError(err);
    } finally {
      setDeleting(false);
    }
  }

  const [bulkOpen, setBulkOpen] = useState(false);
  const [bulkPending, setBulkPending] = useState(false);
  const [bulkError, setBulkError] = useState<unknown>(null);
  async function confirmBulkDelete() {
    setBulkPending(true);
    setBulkError(null);
    try {
      await bulkDeleteAttachments(Array.from(selected));
      toast(selected.size === 1 ? "File removed" : `${selected.size} files removed`);
      setSelected(new Set());
      setBulkOpen(false);
      invalidate();
    } catch (err) {
      setBulkError(err);
    } finally {
      setBulkPending(false);
    }
  }

  if (state.status === "loading" || state.status !== "authenticated" || !isAdmin) {
    return null;
  }

  return (
    <ListPage
      title="Attachments"
      crumbs={[{ label: "Settings", href: "/settings" }]}
      scrollKey={filters.page}
      filters={
        <FilterBar>
          <FilterInput
            placeholder="Search file name, record, module…"
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
          />
          {selected.size > 0 && (
            <Button
              type="button"
              variant="destructive"
              size="sm"
              className="h-8 gap-1.5"
              onClick={() => setBulkOpen(true)}
            >
              <Trash2 className="size-3.5" />
              Delete ({selected.size})
            </Button>
          )}
        </FilterBar>
      }
      footer={
        <Pager
          page={filters.page}
          pages={data?.pages ?? 1}
          size={filters.size}
          total={data?.total ?? 0}
          onPage={(page) => setFilters({ page })}
          sizes={SIZES}
          onSize={(size) => setFilters({ size, page: 1 })}
          busy={isFetching}
          noun="attachments"
        />
      }
    >
      {downloadError && (
        <div className="border-b border-border bg-destructive/5 px-4 py-2 text-xs text-destructive">
          {downloadError}
        </div>
      )}

      {isLoading ? (
        <div className="flex items-center justify-center py-16 text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : error ? (
        <div className="py-10 text-center text-sm text-destructive">
          {attachmentErrorMessage(error)}
        </div>
      ) : items.length === 0 ? (
        <EmptyState
          icon={<Paperclip className="size-6 text-muted-foreground" />}
          title="No attachments found"
          hint={
            filters.q
              ? "Nothing matches that search."
              : "Files attached to any record across the company show up here."
          }
        />
      ) : (
        <ListTable
          head={
            <>
              <Th className="w-8">
                <input
                  type="checkbox"
                  aria-label="Select all"
                  checked={selected.size > 0 && selected.size === items.length}
                  onChange={toggleAll}
                  className="size-3.5 rounded-[3px] accent-[hsl(var(--foreground))]"
                />
              </Th>
              <SortableTh field="file_name" state={sortState} onSort={onSort}>
                File
              </SortableTh>
              <Th>Attached to</Th>
              <Th>Uploaded by</Th>
              <SortableTh field="size_bytes" state={sortState} onSort={onSort} align="right">
                Size
              </SortableTh>
              <SortableTh field="created_at" state={sortState} onSort={onSort}>
                Uploaded
              </SortableTh>
              <Th className="w-20" />
            </>
          }
        >
          {items.map((a) => (
            <Tr
              key={a.id}
              onClick={() => router.push(`/settings/technical/attachments/${a.id}`)}
            >
              <Td>
                <input
                  type="checkbox"
                  aria-label={`Select ${a.file_name}`}
                  checked={selected.has(a.id)}
                  onChange={() => toggleOne(a.id)}
                  onClick={(e) => e.stopPropagation()}
                  className="size-3.5 rounded-[3px] accent-[hsl(var(--foreground))]"
                />
              </Td>
              <Td className="max-w-[240px] truncate font-medium text-foreground" title={a.file_name}>
                {a.file_name}
              </Td>
              <Td className="max-w-[220px]">
                <div className="truncate text-sm" title={a.res_name ?? undefined}>
                  {a.res_name ?? <span className="italic text-muted-foreground">Untitled</span>}
                </div>
                <div className="truncate text-xs text-muted-foreground" title={a.res_model}>
                  {a.res_model}
                </div>
              </Td>
              <Td className="text-sm text-muted-foreground">{authorName(a)}</Td>
              <Td align="right" className="tabular-nums text-sm text-muted-foreground">
                {formatAttachmentSize(a.size_bytes)}
              </Td>
              <Td className="whitespace-nowrap text-sm text-muted-foreground">
                {formatDateTime(a.created_at)}
              </Td>
              <Td>
                <div className="flex items-center justify-end gap-1">
                  <button
                    type="button"
                    aria-label={`Download ${a.file_name}`}
                    title="Download"
                    disabled={downloadingId === a.id}
                    onClick={(e) => {
                      e.stopPropagation();
                      void handleDownload(a);
                    }}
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
                    onClick={(e) => {
                      e.stopPropagation();
                      setPendingDelete(a);
                    }}
                  >
                    <Trash2 className="size-3.5 text-muted-foreground hover:text-destructive" />
                  </button>
                </div>
              </Td>
            </Tr>
          ))}
        </ListTable>
      )}

      <ConfirmDialog
        open={pendingDelete !== null}
        title="Remove attachment"
        message={
          pendingDelete ? (
            <>
              Remove{" "}
              <span className="font-medium text-foreground">{pendingDelete.file_name}</span>{" "}
              from {pendingDelete.res_name ?? pendingDelete.res_model}? This can&apos;t be
              undone.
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
        onCancel={() => setPendingDelete(null)}
      />

      <ConfirmDialog
        open={bulkOpen}
        title="Remove attachments"
        message={`Remove ${selected.size} attachment${selected.size === 1 ? "" : "s"}? This can't be undone.`}
        confirmLabel="Remove"
        destructive
        pending={bulkPending}
        error={bulkError}
        onConfirm={() => void confirmBulkDelete()}
        onCancel={() => setBulkOpen(false)}
      />
    </ListPage>
  );
}
