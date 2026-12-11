"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import FullCalendar from "@fullcalendar/react";
import dayGridPlugin from "@fullcalendar/daygrid";
import timeGridPlugin from "@fullcalendar/timegrid";
import listPlugin from "@fullcalendar/list";
import multiMonthPlugin from "@fullcalendar/multimonth";
import interactionPlugin from "@fullcalendar/interaction";
import type {
  DatesSetArg,
  DateSelectArg,
  EventClickArg,
  EventDropArg,
} from "@fullcalendar/core";
import type { EventResizeDoneArg } from "@fullcalendar/interaction";
import { format } from "date-fns";
import {
  ChevronLeft,
  ChevronRight,
  Loader2,
  Mail,
  Plus,
  Printer,
  Repeat,
  Search,
  X,
} from "lucide-react";

import { useAuth } from "@/context/auth-context";
import { Calendar as MiniCalendar } from "@/components/ui/calendar";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { ApiError } from "@/lib/api-client";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  EVENT_SEARCH_MAX,
  getEvent,
  listEvents,
  MAX_CALENDAR_PEOPLE,
  listMyInvitations,
  updateEvent,
  type CalendarEventResponse,
  type CalendarEventUpdate,
  type CalendarScope,
  type ConflictInfo,
  type RecurrenceUpdateMode,
} from "@/lib/calendar";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useDebouncedValue } from "@/lib/use-list-state";
import { CALENDAR_REFRESH_EVENT } from "@/lib/use-synapse-events";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { EventFormModal, type EventFormSeed } from "./EventFormModal";
import { EventDetailPopover } from "./EventDetailPopover";
import { RecurrenceEditDialog } from "./RecurrenceEditDialog";
import { AttendeePicker } from "./AttendeePicker";
import { ConflictDialog } from "./ConflictDialog";
import { CalendarPrintDialog } from "./CalendarPrintDialog";

import "./ui/fullcalendar-theme.css";

type ViewOption = {
  key: string;
  label: string;
  fcView: string;
};

/** Search text, the "Show" scope and the people picked live in the URL, so a
 *  filtered calendar is a shareable link (CB-16). ``people`` is comma-separated
 *  user ids; while it has any, it replaces the scope. */
const FILTER_DEFAULTS: { q: string; scope: CalendarScope; people: string } = {
  q: "",
  scope: "mine",
  people: "",
};
const USER_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const SCOPES: CalendarScope[] = ["organizing", "mine", "all"];

const VIEW_OPTIONS: ViewOption[] = [
  { key: "day", label: "Day", fcView: "timeGridDay" },
  { key: "week", label: "Week", fcView: "timeGridWeek" },
  { key: "month", label: "Month", fcView: "dayGridMonth" },
  { key: "year", label: "Year", fcView: "multiMonthYear" },
  { key: "list", label: "List", fcView: "listWeek" },
];

export function CalendarContent() {
  const { state } = useAuth();
  const currentUserId = state.status === "authenticated" ? state.user.id : "";
  const qc = useQueryClient();

  const calendarRef = useRef<FullCalendar | null>(null);
  const [activeView, setActiveView] = useState("week");
  const [title, setTitle] = useState("");
  const [range, setRange] = useState<{ start: string; end: string } | null>(null);
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  // Defaults to "mine" (events I'm an attendee of) — never an unscoped
  // "everybody's calendar" overlay by default. An unknown value in a
  // hand-edited link falls back to it too.
  const scope: CalendarScope = SCOPES.includes(filters.scope) ? filters.scope : "mine";
  // Picking a scope leaves the people filter.
  const setScope = (next: CalendarScope) => setFilters({ scope: next, people: "" });
  const people = useMemo(
    () =>
      filters.people
        .split(",")
        .filter((id) => USER_ID.test(id))
        .slice(0, MAX_CALENDAR_PEOPLE),
    [filters.people],
  );
  const setPeople = (ids: string[]) => setFilters({ people: ids.join(",") });
  const searchTerm = useDebouncedValue(filters.q.trim(), 300);

  const [formOpen, setFormOpen] = useState(false);
  const [formSeed, setFormSeed] = useState<EventFormSeed | null>(null);
  const [editingEvent, setEditingEvent] = useState<CalendarEventResponse | null>(null);
  // Bumped every time the form is opened so EventFormModal remounts (its
  // field state is only initialized once from props on mount) instead of
  // reusing a stale instance from the previous open and showing old data.
  const [formKey, setFormKey] = useState(0);

  const [detailEventId, setDetailEventId] = useState<string | null>(null);
  const [printOpen, setPrintOpen] = useState(false);
  // Remounts the print dialog on every open so it starts from the range on
  // screen now, not whatever it held last time (CB-20).
  const [printKey, setPrintKey] = useState(0);

  // Drag-move/resize flow has its own conflict + recurrence dialogs (separate
  // from the create/edit form's) since it bypasses the form entirely. Revert
  // is passed per-mutate-call (not stored in state) so it can never fire
  // against a stale closure.
  const [pendingMove, setPendingMove] = useState<{
    id: string;
    data: CalendarEventUpdate;
  } | null>(null);
  const [showMoveRecurrenceDialog, setShowMoveRecurrenceDialog] = useState(false);
  const [moveConflicts, setMoveConflicts] = useState<ConflictInfo[] | null>(null);

  const eventsQuery = useQuery({
    queryKey: queryKeys.calendar.events({
      start: range?.start ?? "",
      end: range?.end ?? "",
      scope,
      q: searchTerm || undefined,
      userIds: people.length ? people : undefined,
    }),
    queryFn: () =>
      listEvents({
        start: range!.start,
        end: range!.end,
        scope,
        q: searchTerm || undefined,
        userIds: people,
      }),
    enabled: !!range,
  });

  const invitationsQuery = useQuery({
    queryKey: queryKeys.calendar.myInvitations(),
    queryFn: () => listMyInvitations(),
    staleTime: 60 * 1000,
  });

  const detailQuery = useQuery({
    queryKey: queryKeys.calendar.event(detailEventId ?? ""),
    queryFn: () => getEvent(detailEventId!),
    enabled: !!detailEventId,
    // A deleted (cancelled) event is a 404 — show that at once, don't retry.
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  function invalidateEvents() {
    qc.invalidateQueries({ queryKey: ["calendar", "events"] });
    qc.invalidateQueries({ queryKey: queryKeys.calendar.myInvitations() });
  }

  // A calendar invite/reminder/update arrived over the shared Synapse SSE
  // connection (see lib/use-synapse-events.ts) — refetch live, no polling.
  useEffect(() => {
    const onRefresh = () => invalidateEvents();
    window.addEventListener(CALENDAR_REFRESH_EVENT, onRefresh);
    return () => window.removeEventListener(CALENDAR_REFRESH_EVENT, onRefresh);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const moveMutation = useMutation({
    mutationFn: ({ id, data }: { id: string; data: CalendarEventUpdate }) =>
      updateEvent(id, data),
    onSuccess: (_data, vars) => {
      invalidateEvents();
      qc.invalidateQueries({ queryKey: queryKeys.calendar.event(vars.id) });
      setPendingMove(null);
      toast("Saved");
    },
  });

  // A drag/resize that fails for any reason other than an attendee conflict
  // (which has its own dialog) must say so — not just snap back silently.
  function reportMoveError(err: unknown) {
    toast(formErrorFrom(err, "Couldn't move the event.") ?? "Couldn't move the event.", "error");
  }

  const events = useMemo(
    () =>
      (eventsQuery.data ?? []).map((e) => ({
        id: e.id,
        title: e.title,
        start: e.start_at,
        end: e.end_at,
        allDay: e.all_day,
        backgroundColor: e.color ?? undefined,
        borderColor: e.color ?? undefined,
        classNames: e.my_status === "declined" ? ["opacity-50"] : [],
        // Per-event override of the calendar's global editable/*Editable
        // props — events the viewer can't update (someone else's, and they
        // aren't a Calendar Manager/Admin) shouldn't be draggable/resizable
        // at all rather than failing with a 403 after the drop.
        editable: e.can_edit,
        startEditable: e.can_edit,
        durationEditable: e.can_edit,
        extendedProps: {
          isRecurring: e.is_recurring,
          myStatus: e.my_status,
        },
      })),
    [eventsQuery.data],
  );

  const handleDatesSet = useCallback((arg: DatesSetArg) => {
    setRange({ start: arg.start.toISOString(), end: arg.end.toISOString() });
    setTitle(arg.view.title);
  }, []);

  function changeView(view: ViewOption) {
    setActiveView(view.key);
    calendarRef.current?.getApi().changeView(view.fcView);
  }

  function goPrev() {
    calendarRef.current?.getApi().prev();
  }
  function goNext() {
    calendarRef.current?.getApi().next();
  }
  function goToday() {
    calendarRef.current?.getApi().today();
  }
  function goToDate(date: Date) {
    calendarRef.current?.getApi().gotoDate(date);
  }

  function handleSelect(info: DateSelectArg) {
    setFormSeed({ start: info.start, end: info.end, allDay: info.allDay });
    setEditingEvent(null);
    setFormKey((k) => k + 1);
    setFormOpen(true);
    info.view.calendar.unselect();
  }

  function handleEventClick(info: EventClickArg) {
    setDetailEventId(info.event.id);
  }

  function handleMoveOrResize(info: EventDropArg | EventResizeDoneArg) {
    const { event } = info;
    const isRecurring = Boolean(event.extendedProps.isRecurring);
    const newStart = event.start!;
    const newEnd = event.end ?? new Date(newStart.getTime() + 60 * 60 * 1000);
    const data: CalendarEventUpdate = {
      start_at: newStart.toISOString(),
      end_at: newEnd.toISOString(),
    };

    if (isRecurring) {
      // Revert the visual move now; the actual persist happens once the user
      // picks this/this-and-following/all in the recurrence dialog below.
      info.revert();
      setPendingMove({ id: event.id, data });
      setShowMoveRecurrenceDialog(true);
      return;
    }

    moveMutation.mutate(
      { id: event.id, data },
      {
        onError: (err) => {
          info.revert();
          if (err instanceof ApiError && err.code === "calendar_conflict") {
            setPendingMove({ id: event.id, data });
            const details = err.details as { conflicts?: ConflictInfo[] } | null;
            setMoveConflicts(details?.conflicts ?? []);
          } else {
            reportMoveError(err);
          }
        },
      },
    );
  }

  function confirmMoveRecurrence(mode: RecurrenceUpdateMode) {
    setShowMoveRecurrenceDialog(false);
    if (!pendingMove) return;
    const data = { ...pendingMove.data, recurrence_update: mode };
    moveMutation.mutate(
      { id: pendingMove.id, data },
      {
        onError: (err) => {
          if (err instanceof ApiError && err.code === "calendar_conflict") {
            setPendingMove({ id: pendingMove.id, data });
            const details = err.details as { conflicts?: ConflictInfo[] } | null;
            setMoveConflicts(details?.conflicts ?? []);
          } else {
            setPendingMove(null);
            reportMoveError(err);
          }
        },
      },
    );
  }

  function overrideMoveConflict() {
    if (!pendingMove) return;
    const data = { ...pendingMove.data, allow_overtime: true };
    setMoveConflicts(null);
    moveMutation.mutate(
      { id: pendingMove.id, data },
      {
        onError: (err) => {
          setPendingMove(null);
          reportMoveError(err);
        },
      },
    );
  }

  // The print dialog opens on the range on screen, as calendar days in the
  // viewer's zone (the grid's own) — the range end is exclusive, so the last
  // visible day is one millisecond before it.
  const printFrom = range ? format(new Date(range.start), "yyyy-MM-dd") : "";
  const printTo = range
    ? format(new Date(new Date(range.end).getTime() - 1), "yyyy-MM-dd")
    : "";
  const detailNotFound = !!detailEventId && isNotFound(detailQuery.error);

  // The event was deleted since the grid/invitations were loaded — refresh
  // them so the stale entry disappears behind the not-found notice.
  useEffect(() => {
    if (detailNotFound) invalidateEvents();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detailNotFound]);

  const pendingInvitations = invitationsQuery.data ?? [];

  return (
    <div className="flex h-full flex-col">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">Calendar</p>
          <h1 className="truncate text-base font-semibold text-foreground leading-tight">
            {title || "Calendar"}
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search
              className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground"
              aria-hidden="true"
            />
            <input
              type="search"
              value={filters.q}
              onChange={(e) => setFilters({ q: e.target.value })}
              maxLength={EVENT_SEARCH_MAX}
              placeholder="Search events…"
              aria-label="Search events by title, location or description"
              className="h-8 w-44 rounded-lg border border-border bg-background pl-8 pr-7 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
            />
            {filters.q && (
              <button
                type="button"
                onClick={() => setFilters({ q: "" })}
                aria-label="Clear search"
                title="Clear search"
                className="absolute right-1.5 top-1/2 flex size-5 -translate-y-1/2 items-center justify-center rounded text-muted-foreground hover:text-foreground"
              >
                <X className="size-3" />
              </button>
            )}
          </div>

          <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1">
            <button
              onClick={goPrev}
              aria-label="Previous"
              title="Previous"
              className="flex items-center justify-center size-6 rounded-md text-muted-foreground hover:text-foreground hover:bg-card transition-colors"
            >
              <ChevronLeft className="size-3.5" />
            </button>
            <button
              onClick={goToday}
              className="rounded-md px-2 py-0.5 text-xs font-medium text-foreground hover:bg-card transition-colors"
            >
              Today
            </button>
            <button
              onClick={goNext}
              aria-label="Next"
              title="Next"
              className="flex items-center justify-center size-6 rounded-md text-muted-foreground hover:text-foreground hover:bg-card transition-colors"
            >
              <ChevronRight className="size-3.5" />
            </button>
          </div>

          <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1">
            {VIEW_OPTIONS.map((v) => (
              <button
                key={v.key}
                onClick={() => changeView(v)}
                className={cn(
                  "rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                  activeView === v.key
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {v.label}
              </button>
            ))}
          </div>

          <button
            onClick={() => {
              setPrintKey((k) => k + 1);
              setPrintOpen(true);
            }}
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            <Printer className="size-3.5" />
            Print
          </button>

          <PermissionGate appId="calendar" action="create">
            <button
              onClick={() => {
                const now = new Date();
                setFormSeed({
                  start: now,
                  end: new Date(now.getTime() + 60 * 60 * 1000),
                  allDay: false,
                });
                setEditingEvent(null);
                setFormKey((k) => k + 1);
                setFormOpen(true);
              }}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
            >
              <Plus className="size-3.5" />
              New Event
            </button>
          </PermissionGate>
        </div>
      </div>

      {/* Body: sidebar + grid */}
      <div className="flex flex-1 overflow-hidden">
        <aside className="hidden lg:flex w-64 shrink-0 flex-col gap-4 border-r border-border bg-card/30 p-3 overflow-y-auto">
          <MiniCalendar
            mode="single"
            selected={undefined}
            onSelect={(date) => date && goToDate(date)}
            className="p-0 [--cell-size:1.9rem]"
          />

          <div className="flex flex-col gap-1">
            <h2 className="px-1 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Show
            </h2>
            <div className="flex flex-col gap-0.5 rounded-lg border border-border bg-muted/40 p-1">
              {(
                [
                  { key: "organizing", label: "My Events" },
                  { key: "mine", label: "Events I'm Part Of" },
                  { key: "all", label: "Everyone" },
                ] as { key: CalendarScope; label: string }[]
              ).map((opt) => (
                <button
                  key={opt.key}
                  onClick={() => setScope(opt.key)}
                  className={cn(
                    "rounded-md px-2 py-1 text-left text-xs font-medium transition-colors",
                    scope === opt.key && people.length === 0
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between px-1">
              <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                People
              </h2>
              {people.length > 0 && (
                <button
                  type="button"
                  onClick={() => setPeople([])}
                  className="text-[11px] font-medium text-primary hover:underline"
                >
                  Clear
                </button>
              )}
            </div>
            <AttendeePicker
              selectedUserIds={people}
              onChange={setPeople}
              placeholder="Show someone's calendar…"
              ariaLabel="Show people's calendars"
              maxSelected={MAX_CALENDAR_PEOPLE}
            />
            <p className="px-1 text-[11px] text-muted-foreground">
              {people.length === 0
                ? "Pick people to see only their calendars."
                : people.length >= MAX_CALENDAR_PEOPLE
                  ? `Showing only these ${people.length} people's calendars (the most at once).`
                  : people.length === 1
                    ? "Showing only this person's calendar."
                    : `Showing only these ${people.length} people's calendars.`}
            </p>
          </div>

          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between px-1">
              <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                My Invitations
              </h2>
              {pendingInvitations.length > 0 && (
                <span className="rounded-full bg-primary px-1.5 py-0.5 text-[10px] font-semibold text-primary-foreground">
                  {pendingInvitations.length}
                </span>
              )}
            </div>
            {pendingInvitations.length === 0 ? (
              <p className="px-1 text-xs text-muted-foreground">No pending invitations.</p>
            ) : (
              <div className="flex flex-col gap-1">
                {pendingInvitations.map((inv) => (
                  <button
                    key={inv.id}
                    onClick={() => setDetailEventId(inv.id)}
                    className="flex items-start gap-1.5 rounded-lg px-2 py-1.5 text-left text-xs hover:bg-muted/40 transition-colors"
                  >
                    <Mail className="size-3.5 mt-0.5 shrink-0 text-primary" />
                    <span className="text-foreground truncate">{inv.title}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        </aside>

        <div className="flex-1 relative overflow-hidden">
          {searchTerm && eventsQuery.isSuccess && eventsQuery.data.length === 0 && (
            <div className="absolute left-1/2 top-3 z-10 -translate-x-1/2 rounded-full border border-border bg-card px-3 py-1 text-xs text-muted-foreground shadow-sm">
              No events match &ldquo;{searchTerm}&rdquo; in this range.
            </div>
          )}
          {eventsQuery.isLoading && (
            <div className="absolute inset-0 z-10 flex items-center justify-center bg-background/50">
              <Loader2 className="size-6 animate-spin text-primary" />
            </div>
          )}
          <div className="kamilora-calendar h-full p-2">
            <FullCalendar
              ref={calendarRef}
              plugins={[
                dayGridPlugin,
                timeGridPlugin,
                listPlugin,
                multiMonthPlugin,
                interactionPlugin,
              ]}
              initialView="timeGridWeek"
              headerToolbar={false}
              height="100%"
              nowIndicator
              allDaySlot
              selectable
              selectMirror
              editable
              eventStartEditable
              eventDurationEditable
              dayMaxEventRows
              events={events}
              datesSet={handleDatesSet}
              select={handleSelect}
              eventClick={handleEventClick}
              eventDrop={handleMoveOrResize}
              eventResize={handleMoveOrResize}
              eventContent={(arg) => (
                <div className="flex items-center gap-1 overflow-hidden px-0.5">
                  {arg.event.extendedProps.isRecurring && (
                    <Repeat className="size-2.5 shrink-0" />
                  )}
                  <span className="truncate">{arg.event.title}</span>
                </div>
              )}
            />
          </div>
        </div>
      </div>

      <EventFormModal
        key={`form-${formKey}`}
        open={formOpen}
        onClose={() => setFormOpen(false)}
        event={editingEvent}
        seed={formSeed}
        currentUserId={currentUserId}
      />

      <EventDetailPopover
        key={detailEventId ?? "none"}
        open={!!detailEventId && !detailNotFound}
        event={detailQuery.data ?? null}
        currentUserId={currentUserId}
        onClose={() => setDetailEventId(null)}
        onEdit={() => {
          if (detailQuery.data) {
            setEditingEvent(detailQuery.data);
            setFormSeed(null);
            setFormKey((k) => k + 1);
            setFormOpen(true);
            setDetailEventId(null);
          }
        }}
      />

      <RecurrenceEditDialog
        open={showMoveRecurrenceDialog}
        action="save"
        onClose={() => {
          setShowMoveRecurrenceDialog(false);
          setPendingMove(null);
        }}
        onConfirm={confirmMoveRecurrence}
        submitting={moveMutation.isPending}
      />

      <ConflictDialog
        open={!!moveConflicts}
        conflicts={moveConflicts ?? []}
        onClose={() => {
          setMoveConflicts(null);
          setPendingMove(null);
        }}
        onOverride={overrideMoveConflict}
        overriding={moveMutation.isPending}
      />

      <Modal
        open={detailNotFound}
        onClose={() => setDetailEventId(null)}
        title="Event not found"
      >
        <RecordNotFound listHref="/calendar" listLabel="Calendar" what="event" />
        <div className="flex justify-end">
          <button
            type="button"
            onClick={() => setDetailEventId(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Close
          </button>
        </div>
      </Modal>

      <CalendarPrintDialog
        key={`print-${printKey}`}
        open={printOpen}
        onClose={() => setPrintOpen(false)}
        initialDateFrom={printFrom}
        initialDateTo={printTo}
        currentUserId={currentUserId}
      />
    </div>
  );
}
