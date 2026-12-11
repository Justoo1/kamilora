"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import {
  AlertCircle,
  Archive,
  ChevronRight,
  FileText,
  Filter,
  Plus,
  Search,
} from "lucide-react";

import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { rememberRecordIds } from "@/lib/record-pager";
import { CustomFilterBuilder } from "@/components/sop-tracker/CustomFilterBuilder";
import {
  getAllDocuments,
  getDocumentTypes,
  listAllUsers,
  parseCode,
  SOP_DOCUMENT_PAGER_SCOPE,
  userListErrorMessage,
  type CustomFilterPayload,
  type DocumentListItem,
  type DocumentSort,
  type ReviewStatus,
} from "@/lib/sop-tracker";

// ── Page ──────────────────────────────────────────────────────────────────────

export default function SopDocumentsPage() {
  return (
    <PermissionGate appId="sop_tracker" action={["read", "read_external", "read_internal_only"]} fallback={<AccessDenied />}>
      <SopDocumentsBoard />
    </PermissionGate>
  );
}

interface Column {
  prefix: string;
  title: string;
  docs: DocumentListItem[];
}

function SopDocumentsBoard() {
  const router = useRouter();
  const { canCreate } = useAppPermissions("sop_tracker");

  const [search, setSearch] = useState("");
  const [active, setActive] = useState(true);
  const [sort, setSort] = useState<DocumentSort>("code_asc");
  const [reviewStatus, setReviewStatus] = useState<ReviewStatus | null>(null);
  const [ownerId, setOwnerId] = useState<string | null>(null);
  const [customFilter, setCustomFilter] = useState<CustomFilterPayload | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);

  const [debouncedSearch, setDebouncedSearch] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setDebouncedSearch(search.trim()), 300);
    return () => clearTimeout(t);
  }, [search]);

  const { data: typesData } = useQuery({
    queryKey: queryKeys.sopTracker.documentTypes(),
    queryFn: () => getDocumentTypes(),
    staleTime: 5 * 60 * 1000,
  });

  const typeNames = useMemo<Record<string, string>>(() => {
    const map: Record<string, string> = {};
    for (const t of typesData?.items ?? []) map[t.code_prefix] = t.name;
    return map;
  }, [typesData]);

  const { data: usersData, error: usersError } = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listAllUsers(),
    staleTime: 5 * 60 * 1000,
  });
  const users = usersData ?? [];
  const usersMessage = userListErrorMessage(usersError);

  const customFilterJson =
    customFilter && customFilter.conditions.length > 0
      ? JSON.stringify(customFilter)
      : undefined;

  const { data: docs = [], isLoading: loading, error } = useQuery({
    queryKey: queryKeys.sopTracker.documents.list({
      q: debouncedSearch,
      active,
      sort,
      reviewStatus,
      ownerId,
      customFilter: customFilterJson,
      is_internal: false,
    }),
    queryFn: () =>
      getAllDocuments({
        q: debouncedSearch || undefined,
        active,
        sort,
        review_status: reviewStatus ?? undefined,
        owner_id: ownerId ?? undefined,
        custom_filter: customFilterJson,
        is_internal: false,
      }),
  });

  const columns = useMemo<Column[]>(() => {
    const byPrefix = new Map<string, DocumentListItem[]>();
    for (const doc of docs) {
      const { prefix } = parseCode(doc.code);
      const list = byPrefix.get(prefix);
      if (list) list.push(doc);
      else byPrefix.set(prefix, [doc]);
    }
    return Array.from(byPrefix.entries())
      .map(([prefix, list]) => ({
        prefix,
        title: typeNames[prefix] ?? prefix,
        // Sequence always decides card order within a column, regardless of
        // the toolbar "Sort" dropdown (which governs the underlying fetch
        // order used as the tie-break here). Stable sort preserves that order.
        docs: [...list].sort((a, b) => a.sequence - b.sequence),
      }))
      .sort((a, b) => a.title.localeCompare(b.title));
  }, [docs, typeNames]);

  return (
    <div className="flex flex-col h-full">
      {/* Header / toolbar */}
      <div className="flex flex-col gap-2 px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:flex-row sm:items-center sm:gap-3 sm:px-6 sm:py-3">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground flex-1 min-w-0">
          <span className="text-foreground font-medium">Procedures</span>
          <span>/</span>
          <span>Documents</span>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <div className="relative flex items-center">
            <Search className="absolute left-2.5 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              type="search"
              placeholder="Search SOPs…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-8 h-8 w-full sm:w-56 text-sm bg-muted/40"
            />
          </div>

          <div className="flex items-center rounded-md border border-border overflow-hidden h-8">
            <button
              onClick={() => setActive(true)}
              className={cn(
                "px-2.5 h-full text-xs font-medium transition-colors",
                active ? "bg-primary text-white" : "text-muted-foreground hover:bg-muted",
              )}
            >
              Active
            </button>
            <button
              onClick={() => setActive(false)}
              className={cn(
                "px-2.5 h-full text-xs font-medium transition-colors",
                !active ? "bg-primary text-white" : "text-muted-foreground hover:bg-muted",
              )}
            >
              Archived
            </button>
          </div>

          <select
            value={sort}
            onChange={(e) => setSort(e.target.value as DocumentSort)}
            className="h-8 rounded-md border border-input bg-background px-2 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
            aria-label="Sort documents"
          >
            <option value="code_asc">Sort: Code</option>
            <option value="name_asc">Name A–Z</option>
            <option value="name_desc">Name Z–A</option>
            <option value="created_at_desc">Newest</option>
            <option value="created_at_asc">Oldest</option>
          </select>

          <select
            value={ownerId ?? ""}
            onChange={(e) => setOwnerId(e.target.value || null)}
            disabled={!!usersMessage}
            // A filter with only "All" in it looks like a filter that works and
            // finds nothing. Disabling it with the reason on hover says which.
            title={usersMessage ?? "Filter by owner"}
            className="h-8 rounded-md border border-input bg-background px-2 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-ring max-w-36 disabled:opacity-50 disabled:cursor-not-allowed"
            aria-label="Filter by owner"
          >
            <option value="">{usersMessage ? "Owner: unavailable" : "Owner: All"}</option>
            {users.map((u) => (
              <option key={u.id} value={u.id}>
                {u.full_name || u.email}
              </option>
            ))}
          </select>

          <Button
            variant="outline"
            size="sm"
            className={cn(
              "h-8 gap-1.5 text-xs",
              customFilter && customFilter.conditions.length > 0 && "border-primary/40 text-primary",
            )}
            onClick={() => setFiltersOpen((v) => !v)}
          >
            <Filter className="size-3.5" />
            Filters
            {customFilter && customFilter.conditions.length > 0 && (
              <span className="inline-flex items-center justify-center size-4 rounded-full bg-primary text-[10px] font-semibold text-primary-foreground">
                {customFilter.conditions.length}
              </span>
            )}
          </Button>

          {canCreate && (
            <Button
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={() => router.push("/sop-tracker/documents/new")}
            >
              <Plus className="size-3.5" />
              New SOP
            </Button>
          )}
        </div>
      </div>

      {filtersOpen && (
        <CustomFilterBuilder
          value={customFilter}
          onChange={setCustomFilter}
          onClose={() => setFiltersOpen(false)}
          documentTypes={typesData?.items ?? []}
          users={users}
        />
      )}

      {/* Review status filter chips */}
      <div className="flex flex-wrap items-center gap-2 px-4 py-2 border-b border-border bg-card/30 shrink-0 sm:px-6">
        <span className="text-[11px] text-muted-foreground font-medium shrink-0">Review:</span>
        <div className="flex items-center gap-1.5 flex-wrap">
          {([null, "due_soon", "overdue"] as (ReviewStatus | null)[]).map((s) => (
            <button
              key={s ?? "all"}
              onClick={() => setReviewStatus(s)}
              className={cn(
                "px-2.5 py-0.5 rounded-full text-[11px] font-semibold border transition-colors",
                reviewStatus === s
                  ? s === "overdue"
                    ? "bg-destructive/15 border-destructive/40 text-destructive"
                    : s === "due_soon"
                      ? "bg-amber-500/15 border-amber-500/40 text-amber-700 dark:text-amber-400"
                      : "bg-primary/10 border-primary/30 text-primary"
                  : "bg-transparent border-border text-muted-foreground hover:bg-muted",
              )}
            >
              {s === null ? "All" : s === "due_soon" ? "Due soon" : "Overdue"}
            </button>
          ))}
        </div>
      </div>

      {/* Board */}
      <div className="flex-1 overflow-auto px-3 py-4 sm:px-6 sm:py-5">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-4 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error.message}
          </div>
        )}

        {loading ? (
          <BoardSkeleton />
        ) : columns.length === 0 ? (
          <EmptyState
            search={debouncedSearch}
            active={active}
            onClear={() => setSearch("")}
            reviewFiltered={reviewStatus !== null}
            onClearReview={() => setReviewStatus(null)}
          />
        ) : (
          <div className="flex gap-4 items-start pb-2">
            {columns.map((col) => (
              <CategoryColumn
                key={col.prefix}
                column={col}
                onOpen={(id) => {
                  // Board order — column by column, then down each column —
                  // so the document page's ‹ › step through what is on screen.
                  rememberRecordIds(
                    SOP_DOCUMENT_PAGER_SCOPE,
                    columns.flatMap((c) => c.docs.map((d) => d.id)),
                    id,
                  );
                  router.push(`/sop-tracker/documents/${id}`);
                }}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ── Column + Card ─────────────────────────────────────────────────────────────

function CategoryColumn({
  column,
  onOpen,
}: {
  column: Column;
  onOpen: (id: string) => void;
}) {
  return (
    <div className="w-72 shrink-0 flex flex-col rounded-xl border border-border bg-muted/30">
      <div className="sticky top-0 z-10 flex items-center justify-between gap-2 px-3 py-2.5 rounded-t-xl border-b border-border bg-card/80 backdrop-blur">
        <h2 className="text-sm font-semibold text-foreground truncate" title={column.title}>
          {column.title}
        </h2>
        <span className="shrink-0 text-[11px] font-semibold text-muted-foreground bg-muted rounded-full px-2 py-0.5">
          {column.docs.length}
        </span>
      </div>
      <div className="flex flex-col gap-2 p-2">
        {column.docs.map((doc) => (
          <DocumentCard key={doc.id} doc={doc} onOpen={() => onOpen(doc.id)} />
        ))}
      </div>
    </div>
  );
}

function DocumentCard({ doc, onOpen }: { doc: DocumentListItem; onOpen: () => void }) {
  const { rev, isApproved } = parseCode(doc.code);
  return (
    <div
      onClick={onOpen}
      className={cn(
        "group rounded-lg border border-border bg-card p-3 cursor-pointer",
        "hover:border-primary/40 hover:shadow-[0_0_16px_rgba(239,84,37,0.10)] transition-all duration-200",
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-[11px] font-semibold text-primary">{doc.code}</span>
        <ChevronRight className="size-3.5 text-muted-foreground/40 group-hover:text-primary transition-colors" />
      </div>
      <p className="mt-1.5 text-sm font-medium text-foreground leading-snug line-clamp-3">
        {doc.name}
      </p>
      <div className="mt-2 flex items-center gap-1.5">
        {isApproved ? (
          <span className="inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-700 dark:text-emerald-400">
            Approved · rev {rev}
          </span>
        ) : (
          <span className="inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-700 dark:text-amber-400">
            Pending
          </span>
        )}
        {!doc.active && (
          <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-muted text-muted-foreground">
            <Archive className="size-2.5" />
            Archived
          </span>
        )}
      </div>
    </div>
  );
}

// ── States ────────────────────────────────────────────────────────────────────

function BoardSkeleton() {
  return (
    <div className="flex gap-4 items-start">
      {Array.from({ length: 4 }).map((_, c) => (
        <div key={c} className="w-72 shrink-0 rounded-xl border border-border bg-muted/30">
          <div className="h-10 border-b border-border bg-card/80 rounded-t-xl animate-pulse" />
          <div className="flex flex-col gap-2 p-2">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="rounded-lg border border-border bg-card p-3 animate-pulse space-y-2">
                <div className="h-2.5 bg-muted rounded w-16" />
                <div className="h-3 bg-muted rounded w-full" />
                <div className="h-3 bg-muted rounded w-2/3" />
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

function EmptyState({
  search,
  active,
  onClear,
  reviewFiltered,
  onClearReview,
}: {
  search: string;
  active: boolean;
  onClear: () => void;
  reviewFiltered: boolean;
  onClearReview: () => void;
}) {
  return (
    <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
      <FileText className="size-12 text-primary/20" />
      <p className="text-sm font-semibold text-foreground">
        {search
          ? "No SOPs match your search"
          : reviewFiltered
            ? "No SOPs match this review filter"
            : active
              ? "No active SOPs yet"
              : "No archived SOPs"}
      </p>
      {search && (
        <Button variant="ghost" size="sm" onClick={onClear}>
          Clear search
        </Button>
      )}
      {!search && reviewFiltered && (
        <Button variant="ghost" size="sm" onClick={onClearReview}>
          Show all
        </Button>
      )}
    </div>
  );
}
