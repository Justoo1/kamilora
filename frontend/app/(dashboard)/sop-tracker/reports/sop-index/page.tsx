"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import Link from "next/link";
import {
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Hash,
  Loader2,
  Plus,
  Printer,
  RefreshCw,
  Search,
  Trash2,
} from "lucide-react";

import { cn } from "@/lib/utils";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { ReportShell } from "@/components/sop-tracker/ReportShell";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  createSopIndexSnapshot,
  deleteSopIndexSnapshot,
  fetchSopIndexPdf,
  fetchSopIndexSnapshotPdf,
  getSopIndex,
  getSopIndexSnapshot,
  getSopIndexSnapshots,
  regenerateSopIndexSnapshot,
  type SopIndexCategory,
  type SopIndexSnapshotCategoryItem,
  type SopIndexSnapshotListItem,
} from "@/lib/sop-tracker";

export default function SopIndexPage() {
  return (
    <PermissionGate appId="sop_tracker" action="read" fallback={<AccessDenied />}>
      <SopIndex />
    </PermissionGate>
  );
}

// ── Shared category card (Live + Snapshots render the same shape) ───────────

interface CardDoc {
  key: string;
  name: string;
  code: string | null;
  href: string | null;
}

interface CardCategory {
  key: string;
  code_prefix: string;
  type_name: string;
  is_internal: boolean;
  documents: CardDoc[];
}

type SortBy = "code" | "name";

const SORT_LABELS: Record<SortBy, string> = { code: "Code", name: "Title" };

function sortDocuments(documents: CardDoc[], sortBy: SortBy): CardDoc[] {
  return [...documents].sort((a, b) =>
    sortBy === "code"
      ? (a.code ?? "").localeCompare(b.code ?? "")
      : a.name.localeCompare(b.name),
  );
}

function sortCards(cards: CardCategory[], sortBy: SortBy): CardCategory[] {
  return cards.map((c) => ({ ...c, documents: sortDocuments(c.documents, sortBy) }));
}

function filterCards(cards: CardCategory[], search: string): CardCategory[] {
  const q = search.trim().toLowerCase();
  if (!q) return cards;
  return cards
    .map((c) => ({
      ...c,
      documents: c.documents.filter(
        (d) => (d.code ?? "").toLowerCase().includes(q) || d.name.toLowerCase().includes(q),
      ),
    }))
    .filter((c) => c.documents.length > 0);
}

function SearchControl({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="relative w-full max-w-[16rem]">
      <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
      <Input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Search by code or title…"
        className="pl-8 h-8 text-xs"
      />
    </div>
  );
}

function SortControl({
  sortBy,
  onChange,
}: {
  sortBy: SortBy;
  onChange: (sortBy: SortBy) => void;
}) {
  return (
    <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
      <span className="pl-1.5 pr-1 text-xs text-muted-foreground">Sort by</span>
      {(["code", "name"] as SortBy[]).map((s) => (
        <button
          key={s}
          onClick={() => onChange(s)}
          className={cn(
            "rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
            sortBy === s
              ? "bg-card text-foreground shadow-sm"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {SORT_LABELS[s]}
        </button>
      ))}
    </div>
  );
}

function CategoryCard({ category }: { category: CardCategory }) {
  return (
    <section className="rounded-xl border border-border bg-card">
      <div className="flex items-center gap-2 px-4 py-2.5 rounded-t-xl border-b border-border bg-muted/30">
        <span className="inline-flex items-center gap-1 font-mono text-xs font-semibold text-primary">
          <Hash className="size-3" />
          {category.code_prefix}
        </span>
        <h3 className="text-sm font-semibold text-foreground">{category.type_name}</h3>
        {category.is_internal && (
          <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-muted text-muted-foreground">
            Business proc.
          </span>
        )}
        <span className="ml-auto text-xs text-muted-foreground">
          {category.documents.length}
        </span>
      </div>
      <ul className="divide-y divide-border">
        {category.documents.map((d) =>
          d.href ? (
            <li key={d.key}>
              <Link
                href={d.href}
                className="flex items-center gap-3 px-4 py-2.5 text-sm hover:bg-muted/40"
              >
                <span className="font-mono text-xs text-primary shrink-0 w-24 truncate">
                  {d.code ?? "—"}
                </span>
                <span className="flex-1 text-foreground truncate">{d.name}</span>
              </Link>
            </li>
          ) : (
            <li
              key={d.key}
              className="flex items-center gap-3 px-4 py-2.5 text-sm text-muted-foreground"
            >
              <span className="font-mono text-xs shrink-0 w-24 truncate">{d.code ?? "—"}</span>
              <span className="flex-1 truncate">{d.name} (deleted)</span>
            </li>
          ),
        )}
      </ul>
    </section>
  );
}

function liveCategoriesToCards(categories: SopIndexCategory[]): CardCategory[] {
  return categories
    .filter((c) => c.documents.length > 0)
    .map((c) => ({
      key: c.type_id,
      code_prefix: c.code_prefix,
      type_name: c.type_name,
      is_internal: c.is_internal,
      documents: c.documents.map((d) => ({
        key: d.id,
        name: d.name,
        code: d.code,
        href: `/sop-tracker/documents/${d.id}`,
      })),
    }));
}

function snapshotCategoriesToCards(
  categories: SopIndexSnapshotCategoryItem[],
): CardCategory[] {
  return categories
    .filter((c) => c.documents.length > 0)
    .map((c) => ({
      key: c.id,
      code_prefix: c.code_prefix,
      type_name: c.type_name,
      is_internal: c.is_internal,
      documents: c.documents.map((d) => ({
        key: d.id,
        name: d.name,
        code: d.code,
        href: d.document_id ? `/sop-tracker/documents/${d.document_id}` : null,
      })),
    }));
}

// ── Page ──────────────────────────────────────────────────────────────────────

type Tab = "live" | "snapshots";

function SopIndex() {
  const [tab, setTab] = useState<Tab>("live");
  const [sortBy, setSortBy] = useState<SortBy>("code");
  const [search, setSearch] = useState("");
  const perms = useAppPermissions("sop_tracker");

  return (
    <div className="flex flex-col h-full">
      <div className="px-4 sm:px-6 pt-4 flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 w-fit">
        {(["live", "snapshots"] as const).map((t) => (
          <button
            key={t}
            onClick={() => {
              setTab(t);
              setSearch("");
            }}
            className={cn(
              "rounded-md px-3 py-1 text-xs font-medium transition-colors",
              tab === t
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {t === "live" ? "Live" : "Snapshots"}
          </button>
        ))}
      </div>
      {tab === "live" ? (
        <LiveTab sortBy={sortBy} onSortChange={setSortBy} search={search} onSearchChange={setSearch} />
      ) : (
        <SnapshotsTab
          canManage={perms.has("manage_index_snapshots")}
          sortBy={sortBy}
          onSortChange={setSortBy}
          search={search}
          onSearchChange={setSearch}
        />
      )}
    </div>
  );
}

// ── Live tab (unchanged behavior, just extracted) ────────────────────────────

function LiveTab({
  sortBy,
  onSortChange,
  search,
  onSearchChange,
}: {
  sortBy: SortBy;
  onSortChange: (sortBy: SortBy) => void;
  search: string;
  onSearchChange: (search: string) => void;
}) {
  const [includeInternal, setIncludeInternal] = useState(false);

  const { data: categories = [], isLoading: loading, error } = useQuery({
    queryKey: queryKeys.sopTracker.reports.sopIndex({ includeInternal }),
    queryFn: () => getSopIndex(includeInternal),
  });

  const cards = sortCards(liveCategoriesToCards(categories), sortBy);
  const totalDocs = cards.reduce((n, c) => n + c.documents.length, 0);
  const filteredCards = filterCards(cards, search);
  const filteredDocs = filteredCards.reduce((n, c) => n + c.documents.length, 0);

  const [pdfLoading, setPdfLoading] = useState(false);
  async function handleViewPdf() {
    if (pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchSopIndexPdf(includeInternal);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } finally {
      setPdfLoading(false);
    }
  }

  return (
    <>
      <ReportShell
        title="SOP index"
        description="Every document grouped by category."
        loading={loading}
        error={error?.message ?? null}
        isEmpty={filteredDocs === 0}
        emptyText={totalDocs === 0 ? "No documents to index." : "No documents match your search."}
        toolbar={
          <>
            <SearchControl value={search} onChange={onSearchChange} />
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground cursor-pointer">
              <input
                type="checkbox"
                checked={includeInternal}
                onChange={(e) => setIncludeInternal(e.target.checked)}
                className="size-3.5 rounded border-input"
              />
              Include business procedures
            </label>
            <SortControl sortBy={sortBy} onChange={onSortChange} />
            <button
              onClick={handleViewPdf}
              disabled={totalDocs === 0 || pdfLoading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-40 transition-colors"
            >
              {pdfLoading ? <Loader2 className="size-3.5 animate-spin" /> : <Printer className="size-3.5" />}
              {pdfLoading ? "Generating…" : "Print"}
            </button>
          </>
        }
      >
        <div className="space-y-5">
          {filteredCards.map((c) => (
            <CategoryCard key={c.key} category={c} />
          ))}
        </div>
      </ReportShell>
    </>
  );
}

// ── Snapshots tab ─────────────────────────────────────────────────────────────

function SnapshotsTab({
  canManage,
  sortBy,
  onSortChange,
  search,
  onSearchChange,
}: {
  canManage: boolean;
  sortBy: SortBy;
  onSortChange: (sortBy: SortBy) => void;
  search: string;
  onSearchChange: (search: string) => void;
}) {
  const qc = useQueryClient();
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<SopIndexSnapshotListItem | null>(null);
  const [createError, setCreateError] = useState<string | null>(null);

  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.sopTracker.reports.sopIndexSnapshots.all(),
    queryFn: getSopIndexSnapshots,
  });
  const items = data?.items ?? [];

  const { mutate: generate, isPending: generating } = useMutation({
    mutationFn: () => createSopIndexSnapshot({}),
    onSuccess: (created) => {
      setCreateError(null);
      qc.invalidateQueries({ queryKey: queryKeys.sopTracker.reports.sopIndexSnapshots.all() });
      setExpandedId(created.id);
    },
    onError: (err) =>
      setCreateError(err instanceof Error ? err.message : "Failed to generate snapshot."),
  });

  return (
    <>
    {createError && (
      <div className="mx-4 sm:mx-6 mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        <AlertCircle className="size-4 shrink-0" />
        {createError}
      </div>
    )}
    <ReportShell
      title="SOP index snapshots"
      description="Named, dated freezes of the index — reopen an old one to see what it looked like then."
      loading={loading}
      error={error?.message ?? null}
      isEmpty={items.length === 0}
      emptyText="No snapshots yet."
      toolbar={
        <>
          <SearchControl value={search} onChange={onSearchChange} />
          <SortControl sortBy={sortBy} onChange={onSortChange} />
          {canManage && (
            <button
              onClick={() => generate()}
              disabled={generating}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
            >
              {generating ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Plus className="size-3.5" />
              )}
              Generate snapshot
            </button>
          )}
        </>
      }
    >
      <div className="space-y-2">
        {items.map((item) => (
          <SnapshotRow
            key={item.id}
            item={item}
            expanded={expandedId === item.id}
            onToggle={() => setExpandedId(expandedId === item.id ? null : item.id)}
            canManage={canManage}
            onDelete={() => setDeleteTarget(item)}
            sortBy={sortBy}
            search={search}
          />
        ))}
      </div>
    </ReportShell>

    <Modal
      open={!!deleteTarget}
      onClose={() => setDeleteTarget(null)}
      title="Delete Snapshot"
    >
      <p className="text-sm text-muted-foreground">
        Are you sure you want to delete <strong>{deleteTarget?.name}</strong>? This
        cannot be undone.
      </p>
      <div className="mt-5 flex justify-end gap-2">
        <button
          onClick={() => setDeleteTarget(null)}
          className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
        >
          Cancel
        </button>
        <button
          onClick={async () => {
            if (!deleteTarget) return;
            await deleteSopIndexSnapshot(deleteTarget.id);
            if (expandedId === deleteTarget.id) setExpandedId(null);
            qc.invalidateQueries({ queryKey: queryKeys.sopTracker.reports.sopIndexSnapshots.all() });
            setDeleteTarget(null);
          }}
          className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
        >
          Delete
        </button>
      </div>
    </Modal>
    </>
  );
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function SnapshotRow({
  item,
  expanded,
  onToggle,
  canManage,
  onDelete,
  sortBy,
  search,
}: {
  item: SopIndexSnapshotListItem;
  expanded: boolean;
  onToggle: () => void;
  canManage: boolean;
  onDelete: () => void;
  sortBy: SortBy;
  search: string;
}) {
  const qc = useQueryClient();

  const { data: detail, isLoading: detailLoading } = useQuery({
    queryKey: queryKeys.sopTracker.reports.sopIndexSnapshots.detail(item.id),
    queryFn: () => getSopIndexSnapshot(item.id),
    enabled: expanded,
  });
  const snapshotCards = filterCards(
    sortCards(snapshotCategoriesToCards(detail?.categories ?? []), sortBy),
    search,
  );

  const { mutate: regenerate, isPending: regenerating } = useMutation({
    mutationFn: () => regenerateSopIndexSnapshot(item.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sopTracker.reports.sopIndexSnapshots.all() });
      qc.invalidateQueries({
        queryKey: queryKeys.sopTracker.reports.sopIndexSnapshots.detail(item.id),
      });
    },
  });

  const [printing, setPrinting] = useState(false);

  async function handlePrint() {
    setPrinting(true);
    try {
      const blob = await fetchSopIndexSnapshotPdf(item.id);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
      // The PDF endpoint marks the snapshot printed server-side.
      qc.invalidateQueries({ queryKey: queryKeys.sopTracker.reports.sopIndexSnapshots.all() });
    } finally {
      setPrinting(false);
    }
  }

  return (
    <div className="rounded-xl border border-border bg-card">
      <div
        role="button"
        tabIndex={0}
        onClick={onToggle}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            onToggle();
          }
        }}
        className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-muted/30 rounded-xl cursor-pointer"
      >
        {expanded ? (
          <ChevronDown className="size-4 text-muted-foreground shrink-0" />
        ) : (
          <ChevronRight className="size-4 text-muted-foreground shrink-0" />
        )}
        <div className="flex-1 min-w-0">
          <p className="text-sm font-medium text-foreground truncate">{item.name}</p>
          <p className="text-[11px] text-muted-foreground">
            Generated {formatDate(item.created_at)} · {item.category_count} categories ·{" "}
            {item.document_count} documents
            {item.last_printed_at && <> · last printed {formatDate(item.last_printed_at)}</>}
          </p>
        </div>
        {canManage && (
          <div className="flex items-center gap-1 shrink-0" onClick={(e) => e.stopPropagation()}>
            <button
              onClick={() => regenerate()}
              disabled={regenerating}
              title="Regenerate from current data"
              className="inline-flex items-center justify-center size-8 rounded-md text-muted-foreground hover:bg-muted disabled:opacity-40"
            >
              {regenerating ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <RefreshCw className="size-3.5" />
              )}
            </button>
            <button
              onClick={onDelete}
              title="Delete snapshot"
              className="inline-flex items-center justify-center size-8 rounded-md text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
            >
              <Trash2 className="size-3.5" />
            </button>
          </div>
        )}
      </div>

      {expanded && (
        <div className="border-t border-border px-4 py-4">
          <div className="flex justify-end mb-3">
            <button
              onClick={handlePrint}
              disabled={printing}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
            >
              {printing ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Printer className="size-3.5" />
              )}
              {printing ? "Generating…" : "Print"}
            </button>
          </div>
          {detailLoading ? (
            <div className="flex items-center justify-center py-8">
              <Loader2 className="size-5 text-muted-foreground animate-spin" />
            </div>
          ) : snapshotCards.length === 0 ? (
            <p className="text-sm text-muted-foreground text-center py-8">
              No documents match your search.
            </p>
          ) : (
            <div className="space-y-4">
              {snapshotCards.map((c) => (
                <CategoryCard key={c.key} category={c} />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

