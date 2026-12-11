"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { Search } from "lucide-react";

import { getSpecies } from "@/lib/facility";
import { findHousingRoom, type HousingFinder } from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useSettings } from "@/context/settings-context";

import { fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { cn } from "@/lib/utils";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, Pill, inputCls } from "./parts";

// Find a housing room (phase 5, Alf Botchway's room finder): housing rooms free
// for a new study's whole stay plus the room turnaround after it, big enough
// for its animals of the species, soonest first.

export function HousingFinderButton() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className={BUTTON_SECONDARY} onClick={() => setOpen(true)}>
        <Search className="size-3.5" /> Find a housing room
      </button>
      {open ? <HousingFinderDialog onClose={() => setOpen(false)} /> : null}
    </>
  );
}

function HousingFinderDialog({ onClose }: { onClose: () => void }) {
  const { formatDate } = useSettings();
  const [start, setStart] = useState("");
  const [days, setDays] = useState("");
  const [animals, setAnimals] = useState("");
  const [species, setSpecies] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [result, setResult] = useState<HousingFinder | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const { data: speciesList = [] } = useQuery({
    queryKey: queryKeys.facility.species(),
    queryFn: () => getSpecies(),
    staleTime: 5 * 60 * 1000,
  });

  async function find() {
    const next: FieldErrors = {};
    const d = Number(days);
    const n = Number(animals);
    if (!start) next.start = "Start date is required.";
    if (!days) next.days = "Days is required.";
    else if (!Number.isInteger(d) || d < 1 || d > 730) next.days = "Days must be a whole number from 1 to 730.";
    if (animals && (!Number.isInteger(n) || n < 1 || n > 100000)) next.animals = "Animals must be a whole number from 1 to 100000.";
    setErrors(next);
    if (Object.keys(next).length) return;
    setPending(true);
    setFormError(null);
    try {
      setResult(
        await findHousingRoom({ start, days: d, animals: animals ? n : undefined, species_id: species || undefined }),
      );
    } catch (e) {
      setErrors(fieldErrorsFrom(e));
      setFormError(formErrorFrom(e, "Couldn't search the rooms."));
    } finally {
      setPending(false);
    }
  }

  const field = (key: string, label: string, el: React.ReactNode) => (
    <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
      {label}
      {el}
      {errors[key] ? <span className="text-destructive">{errors[key]}</span> : null}
    </label>
  );

  return (
    <Modal open onClose={onClose} title="Find a housing room" maxWidth="max-w-2xl">
      <div className="flex flex-wrap items-end gap-3">
        {field("start", "Animals arrive", (
          <input type="date" aria-label="Animals arrive" className={inputCls} value={start} onChange={(e) => setStart(e.target.value)} />
        ))}
        {field("days", "Days on site", (
          <input type="number" min={1} max={730} step={1} aria-label="Days on site" className={cn(inputCls, "w-28")} value={days} onChange={(e) => setDays(e.target.value)} />
        ))}
        {field("animals", "Animals", (
          <input type="number" min={1} max={100000} step={1} aria-label="Animals" className={cn(inputCls, "w-28")} value={animals} placeholder="Any" onChange={(e) => setAnimals(e.target.value)} />
        ))}
        <div className="w-48">
          {field("species_id", "Species", (
            <SearchableSelect
              value={species}
              onChange={setSpecies}
              options={[{ value: "", label: "—" }, ...speciesList.map((s) => ({ value: s.id, label: s.name }))]}
              placeholder="Any"
            />
          ))}
        </div>
        <button type="button" className={BUTTON_PRIMARY} disabled={pending} onClick={find}>
          <Search className="size-3.5" /> {pending ? "Searching…" : "Find"}
        </button>
      </div>
      {formError ? <p className="mt-2 text-sm text-destructive">{formError}</p> : null}
      {result ? (
        <div className="mt-4 flex flex-col gap-2">
          <p className="text-xs text-muted-foreground">
            Free for the whole stay plus {result.turnaround_days} turnaround day{result.turnaround_days === 1 ? "" : "s"}
            {result.housing_rooms_only
              ? ". Rooms whose Room Rules don't allow animal housing are left out."
              : ". Every room is shown: none has Room Rules yet."}
          </p>
          <div className="max-h-[50vh] overflow-auto rounded-lg border border-border">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-card">
                <tr className="border-b border-border bg-muted/30">
                  {["Room", "Holds", "Free from", "Free until"].map((h) => (
                    <th key={h} className="px-3 py-2 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {result.rooms.map((r) => (
                  <tr key={r.room_id} className="border-b border-border last:border-0">
                    <td className="px-3 py-2 max-w-[220px]">
                      <div className="truncate" title={r.name}>{r.name}</div>
                      {r.type ? <div className="text-xs text-muted-foreground">{r.type}</div> : null}
                    </td>
                    <td className="px-3 py-2 font-mono tabular-nums">{r.capacity}</td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      {formatDate(r.free_from)}{" "}
                      {r.wait_days ? <Pill tone="amber">{r.wait_days} day{r.wait_days === 1 ? "" : "s"} later</Pill> : <Pill tone="emerald">on time</Pill>}
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap text-xs text-muted-foreground">
                      {r.free_until ? `${formatDate(r.free_until)}${r.next_booking ? ` (then ${r.next_booking})` : ""}` : "No later booking"}
                    </td>
                  </tr>
                ))}
                {result.rooms.length === 0 ? (
                  <tr>
                    <td className="px-3 py-6 text-center text-sm text-muted-foreground" colSpan={4}>
                      No room is free for that stay in the next two years.
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </Modal>
  );
}
