"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, AlertCircle, Search } from "lucide-react";
import { format, addDays, isWithinInterval, parseISO } from "date-fns";

import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import { queryKeys } from "@/lib/query-keys";
import {
  getReservationSummary,
  getRoomCalendarGrid,
  RESERVATION_STATE_LABELS,
  type ReservationState,
} from "@/lib/facility";
import { cn } from "@/lib/utils";

import { QuickReservationModal } from "./QuickReservationModal";
import { ReservationSummaryModal } from "./ReservationSummaryModal";
import { RoomReservationListModal } from "./RoomReservationListModal";
import { HousingFinderButton } from "./planner/HousingFinderDialog";

const NUM_DAYS = 14;
// A from/to filter can span an arbitrary range — this keeps the table from
// rendering an unbounded number of date columns.
const MAX_RENDERED_DAYS = 60;

const STATE_CELL_CLASSES: Record<ReservationState, string> = {
  draft: "bg-muted text-muted-foreground",
  tentative: "bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-300",
  confirm: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/50 dark:text-emerald-300",
  done: "bg-blue-100 text-blue-800 dark:bg-blue-900/50 dark:text-blue-300",
  cancel: "bg-rose-100 text-rose-800 dark:bg-rose-900/50 dark:text-rose-300",
};

interface CellTarget {
  reservationId: string;
  roomId: string;
  date: string;
}

/** The condensed hover preview. Same query key as the click-triggered
 * modal, so a hover immediately followed by a click is a cache hit, not a
 * second request. Rendered through Radix's HoverCard, which portals its
 * content to the document body — the grid's table sits inside a scrolling
 * `overflow-x-auto`/`overflow-hidden` ancestor that would otherwise clip an
 * ordinary absolutely-positioned popover regardless of z-index. */
function ReservationHoverCardContent({ target }: { target: CellTarget }) {
  const { data: summary } = useQuery({
    queryKey: queryKeys.facility.reservationSummary(target.reservationId, {
      roomId: target.roomId,
      date: target.date,
    }),
    queryFn: () =>
      getReservationSummary(target.reservationId, { roomId: target.roomId, date: target.date }),
  });

  return !summary ? (
    <div className="h-12 animate-pulse bg-muted rounded" />
  ) : (
    <div className="flex flex-col gap-1 text-xs">
      <span className="font-medium text-foreground">{summary.partner_name || "—"}</span>
      <span className="text-muted-foreground">{RESERVATION_STATE_LABELS[summary.state]}</span>
      <span className="text-muted-foreground">
        {format(parseISO(summary.checkin_date), "MMM d")} → {format(parseISO(summary.checkout_date), "MMM d, yyyy")}
      </span>
      {summary.occupancy_count !== null && summary.occupancy_capacity !== null && (
        <span className="font-mono tabular-nums text-foreground">
          {summary.occupancy_count} / {summary.occupancy_capacity}
        </span>
      )}
    </div>
  );
}

/** ERP-525 — a plain HTML/CSS room×date grid, not @fullcalendar/resource-timeline
 * (that plugin is FullCalendar Premium, not the free tier the rest of Calendar
 * uses — see the licensing decision made for this ticket). Rooms as rows, each
 * visible day as a column, cells colored by the occupying reservation's state. */
export function RoomAvailabilityGrid() {
  const [windowStart, setWindowStart] = useState(() => format(new Date(), "yyyy-MM-dd"));
  const [search, setSearch] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [quickReserve, setQuickReserve] = useState<{ roomId: string; date: string } | null>(null);
  const [summaryTarget, setSummaryTarget] = useState<CellTarget | null>(null);
  const [roomListTarget, setRoomListTarget] = useState<{ roomId: string; roomName: string } | null>(null);

  // An explicit from/to range overrides the sliding window; otherwise it's
  // today (or wherever the chevrons moved to) + NUM_DAYS.
  const effectiveStart = dateFrom || windowStart;
  const effectiveEnd = dateTo || format(addDays(parseISO(effectiveStart), NUM_DAYS), "yyyy-MM-dd");
  const spanDays = Math.min(
    MAX_RENDERED_DAYS,
    Math.max(1, Math.round((parseISO(effectiveEnd).getTime() - parseISO(effectiveStart).getTime()) / 86_400_000)),
  );
  const days = useMemo(
    () => Array.from({ length: spanDays }, (_, i) => addDays(parseISO(effectiveStart), i)),
    [effectiveStart, spanDays],
  );
  const windowEnd = format(addDays(parseISO(effectiveStart), spanDays), "yyyy-MM-dd");

  function moveWindow(deltaDays: number) {
    setDateFrom("");
    setDateTo("");
    setWindowStart(format(addDays(parseISO(effectiveStart), deltaDays), "yyyy-MM-dd"));
  }

  const { data: rows = [], isLoading: loading, error } = useQuery({
    queryKey: queryKeys.facility.rooms.calendarGrid({
      date_from: effectiveStart,
      date_to: windowEnd,
      search: search || null,
    }),
    queryFn: () => getRoomCalendarGrid({ date_from: effectiveStart, date_to: windowEnd, q: search || undefined }),
  });

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Room Availability</h1>
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <HousingFinderButton />
          <button
            onClick={() => moveWindow(-7)}
            className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 transition-colors"
          >
            <ChevronLeft className="size-3.5" />
          </button>
          <button
            onClick={() => {
              setDateFrom("");
              setDateTo("");
              setWindowStart(format(new Date(), "yyyy-MM-dd"));
            }}
            className="rounded-md border border-border px-2.5 py-1 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Today
          </button>
          <button
            onClick={() => moveWindow(7)}
            className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 transition-colors"
          >
            <ChevronRight className="size-3.5" />
          </button>
        </div>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center px-4 py-3 border-b border-border bg-card/30">
        <div className="relative flex-1 min-w-45">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search rooms…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
          <span className="text-xs text-muted-foreground">–</span>
          <input
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
      </div>

      <div className="flex-1 overflow-auto p-4">
        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {error.message}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm border-collapse">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th className="sticky left-0 z-10 bg-muted/30 px-3 py-2 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap min-w-35">
                    Room
                  </th>
                  {days.map((d) => (
                    <th
                      key={d.toISOString()}
                      className="px-2 py-2 text-center text-xs font-medium text-muted-foreground whitespace-nowrap min-w-16"
                    >
                      {format(d, "EEE M/d")}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {loading
                  ? Array.from({ length: 5 }).map((_, i) => (
                      <tr key={i} className="border-b border-border animate-pulse">
                        <td className="sticky left-0 bg-card px-3 py-3">
                          <div className="h-3 bg-muted rounded w-24" />
                        </td>
                        {days.map((d) => (
                          <td key={d.toISOString()} className="px-2 py-3">
                            <div className="h-4 bg-muted rounded" />
                          </td>
                        ))}
                      </tr>
                    ))
                  : rows.map((row) => (
                      <tr key={row.room_id} className="border-b border-border last:border-0">
                        <td className="sticky left-0 z-10 bg-card px-3 py-2 whitespace-nowrap">
                          <button
                            onClick={() => setRoomListTarget({ roomId: row.room_id, roomName: row.room_name })}
                            className="text-foreground font-medium hover:text-primary hover:underline transition-colors"
                          >
                            {row.room_name}
                          </button>
                        </td>
                        {days.map((d) => {
                          const dayStr = format(d, "yyyy-MM-dd");
                          const occupying = row.reservations.find((r) =>
                            isWithinInterval(d, { start: parseISO(r.check_in), end: addDays(parseISO(r.check_out), -1) }),
                          );
                          const target: CellTarget | null = occupying
                            ? { reservationId: occupying.reservation_id, roomId: row.room_id, date: dayStr }
                            : null;
                          return (
                            <td key={dayStr} className="p-0.5">
                              {occupying && target ? (
                                <HoverCard openDelay={300} closeDelay={100}>
                                  <HoverCardTrigger asChild>
                                    <button
                                      onClick={() => setSummaryTarget(target)}
                                      className={cn(
                                        "w-full h-8 rounded-md text-[10px] font-medium px-1 truncate transition-opacity hover:opacity-80",
                                        STATE_CELL_CLASSES[occupying.state],
                                      )}
                                    >
                                      {occupying.reservation_no}
                                    </button>
                                  </HoverCardTrigger>
                                  <HoverCardContent className="w-56 p-2.5">
                                    <ReservationHoverCardContent target={target} />
                                  </HoverCardContent>
                                </HoverCard>
                              ) : (
                                <button
                                  title="Click to quick-reserve"
                                  onClick={() => setQuickReserve({ roomId: row.room_id, date: dayStr })}
                                  className="w-full h-8 rounded-md hover:bg-muted/40 transition-colors"
                                />
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
              </tbody>
            </table>
          </div>
          {!loading && rows.length === 0 && (
            <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
              <p className="text-sm font-semibold text-foreground">No active rooms configured</p>
            </div>
          )}
        </div>
      </div>

      <QuickReservationModal
        key={quickReserve ? `${quickReserve.roomId}-${quickReserve.date}` : "closed"}
        open={!!quickReserve}
        onClose={() => setQuickReserve(null)}
        initialRoomId={quickReserve?.roomId}
        initialCheckinDate={quickReserve?.date}
      />

      <ReservationSummaryModal
        open={!!summaryTarget}
        onClose={() => setSummaryTarget(null)}
        reservationId={summaryTarget?.reservationId ?? null}
        roomId={summaryTarget?.roomId}
        date={summaryTarget?.date}
      />

      <RoomReservationListModal
        open={!!roomListTarget}
        onClose={() => setRoomListTarget(null)}
        roomId={roomListTarget?.roomId ?? null}
        roomName={roomListTarget?.roomName ?? ""}
        dateFrom={effectiveStart}
        dateTo={windowEnd}
      />
    </div>
  );
}
