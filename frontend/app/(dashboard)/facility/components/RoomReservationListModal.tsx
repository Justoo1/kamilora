"use client";

import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";

import { Modal } from "@/components/shared/Modal";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import {
  getRoomReservationsForWindow,
  RESERVATION_STATE_LABELS,
  type ReservationState,
} from "@/lib/facility";
import { cn } from "@/lib/utils";

const STATE_CLASSES: Record<ReservationState, string> = {
  draft: "bg-muted text-muted-foreground",
  tentative: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  confirm: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  done: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  cancel: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
};

export function RoomReservationListModal({
  open,
  onClose,
  roomId,
  roomName,
  dateFrom,
  dateTo,
}: {
  open: boolean;
  onClose: () => void;
  roomId: string | null;
  roomName: string;
  dateFrom: string;
  dateTo: string;
}) {
  const router = useRouter();
  const { formatDate } = useSettings();

  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.rooms.reservationsWindow(roomId ?? "", { dateFrom, dateTo }),
    queryFn: () => getRoomReservationsForWindow(roomId as string, { date_from: dateFrom, date_to: dateTo }),
    enabled: open && !!roomId,
  });

  const reservations = data?.reservations ?? [];

  return (
    <Modal open={open} onClose={onClose} title={roomName} maxWidth="max-w-lg">
      <p className="mb-3 text-xs text-muted-foreground">
        Reservations for {formatDate(dateFrom)} – {formatDate(dateTo)}
      </p>

      {isLoading ? (
        <div className="flex flex-col gap-2 animate-pulse">
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="h-16 bg-muted rounded-lg" />
          ))}
        </div>
      ) : error ? (
        <p className="text-sm text-destructive">Failed to load reservations.</p>
      ) : reservations.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">
          No reservations for this room in this window.
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          {reservations.map((r) => (
            <button
              key={r.id}
              onClick={() => router.push(`/facility/reservations/${r.id}`)}
              className="flex flex-col gap-1 rounded-lg border border-border px-3 py-2.5 text-left text-sm hover:bg-muted/30 transition-colors"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-foreground">{r.reservation_no}</span>
                <span className={cn("rounded-full px-2 py-0.5 text-[10px] font-medium", STATE_CLASSES[r.state])}>
                  {RESERVATION_STATE_LABELS[r.state]}
                </span>
              </div>
              <span className="text-xs text-muted-foreground">
                {r.partner_name || "—"} · {formatDate(r.checkin_date)} → {formatDate(r.checkout_date)}
              </span>
              {(r.species_name || r.study_title) && (
                <span className="text-xs text-muted-foreground">
                  {[r.species_name, r.study_title].filter(Boolean).join(" · ")}
                </span>
              )}
              {(r.study_director || r.coordinator || r.lead_technician) && (
                <span className="text-xs text-muted-foreground">
                  {[
                    r.study_director && `Director: ${r.study_director}`,
                    r.coordinator && `Coordinator: ${r.coordinator}`,
                    r.lead_technician && `Tech: ${r.lead_technician}`,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              )}
              {(r.no_of_test_systems > 0 || r.occupancy_count !== null) && (
                <span className="text-xs text-muted-foreground">
                  {[
                    r.no_of_test_systems > 0
                      ? `${r.no_of_test_systems} test system${r.no_of_test_systems === 1 ? "" : "s"}`
                      : null,
                    r.occupancy_count !== null && r.occupancy_capacity !== null
                      ? `On ${formatDate(r.occupancy_date as string)}: ${r.occupancy_count} here, ` +
                        `${r.occupancy_others ?? 0} from other bookings, ` +
                        `${r.occupancy_remaining ?? 0} of ${r.occupancy_capacity} places free`
                      : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              )}
            </button>
          ))}
        </div>
      )}

      <div className="mt-5 flex justify-end">
        <button
          onClick={onClose}
          className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
        >
          Close
        </button>
      </div>
    </Modal>
  );
}
