"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, Loader2 } from "lucide-react";
import { format, parseISO } from "date-fns";

import { queryKeys } from "@/lib/query-keys";
import {
  FACILITY_LIMITS,
  getLineOccupancy,
  updateLineOccupancy,
  type LineOccupancyItem,
} from "@/lib/facility";
import { cn } from "@/lib/utils";

/** Per-date test-system headcount for one reservation line. A line's own
 * check_in/check_out never change after booking, but who's actually in the
 * room on a given day can — this is where that gets corrected. */
export function LineOccupancyEditor({ lineId }: { lineId: string }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  // Only edits the user has actually typed — the fetched value is the
  // fallback for everything else, so there's no query-data-into-state sync
  // to keep in an effect.
  const [overrides, setOverrides] = useState<Record<string, number>>({});

  const { data: entries, isLoading } = useQuery({
    queryKey: queryKeys.facility.reservationLines.occupancy(lineId),
    queryFn: () => getLineOccupancy(lineId),
    enabled: open,
  });

  function valueFor(entry: LineOccupancyItem): number {
    return overrides[entry.date] ?? entry.test_system_count;
  }

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: () => {
      const payload: LineOccupancyItem[] = (entries ?? []).map((e) => ({
        date: e.date,
        test_system_count: valueFor(e),
      }));
      return updateLineOccupancy(lineId, payload);
    },
    onSuccess: () => {
      setOverrides({});
      qc.invalidateQueries({ queryKey: queryKeys.facility.reservationLines.occupancy(lineId) });
    },
  });

  const dirty = !!entries && entries.some((e) => valueFor(e) !== e.test_system_count);
  const overLimit = !!entries && entries.some((e) => valueFor(e) > FACILITY_LIMITS.count);

  return (
    <div className="mt-1.5">
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
      >
        <ChevronDown className={cn("size-3 transition-transform", open && "rotate-180")} />
        Occupancy
      </button>

      {open && (
        <div className="mt-2 rounded-lg border border-border bg-muted/10 p-2.5">
          {isLoading ? (
            <div className="h-16 animate-pulse bg-muted rounded" />
          ) : !entries || entries.length === 0 ? (
            <p className="text-xs text-muted-foreground">No occupancy dates recorded.</p>
          ) : (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                {entries.map((e) => (
                  <div key={e.date} className="flex items-center justify-between gap-2 text-xs">
                    <span className="text-muted-foreground">{format(parseISO(e.date), "MMM d")}</span>
                    <input
                      type="number"
                      min={0}
                      max={FACILITY_LIMITS.count}
                      aria-invalid={valueFor(e) > FACILITY_LIMITS.count}
                      value={valueFor(e)}
                      onChange={(ev) =>
                        setOverrides((o) => ({ ...o, [e.date]: Number(ev.target.value) || 0 }))
                      }
                      className="w-14 rounded-md border border-border bg-background px-1.5 py-1 text-xs text-foreground text-right focus:outline-none focus:ring-1 focus:ring-primary"
                    />
                  </div>
                ))}
              </div>
              {overLimit && (
                <p className="mt-2 text-xs text-destructive">
                  Each day&apos;s count must be {FACILITY_LIMITS.count.toLocaleString()} or less.
                </p>
              )}
              {saveError && (
                <p className="mt-2 text-xs text-destructive">Failed to save occupancy.</p>
              )}
              <div className="mt-2.5 flex justify-end">
                <button
                  onClick={() => save()}
                  disabled={!dirty || overLimit || saving}
                  className="flex items-center gap-1.5 rounded-md bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 transition-colors"
                >
                  {saving && <Loader2 className="size-3 animate-spin" />}
                  Save
                </button>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
