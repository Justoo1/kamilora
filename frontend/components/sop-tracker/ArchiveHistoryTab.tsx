"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Loader2 } from "lucide-react";

import { queryKeys } from "@/lib/query-keys";
import { getDocumentArchiveHistory, type DocumentArchiveHistoryItem } from "@/lib/sop-tracker";

const PAGE_SIZE = 20;

const ACTION_LABELS: Record<DocumentArchiveHistoryItem["action"], string> = {
  archived: "Archived",
  unarchive_requested: "Unarchive requested",
  unarchive_approved: "Unarchive approved",
  unarchive_rejected: "Unarchive rejected",
};

function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

export function ArchiveHistoryTab({
  documentId,
  ownerNames,
  resolveOwner,
}: {
  documentId: string;
  ownerNames: Record<string, string>;
  resolveOwner: (userId: string | null | undefined) => void;
}) {
  const [page, setPage] = useState(1);

  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.sopTracker.documents.archiveHistory(documentId, { page }),
    queryFn: () => getDocumentArchiveHistory(documentId, { page, size: PAGE_SIZE }),
  });

  const items = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;

  useEffect(() => {
    for (const it of data?.items ?? []) resolveOwner(it.actor_id);
  }, [data, resolveOwner]);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-16">
        <Loader2 className="size-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (error) {
    return <p className="text-sm text-destructive">{error.message}</p>;
  }

  if (items.length === 0) {
    return (
      <div className="rounded-xl border border-border bg-muted/30 p-8 text-center text-sm text-muted-foreground">
        No archive or unarchive events yet.
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-border bg-card overflow-hidden">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-border bg-muted/30 text-xs text-muted-foreground">
            <th className="px-4 py-2.5 font-semibold">Action</th>
            <th className="px-4 py-2.5 font-semibold">By</th>
            <th className="px-4 py-2.5 font-semibold whitespace-nowrap">When</th>
            <th className="px-4 py-2.5 font-semibold">Reason</th>
          </tr>
        </thead>
        <tbody>
          {items.map((it) => (
            <tr key={it.id} className="border-b border-border last:border-0">
              <td className="px-4 py-2.5 font-medium text-foreground whitespace-nowrap">
                {ACTION_LABELS[it.action] ?? it.action}
              </td>
              <td className="px-4 py-2.5 text-muted-foreground">
                {it.actor_id ? ownerNames[it.actor_id] ?? "—" : "—"}
              </td>
              <td className="px-4 py-2.5 text-muted-foreground whitespace-nowrap">
                {formatDateTime(it.created_at)}
              </td>
              <td className="px-4 py-2.5 text-foreground break-words max-w-md">
                {it.reason ?? "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {totalPages > 1 && (
        <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
          <span>
            Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, totalItems)} of{" "}
            {totalItems}
          </span>
          <div className="flex items-center gap-1">
            <button
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
              className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              <ChevronLeft className="size-3.5" />
            </button>
            <span className="px-2">
              {page} / {totalPages}
            </span>
            <button
              disabled={page >= totalPages}
              onClick={() => setPage((p) => p + 1)}
              className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              <ChevronRight className="size-3.5" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
