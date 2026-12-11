"use client";

import { useEffect, useMemo, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import {
  AlertCircle,
  BookOpen,
  ChevronRight,
  Eye,
  Loader2,
  Paperclip,
  PenLine,
  Printer,
  Search,
  X,
} from "lucide-react";

import { cn } from "@/lib/utils";
import { useSettings } from "@/context/settings-context";
import { Button } from "@/components/ui/button";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SignAndPinModal } from "@/components/sop-tracker/SignAndPinModal";
import { VersionAttachments } from "@/components/sop-tracker/VersionAttachments";
import {
  fetchAllPages,
  fetchSopVersionPdf,
  getDocumentTypes,
  getMyReadings,
  markReadingRead,
  markReadingViewed,
  type ReadingListItem,
  type ReadStatus,
} from "@/lib/sop-tracker";
import { useDebouncedValue } from "@/lib/use-list-state";
import { useUrlFilters } from "@/lib/use-url-filters";

// ── Page ──────────────────────────────────────────────────────────────────────

export default function SopReadingsPage() {
  return (
    <PermissionGate appId="sop_tracker" action={["read", "read_external", "read_internal_only"]} fallback={<AccessDenied />}>
      <ReadingsInbox />
    </PermissionGate>
  );
}

type Filter = "all" | ReadStatus;

// Tab, search and type live in the URL, so a filtered view is a shareable link.
// My Readings opens on Updated Versions. ``document_id`` arrives from a "New
// SOP to read" notification and is turned into a search for that SOP's
// version code (then dropped).
const FILTER_DEFAULTS = { tab: "updated" as Filter, q: "", type: "", document_id: "" };

// Updated Versions first: a revision of an SOP someone already read is the
// reading most likely to be overdue for them.
const FILTERS: { id: Filter; label: string }[] = [
  { id: "updated", label: "Updated Versions" },
  { id: "unread", label: "Unread" },
  { id: "read", label: "Read" },
  { id: "all", label: "All" },
];

function ReadingsInbox() {
  const qc = useQueryClient();

  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  // The box shows every keystroke; the request waits until typing pauses.
  const search = useDebouncedValue(filters.q.trim());
  const searching = search !== "" || filters.type !== "";
  const [signing, setSigning] = useState<ReadingListItem | null>(null);
  const [filesFor, setFilesFor] = useState<ReadingListItem | null>(null);
  const [viewingId, setViewingId] = useState<string | null>(null);
  const [viewError, setViewError] = useState<string | null>(null);

  const { data: readings = [], isLoading: loading, error } = useQuery({
    queryKey: queryKeys.sopTracker.readings.list({ mine: true, q: search, type: filters.type }),
    queryFn: () =>
      fetchAllPages((page) =>
        getMyReadings({
          active: true,
          q: search || undefined,
          type_id: filters.type || undefined,
          page,
          size: 100,
        }),
      ),
    placeholderData: keepPreviousData,
  });

  const { data: types } = useQuery({
    queryKey: queryKeys.sopTracker.documentTypes(),
    queryFn: getDocumentTypes,
    staleTime: 5 * 60 * 1000,
  });
  const typeOptions = useMemo(
    () => [
      { value: "", label: "All types" },
      ...[...(types?.items ?? [])]
        .sort((a, b) => a.name.localeCompare(b.name))
        .map((t) => ({ value: t.id, label: `${t.name} (${t.code_prefix})` })),
    ],
    [types],
  );

  const counts = useMemo(() => {
    const c: Record<Filter, number> = { all: readings.length, unread: 0, updated: 0, read: 0 };
    for (const r of readings) c[r.read_status] += 1;
    return c;
  }, [readings]);
  const filter: Filter = FILTERS.some((f) => f.id === filters.tab) ? filters.tab : "updated";

  // From a "New SOP to read" notification: find this user's reading of that
  // SOP, put its version code in the search box and open its tab.
  const { data: arrivedFor } = useQuery({
    queryKey: queryKeys.sopTracker.readings.list({ mine: true, document: filters.document_id }),
    queryFn: () =>
      getMyReadings({ document_id: filters.document_id, active: true, size: 100 }),
    enabled: !!filters.document_id,
  });
  useEffect(() => {
    if (!filters.document_id || !arrivedFor) return;
    const items = arrivedFor.items;
    const target =
      items.find((r) => r.read_status === "updated") ??
      items.find((r) => r.read_status === "unread") ??
      items[0];
    setFilters({
      document_id: "",
      q: target?.version_code ?? "",
      tab: target ? target.read_status : "updated",
    });
  }, [filters.document_id, arrivedFor, setFilters]);

  const visible = useMemo(
    () => (filter === "all" ? readings : readings.filter((r) => r.read_status === filter)),
    [readings, filter],
  );

  const displayError = error?.message ?? viewError;

  async function viewDocument(reading: ReadingListItem) {
    if (viewingId) return;
    setViewError(null);
    setViewingId(reading.id);
    try {
      const blob = await fetchSopVersionPdf(reading.version_id);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
      await markReadingViewed(reading.id);
      qc.invalidateQueries({ queryKey: queryKeys.sopTracker.readings.all() });
    } catch (err) {
      setViewError(err instanceof Error ? err.message : "Failed to open document.");
    } finally {
      setViewingId(null);
    }
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Procedures</span>
          <span>/</span>
          <span>My Readings</span>
        </div>
      </div>

      {/* Search + type */}
      <div className="flex flex-col gap-2 px-4 py-3 border-b border-border bg-card/30 sm:flex-row sm:items-center sm:px-6">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="search"
            value={filters.q}
            maxLength={255}
            onChange={(e) => setFilters({ q: e.target.value })}
            placeholder="Search by version code or SOP name…"
            aria-label="Search readings"
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="w-full sm:w-60">
          <SearchableSelect
            value={filters.type}
            onChange={(v) => setFilters({ type: v })}
            options={typeOptions}
            placeholder="All types"
            searchPlaceholder="Search types…"
          />
        </div>
        {searching && (
          <button
            type="button"
            onClick={() => setFilters({ q: "", type: "" })}
            className="inline-flex items-center gap-1 self-start rounded-lg px-2 py-1.5 text-xs text-muted-foreground hover:text-foreground sm:self-auto"
          >
            <X className="size-3.5" /> Clear
          </button>
        )}
      </div>

      {/* Filter tabs */}
      <div className="px-4 sm:px-6 border-b border-border bg-card/30 flex items-center gap-1 overflow-x-auto">
        {FILTERS.map((f) => (
          <button
            key={f.id}
            onClick={() => setFilters({ tab: f.id })}
            aria-pressed={filter === f.id}
            className={cn(
              "flex items-center gap-1.5 px-3 py-2.5 text-sm font-medium border-b-2 whitespace-nowrap transition-colors",
              filter === f.id
                ? "border-primary text-primary"
                : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {f.label}
            <span
              className={cn(
                "text-[10px] font-semibold rounded-full px-1.5 py-0.5",
                filter === f.id ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground",
              )}
            >
              {counts[f.id]}
            </span>
          </button>
        ))}
      </div>

      {/* List */}
      <div className="flex-1 overflow-auto px-3 py-4 sm:px-6 sm:py-5">
        {displayError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-4 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {displayError}
          </div>
        )}

        {loading ? (
          <div className="space-y-2">
            {Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="h-16 rounded-xl border border-border bg-card animate-pulse" />
            ))}
          </div>
        ) : visible.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
            <BookOpen className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">
              {searching ? "No matching readings" : filter === "unread" ? "You're all caught up" : "Nothing here"}
            </p>
            <p className="text-xs text-muted-foreground">
              {searching
                ? "Try another version code or SOP name, or clear the search."
                : filter === "unread"
                  ? "No SOPs are waiting for your acknowledgment."
                  : "No readings match this filter."}
            </p>
          </div>
        ) : (
          <div className="space-y-2">
            {visible.map((r) => (
              <ReadingRow
                key={r.id}
                reading={r}
                docName={r.document_name ?? undefined}
                viewing={viewingId === r.id}
                onView={() => viewDocument(r)}
                onMarkRead={() => setSigning(r)}
                onShowFiles={() => setFilesFor(r)}
              />
            ))}
          </div>
        )}
      </div>

      {/* The SOP's attached files (Odoo showed them on the reading record) */}
      {filesFor && (
        <Modal
          open
          onClose={() => setFilesFor(null)}
          title={`Attached files — ${filesFor.version_code ?? filesFor.document_name ?? "SOP"}`}
          maxWidth="max-w-lg"
        >
          <VersionAttachments
            versionId={filesFor.version_id}
            documentId={filesFor.document_id}
            editable={false}
          />
        </Modal>
      )}

      {/* Sign & acknowledge */}
      {signing && (
        <SignAndPinModal
          open
          onClose={() => setSigning(null)}
          title={
            signing.read_status === "updated"
              ? "Acknowledge updated SOP"
              : "Acknowledge SOP"
          }
          confirmLabel="Sign & acknowledge"
          onConfirm={async (signature_image, pin) => {
            await markReadingRead(signing.id, { signature_image, pin });
            qc.invalidateQueries({ queryKey: queryKeys.sopTracker.readings.all() });
            setSigning(null);
          }}
        />
      )}
    </div>
  );
}

// ── Row ───────────────────────────────────────────────────────────────────────

const STATUS_PILL: Record<ReadStatus, string> = {
  unread: "bg-amber-500/10 text-amber-700 dark:text-amber-400",
  updated: "bg-sky-500/10 text-sky-700 dark:text-sky-400",
  read: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
};

const STATUS_TEXT: Record<ReadStatus, string> = {
  unread: "Unread",
  updated: "Update",
  read: "Read",
};

function ReadingRow({
  reading,
  docName,
  viewing,
  onView,
  onMarkRead,
  onShowFiles,
}: {
  reading: ReadingListItem;
  docName?: string;
  viewing: boolean;
  onView: () => void;
  onMarkRead: () => void;
  onShowFiles: () => void;
}) {
  const { formatDateTime } = useSettings();
  const isRead = reading.read_status === "read";
  const fileCount = reading.attachment_count ?? 0;
  return (
    <div className="group flex items-center gap-3 rounded-xl border border-border bg-card px-4 py-3 hover:border-primary/40 transition-colors">
      <button className="flex-1 min-w-0 text-left">
        <div className="flex items-center gap-2">
          <span className="font-mono text-[11px] font-semibold text-primary">
            {reading.version_code ?? "—"}
          </span>
          <span
            className={cn(
              "inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded-full",
              STATUS_PILL[reading.read_status],
            )}
          >
            {STATUS_TEXT[reading.read_status]}
          </span>
          {reading.is_printed && (
            <span className="inline-flex items-center gap-1 text-[10px] text-muted-foreground">
              <Printer className="size-2.5" /> Printed
            </span>
          )}
        </div>
        <p className="mt-1 text-sm font-medium text-foreground truncate">
          {docName ?? "Document"}
        </p>
        {isRead && reading.date_read && (
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            Read {formatDateTime(reading.date_read)}
          </p>
        )}
      </button>

      <div className="flex flex-wrap items-center justify-end gap-2 sm:gap-4 shrink-0">
        {fileCount > 0 && (
          <button
            onClick={onShowFiles}
            title="Files attached to this SOP"
            aria-label={`Attached files (${fileCount})`}
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors cursor-pointer"
          >
            <Paperclip className="size-3.5" />
            Files ({fileCount})
          </button>
        )}
        {!isRead && (
          <button
            onClick={onView}
            disabled={viewing}
            title="View Document"
            aria-label="View Document"
            className="flex justify-between items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors cursor-pointer"
          >
            {viewing ? <Loader2 className="size-3.5 animate-spin" /> : <Eye className="size-3.5" />}
            {viewing ? "Opening…" : "View Document"}
          </button>
        )}
        {isRead ? (
          <button
            onClick={onView}
            disabled={viewing}
            className="inline-flex items-center justify-center size-8 rounded-md text-muted-foreground group-hover:text-primary disabled:opacity-60"
          >
            {viewing ? <Loader2 className="size-4 animate-spin" /> : <ChevronRight className="size-4" />}
          </button>
        ) : (
          <Button
            size="sm"
            onClick={onMarkRead}
            disabled={!reading.has_viewed}
            title={reading.has_viewed ? undefined : "Open the document first"}
            className="cursor-pointer"
          >
            <PenLine className="size-3.5 mr-1.5" />
            Mark read & Sign
          </Button>
        )}
      </div>
    </div>
  );
}
