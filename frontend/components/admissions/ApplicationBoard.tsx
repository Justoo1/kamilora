"use client";

/**
 * Applications as a board: one column per status, in the order an application
 * goes through them.
 *
 * Each column loads its own cards twenty at a time ("Show more" is the board's
 * pagination). A card moves by being dragged to another column or through its
 * "Move to…" list, which works from the keyboard. Both go through the same
 * check (`moveProblem`), so a move the rules or the user's rights don't allow
 * is refused with the reason before anything is sent; the server checks again
 * and its answer is the one shown. Ticked cards use the page's bulk bar.
 */

import { useState } from "react";
import Link from "next/link";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  DndContext,
  DragOverlay,
  PointerSensor,
  pointerWithin,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core";

import { ErpTextarea, Field } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { cn } from "@/lib/utils";
import {
  ADMISSIONS_APP,
  ADM_LIMITS,
  APPLICATION_STATUSES,
  STATUS_LABELS,
  STATUS_TONES,
  changeStatus,
  fetchApplications,
  fetchStatusCounts,
  type AdmissionsVerb,
  type ApplicationListItem,
  type ApplicationSource,
  type FeeState,
  type ApplicationStatus,
} from "@/lib/admissions";

import {
  FAMILY_EMAIL_HELP,
  allowedMoves,
  moveProblem,
  noteBeforeMove,
  noteLabel,
  pluralApplications,
  toldToFamily,
} from "./shared";

/** Cards a column loads at a time. */
export const COLUMN_PAGE = 20;

export interface BoardFilters {
  q?: string;
  grade_level_id?: string;
  source?: ApplicationSource;
  fee_state?: FeeState;
}

interface CardData {
  application: ApplicationListItem;
}

type Can = (verb: AdmissionsVerb) => boolean;

const isStatus = (value: string): value is ApplicationStatus =>
  (APPLICATION_STATUSES as readonly string[]).includes(value);

// ── A card ────────────────────────────────────────────────────────────────────

function MoveMenu({
  application,
  moves,
  onMove,
}: {
  application: ApplicationListItem;
  moves: ApplicationStatus[];
  onMove: (application: ApplicationListItem, to: ApplicationStatus) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div
      className="mt-2"
      onKeyDown={(e) => {
        if (e.key === "Escape" && open) {
          e.stopPropagation();
          setOpen(false);
        }
      }}
    >
      <button
        type="button"
        aria-expanded={open}
        aria-label={`Move to… ${application.child_name}`}
        title="Move this application to another status"
        onClick={() => setOpen((value) => !value)}
        className="rounded-md px-1.5 py-0.5 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground"
      >
        Move to…
      </button>
      {open && (
        <ul aria-label={`Move ${application.child_name} to`} className="mt-1 space-y-0.5 rounded-md border border-border bg-card p-1">
          {moves.map((to) => (
            <li key={to}>
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  onMove(application, to);
                }}
                className="block w-full rounded px-2 py-1 text-left text-xs text-foreground hover:bg-muted"
              >
                {STATUS_LABELS[to]}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function CardFace({
  application,
  formatDate,
  children,
  checkbox,
}: {
  application: ApplicationListItem;
  formatDate: (iso: string) => string;
  children?: React.ReactNode;
  checkbox?: React.ReactNode;
}) {
  return (
    <>
      <div className="flex items-start gap-2">
        <Link
          href={`/admissions/applications/${application.id}`}
          draggable={false}
          onPointerDown={(e) => e.stopPropagation()}
          title={application.child_name}
          className="min-w-0 flex-1 truncate text-sm font-medium text-foreground underline-offset-2 hover:text-primary hover:underline"
        >
          {application.child_name}
        </Link>
        {checkbox}
      </div>
      <p className="mt-0.5 truncate font-mono text-xs text-muted-foreground" title={application.reference}>
        {application.reference}
      </p>
      <p className="mt-1.5 truncate text-xs text-foreground" title={application.grade_level.name}>
        {application.grade_level.name}
      </p>
      <p className="truncate text-xs text-muted-foreground" title={application.guardian_name ?? undefined}>
        {application.guardian_name ?? "No guardian named"}
      </p>
      <p className="mt-1.5 text-[11px] text-muted-foreground">Received {formatDate(application.created_at)}</p>
      {children}
    </>
  );
}

function Card({
  application,
  draggable,
  selectable,
  selected,
  onToggle,
  moves,
  onMove,
  formatDate,
}: {
  application: ApplicationListItem;
  draggable: boolean;
  selectable: boolean;
  selected: boolean;
  onToggle: (id: string) => void;
  moves: ApplicationStatus[];
  onMove: (application: ApplicationListItem, to: ApplicationStatus) => void;
  formatDate: (iso: string) => string;
}) {
  // Only the pointer listeners are used: the card holds a link, a tick box and
  // the "Move to…" list, so it is not made a button of its own. The list is
  // how a card moves from the keyboard.
  const { listeners, setNodeRef, isDragging } = useDraggable({
    id: application.id,
    data: { application } satisfies CardData,
    disabled: !draggable,
  });
  return (
    <li
      ref={setNodeRef}
      {...listeners}
      className={cn(
        "rounded-lg border border-border bg-card p-2.5 shadow-sm",
        draggable && "cursor-grab active:cursor-grabbing",
        isDragging && "opacity-40",
        selected && "border-primary ring-1 ring-primary/40",
      )}
    >
      <CardFace
        application={application}
        formatDate={formatDate}
        checkbox={
          selectable ? (
            <input
              type="checkbox"
              aria-label={`Select ${application.child_name}`}
              checked={selected}
              onChange={() => onToggle(application.id)}
              onPointerDown={(e) => e.stopPropagation()}
              className="mt-0.5 size-3.5 shrink-0 cursor-pointer"
            />
          ) : undefined
        }
      >
        {moves.length > 0 && (
          <div onPointerDown={(e) => e.stopPropagation()}>
            <MoveMenu application={application} moves={moves} onMove={onMove} />
          </div>
        )}
      </CardFace>
    </li>
  );
}

// ── A column ──────────────────────────────────────────────────────────────────

function Column({
  status,
  count,
  filters,
  filtered,
  draggingFrom,
  can,
  canMove,
  selectable,
  selected,
  onToggle,
  onMove,
  formatDate,
}: {
  status: ApplicationStatus;
  /** Every application with this status, before the filters. */
  count: number | undefined;
  filters: BoardFilters;
  filtered: boolean;
  /** The status of the card being dragged, if one is. */
  draggingFrom: ApplicationStatus | null;
  can: Can;
  canMove: boolean;
  selectable: boolean;
  selected: Set<string>;
  onToggle: (id: string) => void;
  onMove: (application: ApplicationListItem, to: ApplicationStatus) => void;
  formatDate: (iso: string) => string;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: status });
  const label = STATUS_LABELS[status];
  const params = { status, ...filters };

  const { data, error, isPending, hasNextPage, isFetchingNextPage, fetchNextPage } = useInfiniteQuery({
    queryKey: queryKeys.admissions.applications.board(params),
    queryFn: ({ pageParam }) => fetchApplications({ ...params, size: COLUMN_PAGE, page: pageParam }),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.page < last.pages ? last.page + 1 : undefined),
  });

  // A card that moved between two pages while they loaded is shown once.
  const cards = [
    ...new Map((data?.pages ?? []).flatMap((page) => page.items).map((item) => [item.id, item])).values(),
  ];
  const matching = data?.pages[data.pages.length - 1]?.total;
  // With a search or filter on, the heading counts what matches, as the cards do.
  const heading = filtered ? matching : (count ?? matching);
  const total = matching ?? 0;

  const dropProblem =
    draggingFrom && draggingFrom !== status ? moveProblem(draggingFrom, status, can) : null;
  const dropTarget = draggingFrom !== null && draggingFrom !== status && isOver;

  return (
    <section
      ref={setNodeRef}
      aria-label={label}
      className={cn(
        "flex w-64 shrink-0 flex-col rounded-xl border border-border bg-muted/30",
        dropTarget && (dropProblem ? "ring-2 ring-destructive/40" : "ring-2 ring-primary/50"),
      )}
    >
      <header className="flex items-center justify-between gap-2 px-3 py-2.5">
        <h2 className={cn("truncate rounded-md border px-1.5 py-0.5 text-xs font-semibold", STATUS_TONES[status])}>
          {label}
        </h2>
        {heading !== undefined && (
          <span title={pluralApplications(heading)} className="shrink-0 text-xs tabular-nums text-muted-foreground">
            {heading}
            <span className="sr-only"> {heading === 1 ? "application" : "applications"}</span>
          </span>
        )}
      </header>

      {error ? (
        <p role="alert" className="px-3 pb-3 text-xs text-destructive">
          {formErrorFrom(error, "Couldn't load these applications.")}
        </p>
      ) : isPending ? (
        <p className="px-3 pb-3 text-xs text-muted-foreground">Loading…</p>
      ) : cards.length === 0 ? (
        <p className="px-3 pb-3 text-xs text-muted-foreground">
          {filtered ? "No applications match these filters." : "No applications."}
        </p>
      ) : (
        <>
          <ul className="space-y-2 px-2 pb-2">
            {cards.map((application) => (
              <Card
                key={application.id}
                application={application}
                draggable={canMove && status !== "enrolled"}
                selectable={selectable}
                selected={selected.has(application.id)}
                onToggle={onToggle}
                moves={allowedMoves(application.status, can)}
                onMove={onMove}
                formatDate={formatDate}
              />
            ))}
          </ul>
          <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-3 py-2 text-xs text-muted-foreground">
            <span>
              Showing {cards.length} of {total}
            </span>
            {hasNextPage && (
              <button
                type="button"
                aria-label={`Show more ${label} applications`}
                disabled={isFetchingNextPage}
                onClick={() => fetchNextPage()}
                className="rounded-md px-1.5 py-0.5 font-medium text-foreground hover:bg-muted disabled:opacity-50"
              >
                {isFetchingNextPage ? "Loading…" : "Show more"}
              </button>
            )}
          </footer>
        </>
      )}
    </section>
  );
}

// ── The note asked before some moves ──────────────────────────────────────────

function MoveDialog({
  application,
  to,
  required,
  pending,
  error,
  onClearError,
  onSubmit,
  onCancel,
}: {
  application: ApplicationListItem;
  to: ApplicationStatus;
  required: boolean;
  pending: boolean;
  error: unknown;
  onClearError: () => void;
  onSubmit: (note: string | null) => void;
  onCancel: () => void;
}) {
  const [note, setNote] = useState("");
  const [missing, setMissing] = useState(false);
  const label = noteLabel(to);
  const family = toldToFamily(to);
  const fieldError = missing ? `${label} is required.` : fieldErrorsFrom(error).note;
  const formError = formErrorFrom(error, "Couldn't change the status.");

  const submit = () => {
    const text = note.trim();
    if (required && !text) {
      setMissing(true);
      return;
    }
    onSubmit(text || null);
  };

  return (
    <Modal open onClose={onCancel} title={`Move to ${STATUS_LABELS[to]}`}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <p className="break-words text-sm text-muted-foreground">
          {application.child_name} ({application.reference}) moves from {STATUS_LABELS[application.status]} to{" "}
          {STATUS_LABELS[to]}.
        </p>
        <Field
          label={required ? label : `${label} (optional)`}
          required={required}
          help={family ? FAMILY_EMAIL_HELP : "Kept in the application's history."}
        >
          <ErpTextarea
            rows={4}
            maxLength={ADM_LIMITS.decisionNote}
            value={note}
            aria-invalid={fieldError ? true : undefined}
            onChange={(e) => {
              setNote(e.target.value);
              setMissing(false);
              if (error) onClearError();
            }}
          />
          {fieldError && (
            <p role="alert" className="text-xs text-destructive">
              {fieldError}
            </p>
          )}
        </Field>
        {formError && (
          <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            {formError}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" disabled={pending}>
            {pending ? "Working…" : "Change status"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ── The board ─────────────────────────────────────────────────────────────────

export function ApplicationBoard({
  filters,
  filtered,
  selectable,
  selected,
  onToggle,
}: {
  /** The page's search and filters; the status tabs don't apply to a board. */
  filters: BoardFilters;
  /** Whether any of them is set. */
  filtered: boolean;
  selectable: boolean;
  selected: Set<string>;
  onToggle: (id: string) => void;
}) {
  const queryClient = useQueryClient();
  const { formatDate } = useSettings();
  const perms = useAppPermissions(ADMISSIONS_APP);
  const can: Can = (verb) => perms.has(verb);
  const canMove = perms.has("update") || perms.has("decide");

  const [dragging, setDragging] = useState<ApplicationListItem | null>(null);
  const [asking, setAsking] = useState<{ application: ApplicationListItem; to: ApplicationStatus; required: boolean } | null>(
    null,
  );

  const { data: counts } = useQuery({
    queryKey: queryKeys.admissions.applications.counts(),
    queryFn: fetchStatusCounts,
  });
  const countOf = (status: ApplicationStatus) =>
    counts ? (counts.find((row) => row.status === status)?.count ?? 0) : undefined;

  const move = useMutation({
    mutationFn: (step: { id: string; to: ApplicationStatus; note: string | null; inDialog: boolean }) =>
      changeStatus(step.id, step.to, step.note),
    onSuccess: () => {
      setAsking(null);
      toast("Status changed");
      queryClient.invalidateQueries({ queryKey: queryKeys.admissions.applications.all() });
    },
    onError: (error, step) => {
      // A move made through the dialog shows its error there.
      if (step.inDialog) return;
      toast(
        fieldErrorsFrom(error).note ?? formErrorFrom(error, "Couldn't change the status.") ?? "Couldn't change the status.",
        "error",
      );
    },
  });

  /** Check a move, then ask for its note or make it. */
  const requestMove = (application: ApplicationListItem, to: ApplicationStatus) => {
    if (to === application.status) return;
    const problem = moveProblem(application.status, to, can);
    if (problem) {
      toast(problem, "error");
      return;
    }
    const note = noteBeforeMove(application.status, to);
    if (note) {
      move.reset();
      setAsking({ application, to, required: note.required });
      return;
    }
    move.mutate({ id: application.id, to, note: null, inDialog: false });
  };

  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));
  const onDragStart = (event: DragStartEvent) =>
    setDragging((event.active.data.current as CardData | undefined)?.application ?? null);
  const onDragEnd = (event: DragEndEvent) => {
    setDragging(null);
    const application = (event.active.data.current as CardData | undefined)?.application;
    const to = event.over ? String(event.over.id) : "";
    if (!application || !isStatus(to)) return;
    requestMove(application, to);
  };

  return (
    <>
      <DndContext
        sensors={sensors}
        collisionDetection={pointerWithin}
        onDragStart={onDragStart}
        onDragEnd={onDragEnd}
        onDragCancel={() => setDragging(null)}
      >
        {/* The columns scroll sideways in here, never the page (CB-11). */}
        <div data-testid="application-board" className="min-h-0 min-w-0 flex-1 overflow-auto">
          <div className="flex min-w-max items-start gap-3 p-4">
            {APPLICATION_STATUSES.map((status) => (
              <Column
                key={status}
                status={status}
                count={countOf(status)}
                filters={filters}
                filtered={filtered}
                draggingFrom={dragging?.status ?? null}
                can={can}
                canMove={canMove}
                selectable={selectable}
                selected={selected}
                onToggle={onToggle}
                onMove={requestMove}
                formatDate={formatDate}
              />
            ))}
          </div>
        </div>
        <DragOverlay dropAnimation={null}>
          {dragging ? (
            <div className="w-60 rotate-1 rounded-lg border border-border bg-card p-2.5 shadow-lg">
              <CardFace application={dragging} formatDate={formatDate} />
            </div>
          ) : null}
        </DragOverlay>
      </DndContext>

      {asking && (
        <MoveDialog
          key={`${asking.application.id}:${asking.to}`}
          application={asking.application}
          to={asking.to}
          required={asking.required}
          pending={move.isPending}
          error={move.error}
          onClearError={() => move.reset()}
          onSubmit={(note) => move.mutate({ id: asking.application.id, to: asking.to, note, inDialog: true })}
          onCancel={() => {
            move.reset();
            setAsking(null);
          }}
        />
      )}
    </>
  );
}
