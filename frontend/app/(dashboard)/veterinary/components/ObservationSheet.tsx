"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";

import { AlertTriangle } from "lucide-react";

import { SEVERITY_LABELS, fetchClinicalSigns, type ClinicalSign, type Severity, VET_LIMITS } from "@/lib/veterinary";
import { queryKeys } from "@/lib/query-keys";

import { cn } from "@/lib/utils";

const CATEGORY_LABELS: Record<string, string> = {
  general: "General",
  behaviour: "Behaviour",
  gi: "Eating & GI",
  respiratory: "Breathing",
  skin: "Skin & coat",
  musculoskeletal: "Movement",
  neuro: "Neurological",
  other: "Other",
};

const SEVERITY_ACTIVE: Record<Severity, string> = {
  mild: "bg-card text-foreground shadow-sm",
  moderate: "bg-amber-500 text-white shadow-sm",
  severe: "bg-rose-600 text-white shadow-sm",
};

const RANK: Record<Severity, number> = { mild: 0, moderate: 1, severe: 2 };

export interface SheetValue {
  signIds: string[];
  severity: Severity | null;
  notes: string;
}

/** Big tap-target sign chips grouped by body system, an auto-suggested
 *  severity the reporter can override, and a free-text note. */
export function ObservationSheet({ value, onChange }: { value: SheetValue; onChange: (v: SheetValue) => void }) {
  const { data: signs = [] } = useQuery({
    queryKey: queryKeys.veterinary.signs(),
    queryFn: () => fetchClinicalSigns(),
    staleTime: 5 * 60_000,
  });

  const groups = useMemo(() => {
    const map = new Map<string, ClinicalSign[]>();
    for (const s of signs) {
      if (!map.has(s.category)) map.set(s.category, []);
      map.get(s.category)!.push(s);
    }
    return [...map.entries()];
  }, [signs]);

  const picked = signs.filter((s) => value.signIds.includes(s.id));
  const critical = picked.some((s) => s.is_critical);
  const suggested: Severity = critical
    ? "severe"
    : picked.reduce<Severity>((acc, s) => (RANK[s.default_severity] > RANK[acc] ? s.default_severity : acc), "mild");
  const severity = value.severity ?? suggested;

  function toggle(id: string) {
    const next = value.signIds.includes(id) ? value.signIds.filter((x) => x !== id) : [...value.signIds, id];
    onChange({ ...value, signIds: next });
  }

  return (
    <div className="space-y-4">
      {groups.map(([category, list]) => (
        <div key={category}>
          <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
            {CATEGORY_LABELS[category] ?? category}
          </p>
          <div className="flex flex-wrap gap-2">
            {list.map((s) => {
              const on = value.signIds.includes(s.id);
              return (
                <button
                  type="button"
                  key={s.id}
                  onClick={() => toggle(s.id)}
                  aria-pressed={on}
                  className={cn(
                    "min-h-10 rounded-full border px-3.5 py-2 text-sm transition-colors",
                    on
                      ? s.is_critical
                        ? "border-rose-600 bg-rose-600 text-white"
                        : "border-primary bg-primary text-primary-foreground"
                      : s.is_critical
                        ? "border-rose-300 text-rose-700 hover:bg-rose-50 dark:border-rose-800 dark:text-rose-300 dark:hover:bg-rose-950"
                        : "border-border text-foreground hover:bg-muted/50",
                  )}
                >
                  {s.name}
                </button>
              );
            })}
          </div>
        </div>
      ))}

      {critical && (
        <p className="flex items-center gap-2 rounded-lg bg-rose-600 px-3 py-2 text-sm font-medium text-white">
          <AlertTriangle className="size-4" /> Critical sign — this opens an urgent case and alerts the vets immediately.
        </p>
      )}

      <div>
        <p className="mb-1.5 text-xs font-medium text-muted-foreground">How bad?</p>
        <div className="inline-flex rounded-lg border border-border bg-muted/40 p-0.5">
          {(Object.keys(SEVERITY_LABELS) as Severity[]).map((s) => (
            <button
              type="button"
              key={s}
              onClick={() => onChange({ ...value, severity: s })}
              className={cn(
                "min-h-9 rounded-md px-4 text-sm font-medium",
                severity === s ? SEVERITY_ACTIVE[s] : "text-muted-foreground hover:text-foreground",
              )}
            >
              {SEVERITY_LABELS[s]}
            </button>
          ))}
        </div>
        {value.severity === null && picked.length > 0 && (
          <p className="mt-1 text-[11px] text-muted-foreground">Suggested from the signs you picked.</p>
        )}
      </div>

      <label className="block">
        <span className="mb-1 block text-xs font-medium text-muted-foreground">Anything else?</span>
        <textarea
          value={value.notes}
          maxLength={VET_LIMITS.note}
          onChange={(e) => onChange({ ...value, notes: e.target.value })}
          rows={3}
          className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          placeholder="What you saw, when it started…"
        />
      </label>
    </div>
  );
}
