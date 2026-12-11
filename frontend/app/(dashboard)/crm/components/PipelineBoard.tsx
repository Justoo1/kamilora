"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  DndContext,
  DragOverlay,
  PointerSensor,
  closestCorners,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import {
  AlertCircle,
  CalendarClock,
  ChevronLeft,
  ChevronRight,
  Kanban,
  List,
  Loader2,
  Plus,
  Search,
  ThumbsDown,
  Trash2,
  X,
} from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { ACTIVITY_STATE_TONES, fetchMyActivities, nextActivityByRecord, type Activity } from "@/lib/activities";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { MarkLostDialog } from "@/app/(dashboard)/sales/components/MarkLostDialog";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import {
  bulkDeleteOpportunities,
  bulkMarkOpportunitiesLost,
  fetchPipeline,
  initials,
  markOpportunityLost,
  money,
  moveOpportunity,
  percent,
  userLabel,
  type CrmMarkLostPayload,
  type CrmOpportunity,
  type CrmPipeline,
  type CrmPipelineColumn,
  type FetchPipelineParams,
} from "@/lib/crm";
import { cn } from "@/lib/utils";
import { OpportunitiesList } from "./OpportunitiesList";
import { Stars } from "./Stars";

const COLLAPSE_KEY = "crm-pipeline-collapsed-columns";
const VIEW_KEY = "crm-pipeline-view";
type View = "board" | "list";
/** Cards shown per column before "Show more" — the board's pagination. */
const COLUMN_PAGE = 25;

function messageFor(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}

function readCollapsed(): Set<string> | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(COLLAPSE_KEY);
    return raw ? new Set<string>(JSON.parse(raw)) : null;
  } catch {
    return null;
  }
}

function writeCollapsed(ids: Set<string>) {
  try {
    window.localStorage.setItem(COLLAPSE_KEY, JSON.stringify([...ids]));
  } catch {
    /* private window, blocked storage — the board still works */
  }
}

/** The view last chosen on this browser, for an address that names none. */
function readView(): View | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(VIEW_KEY);
    return raw === "list" || raw === "board" ? raw : null;
  } catch {
    return null;
  }
}

function writeView(view: View) {
  try {
    window.localStorage.setItem(VIEW_KEY, view);
  } catch {
    /* as above */
  }
}

/** Move a card between columns in the cached board, for the optimistic drop. */
function moveCard(board: CrmPipeline, id: string, stageId: string): CrmPipeline {
  let moved: CrmOpportunity | null = null;
  const stripped = board.columns.map((c) => {
    const rest = c.opportunities.filter((o) => {
      if (o.id === id) {
        moved = o;
        return false;
      }
      return true;
    });
    return { ...c, opportunities: rest, count: rest.length };
  });
  if (!moved) return board;
  const card: CrmOpportunity = moved;
  return {
    ...board,
    columns: stripped.map((c) =>
      c.stage.id === stageId
        ? {
            ...c,
            opportunities: [
              {
                ...card,
                stage: { id: c.stage.id, name: c.stage.name, kind: c.stage.kind, sequence: c.stage.sequence, fold: c.stage.fold },
                probability: c.stage.probability,
              },
              ...c.opportunities,
            ],
            count: c.count + 1,
          }
        : c,
    ),
  };
}

function OpportunityCard({
  opp,
  draggable,
  selectable,
  selected,
  onToggleSelect,
  currency,
  decimals,
  nextActivity,
  settling,
}: {
  opp: CrmOpportunity;
  draggable: boolean;
  selectable: boolean;
  selected: boolean;
  onToggleSelect: (id: string) => void;
  currency: string;
  decimals: number;
  /** The earliest open activity on this deal, from the viewer's own list. */
  nextActivity?: Activity;
  /** Just dropped into this column: ease in rather than appear (Q5). */
  settling?: boolean;
}) {
  // The overlay is what follows the pointer, so the card itself stays put and
  // only dims — translating it as well put the deal in two places at once and
  // made the drop look like a snap back to where it started (QA round 1, Q5).
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: opp.id,
    data: { stageId: opp.stage.id },
    disabled: !draggable,
  });

  return (
    <div
      ref={setNodeRef}
      {...attributes}
      {...listeners}
      data-testid={`card-${opp.id}`}
      className={cn(
        "group relative rounded-xl border border-border bg-card p-3 transition-colors duration-150 hover:border-primary/40",
        isDragging && "opacity-40",
        selected && "border-primary ring-1 ring-primary/40",
        draggable ? "cursor-grab active:cursor-grabbing" : "cursor-default",
        settling && "animate-in fade-in slide-in-from-top-1 duration-300",
      )}
    >
      {selectable && (
        <input
          type="checkbox"
          aria-label={`Select ${opp.name}`}
          checked={selected}
          onChange={() => onToggleSelect(opp.id)}
          onPointerDown={(e) => e.stopPropagation()}
          className={cn(
            "absolute right-2 top-2 size-3.5 accent-primary transition-opacity",
            selected ? "opacity-100" : "opacity-0 group-hover:opacity-100",
          )}
        />
      )}
      <Link
        href={`/crm/opportunities/${opp.id}`}
        draggable={false}
        onPointerDown={(e) => e.stopPropagation()}
        className="block pr-5 text-sm font-medium text-foreground hover:text-primary leading-snug"
      >
        {opp.name}
      </Link>
      {opp.partner && (
        <p className="mt-0.5 truncate text-xs text-muted-foreground">{opp.partner.name}</p>
      )}
      <div className="mt-2 flex items-center justify-between gap-2">
        <span className="font-mono text-xs tabular-nums text-foreground">
          {money(opp.expected_revenue, currency, decimals)}
        </span>
        <span className="text-[11px] text-muted-foreground">{percent(opp.probability)}</span>
      </div>
      {opp.tags.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1">
          {opp.tags.map((t) => (
            <span
              key={t.id}
              className="rounded-full border px-1.5 py-px text-[10px] font-medium"
              style={t.color ? { borderColor: t.color + "66", color: t.color } : undefined}
            >
              {t.name}
            </span>
          ))}
        </div>
      )}
      <div className="mt-2 flex items-center justify-between">
        <Stars value={opp.priority} />
        {nextActivity ? (
          <span
            title={` · due `}
            className={cn("ml-2 flex items-center gap-1 text-[11px]", ACTIVITY_STATE_TONES[nextActivity.state])}
          >
            <CalendarClock className="size-3" />
            {nextActivity.due_on.slice(5)}
          </span>
        ) : null}
        <span
          title={userLabel(opp.salesperson)}
          className="ml-auto flex size-6 items-center justify-center rounded-full bg-muted text-[10px] font-semibold text-muted-foreground"
        >
          {initials(opp.salesperson)}
        </span>
      </div>
    </div>
  );
}

function Column({
  column,
  collapsed,
  onToggleCollapsed,
  dragging,
  canUpdate,
  selected,
  onToggleSelect,
  shown,
  onShowMore,
  currency,
  decimals,
  nextByRecord,
  settlingId,
}: {
  column: CrmPipelineColumn;
  collapsed: boolean;
  onToggleCollapsed: () => void;
  dragging: boolean;
  canUpdate: boolean;
  selected: Set<string>;
  onToggleSelect: (id: string) => void;
  shown: number;
  onShowMore: () => void;
  currency: string;
  decimals: number;
  nextByRecord: Map<string, Activity>;
  settlingId: string | null;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: column.stage.id });
  const { stage } = column;
  const dot =
    stage.kind === "won" ? "bg-emerald-500" : stage.kind === "lost" ? "bg-zinc-400" : "bg-primary";

  if (collapsed) {
    return (
      <div
        ref={setNodeRef}
        data-testid={`column-${stage.id}`}
        className={cn(
          "flex w-9 shrink-0 flex-col items-center rounded-xl py-2 transition-colors",
          isOver && dragging && "bg-primary/5 ring-1 ring-primary/40",
        )}
      >
        <button
          type="button"
          onClick={onToggleCollapsed}
          title={`Expand ${stage.name}`}
          className="flex size-6 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          <ChevronRight className="size-3.5" />
        </button>
        <span className={cn("mt-2 size-2 shrink-0 rounded-full", dot)} />
        <span
          className="mt-3 whitespace-nowrap text-xs font-semibold text-foreground"
          style={{ writingMode: "vertical-rl", transform: "rotate(180deg)" }}
        >
          {stage.name}
        </span>
        <span className="mt-3 rounded-full bg-muted px-1 py-0.5 text-[10px] leading-none text-muted-foreground">
          {column.count}
        </span>
      </div>
    );
  }

  const cards = column.opportunities.slice(0, shown);
  const hidden = column.opportunities.length - cards.length;

  return (
    <div
      ref={setNodeRef}
      data-testid={`column-${stage.id}`}
      className={cn(
        "flex w-72 shrink-0 flex-col rounded-xl p-2 transition-colors",
        isOver && dragging && "bg-primary/5 ring-1 ring-primary/40",
      )}
    >
      <div className="mb-3 flex items-center justify-between px-1">
        <div className="flex min-w-0 items-center gap-2">
          <span className={cn("size-2 shrink-0 rounded-full", dot)} />
          <span className="truncate text-sm font-semibold text-foreground">{stage.name}</span>
          <span className="shrink-0 rounded-full bg-muted px-1.5 py-0.5 text-xs leading-none text-muted-foreground">
            {column.count}
          </span>
        </div>
        <button
          type="button"
          onClick={onToggleCollapsed}
          title={`Collapse ${stage.name}`}
          className="flex size-6 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          <ChevronLeft className="size-3.5" />
        </button>
      </div>
      <p className="mb-2 px-1 font-mono text-[11px] tabular-nums text-muted-foreground">
        {money(column.expected_revenue, currency, decimals)}
        {stage.requirements ? <span className="ml-2 font-sans" title={stage.requirements}>· requirements</span> : null}
      </p>
      <div className="flex min-h-16 flex-1 flex-col gap-2">
        {cards.length === 0 ? (
          <div className="flex h-16 items-center justify-center rounded-xl border border-dashed border-border">
            <span className="text-xs text-muted-foreground">No opportunities</span>
          </div>
        ) : (
          cards.map((opp) => (
            <OpportunityCard
              key={opp.id}
              opp={opp}
              draggable={canUpdate && opp.state === "open"}
              selectable={canUpdate}
              selected={selected.has(opp.id)}
              onToggleSelect={onToggleSelect}
              currency={currency}
              decimals={decimals}
              nextActivity={nextByRecord.get(opp.id)}
              settling={opp.id === settlingId}
            />
          ))
        )}
        {hidden > 0 && (
          <button
            type="button"
            onClick={onShowMore}
            className="rounded-lg border border-border py-1.5 text-xs text-muted-foreground hover:bg-muted/50 hover:text-foreground"
          >
            Show {Math.min(hidden, COLUMN_PAGE)} more of {hidden}
          </button>
        )}
      </div>
    </div>
  );
}

/**
 * My Pipeline — Odoo's kanban by stage, as the sales team's board, and the
 * same page as a list (decision 37: one page, two views; the switch is
 * `?view=list`, and the last choice is remembered on this browser).
 *
 * Dragging a card into an open stage moves it (and resets its probability to
 * the stage's); into the Won column marks it won; into the Lost column opens
 * the Mark Lost dialog, because a lost deal without a reason is what made
 * Odoo's lost reporting useless. Won and Lost columns start folded (the stage
 * says so) so closed deals do not crowd the board.
 *
 * A salesperson's "all" is already their own plus the unassigned — the server
 * narrows it — so the Mine/All switch only appears for someone who can see
 * the whole pipeline, and opens on Mine for them. The search box and that
 * scope apply to both views.
 */
export function PipelineBoard() {
  const qc = useQueryClient();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const { has } = useAppPermissions("crm");
  const canUpdate = has("update");
  const { decimalAccuracy, defaultCurrency } = useSettings();
  const currency = defaultCurrency || "USD";

  const [rememberedView] = useState<View | null>(readView);
  const urlView = searchParams.get("view");
  const view: View = urlView === "list" ? "list" : urlView === "board" ? "board" : (rememberedView ?? "board");
  const switchView = (next: View) => {
    writeView(next);
    router.replace(`${pathname}?view=${next}`);
  };

  const [search, setSearch] = useState("");
  const [scope, setScope] = useState<"mine" | "all" | null>(null);
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const [settlingId, setSettlingId] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [lostTarget, setLostTarget] = useState<string[] | null>(null);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState<Set<string> | null>(readCollapsed);
  const [shown, setShown] = useState<Record<string, number>>({});

  // Decide the scope from what the server says the user may see. Until the
  // first answer arrives, "all" — which for a salesperson is already "mine".
  const lastReadAll = qc.getQueryData<CrmPipeline>(queryKeys.crm.pipeline({}))?.read_all;
  const readAllKnown = lastReadAll ?? false;
  const effectiveScope = scope ?? (readAllKnown ? "mine" : "all");
  const params: FetchPipelineParams = {
    ...(effectiveScope === "mine" ? { mine: true } : {}),
    ...(search.trim() ? { search: search.trim() } : {}),
  };

  const { data, isLoading, error: loadError } = useQuery({
    queryKey: queryKeys.crm.pipeline(params),
    queryFn: () => fetchPipeline(params),
    placeholderData: (prev) => prev,
  });
  const readAll = data?.read_all ?? readAllKnown;

  // The viewer's own open activities, so each card can show its next step.
  const { data: myActivities } = useQuery({
    queryKey: queryKeys.activities.mine({ state: ["overdue", "today", "planned"] }),
    queryFn: () => fetchMyActivities({ state: ["overdue", "today", "planned"] }),
    retry: false,
    staleTime: 60 * 1000,
  });
  const nextByRecord = useMemo(() => nextActivityByRecord(myActivities ?? []), [myActivities]);

  const columns = useMemo(() => data?.columns ?? [], [data]);
  const isCollapsed = (stageId: string, fold: boolean) =>
    collapsed ? collapsed.has(stageId) : fold;
  const toggleCollapsed = (stageId: string) => {
    setCollapsed((prev) => {
      const base = prev ?? new Set(columns.filter((c) => c.stage.fold).map((c) => c.stage.id));
      const next = new Set(base);
      if (next.has(stageId)) next.delete(stageId);
      else next.add(stageId);
      writeCollapsed(next);
      return next;
    });
  };

  const invalidate = () => qc.invalidateQueries({ queryKey: queryKeys.crm.all() });

  const move = useMutation({
    mutationFn: ({ id, stageId }: { id: string; stageId: string }) => moveOpportunity(id, stageId),
    onMutate: async ({ id, stageId }) => {
      const key = queryKeys.crm.pipeline(params);
      await qc.cancelQueries({ queryKey: key });
      const prev = qc.getQueryData<CrmPipeline>(key);
      if (prev) qc.setQueryData(key, moveCard(prev, id, stageId));
      setSettlingId(id);
      setError(null);
      return { prev, key };
    },
    onError: (err, _vars, ctx) => {
      if (ctx?.prev) qc.setQueryData(ctx.key, ctx.prev);
      setError(messageFor(err));
    },
    onSettled: invalidate,
  });

  const markLost = useMutation({
    mutationFn: async ({ ids, payload }: { ids: string[]; payload: CrmMarkLostPayload }) => {
      if (ids.length === 1) await markOpportunityLost(ids[0], payload);
      else await bulkMarkOpportunitiesLost(ids, payload);
    },
    onSuccess: () => {
      invalidate();
      setLostTarget(null);
      setSelected(new Set());
    },
  });

  const remove = useMutation({
    mutationFn: (ids: string[]) => bulkDeleteOpportunities(ids),
    onSuccess: () => {
      invalidate();
      setConfirmingDelete(false);
      setSelected(new Set());
    },
  });

  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));

  const handleDragStart = (e: DragStartEvent) => setDraggingId(String(e.active.id));
  const handleDragEnd = (e: DragEndEvent) => {
    setDraggingId(null);
    const { active, over } = e;
    if (!over) return;
    const id = String(active.id);
    const stageId = String(over.id);
    const target = columns.find((c) => c.stage.id === stageId);
    const fromStageId = (active.data.current as { stageId?: string } | undefined)?.stageId;
    if (!target || stageId === fromStageId) return;
    if (target.stage.kind === "lost") {
      setLostTarget([id]);
      return;
    }
    move.mutate({ id, stageId });
  };

  const toggleSelect = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const dragging = draggingId ? columns.flatMap((c) => c.opportunities).find((o) => o.id === draggingId) : null;
  const selectedIds = [...selected];
  const allSelectedOpen = selectedIds.every((id) =>
    columns.some((c) => c.opportunities.some((o) => o.id === id && o.state === "open")),
  );

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 border-b border-border bg-card/50 px-5 py-3.5">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">CRM · Sales</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">
            {effectiveScope === "mine" || !readAll ? "My Pipeline" : "Pipeline"}
          </h1>
        </div>
        {data && (
          <p className="text-xs text-muted-foreground">
            {data.open_count} open · {money(data.open_expected_revenue, currency, decimalAccuracy)} expected
          </p>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
            <input
              type="search"
              aria-label="Search opportunities"
              placeholder="Search…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="h-8 w-48 rounded-lg border border-border bg-card pl-8 pr-3 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          {readAll && (
            <div className="flex overflow-hidden rounded-lg border border-border text-xs" role="group" aria-label="Scope">
              {(["mine", "all"] as const).map((s) => (
                <button
                  key={s}
                  type="button"
                  aria-pressed={effectiveScope === s}
                  onClick={() => setScope(s)}
                  className={cn(
                    "px-3 py-1.5 transition-colors",
                    effectiveScope === s ? "bg-primary text-primary-foreground" : "bg-card text-muted-foreground hover:text-foreground",
                  )}
                >
                  {s === "mine" ? "Mine" : "All"}
                </button>
              ))}
            </div>
          )}
          <div className="flex overflow-hidden rounded-lg border border-border text-xs" role="group" aria-label="View">
            {(["board", "list"] as const).map((v) => (
              <button
                key={v}
                type="button"
                aria-pressed={view === v}
                onClick={() => switchView(v)}
                className={cn(
                  "flex items-center gap-1.5 px-3 py-1.5 transition-colors",
                  view === v ? "bg-primary text-primary-foreground" : "bg-card text-muted-foreground hover:text-foreground",
                )}
              >
                {v === "board" ? <Kanban className="size-3.5" /> : <List className="size-3.5" />}
                {v === "board" ? "Board" : "List"}
              </button>
            ))}
          </div>
          <PermissionGate appId="crm" action="create">
            <Link
              href="/crm/opportunities/new"
              className="flex h-8 items-center gap-1.5 rounded-lg bg-primary px-3 text-xs font-medium text-primary-foreground hover:bg-primary/90"
            >
              <Plus className="size-3.5" />
              New Opportunity
            </Link>
          </PermissionGate>
        </div>
      </div>

      {view === "list" ? (
        <OpportunitiesList search={search.trim()} mine={effectiveScope === "mine"} />
      ) : (
        <>
      {selectedIds.length > 0 && (
        <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-primary/5 px-5 py-2 text-xs">
          <span className="font-medium text-foreground">{selectedIds.length} selected</span>
          <button
            type="button"
            disabled={!allSelectedOpen}
            title={allSelectedOpen ? undefined : "Only open opportunities can be marked lost"}
            onClick={() => setLostTarget(selectedIds)}
            className="flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 font-medium text-foreground hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <ThumbsDown className="size-3.5" />
            Mark lost ({selectedIds.length})
          </button>
          <PermissionGate appId="crm" action="delete">
            <button
              type="button"
              onClick={() => setConfirmingDelete(true)}
              className="flex items-center gap-1.5 rounded-lg border border-destructive/30 bg-card px-3 py-1.5 font-medium text-destructive hover:bg-destructive/5"
            >
              <Trash2 className="size-3.5" />
              Delete ({selectedIds.length})
            </button>
          </PermissionGate>
          <button
            type="button"
            onClick={() => setSelected(new Set())}
            className="ml-auto flex items-center gap-1 text-muted-foreground hover:text-foreground"
          >
            <X className="size-3.5" />
            Clear
          </button>
        </div>
      )}

      {(error || loadError) && (
        <div className="mx-4 mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-2.5 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          <span className="flex-1">{error ?? messageFor(loadError)}</span>
          {error && (
            <button type="button" onClick={() => setError(null)} className="text-xs underline">
              Dismiss
            </button>
          )}
        </div>
      )}

      {isLoading && !data ? (
        <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">
          <Loader2 className="mr-2 size-4 animate-spin" /> Loading pipeline…
        </div>
      ) : columns.length === 0 ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-2 text-center">
          <p className="text-sm font-medium text-foreground">No pipeline stages yet.</p>
          <p className="text-xs text-muted-foreground">A CRM Manager adds them under Configuration → Stages.</p>
        </div>
      ) : (
        <DndContext
          sensors={sensors}
          collisionDetection={closestCorners}
          onDragStart={handleDragStart}
          onDragEnd={handleDragEnd}
          onDragCancel={() => setDraggingId(null)}
        >
          <div className="flex-1 overflow-x-auto">
            <div className="flex h-full min-w-max items-start gap-2 p-4">
              {columns.map((column) => (
                <Column
                  key={column.stage.id}
                  column={column}
                  collapsed={isCollapsed(column.stage.id, column.stage.fold)}
                  onToggleCollapsed={() => toggleCollapsed(column.stage.id)}
                  dragging={draggingId !== null}
                  canUpdate={canUpdate}
                  selected={selected}
                  onToggleSelect={toggleSelect}
                  shown={shown[column.stage.id] ?? COLUMN_PAGE}
                  onShowMore={() =>
                    setShown((prev) => ({
                      ...prev,
                      [column.stage.id]: (prev[column.stage.id] ?? COLUMN_PAGE) + COLUMN_PAGE,
                    }))
                  }
                  currency={currency}
                  decimals={decimalAccuracy}
                  nextByRecord={nextByRecord}
                  settlingId={settlingId}
                />
              ))}
            </div>
          </div>
          {/* No drop animation: the default one flies the overlay back to the
              card's old spot while the optimistic move has already put it in
              the new column (Q5). The card eases in there instead. */}
          <DragOverlay dropAnimation={null}>
            {dragging ? (
              <div className="w-72 rotate-1">
                <OpportunityCard
                  opp={dragging}
                  draggable={false}
                  selectable={false}
                  selected={false}
                  onToggleSelect={() => undefined}
                  currency={currency}
                  decimals={decimalAccuracy}
                />
              </div>
            ) : null}
          </DragOverlay>
        </DndContext>
      )}
        </>
      )}

      <MarkLostDialog
        open={lostTarget !== null}
        title={lostTarget && lostTarget.length > 1 ? `Mark ${lostTarget.length} opportunities lost` : "Mark opportunity lost"}
        message={
          lostTarget && lostTarget.length > 1
            ? "The same reason goes on every selected opportunity, and each one's history gets the note."
            : "The reason is recorded and the opportunity moves to Lost. A manager can restore it later."
        }
        pending={markLost.isPending}
        error={markLost.error}
        onConfirm={(payload) => lostTarget && markLost.mutate({ ids: lostTarget, payload })}
        onCancel={() => {
          setLostTarget(null);
          markLost.reset();
        }}
      />
      <ConfirmDialog
        open={confirmingDelete}
        title="Delete opportunities"
        message={`Delete ${selectedIds.length} opportunit${selectedIds.length === 1 ? "y" : "ies"}? Their history goes with them; a lost deal is better marked lost than deleted.`}
        confirmLabel="Delete"
        destructive
        pending={remove.isPending}
        error={remove.error}
        onCancel={() => {
          setConfirmingDelete(false);
          remove.reset();
        }}
        onConfirm={() => remove.mutate(selectedIds)}
      />
    </div>
  );
}
