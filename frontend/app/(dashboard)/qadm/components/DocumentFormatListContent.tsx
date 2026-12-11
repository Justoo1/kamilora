"use client";

import { useRouter } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { FileText, LayoutGrid, LayoutList, Plus } from "lucide-react";

import {
  bulkDeleteDocumentFormats,
  getDocumentFormats,
  getDocumentFormatTypes,
  listDocumentFormatActions,
  DOCUMENT_FORMAT_KANBAN_STATES,
  DOCUMENT_FORMAT_PAGER_SCOPE,
  DOCUMENT_FORMAT_STATE_LABELS,
  type DocumentFormatListItem,
  type DocumentFormatState,
} from "@/lib/qadm";
import { queryKeys } from "@/lib/query-keys";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { rememberRecordList } from "@/lib/record-pager";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useSettings } from "@/context/settings-context";

import { PrimaryButton } from "@/components/erp";
import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { cn } from "@/lib/utils";
import {
  ONLY_DRAFT_HINT,
  QADM_PAGE_SIZES,
  QadmRecordList,
  QadmSearch,
  RowCheckbox,
  type Selection,
} from "./QadmRecordList";
import { StatusBadge } from "./StatusBadge";

// Two views over the same server-paged data: a list (default) and the legacy's
// Draft/DM/QA/SD/Completed kanban, grouped client-side by state within the
// current page. Both share the checkbox selection + bulk delete.
type ViewMode = "list" | "kanban";

// Column headings use the same labels as every badge and message (CB-17).
const COLUMNS: { state: DocumentFormatState; label: string }[] = DOCUMENT_FORMAT_KANBAN_STATES.map(
  (state) => ({ state, label: DOCUMENT_FORMAT_STATE_LABELS[state] }),
);

const FILTER_DEFAULTS = {
  q: "",
  view: "list",
  page: 1,
  size: QADM_PAGE_SIZES[0],
  sort: "",
  dir: "asc" as SortDir,
};

function CardSkeleton() {
  return (
    <div className="rounded-lg border border-border bg-card p-3 animate-pulse flex flex-col gap-2">
      <div className="h-3 bg-muted rounded w-20" />
      <div className="h-2.5 bg-muted rounded w-28" />
    </div>
  );
}

function DocumentFormatCard({
  item,
  selection,
  canDelete,
  onOpen,
}: {
  item: DocumentFormatListItem;
  selection: Selection;
  canDelete: boolean;
  onOpen: (item: DocumentFormatListItem) => void;
}) {
  const { formatDate } = useSettings();

  // The kanban card's "pending task" line reads from the ad-hoc follow-up
  // actions (mirrors the legacy's study.format.action), not the structured
  // checklist — see lib/qadm.ts's Document Format Action section.
  const { data: actions = [] } = useQuery({
    queryKey: queryKeys.qadm.documentFormats.actions(item.id),
    queryFn: () => listDocumentFormatActions(item.id),
    staleTime: 60 * 1000,
  });

  const pending = actions
    .filter((a) => a.state === "draft" || a.state === "in_progress")
    .sort((a, b) => (a.due_date ?? "9999-99-99").localeCompare(b.due_date ?? "9999-99-99"))[0];

  const isTerminal = item.state === "completed" || item.state === "cancelled";

  return (
    <div
      onClick={() => onOpen(item)}
      className="rounded-lg border border-border bg-card p-3 flex flex-col gap-2 cursor-pointer hover:border-primary/40 hover:shadow-sm transition-all"
    >
      <div className="flex items-center justify-between gap-2">
        <p className="font-mono text-sm font-semibold text-foreground">
          {item.production_number}
        </p>
        {canDelete && (
          <RowCheckbox
            label={`Select ${item.production_number}`}
            checked={selection.selected.has(item.id)}
            disabled={item.state !== "draft"}
            title={ONLY_DRAFT_HINT}
            onChange={() => selection.toggle(item.id)}
          />
        )}
      </div>

      {pending && (
        <div className="rounded-md bg-blue-50 dark:bg-blue-950 px-2 py-1.5 text-xs">
          <p className="font-medium text-blue-700 dark:text-blue-300">
            Pending Task: {pending.title}
          </p>
          {pending.due_date && (
            <p className="text-blue-700/70 dark:text-blue-300/70">
              Task Due: {formatDate(pending.due_date)}
            </p>
          )}
        </div>
      )}

      {item.state === "completed" ? null : item.due_date ? (
        <p className="flex items-center gap-2 text-xs text-muted-foreground">
          Deadline: {formatDate(item.due_date)}
          <OverdueBadge due={item.due_date} open={!isTerminal} />
        </p>
      ) : null}
    </div>
  );
}

function KanbanColumn({
  label,
  items,
  loading,
  selection,
  canDelete,
  onOpen,
}: {
  label: string;
  items: DocumentFormatListItem[];
  loading: boolean;
  selection: Selection;
  canDelete: boolean;
  onOpen: (item: DocumentFormatListItem) => void;
}) {
  return (
    <div className="flex flex-col w-72 shrink-0 gap-2">
      <div className="flex items-center justify-between px-1">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
          {label}
        </h2>
        {!loading && <span className="text-xs text-muted-foreground">{items.length}</span>}
      </div>
      <div className="flex flex-col gap-2">
        {loading ? (
          Array.from({ length: 3 }).map((_, i) => <CardSkeleton key={i} />)
        ) : items.length === 0 ? (
          <p className="text-xs text-muted-foreground px-1 py-2">None</p>
        ) : (
          items.map((item) => (
            <DocumentFormatCard
              key={item.id}
              item={item}
              selection={selection}
              canDelete={canDelete}
              onOpen={onOpen}
            />
          ))
        )}
      </div>
    </div>
  );
}

export function DocumentFormatListContent() {
  const router = useRouter();
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { q, page, size } = filters;
  const view: ViewMode = filters.view === "kanban" ? "kanban" : "list";
  const setView = (mode: ViewMode) => setFilters({ view: mode });
  const sort = sortParam(filters.sort, filters.dir);

  const query = { q: q.trim() || undefined, sort };
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: queryKeys.qadm.documentFormats.list({ page, size, q, sort }),
    queryFn: () => getDocumentFormats({ ...query, page, size }),
    placeholderData: keepPreviousData,
  });

  const { data: formatTypes = [] } = useQuery({
    queryKey: queryKeys.qadm.documentFormatTypes.list(true),
    queryFn: () => getDocumentFormatTypes(true),
    staleTime: 5 * 60 * 1000,
  });
  const formatTypeName = (id: string) => formatTypes.find((t) => t.id === id)?.name ?? "—";

  const items = data?.items ?? [];
  const byState = new Map<DocumentFormatState, DocumentFormatListItem[]>();
  for (const item of items) {
    const list = byState.get(item.state) ?? [];
    list.push(item);
    byState.set(item.state, list);
  }

  // This page in the order shown (the kanban: column by column) plus the query,
  // so the pager can load the next pages the same way.
  const kanban = view === "kanban";
  function rememberFormats(f: DocumentFormatListItem) {
    const ids = kanban
      ? COLUMNS.flatMap((col) => (byState.get(col.state) ?? []).map((r) => r.id))
      : items.map((r) => r.id);
    rememberRecordList(
      DOCUMENT_FORMAT_PAGER_SCOPE,
      {
        total: data?.total ?? 0,
        pageSize: size,
        pages: { [data?.page ?? page]: ids },
        query: kanban ? { ...query, kanban: true } : query,
      },
      f.id,
    );
  }
  function openCard(f: DocumentFormatListItem) {
    rememberFormats(f);
    router.push(`/qadm/document-formats/${f.id}`);
  }

  const toggle = (mode: ViewMode, Icon: typeof LayoutList, label: string) => (
    <button
      key={mode}
      type="button"
      aria-pressed={view === mode}
      onClick={() => setView(mode)}
      className={cn(
        "flex items-center gap-1 rounded px-2 py-1 text-xs",
        view === mode
          ? "bg-card font-medium text-foreground shadow-sm"
          : "text-muted-foreground hover:text-foreground",
      )}
    >
      <Icon className="size-3.5" />
      {label}
    </button>
  );

  return (
    <QadmRecordList<DocumentFormatListItem>
      title="Document Formats"
      crumbs={[{ label: "QADM", href: "/qadm" }]}
      noun="document format"
      icon={<FileText />}
      emptyTitle={q ? "No document formats match your search" : "No document formats found"}
      emptyHint={
        q
          ? "Try a different number, format type or study."
          : "Start one to begin tracking a study document through DM, QA and SD review."
      }
      sort={{ sort: filters.sort, dir: filters.dir }}
      onSort={(field) => setFilters({ ...nextSort(filters, field), page: 1 })}
      columns={[
        {
          label: "Number",
          sortKey: "production_number",
          render: (f) => <span className="font-mono text-foreground">{f.production_number}</span>,
        },
        {
          label: "Format Type",
          sortKey: "format_type",
          render: (f) => (
            <span className="block max-w-[16rem] truncate" title={formatTypeName(f.format_type_id)}>
              {formatTypeName(f.format_type_id)}
            </span>
          ),
        },
        {
          label: "State",
          sortKey: "state",
          render: (f) => (
            <StatusBadge status={f.state} label={DOCUMENT_FORMAT_STATE_LABELS[f.state]} />
          ),
        },
        {
          label: "Deadline",
          sortKey: "due_date",
          render: (f) => (
            <span className="inline-flex items-center gap-2 text-xs text-muted-foreground">
              {f.due_date ? formatDate(f.due_date) : "—"}
              <OverdueBadge
                due={f.due_date}
                open={f.state !== "completed" && f.state !== "cancelled"}
              />
            </span>
          ),
        },
      ]}
      rows={items}
      loading={isLoading}
      error={error}
      rowHref={(f) => `/qadm/document-formats/${f.id}`}
      rowLabel={(f) => f.production_number}
      onOpen={rememberFormats}
      isDeletable={(f) => f.state === "draft"}
      deleteAction="archive"
      bulkDelete={bulkDeleteDocumentFormats}
      invalidateKey={queryKeys.qadm.documentFormats.all()}
      pager={{
        page,
        pages: data?.pages ?? 1,
        size,
        total: data?.total ?? 0,
        onPage: (p) => setFilters({ page: p }),
        onSize: (s) => setFilters({ size: s, page: 1 }),
        busy: isFetching,
      }}
      filters={
        <>
          <QadmSearch
            value={q}
            onChange={(value) => setFilters({ q: value, page: 1 })}
            placeholder="Search number, format type or study…"
          />
          <div className="flex items-center gap-0.5 rounded-md bg-muted p-0.5">
            {toggle("list", LayoutList, "List")}
            {toggle("kanban", LayoutGrid, "Kanban")}
          </div>
        </>
      }
      actions={
        <PermissionGate appId="qadm" action="report_dm_action">
          <PrimaryButton onClick={() => router.push("/qadm/document-formats/new")}>
            <Plus className="size-3.5" />
            New Document Format
          </PrimaryButton>
        </PermissionGate>
      }
      customBody={
        view === "kanban"
          ? ({ selection, canDelete }) => (
              <div className="overflow-x-auto p-4">
                <div className="flex items-start gap-4 min-w-max">
                  {COLUMNS.map((col) => (
                    <KanbanColumn
                      key={col.state}
                      label={col.label}
                      items={byState.get(col.state) ?? []}
                      loading={isLoading}
                      selection={selection}
                      canDelete={canDelete}
                      onOpen={openCard}
                    />
                  ))}
                </div>
              </div>
            )
          : undefined
      }
    />
  );
}
