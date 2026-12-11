"use client";

import { useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { addDays, format, parseISO } from "date-fns";

import { queryKeys } from "@/lib/query-keys";
import { getRooms, getTaskTypes } from "@/lib/facility";

import { SchedulerGrid, type SchedulerFilters } from "./SchedulerGrid";

const WINDOW_DAYS = 14;

const selectClass =
  "h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary";

/** ERP-535 — personnel scheduling board. `reservation_id` / `task_id` come in
 * from the "View on Scheduler" link on a reservation's schedule section, so
 * that link lands on a board already narrowed to the work it was about. */
export function SchedulerContent() {
  const router = useRouter();
  const searchParams = useSearchParams();

  const reservationId = searchParams.get("reservation_id") ?? "";
  const taskId = searchParams.get("task_id") ?? "";

  const [dateFrom, setDateFrom] = useState(() => format(new Date(), "yyyy-MM-dd"));
  const [dateTo, setDateTo] = useState(() =>
    format(addDays(new Date(), WINDOW_DAYS - 1), "yyyy-MM-dd"),
  );
  const [taskTypeId, setTaskTypeId] = useState("");
  const [roomName, setRoomName] = useState("");

  const { data: taskTypes = [] } = useQuery({
    queryKey: queryKeys.facility.taskTypes(),
    queryFn: () => getTaskTypes(),
    staleTime: 5 * 60 * 1000,
  });

  const { data: rooms = [] } = useQuery({
    queryKey: queryKeys.facility.rooms.list(),
    queryFn: () => getRooms(),
    staleTime: 5 * 60 * 1000,
  });

  const filters: SchedulerFilters = useMemo(
    () => ({ dateFrom, dateTo, taskTypeId, roomName, reservationId, taskId }),
    [dateFrom, dateTo, taskTypeId, roomName, reservationId, taskId],
  );

  function shiftWindow(days: number) {
    setDateFrom(format(addDays(parseISO(dateFrom), days), "yyyy-MM-dd"));
    setDateTo(format(addDays(parseISO(dateTo), days), "yyyy-MM-dd"));
  }

  function resetWindow() {
    setDateFrom(format(new Date(), "yyyy-MM-dd"));
    setDateTo(format(addDays(new Date(), WINDOW_DAYS - 1), "yyyy-MM-dd"));
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">Scheduled</h1>
        </div>
        <div className="flex items-center gap-1">
          <button
            onClick={() => shiftWindow(-WINDOW_DAYS)}
            className="flex size-7 items-center justify-center rounded-md border border-border transition-colors hover:bg-muted/50"
          >
            <ChevronLeft className="size-3.5" />
          </button>
          <button
            onClick={resetWindow}
            className="rounded-md border border-border px-2.5 py-1 text-xs font-medium text-foreground transition-colors hover:bg-muted/50"
          >
            Today
          </button>
          <button
            onClick={() => shiftWindow(WINDOW_DAYS)}
            className="flex size-7 items-center justify-center rounded-md border border-border transition-colors hover:bg-muted/50"
          >
            <ChevronRight className="size-3.5" />
          </button>
        </div>
      </div>

      <div className="flex shrink-0 flex-col gap-3 border-b border-border bg-card/30 px-4 py-3 sm:flex-row sm:flex-wrap sm:items-center">
        <div className="flex shrink-0 items-center gap-2">
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            className={selectClass}
          />
          <span className="text-xs text-muted-foreground">–</span>
          <input
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            className={selectClass}
          />
        </div>

        <select
          value={taskTypeId}
          onChange={(e) => setTaskTypeId(e.target.value)}
          className={`${selectClass} shrink-0`}
        >
          <option value="">All task types</option>
          {taskTypes.map((t) => (
            <option key={t.id} value={t.id}>
              {t.skill_name}
            </option>
          ))}
        </select>

        <select
          value={roomName}
          onChange={(e) => setRoomName(e.target.value)}
          className={`${selectClass} shrink-0`}
        >
          <option value="">All rooms</option>
          {rooms.map((r) => (
            <option key={r.id} value={r.name}>
              {r.name}
            </option>
          ))}
        </select>

        {(reservationId || taskId) && (
          <button
            onClick={() => router.replace("/facility/scheduler")}
            className="flex shrink-0 items-center gap-1.5 rounded-full border border-border bg-muted/40 px-2.5 py-1 text-xs text-foreground transition-colors hover:bg-muted"
          >
            {taskId ? "Single task" : "One reservation"}
            <X className="size-3" />
          </button>
        )}
      </div>

      <SchedulerGrid filters={filters} />
    </div>
  );
}
