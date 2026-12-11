"use client";

import { useQuery } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";

import { queryKeys } from "@/lib/query-keys";
import { getRoomAvailability, getRoomTypes, getRooms, type RoomAvailabilityItem } from "@/lib/facility";
import { cn } from "@/lib/utils";

/** A room line being drafted. `check_in`/`check_out` are carried but never
 * exposed as inputs: legacy only ever had one date range, at the header, applied
 * to every room, and this editor now matches that. The columns still exist
 * server-side (the availability engine reads them), so the form always sends the
 * header window — see `ReservationFormContent`'s create payload.
 *
 * `room_type_id` is UI-only (not sent to the backend) — it just drives which
 * rooms the second select offers, matching legacy's two-step Room Type → Room
 * picker instead of one flat room list. */
export interface LineItem {
  _key: string;
  room_type_id: string;
  room_id: string;
  check_in: string;
  check_out: string;
}

export function newLine(checkIn: string, checkOut: string): LineItem {
  return {
    _key: crypto.randomUUID(),
    room_type_id: "",
    room_id: "",
    check_in: checkIn,
    check_out: checkOut,
  };
}

/** "Room 1 — 70 of 100 places free" / "Room 1 — full". */
export function roomCapacityLabel(name: string, a: RoomAvailabilityItem): string {
  if (a.remaining_capacity <= 0) return `${name} — full (${a.effective_capacity} places)`;
  const free = `${a.remaining_capacity} of ${a.effective_capacity} places free`;
  return a.available ? `${name} — ${free}` : `${name} — only ${free}, not enough`;
}

export function ReservationLineEditor({
  lines,
  onChange,
  headerCheckIn,
  headerCheckOut,
  excludeReservationId,
  speciesId,
  testSystems,
  error,
}: {
  lines: LineItem[];
  onChange: (lines: LineItem[]) => void;
  headerCheckIn: string;
  headerCheckOut: string;
  excludeReservationId?: string;
  /** The species being booked — a room's capacity follows it (e.g. 60 dogs
   * in a 100-place room), so free places are shown for this species. */
  speciesId?: string;
  /** How many test systems this reservation needs; rooms that can't fit
   * them are disabled. */
  testSystems?: number;
  error?: string;
}) {
  // Availability is keyed off the header dates, which are now also the only
  // dates a line can have. Rooms are shared by capacity: a room stays
  // pickable while it has space for this booking (the backend's capacity
  // check at set-tentative/confirm remains the source of truth, per ERP-506).
  const { data: availability = [] } = useQuery({
    queryKey: queryKeys.facility.rooms.availability({
      date_from: headerCheckIn,
      date_to: headerCheckOut,
      excludeReservationId,
      speciesId,
      testSystems,
    }),
    queryFn: () =>
      getRoomAvailability({
        date_from: headerCheckIn,
        date_to: headerCheckOut,
        exclude_reservation_id: excludeReservationId,
        species_id: speciesId || undefined,
        test_systems: testSystems || undefined,
      }),
    enabled: !!headerCheckIn && !!headerCheckOut,
  });

  const { data: roomTypes = [] } = useQuery({
    queryKey: queryKeys.facility.roomTypes(),
    queryFn: () => getRoomTypes(),
    staleTime: 5 * 60 * 1000,
  });

  // Fetched once, filtered per-line client-side by room_type_id — cheaper than
  // a separate request per line, and the whole-room-list size is small.
  const { data: rooms = [] } = useQuery({
    queryKey: queryKeys.facility.rooms.list(),
    queryFn: () => getRooms(),
    staleTime: 5 * 60 * 1000,
  });

  function addLine() {
    onChange([...lines, newLine(headerCheckIn, headerCheckOut)]);
  }

  function removeLine(key: string) {
    onChange(lines.filter((l) => l._key !== key));
  }

  function updateLine(key: string, patch: Partial<LineItem>) {
    onChange(lines.map((l) => (l._key === key ? { ...l, ...patch } : l)));
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="rounded-lg border border-border overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border bg-muted/30">
              <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Room Type</th>
              <th className="px-3 py-2 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Room</th>
              <th className="px-3 py-2 w-10" />
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => {
              const roomsOfType = rooms.filter((r) => r.room_type_id === line.room_type_id);
              const roomAvailability = availability.find((a) => a.room_id === line.room_id);
              return (
                <tr key={line._key} className="border-b border-border last:border-0">
                  <td className="px-3 py-2">
                    <select
                      value={line.room_type_id}
                      onChange={(e) =>
                        updateLine(line._key, { room_type_id: e.target.value, room_id: "" })
                      }
                      className="w-full rounded-lg border border-border bg-background px-2.5 py-1.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                    >
                      <option value="">Select a room type</option>
                      {roomTypes.map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.name}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td className="px-3 py-2">
                    <select
                      value={line.room_id}
                      onChange={(e) => updateLine(line._key, { room_id: e.target.value })}
                      disabled={!line.room_type_id}
                      className={cn(
                        "w-full rounded-lg border bg-background px-2.5 py-1.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-50",
                        roomAvailability && !roomAvailability.available
                          ? "border-destructive/50"
                          : "border-border",
                      )}
                    >
                      <option value="">
                        {line.room_type_id ? "Select a room" : "Select a room type first"}
                      </option>
                      {roomsOfType.map((r) => {
                        const a = availability.find((item) => item.room_id === r.id);
                        const available = a?.available ?? true;
                        // The room already chosen stays selectable so an edit
                        // doesn't silently drop it.
                        const selected = r.id === line.room_id;
                        return (
                          <option key={r.id} value={r.id} disabled={!available && !selected}>
                            {a ? roomCapacityLabel(r.name, a) : `${r.name} (cap. ${r.capacity})`}
                          </option>
                        );
                      })}
                    </select>
                  </td>
                  <td className="px-3 py-2">
                    <button
                      type="button"
                      onClick={() => removeLine(line._key)}
                      disabled={lines.length === 1}
                      className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-destructive hover:bg-destructive/5 disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-muted-foreground">
        {headerCheckIn && headerCheckOut
          ? `Every room is booked for ${headerCheckIn} → ${headerCheckOut}, the reservation's own window.`
          : "Set the reservation's check-in and check-out dates to book rooms."}
      </p>
      {error && <p className="text-xs text-destructive">{error}</p>}
      <button
        type="button"
        onClick={addLine}
        className="flex items-center gap-1.5 self-start rounded-lg border border-dashed border-border px-3 py-1.5 text-xs font-medium text-muted-foreground hover:text-foreground hover:border-foreground/30 transition-colors"
      >
        <Plus className="size-3.5" />
        Add room
      </button>
    </div>
  );
}
