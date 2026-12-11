"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, Loader2 } from "lucide-react";

import { queryKeys } from "@/lib/query-keys";
import {
  getSpecies,
  getRoomSpeciesCapacities,
  createRoomSpeciesCapacity,
  updateRoomSpeciesCapacity,
  deleteRoomSpeciesCapacity,
  FACILITY_LIMITS,
  numberFieldError,
} from "@/lib/facility";

/** This room holds up to N of a given species — the true occupancy
 * denominator when a reservation's species matches one of these rows;
 * Room.capacity is the fallback when no species-specific row exists. */
export function RoomSpeciesCapacitiesSection({ roomId }: { roomId: string }) {
  const qc = useQueryClient();
  const [speciesId, setSpeciesId] = useState("");
  const [capacity, setCapacity] = useState("");
  /** An existing row's inline edit that was refused, keyed by row id. */
  const [rowError, setRowError] = useState<{ id: string; message: string } | null>(null);
  const capacityError = numberFieldError(capacity, { min: 1, max: FACILITY_LIMITS.count });

  const { data: capacities = [] } = useQuery({
    queryKey: queryKeys.facility.rooms.speciesCapacities(roomId),
    queryFn: () => getRoomSpeciesCapacities(roomId),
  });

  const { data: speciesOptions = [] } = useQuery({
    queryKey: queryKeys.facility.species(),
    queryFn: () => getSpecies(),
    staleTime: 5 * 60 * 1000,
  });

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: queryKeys.facility.rooms.speciesCapacities(roomId) });

  const { mutate: add, isPending: adding, error: addError } = useMutation({
    mutationFn: () => createRoomSpeciesCapacity(roomId, { species_id: speciesId, capacity: Number(capacity) }),
    onSuccess: () => {
      setSpeciesId("");
      setCapacity("");
      invalidate();
    },
  });

  const { mutate: update } = useMutation({
    mutationFn: ({ id, capacity }: { id: string; capacity: number }) =>
      updateRoomSpeciesCapacity(roomId, id, { capacity }),
    onSuccess: invalidate,
  });

  const { mutate: remove } = useMutation({
    mutationFn: (id: string) => deleteRoomSpeciesCapacity(roomId, id),
    onSuccess: invalidate,
  });

  const availableSpecies = speciesOptions.filter(
    (s) => !capacities.some((c) => c.species_id === s.id),
  );

  return (
    <div className="flex flex-col gap-1.5">
      <label className="text-xs font-medium text-muted-foreground">Species Capacities</label>

      {capacities.length > 0 && (
        <div className="flex flex-col gap-1.5">
          {capacities.map((c) => (
            <div key={c.id} className="flex items-center gap-2 rounded-lg border border-border px-2.5 py-1.5 text-xs">
              <span className="flex-1 text-foreground">{c.species_name}</span>
              <input
                type="number"
                min={1}
                max={FACILITY_LIMITS.count}
                defaultValue={c.capacity}
                onBlur={(e) => {
                  const message = numberFieldError(e.target.value, {
                    min: 1,
                    max: FACILITY_LIMITS.count,
                  });
                  if (message) {
                    setRowError({ id: c.id, message: `${c.species_name}: ${message}` });
                    return;
                  }
                  setRowError(null);
                  const v = Number(e.target.value);
                  if (v > 0 && v !== c.capacity) update({ id: c.id, capacity: v });
                }}
                className="w-16 rounded-md border border-border bg-background px-1.5 py-1 text-right focus:outline-none focus:ring-1 focus:ring-primary"
              />
              <button
                type="button"
                onClick={() => remove(c.id)}
                className="text-muted-foreground hover:text-destructive transition-colors"
              >
                <Trash2 className="size-3.5" />
              </button>
            </div>
          ))}
          {rowError && <p className="text-xs text-destructive">{rowError.message}</p>}
        </div>
      )}

      <div className="flex items-center gap-2">
        <select
          value={speciesId}
          onChange={(e) => setSpeciesId(e.target.value)}
          className="flex-1 rounded-lg border border-border bg-background px-2 py-1.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        >
          <option value="">Add a species…</option>
          {availableSpecies.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
        <input
          type="number"
          min={1}
          max={FACILITY_LIMITS.count}
          placeholder="Cap."
          value={capacity}
          onChange={(e) => setCapacity(e.target.value)}
          className="w-16 rounded-lg border border-border bg-background px-2 py-1.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        />
        <button
          type="button"
          onClick={() => add()}
          disabled={!speciesId || !capacity || !!capacityError || adding}
          className="flex items-center justify-center size-7 rounded-md border border-border text-muted-foreground hover:text-foreground hover:bg-muted/50 disabled:opacity-50 transition-colors"
        >
          {adding ? <Loader2 className="size-3.5 animate-spin" /> : <Plus className="size-3.5" />}
        </button>
      </div>
      {capacityError && <p className="text-xs text-destructive">Capacity: {capacityError}</p>}
      {addError && <p className="text-xs text-destructive">Failed to add capacity.</p>}
    </div>
  );
}
