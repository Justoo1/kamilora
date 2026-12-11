"use client";

import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import {
  getReservationSummary,
  RESERVATION_STATE_LABELS,
  type ReservationState,
  type FacilityReservationSummary,
} from "@/lib/facility";
import { cn } from "@/lib/utils";

const STATE_CLASSES: Record<ReservationState, string> = {
  draft: "bg-muted text-muted-foreground",
  tentative: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  confirm: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  done: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  cancel: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
};

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 py-1.5 text-sm">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <span className="text-foreground text-right">{value}</span>
    </div>
  );
}

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** A bare "3 / 200" read as ambiguous — whose 3, which 200? — so this spells
 * out the room's day: this booking's share, other bookings sharing the room,
 * the capacity that applies (and why), and the places still free. */
function OccupancyBreakdown({ summary }: { summary: FacilityReservationSummary }) {
  const { formatDate } = useSettings();
  const mine = summary.occupancy_count ?? 0;
  const capacity = summary.occupancy_capacity ?? 0;
  const others = summary.occupancy_others ?? 0;
  const remaining = summary.occupancy_remaining ?? Math.max(capacity - others - mine, 0);
  const inUse = Math.max(capacity - remaining, 0);
  const pct = (n: number) => (capacity > 0 ? `${Math.min((n / capacity) * 100, 100)}%` : "0%");
  const day = summary.occupancy_date
    ? formatDate(summary.occupancy_date)
    : "this day";

  return (
    <div className="flex flex-col gap-2 py-2.5">
      <div className="flex items-center justify-between gap-3">
        <span className="text-xs font-medium text-muted-foreground">Room occupancy on {day}</span>
        <span className="text-xs text-muted-foreground tabular-nums">
          {inUse} of {capacity} places in use
        </span>
      </div>
      <div
        className="flex h-2 w-full overflow-hidden rounded-full bg-muted"
        role="img"
        aria-label={`${mine} from this reservation, ${others} from other reservations, ${remaining} free of ${capacity}`}
      >
        <div className="h-full bg-primary" style={{ width: pct(Math.min(mine, inUse)) }} />
        <div className="h-full bg-amber-500/70" style={{ width: pct(others) }} />
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
        <dt className="flex items-center gap-1.5 text-muted-foreground">
          <span className="size-2 rounded-full bg-primary" /> This reservation
        </dt>
        <dd className="text-right text-foreground tabular-nums">{plural(mine, "test system")}</dd>
        <dt className="flex items-center gap-1.5 text-muted-foreground">
          <span className="size-2 rounded-full bg-amber-500/70" /> Other reservations in this room
        </dt>
        <dd className="text-right text-foreground tabular-nums">{plural(others, "test system")}</dd>
        <dt className="flex items-center gap-1.5 text-muted-foreground">
          <span className="size-2 rounded-full bg-muted-foreground/30" /> Places still free
        </dt>
        <dd className="text-right font-medium text-foreground tabular-nums">{remaining}</dd>
        <dt className="text-muted-foreground">Room capacity</dt>
        <dd className="text-right text-foreground tabular-nums">
          {capacity}
          {summary.occupancy_capacity_basis && (
            <span className="text-muted-foreground"> ({summary.occupancy_capacity_basis})</span>
          )}
        </dd>
      </dl>
      {summary.state === "draft" && (
        <p className="text-[11px] text-muted-foreground">
          A draft doesn&apos;t hold space yet — its test systems count once it is set to tentative.
        </p>
      )}
    </div>
  );
}

export function ReservationSummaryModal({
  open,
  onClose,
  reservationId,
  roomId,
  date,
}: {
  open: boolean;
  onClose: () => void;
  reservationId: string | null;
  roomId?: string;
  date?: string;
}) {
  const { formatDate } = useSettings();
  const router = useRouter();

  const { data: summary, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.reservationSummary(reservationId ?? "", { roomId, date }),
    queryFn: () => getReservationSummary(reservationId as string, { roomId, date }),
    enabled: open && !!reservationId,
  });

  return (
    <Modal open={open} onClose={onClose} title="Reservation Summary">
      {isLoading ? (
        <div className="flex flex-col gap-2 animate-pulse">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="h-4 bg-muted rounded" />
          ))}
        </div>
      ) : error ? (
        <p className="text-sm text-destructive">Failed to load reservation summary.</p>
      ) : summary ? (
        <div className="flex flex-col divide-y divide-border">
          <Row label="Client" value={summary.partner_name || "—"} />
          <Row
            label="State"
            value={
              <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-medium", STATE_CLASSES[summary.state])}>
                {RESERVATION_STATE_LABELS[summary.state]}
              </span>
            }
          />
          <Row
            label="Check In → Check Out"
            value={`${formatDate(summary.checkin_date)} → ${formatDate(summary.checkout_date)}`}
          />
          <Row label="Room" value={summary.room_names.join(", ") || "—"} />
          <Row label="Reservation No." value={summary.reservation_no} />
          {summary.species_name && <Row label="Species" value={summary.species_name} />}
          {summary.study_reference_id && (
            <Row label="Study" value={summary.study_title ?? "—"} />
          )}
          {summary.occupancy_count !== null && summary.occupancy_capacity !== null && (
            <OccupancyBreakdown summary={summary} />
          )}
        </div>
      ) : null}

      <div className="mt-5 flex justify-end gap-2">
        <button
          onClick={onClose}
          className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
        >
          Close
        </button>
        <button
          onClick={() => reservationId && router.push(`/facility/reservations/${reservationId}`)}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
        >
          View full reservation
          <ExternalLink className="size-3.5" />
        </button>
      </div>
    </Modal>
  );
}
