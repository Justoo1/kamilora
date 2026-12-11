"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient, type InfiniteData } from "@tanstack/react-query";
import {
  DndContext,
  PointerSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";

import {
  AlertCircle,
  ClipboardList,
  Columns3,
  List,
  Loader2,
  Plus,
  Search,
  UserPlus,
} from "lucide-react";

import {
  CASE_PAGER_SCOPE,
  PRIORITY_LABELS,
  STATE_LABELS,
  bulkAssignCases,
  bulkDeleteCases,
  fetchCareTypes,
  fetchCases,
  fetchVetOptions,
  takeCase,
  transitionCase,
  type CaseListItem,
  type CasePriority,
  type CaseState,
  type BulkResult,
  type Page,
  type VetCase,
  VET_LIMITS,
} from "@/lib/veterinary";
import { ariaSort, nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { rememberRecordIds, rememberRecordList } from "@/lib/record-pager";
import { toast } from "@/lib/toast";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useAppPermissions } from "@/lib/use-app-permissions";

import { FilterCheck, FilterSelect, GhostButton, Pager } from "@/components/erp";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SortHeader } from "@/components/shared/SortHeader";

import { cn } from "@/lib/utils";

import { AssignDialog, CompleteCaseDialog } from "./CaseDialogs";
import {
  CareTypeChip,
  OverdueBadge,
  PriorityBadge,
  StateBadge,
  careColor,
  CareIcon,
  messageFor,
  timeAgo,
  useVetDates,
} from "./ui";

const FILTER_DEFAULTS = {
  view: "list" as "list" | "board",
  q: "",
  // "open" (draft/submitted/in progress) by default — the working set. "all"
  // is an explicit token because an empty string reads as "default".
  state: "open",
  priority: "" as CasePriority | "",
  care_type_id: "",
  assigned_to: "",
  requested_by: "",
  overdue: false,
  unassigned: false,
  // Click-a-heading sort (CLAUDE.md): empty = the addon's queue order.
  sort: "",
  dir: "asc" as SortDir,
  page: 1,
};

/** The list's sortable columns: heading → API sort key. */
const COLUMNS: { label: string; field: string }[] = [
  { label: "Case", field: "number" },
  { label: "Animal(s)", field: "animal" },
  { label: "Care type", field: "care_type" },
  { label: "Priority", field: "priority" },
  { label: "Status", field: "state" },
  { label: "Requested", field: "request_date" },
  { label: "Assigned to", field: "assigned_to" },
  { label: "Due", field: "due_at" },
];

/** "3 deleted. 1 couldn't be: VET00012 has 1 treatment plan…" */
function bulkMessage(result: BulkResult, verb: string): string | null {
  if (result.failed.length === 0) return null;
  const done = result.done_ids.length;
  return `${done ? `${done} ${verb}. ` : ""}${result.failed.length} couldn't be: ${result.failed
    .map((f) => f.reason)
    .join(" ")}`;
}

const PAGE_SIZE = 25;
const BOARD_PAGE = 15;
const BOARD_COLUMNS: CaseState[] = ["draft", "submitted", "in_progress", "completed"];

function titleFor(f: typeof FILTER_DEFAULTS): string {
  if (f.assigned_to === "me") return "My Tasks";
  if (f.requested_by === "me") return "My Requests";
  if (f.state === "completed") return "Completed Cases";
  if (f.overdue) return "Overdue Cases";
  if (f.unassigned) return "Awaiting Triage";
  return "Cases";
}

function SkeletonRow() {
  return (
    <tr className="animate-pulse border-b border-border">
      {Array.from({ length: 8 }).map((_, i) => (
        <td key={i} className="px-4 py-3">
          <div className="h-3 w-20 rounded bg-muted" />
        </td>
      ))}
    </tr>
  );
}

// ── Board ────────────────────────────────────────────────────────────────

function BoardCard({
  item,
  selected,
  onToggle,
  onOpen,
}: {
  item: CaseListItem;
  selected: boolean;
  onToggle: () => void;
  onOpen: (id: string) => void;
}) {
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({
    id: item.id,
    data: { item },
  });
  return (
    <div
      ref={setNodeRef}
      style={transform ? { transform: `translate3d(${transform.x}px, ${transform.y}px, 0)` } : undefined}
      className={cn(
        "group relative rounded-lg border bg-card p-3 shadow-sm transition-shadow",
        selected ? "border-primary ring-1 ring-primary/30" : "border-border",
        isDragging && "z-50 shadow-lg ring-2 ring-primary/40",
        item.priority === "urgent" && "border-l-4 border-l-rose-500",
      )}
    >
      <div {...listeners} {...attributes} className="cursor-grab active:cursor-grabbing">
        <div className="flex items-start justify-between gap-2">
          <span className="font-mono text-[11px] text-muted-foreground">{item.number}</span>
          <div className="flex items-center gap-1">
            {item.is_overdue && <OverdueBadge />}
            <PriorityBadge priority={item.priority} />
          </div>
        </div>
        <Link
          href={`/veterinary/cases/${item.id}`}
          onPointerDown={(e) => e.stopPropagation()}
          onClick={() => onOpen(item.id)}
          className="mt-1 block text-sm font-medium text-foreground hover:text-primary hover:underline"
        >
          {item.animals.map((a) => a.name).join(", ")}
        </Link>
        <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{item.title || item.description}</p>
        <div className="mt-2 flex items-center justify-between gap-2">
          <span className={cn("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px]", careColor(item.care_type.color).chip)}>
            <CareIcon name={item.care_type.icon} className="size-3" />
            {item.care_type.name}
          </span>
          <span className="truncate text-[11px] text-muted-foreground">{item.assigned_to?.name ?? "Unassigned"}</span>
        </div>
      </div>
      <input
        type="checkbox"
        checked={selected}
        onChange={onToggle}
        onPointerDown={(e) => e.stopPropagation()}
        aria-label={`Select ${item.number}`}
        className={cn(
          "absolute -left-1.5 -top-1.5 size-4 cursor-pointer rounded",
          selected ? "opacity-100" : "opacity-0 group-hover:opacity-100",
        )}
      />
    </div>
  );
}

function BoardColumn({
  state,
  params,
  selected,
  onToggle,
  onOpen,
}: {
  state: CaseState;
  params: Record<string, unknown>;
  selected: Set<string>;
  onToggle: (id: string) => void;
  onOpen: (id: string) => void;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: state });
  const query = useInfiniteQuery({
    queryKey: queryKeys.veterinary.cases.list({ ...params, state, board: true }),
    // Done work reads newest-first; open work keeps the queue order.
    queryFn: ({ pageParam }) =>
      fetchCases({
        ...params,
        state,
        sort: state === "completed" ? "-completed_at" : (params.sort as string | undefined),
        page: pageParam,
        size: BOARD_PAGE,
      }),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.page < last.pages ? last.page + 1 : undefined),
  });
  const items = query.data?.pages.flatMap((p) => p.items) ?? [];
  const total = query.data?.pages[0]?.total ?? 0;
  return (
    <div className="flex min-w-0 flex-col">
      <div className="flex items-center justify-between px-1 pb-2">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{STATE_LABELS[state]}</h3>
        <span className="flex h-5 min-w-5 items-center justify-center rounded-full bg-muted px-1.5 text-[10px] font-medium text-muted-foreground">
          {query.isLoading ? "…" : total}
        </span>
      </div>
      <div
        ref={setNodeRef}
        className={cn(
          "flex min-h-32 flex-1 flex-col gap-2 rounded-xl border bg-muted/10 p-2 transition-colors",
          isOver ? "border-primary bg-primary/5" : "border-border",
        )}
      >
        {query.isLoading ? (
          Array.from({ length: 2 }).map((_, i) => <div key={i} className="h-24 animate-pulse rounded-lg bg-muted/40" />)
        ) : items.length === 0 ? (
          <p className="px-2 py-4 text-center text-xs text-muted-foreground">Nothing here</p>
        ) : (
          items.map((item) => (
            <BoardCard key={item.id} item={item} selected={selected.has(item.id)} onToggle={() => onToggle(item.id)} onOpen={onOpen} />
          ))
        )}
        {query.hasNextPage && (
          <button
            type="button"
            onClick={() => query.fetchNextPage()}
            disabled={query.isFetchingNextPage}
            className="mt-1 flex items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs font-medium text-primary hover:bg-primary/5 disabled:opacity-60"
          >
            {query.isFetchingNextPage && <Loader2 className="size-3 animate-spin" />}
            Load more ({total - items.length})
          </button>
        )}
      </div>
    </div>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────

function CaseListInner() {
  const router = useRouter();
  const qc = useQueryClient();
  const perms = useAppPermissions("veterinary");
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  // The list/board toggle and the page are where you are, not what you
  // filtered — "Clear" should not appear for them, nor wipe the view.
  // Sorting reorders; it doesn't filter (CB-16).
  const isFiltered = (Object.keys(FILTER_DEFAULTS) as (keyof typeof FILTER_DEFAULTS)[]).some(
    (k) => !["view", "page", "sort", "dir"].includes(k) && filters[k] !== FILTER_DEFAULTS[k],
  );
  const { formatDate } = useVetDates();
  const [bulkError, setBulkError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [assignOpen, setAssignOpen] = useState(false);
  const [completing, setCompleting] = useState<CaseListItem | null>(null);
  const [boardError, setBoardError] = useState<string | null>(null);

  const { data: careTypes = [] } = useQuery({
    queryKey: queryKeys.veterinary.careTypes(),
    queryFn: () => fetchCareTypes(),
    staleTime: 5 * 60_000,
  });
  const { data: vets = [] } = useQuery({
    queryKey: queryKeys.veterinary.vets(),
    queryFn: fetchVetOptions,
    staleTime: 5 * 60_000,
  });

  const baseParams = {
    q: filters.q || undefined,
    priority: filters.priority || undefined,
    care_type_id: filters.care_type_id || undefined,
    assigned_to: filters.assigned_to || undefined,
    requested_by: filters.requested_by || undefined,
    overdue: filters.overdue || undefined,
    unassigned: filters.unassigned || undefined,
    // Omitted entirely when no heading was clicked, so the backend's own
    // default order (the addon's: priority, then newest) applies.
    sort: sortParam(filters.sort, filters.dir),
  };
  const listParams = {
    ...baseParams,
    state: filters.state === "all" ? undefined : filters.state,
    page: filters.page,
    size: PAGE_SIZE,
  };

  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: queryKeys.veterinary.cases.list(listParams),
    queryFn: () => fetchCases(listParams),
    enabled: filters.view === "list",
  });
  const rows = data?.items ?? [];
  const allOnPage = rows.length > 0 && rows.every((r) => selected.has(r.id));

  // Opening a case saves this page and the list's query, so the case page's
  // ‹ › step through the list in this order, loading further pages as needed.
  function openCase(caseId: string) {
    const { page, size, ...query } = listParams;
    rememberRecordList(
      CASE_PAGER_SCOPE,
      { total: data?.total ?? rows.length, pageSize: size, pages: { [data?.page ?? page]: rows.map((r) => r.id) }, query },
      caseId,
    );
    router.push(`/veterinary/cases/${caseId}`);
  }

  // From the board: the cards loaded so far, column by column, top to bottom.
  function openFromBoard(caseId: string) {
    const ids = BOARD_COLUMNS.flatMap(
      (state) =>
        qc
          .getQueryData<InfiniteData<Page<CaseListItem>>>(
            queryKeys.veterinary.cases.list({ ...baseParams, state, board: true }),
          )
          ?.pages.flatMap((p) => p.items.map((i) => i.id)) ?? [],
    );
    rememberRecordIds(CASE_PAGER_SCOPE, ids, caseId);
  }

  const change = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };
  const toggle = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const invalidate = () => qc.invalidateQueries({ queryKey: queryKeys.veterinary.cases.all() });

  const del = useMutation({
    mutationFn: () => bulkDeleteCases([...selected]),
    onSuccess: (result) => {
      setSelected(new Set(result.failed.map((f) => f.id)));
      setConfirmDelete(false);
      setBulkError(bulkMessage(result, "deleted"));
      if (result.done_ids.length) toast(`Deleted ${result.done_ids.length} case${result.done_ids.length === 1 ? "" : "s"}`);
      invalidate();
    },
  });
  const assign = useMutation({
    mutationFn: (userId: string) => bulkAssignCases([...selected], userId),
    onSuccess: (result) => {
      setSelected(new Set(result.failed.map((f) => f.id)));
      setAssignOpen(false);
      setBulkError(bulkMessage(result, "assigned"));
      if (result.done_ids.length) toast("Saved");
      invalidate();
    },
  });
  const onSort = (field: string) => change({ ...nextSort(filters, field), page: 1 });

  const move = useMutation({
    mutationFn: async ({ item, target }: { item: CaseListItem; target: CaseState }): Promise<VetCase | null> => {
      if (target === "submitted" && item.state === "draft") return transitionCase(item.id, { action: "submit" });
      if (target === "in_progress") {
        // A vet dragging a case into progress is taking it.
        if (perms.has("treat")) return takeCase(item.id);
        return transitionCase(item.id, { action: "start" });
      }
      // Cancelling and reopening need a reason — done from the case page.
      throw new Error(`A ${STATE_LABELS[item.state].toLowerCase()} case can't be moved to ${STATE_LABELS[target]}.`);
    },
    onSuccess: () => {
      setBoardError(null);
      toast("Saved");
      invalidate();
    },
    onError: (err) => setBoardError(messageFor(err)),
  });

  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));

  function onDragEnd(e: DragEndEvent) {
    const item = e.active.data.current?.item as CaseListItem | undefined;
    const target = e.over?.id as CaseState | undefined;
    if (!item || !target || target === item.state) return;
    if (target === "completed") {
      if (item.state !== "in_progress") {
        setBoardError("Only an in-progress case can be completed.");
        return;
      }
      setCompleting(item);
      return;
    }
    move.mutate({ item, target });
  }

  const title = titleFor(filters);
  const careOptions = useMemo(
    () => [{ value: "", label: "All care types" }, ...careTypes.map((c) => ({ value: c.id, label: c.name }))],
    [careTypes],
  );
  const assigneeOptions = useMemo(
    () => [
      { value: "", label: "Anyone" },
      { value: "me", label: "Me" },
      ...vets.map((v) => ({ value: v.id, label: v.name })),
    ],
    [vets],
  );

  return (
    <div className="flex h-full flex-col">
      {/* Header */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Veterinary Care</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">{title}</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {selected.size > 0 && (
            <>
              <span className="text-xs text-muted-foreground">{selected.size} selected</span>
              <PermissionGate appId="veterinary" action="treat">
                <GhostButton onClick={() => setAssignOpen(true)}>
                  <UserPlus className="size-3.5" /> Assign
                </GhostButton>
              </PermissionGate>
              <PermissionGate appId="veterinary" action="delete">
                <GhostButton onClick={() => setConfirmDelete(true)}>Delete ({selected.size})</GhostButton>
              </PermissionGate>
            </>
          )}
          <div className="flex items-center rounded-lg border border-border bg-muted/40 p-0.5">
            {(["list", "board"] as const).map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => change({ view: v, page: 1 })}
                aria-pressed={filters.view === v}
                className={cn(
                  "flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium",
                  filters.view === v ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
                )}
              >
                {v === "list" ? <List className="size-3.5" /> : <Columns3 className="size-3.5" />}
                {v === "list" ? "List" : "Board"}
              </button>
            ))}
          </div>
          <PermissionGate appId="veterinary" action="create">
            <Link
              href="/veterinary/cases/new"
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90"
            >
              <Plus className="size-3.5" /> New request
            </Link>
          </PermissionGate>
        </div>
      </div>

      {/* Filters */}
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-card px-4 py-2.5">
        <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            type="search"
            value={filters.q}
            maxLength={VET_LIMITS.search}
            onChange={(e) => change({ q: e.target.value, page: 1 })}
            aria-label="Search cases"
            placeholder="Case number, animal, description…"
            className="h-8 w-full rounded-md border border-transparent bg-muted/70 pl-8 pr-3 text-sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none"
          />
        </div>
        {filters.view === "list" && (
          <FilterSelect value={filters.state} onChange={(e) => change({ state: e.target.value, page: 1 })} aria-label="Status">
            <option value="open">Open</option>
            <option value="all">All statuses</option>
            {(Object.keys(STATE_LABELS) as CaseState[]).map((s) => (
              <option key={s} value={s}>{STATE_LABELS[s]}</option>
            ))}
          </FilterSelect>
        )}
        <FilterSelect
          value={filters.priority}
          onChange={(e) => change({ priority: e.target.value as CasePriority | "", page: 1 })}
          aria-label="Priority"
        >
          <option value="">Any priority</option>
          {(Object.keys(PRIORITY_LABELS) as CasePriority[]).map((p) => (
            <option key={p} value={p}>{PRIORITY_LABELS[p]}</option>
          ))}
        </FilterSelect>
        <SearchableSelect
          className="sm:w-44"
          value={filters.care_type_id}
          onChange={(v) => change({ care_type_id: v, page: 1 })}
          options={careOptions}
          placeholder="All care types"
        />
        <SearchableSelect
          className="sm:w-44"
          value={filters.assigned_to}
          onChange={(v) => change({ assigned_to: v, page: 1 })}
          options={assigneeOptions}
          placeholder="Assigned to anyone"
        />
        <FilterCheck label="Overdue" checked={filters.overdue} onChange={(v) => change({ overdue: v, page: 1 })} />
        <FilterCheck label="Unassigned" checked={filters.unassigned} onChange={(v) => change({ unassigned: v, page: 1 })} />
        {isFiltered && (
          <button
            type="button"
            onClick={() => {
              setSelected(new Set());
              // Clear filters; keep the view and the chosen sort.
              setFilters({ ...FILTER_DEFAULTS, view: filters.view, sort: filters.sort, dir: filters.dir });
            }}
            className="text-xs text-primary hover:underline"
          >
            Clear
          </button>
        )}
      </div>

      {(error || boardError || bulkError) && (
        <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-5 py-2.5 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {boardError ?? bulkError ?? messageFor(error)}
          {(boardError || bulkError) && (
            <button
              type="button"
              onClick={() => {
                setBoardError(null);
                setBulkError(null);
              }}
              className="ml-auto text-xs underline"
            >
              Dismiss
            </button>
          )}
        </div>
      )}

      {filters.view === "board" ? (
        <DndContext sensors={sensors} onDragEnd={onDragEnd}>
          <div className="flex-1 overflow-auto p-4">
            <div className="grid min-w-[960px] grid-cols-4 gap-4 pl-1.5 pt-1.5">
              {BOARD_COLUMNS.map((state) => (
                <BoardColumn key={state} state={state} params={baseParams} selected={selected} onToggle={toggle} onOpen={openFromBoard} />
              ))}
            </div>
            <p className="mt-3 text-[11px] text-muted-foreground">
              Drag a card to move it: Draft → Submitted submits it, → In Progress takes it, → Completed asks for the outcome.
              {move.isPending && " Saving…"}
            </p>
          </div>
        </DndContext>
      ) : (
        <>
          <div className="relative min-h-0 flex-1 overflow-auto bg-card">
            <table className="w-full min-w-[1080px] text-sm">
              <thead className="sticky top-0 z-10 border-b border-border bg-muted/40 backdrop-blur">
                <tr>
                  <th className="w-10 px-4 py-2.5">
                    <input
                      type="checkbox"
                      checked={allOnPage}
                      onChange={() =>
                        setSelected((prev) => {
                          const next = new Set(prev);
                          if (allOnPage) rows.forEach((r) => next.delete(r.id));
                          else rows.forEach((r) => next.add(r.id));
                          return next;
                        })
                      }
                      aria-label="Select all on this page"
                      className="size-3.5 cursor-pointer"
                    />
                  </th>
                  {COLUMNS.map((c) => (
                    <th
                      key={c.field}
                      aria-sort={ariaSort(c.field, filters)}
                      className="whitespace-nowrap px-4 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground"
                    >
                      <SortHeader field={c.field} state={filters} onSort={onSort}>
                        {c.label}
                      </SortHeader>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {isLoading
                  ? Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
                  : rows.map((r) => (
                      <tr
                        key={r.id}
                        onClick={() => openCase(r.id)}
                        className={cn(
                          "cursor-pointer transition-colors",
                          selected.has(r.id) ? "bg-primary/5 hover:bg-primary/10" : "hover:bg-muted/30",
                        )}
                      >
                        <td className="px-4 py-2.5" onClick={(e) => e.stopPropagation()}>
                          <input
                            type="checkbox"
                            checked={selected.has(r.id)}
                            onChange={() => toggle(r.id)}
                            aria-label={`Select ${r.number}`}
                            className="size-3.5 cursor-pointer"
                          />
                        </td>
                        <td className="px-4 py-2.5">
                          <p className="font-mono text-xs text-foreground">{r.number}</p>
                          <p className="max-w-[220px] truncate text-[11px] text-muted-foreground" title={r.title || r.description}>
                            {r.title || r.description}
                          </p>
                        </td>
                        <td className="px-4 py-2.5">
                          <p className="max-w-[220px] truncate font-medium text-foreground" title={r.animals.map((a) => a.name).join(", ")}>
                            {r.animals.map((a) => a.name).join(", ")}
                          </p>
                          <p className="text-[11px] text-muted-foreground">
                            {[r.animals[0]?.species, r.animals[0]?.location].filter(Boolean).join(" · ")}
                          </p>
                        </td>
                        <td className="px-4 py-2.5"><CareTypeChip careType={r.care_type} /></td>
                        <td className="px-4 py-2.5"><PriorityBadge priority={r.priority} /></td>
                        <td className="px-4 py-2.5">
                          <div className="flex items-center gap-1">
                            <StateBadge state={r.state} />
                            {r.is_overdue && <OverdueBadge />}
                          </div>
                        </td>
                        <td className="px-4 py-2.5">
                          <p className="text-xs text-foreground">{formatDate(r.request_date)}</p>
                          <p className="text-[11px] text-muted-foreground">{r.requested_by?.name ?? "—"}</p>
                        </td>
                        <td className="px-4 py-2.5 text-xs">
                          {r.assigned_to?.name ?? <span className="text-amber-600 dark:text-amber-400">Unassigned</span>}
                        </td>
                        <td className={cn("px-4 py-2.5 text-xs", r.is_overdue ? "font-medium text-rose-600" : "text-muted-foreground")}>
                          {r.state === "completed"
                            ? `Done ${timeAgo(r.completed_at)}`
                            : r.state === "cancelled"
                              ? STATE_LABELS.cancelled
                              : timeAgo(r.due_at)}
                        </td>
                      </tr>
                    ))}
              </tbody>
            </table>
            {!isLoading && rows.length === 0 && (
              <div className="flex flex-col items-center justify-center gap-3 py-20 text-center">
                <ClipboardList className="size-12 text-primary/20" />
                <p className="text-sm font-semibold text-foreground">No cases found</p>
                <p className="text-xs text-muted-foreground">
                  {isFiltered ? "Try clearing a filter." : "File a care request to get started."}
                </p>
              </div>
            )}
          </div>
          {data && (
            <div className="flex shrink-0 items-center justify-between gap-3 border-t border-border bg-card px-4 py-2.5">
              <Pager
                page={data.page}
                pages={data.pages}
                size={data.size}
                total={data.total}
                onPage={(page) => change({ page })}
                busy={isFetching}
                noun="cases"
              />
            </div>
          )}
        </>
      )}

      <ConfirmDialog
        open={confirmDelete}
        title={`Delete ${selected.size} case${selected.size === 1 ? "" : "s"}?`}
        message="Deleting removes the case, its notes and treatment plans. Cancel the case instead if it should stay on the record."
        confirmLabel="Delete"
        destructive
        pending={del.isPending}
        error={del.error ? messageFor(del.error) : undefined}
        onConfirm={() => del.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
      <AssignDialog
        open={assignOpen}
        title={`Assign ${selected.size} case${selected.size === 1 ? "" : "s"}`}
        onClose={() => setAssignOpen(false)}
        onAssign={(id) => assign.mutate(id)}
        pending={assign.isPending}
        error={assign.error}
      />
      {completing && (
        <CompleteCaseDialog
          open
          vetCase={{ ...completing, diagnosis: null, completion_notes: null }}
          onClose={() => setCompleting(null)}
          onDone={() => invalidate()}
        />
      )}
    </div>
  );
}

export function CaseListContent() {
  return (
    <PermissionGate appId="veterinary" action="read" fallback={<AccessDenied />}>
      <CaseListInner />
    </PermissionGate>
  );
}
