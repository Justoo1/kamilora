"use client";

/**
 * The Rooms tab.
 *
 * Read-only by design: room booking lives entirely in Facility (models,
 * validation, state machine). This panel exists so a Study Coordinator can
 * see what's booked for their study without leaving Projects — editing
 * happens in Facility, reached via the link on each row.
 */

import { useQuery } from "@tanstack/react-query";
import { format, parseISO } from "date-fns";
import { AlertCircle, DoorOpen, ExternalLink } from "lucide-react";
import Link from "next/link";
import { queryKeys } from "@/lib/query-keys";
import { fetchFacilityReservationsForStudy, type Study } from "@/lib/study-radar";
import { cn } from "@/lib/utils";

const STATE_CLASSES: Record<string, string> = {
  draft: "bg-muted text-muted-foreground",
  tentative: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  confirm: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  done: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  cancel: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
};

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-40" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-32" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20" /></td>
      <td className="px-4 py-3" />
    </tr>
  );
}

export function FacilityReservationsPanel({ study }: { study: Study }) {
  const { data: reservations, isLoading, error } = useQuery({
    queryKey: queryKeys.studyRadar.facilityReservations(study.id),
    queryFn: () => fetchFacilityReservationsForStudy(study.id),
  });

  return (
    <div className="p-4">
      {error && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {error instanceof Error ? error.message : "Failed to load room reservations."}
        </div>
      )}

      {!isLoading && !error && (reservations ?? []).length === 0 ? (
        <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
          <DoorOpen className="size-12 text-primary/20" />
          <p className="text-sm font-semibold text-foreground">
            No rooms booked for this study yet
          </p>
          <p className="text-xs text-muted-foreground">
            Room reservations are created in Facility and linked back here.
          </p>
        </div>
      ) : (
        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                    Reservation
                  </th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                    Room(s)
                  </th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                    Dates
                  </th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">
                    Status
                  </th>
                  <th className="px-4 py-2.5" />
                </tr>
              </thead>
              <tbody>
                {isLoading
                  ? Array.from({ length: 3 }).map((_, i) => <SkeletonRow key={i} />)
                  : (reservations ?? []).map((r) => (
                      <tr
                        key={r.id}
                        className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors"
                      >
                        <td className="px-4 py-3 font-medium text-foreground">
                          {r.reservation_no}
                        </td>
                        <td className="px-4 py-3 text-muted-foreground">
                          {r.room_names.length > 0 ? r.room_names.join(", ") : "—"}
                        </td>
                        <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">
                          {format(parseISO(r.checkin_date), "MMM d, yyyy")} –{" "}
                          {format(parseISO(r.checkout_date), "MMM d, yyyy")}
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={cn(
                              "rounded-full px-2.5 py-0.5 text-xs font-medium",
                              STATE_CLASSES[r.state] ?? "bg-muted text-muted-foreground",
                            )}
                          >
                            {r.state}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <Link
                            href={`/facility/reservations/${r.id}`}
                            className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
                          >
                            View in Facility
                            <ExternalLink className="size-3" />
                          </Link>
                        </td>
                      </tr>
                    ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
