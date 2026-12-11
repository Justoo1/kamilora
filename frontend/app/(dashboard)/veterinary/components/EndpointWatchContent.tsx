"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, HeartPulse, Plus, Search } from "lucide-react";

import { ANIMAL_PAGER_SCOPE, VET_LIMITS, fetchEndpointWatch, formatGrams, type AnimalOption, type EndpointLevel } from "@/lib/veterinary";
import { sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { rememberRecordIds } from "@/lib/record-pager";
import { useUrlFilters } from "@/lib/use-url-filters";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SortHeader } from "@/components/shared/SortHeader";

import { EndpointScoreDialog } from "./EndpointScoreDialog";
import { AnimalPicker, EmptyHint, EndpointBadge, messageFor, timeAgo, useVetDates } from "./ui";

const FILTERS = { q: "", sort: "", dir: "asc" as SortDir };
const LEVEL_RANK: Record<EndpointLevel, number> = { normal: 0, warn: 1, critical: 2 };
const SORT_FIELDS: { field: string; label: string }[] = [
  { field: "animal", label: "Animal" },
  { field: "level", label: "Level" },
  { field: "total", label: "Score" },
  { field: "scored_at", label: "Scored" },
];

function WatchInner() {
  const qc = useQueryClient();
  const [scoring, setScoring] = useState<{ id: string; name: string } | null>(null);
  const [picking, setPicking] = useState(false);
  const [picked, setPicked] = useState<AnimalOption[]>([]);
  const { filters, setFilters } = useUrlFilters(FILTERS);
  const { formatDateTime } = useVetDates();
  const q = filters.q.trim();
  const { data = [], isLoading, error } = useQuery({
    queryKey: queryKeys.veterinary.endpointWatch(q),
    queryFn: () => fetchEndpointWatch(q || undefined),
    refetchInterval: 120_000,
  });
  // Unsorted = the API's order (critical first, then highest score).
  const rows = sortRows(data, filters, {
    animal: (r) => r.animal.name,
    level: (r) => LEVEL_RANK[r.latest.level],
    total: (r) => r.latest.total,
    scored_at: (r) => r.latest.scored_at,
  });
  const onSort = (field: string) =>
    setFilters(filters.sort === field ? { dir: filters.dir === "asc" ? "desc" : "asc" } : { sort: field, dir: "asc" });

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Veterinary Care</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">Endpoint Watch</h1>
        </div>
        <PermissionGate appId="veterinary" action="record">
          <button type="button" onClick={() => setPicking(true)} className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90">
            <Plus className="size-3.5" /> Score an animal
          </button>
        </PermissionGate>
      </div>
      <div className="flex-1 overflow-auto px-4 py-5">
        <p className="mx-auto mb-4 max-w-4xl text-xs text-muted-foreground">
          Animals whose most recent humane-endpoint score (last 14 days) is above the watch threshold, critical first.
          Score them daily until they come off this list.
        </p>
        <div className="mx-auto mb-3 flex max-w-4xl flex-wrap items-center gap-3">
          <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
            <input
              type="search"
              value={filters.q}
              maxLength={VET_LIMITS.search}
              onChange={(e) => setFilters({ q: e.target.value })}
              aria-label="Search animals"
              placeholder="Animal ID, chip, cage…"
              className="h-8 w-full rounded-md border border-border bg-card pl-8 pr-3 text-sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none"
            />
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
            <span>Sort:</span>
            {SORT_FIELDS.map((f) => (
              <SortHeader key={f.field} field={f.field} state={filters} onSort={onSort}>
                {f.label}
              </SortHeader>
            ))}
          </div>
        </div>
        {error && (
          <div className="mx-auto mb-3 flex max-w-4xl items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4" /> {messageFor(error)}
          </div>
        )}
        <div className="mx-auto max-w-4xl space-y-2">
          {isLoading ? (
            Array.from({ length: 3 }).map((_, i) => <div key={i} className="h-16 animate-pulse rounded-xl bg-muted/40" />)
          ) : rows.length === 0 ? (
            <EmptyHint
              icon={HeartPulse}
              title={q ? "No watched animals match your search" : "No animals on watch"}
              hint={q ? "Try another ID or cage." : "Nothing has scored above the watch threshold in the last two weeks."}
            />
          ) : (
            rows.map(({ animal, latest }) => (
              <div key={animal.id} className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-card px-4 py-3">
                <div className="min-w-0 flex-1">
                  <Link
                    href={`/veterinary/animals/${animal.id}`}
                    // The watched animals in the order shown, for the animal page's ‹ ›.
                    onClick={() => rememberRecordIds(ANIMAL_PAGER_SCOPE, rows.map((r) => r.animal.id), animal.id)}
                    className="text-sm font-semibold text-foreground hover:text-primary hover:underline"
                  >
                    {animal.name}
                  </Link>
                  <p className="text-xs text-muted-foreground">
                    {[animal.species, animal.location, animal.room, animal.study?.name].filter(Boolean).join(" · ")}
                  </p>
                </div>
                <div className="text-right text-xs text-muted-foreground">
                  <p title={formatDateTime(latest.scored_at)}>Scored {timeAgo(latest.scored_at)} by {latest.scored_by?.name ?? "—"}</p>
                  {latest.weight_loss_pct != null && (
                    <p>
                      Weight {formatGrams(latest.current_weight_grams)} ({Number(latest.weight_loss_pct) > 0 ? "−" : "+"}
                      {Math.abs(Number(latest.weight_loss_pct))}%)
                    </p>
                  )}
                </div>
                <EndpointBadge level={latest.level} total={latest.total} />
                <PermissionGate appId="veterinary" action="record">
                  <button
                    type="button"
                    onClick={() => setScoring({ id: animal.id, name: animal.name })}
                    className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50"
                  >
                    Re-score
                  </button>
                </PermissionGate>
              </div>
            ))
          )}
        </div>
      </div>

      {picking && (
        <Modal open onClose={() => setPicking(false)} title="Which animal?">
          <div className="space-y-4">
            <AnimalPicker value={picked} onChange={setPicked} single autoFocus />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setPicking(false)} className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium">Cancel</button>
              <button
                type="button"
                disabled={picked.length === 0}
                onClick={() => {
                  setScoring({ id: picked[0].id, name: picked[0].name });
                  setPicking(false);
                  setPicked([]);
                }}
                className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60"
              >
                Continue
              </button>
            </div>
          </div>
        </Modal>
      )}
      {scoring && (
        <EndpointScoreDialog
          open
          animal={scoring}
          onClose={() => setScoring(null)}
          onScored={() => {
            qc.invalidateQueries({ queryKey: ["veterinary", "endpoint-watch"] });
            qc.invalidateQueries({ queryKey: queryKeys.veterinary.animals.scores(scoring.id) });
          }}
        />
      )}
    </div>
  );
}

export function EndpointWatchContent() {
  return (
    <PermissionGate appId="veterinary" action="read" fallback={<AccessDenied />}>
      <WatchInner />
    </PermissionGate>
  );
}
