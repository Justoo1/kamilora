"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import {
  AlertCircle,
  Download,
  FileText,
  History,
  ImageIcon,
  Loader2,
  PenLine,
} from "lucide-react";

import { useSettings } from "@/context/settings-context";
import {
  type Attachment,
  downloadAttachment,
  fetchChannelFiles,
  formatFileSize,
} from "@/lib/synapse";
import { queryKeys } from "@/lib/query-keys";
import { formErrorFrom } from "@/lib/api-errors";
import { type SortDir, nextSort, sortParam } from "@/lib/list-sort";
import { useUrlFilters } from "@/lib/use-url-filters";

import { FilterInput, ListTable, Pager, SortableTh, Td, Th, Tr } from "@/components/erp";

import { AttachmentVersions } from "./AttachmentVersions";
import { LiveDocEditor } from "./LiveDocEditor";

const PAGE_SIZE = 25;

/** The conversation's Shared tab (ADR 0001 D2): every file on a live message,
 *  searchable by name and sortable by heading, with the view kept in the URL. */
export function SharedFilesPanel({ channelId }: { channelId: string }) {
  const { formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters({
    fq: "",
    fsort: "",
    fdir: "asc",
    fpage: 1,
  });
  const sortState = { sort: filters.fsort, dir: filters.fdir as SortDir };
  const params = {
    q: filters.fq.trim() || undefined,
    sort: sortParam(filters.fsort, filters.fdir as SortDir),
    page: filters.fpage,
    size: PAGE_SIZE,
  };
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: queryKeys.synapse.files(channelId, params),
    queryFn: () => fetchChannelFiles(channelId, params),
    placeholderData: (prev) => prev,
  });
  const [downloading, setDownloading] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Attachment | null>(null);
  const [versionsOf, setVersionsOf] = useState<Attachment | null>(null);

  const onSort = (field: string) => {
    const next = nextSort(sortState, field);
    setFilters({ fsort: next.sort, fdir: next.dir, fpage: 1 });
  };

  const download = async (a: Attachment) => {
    setDownloading(a.id);
    setDownloadError(null);
    try {
      await downloadAttachment(a);
    } catch {
      setDownloadError(`Couldn't download ${a.file_name}.`);
    } finally {
      setDownloading(null);
    }
  };

  const items = data?.items ?? [];

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-3 border-b border-border bg-card/30 px-4 py-2.5">
        <FilterInput
          type="search"
          placeholder="Search files…"
          value={filters.fq}
          maxLength={200}
          onChange={(e) => setFilters({ fq: e.target.value, fpage: 1 })}
          aria-label="Search files"
        />
      </div>

      {(error || downloadError) && (
        <div className="mx-4 mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {downloadError ?? formErrorFrom(error, "Couldn't load the files.")}
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-auto">
        <ListTable
          head={
            <>
              <SortableTh field="file_name" state={sortState} onSort={onSort}>
                Name
              </SortableTh>
              <SortableTh field="size" state={sortState} onSort={onSort} align="right">
                Size
              </SortableTh>
              <Th>Shared by</Th>
              <SortableTh field="created_at" state={sortState} onSort={onSort}>
                Shared
              </SortableTh>
              <Th className="w-20">
                <span className="sr-only">Open, versions or download</span>
              </Th>
            </>
          }
        >
          {isLoading ? (
            <tr>
              <td colSpan={5} className="py-10 text-center text-muted-foreground">
                <Loader2 className="mx-auto size-5 animate-spin" />
              </td>
            </tr>
          ) : items.length === 0 ? (
            <tr>
              <td colSpan={5} className="py-10 text-center text-sm text-muted-foreground">
                {filters.fq ? `No files match “${filters.fq}”.` : "No files have been shared here yet."}
              </td>
            </tr>
          ) : (
            items.map((a) => (
              <Tr key={a.id}>
                <Td title={a.file_name}>
                  <span className="flex min-w-0 items-center gap-2">
                    {a.is_image ? (
                      <ImageIcon className="size-4 shrink-0 text-primary" />
                    ) : (
                      <FileText className="size-4 shrink-0 text-primary" />
                    )}
                    <span className="truncate">{a.file_name}</span>
                  </span>
                </Td>
                <Td align="right" className="tabular-nums">
                  {formatFileSize(a.size_bytes)}
                </Td>
                <Td className="truncate">{a.uploaded_by?.full_name ?? "Former member"}</Td>
                <Td className="whitespace-nowrap">
                  {a.created_at ? formatDateTime(a.created_at) : ""}
                </Td>
                <Td align="center">
                  {a.editable ? (
                    <span className="flex items-center justify-center gap-1">
                      <button
                        onClick={() => setEditing(a)}
                        className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                        aria-label={`Open ${a.file_name}`}
                        title={`Open ${a.file_name}`}
                      >
                        <PenLine className="size-3.5" />
                      </button>
                      <button
                        onClick={() => setVersionsOf(a)}
                        className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                        aria-label={`Versions of ${a.file_name}`}
                        title="Versions"
                      >
                        <History className="size-3.5" />
                      </button>
                    </span>
                  ) : (
                    <button
                      onClick={() => download(a)}
                      disabled={downloading === a.id}
                      className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                      aria-label={`Download ${a.file_name}`}
                      title={`Download ${a.file_name}`}
                    >
                      {downloading === a.id ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : (
                        <Download className="size-3.5" />
                      )}
                    </button>
                  )}
                </Td>
              </Tr>
            ))
          )}
        </ListTable>
      </div>

      {editing && <LiveDocEditor attachment={editing} onClose={() => setEditing(null)} />}
      {versionsOf && (
        <AttachmentVersions attachment={versionsOf} onClose={() => setVersionsOf(null)} />
      )}

      {data && data.total > 0 && (
        <div className="border-t border-border px-4 py-2.5">
          <Pager
            page={data.page}
            pages={data.pages}
            size={data.size}
            total={data.total}
            busy={isFetching}
            onPage={(page) => setFilters({ fpage: page })}
            noun="files"
          />
        </div>
      )}
    </div>
  );
}
