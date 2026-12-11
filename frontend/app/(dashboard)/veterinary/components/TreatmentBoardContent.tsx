"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Check, ChevronLeft, ChevronRight, Clock, Pill, Search, X } from "lucide-react";

import {
  DOSE_STATUS_LABELS,
  VET_LIMITS,
  fetchDoseBoard,
  fetchRoomOptions,
  formatDoseLine,
  type BoardDose,
  type DoseStatus,
} from "@/lib/veterinary";
import { sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SortHeader } from "@/components/shared/SortHeader";

import { cn } from "@/lib/utils";

import { RecordDoseDialog } from "./TreatmentsTab";
import { EmptyHint, messageFor, useVetDates } from "./ui";

/** Date-only arithmetic in UTC, so no zone can shift the day. */
function shiftDay(from: string, offset: number) {
  const d = new Date(`${from}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);
}

const FILTER_DEFAULTS = { day: "", room_id: "", status: "" as DoseStatus | "", q: "", sort: "", dir: "asc" as SortDir };

const SORT_FIELDS: { field: string; label: string }[] = [
  { field: "time", label: "Time" },
  { field: "animal", label: "Animal" },
  { field: "drug", label: "Drug" },
  { field: "status", label: "Status" },
];

/** How early a dose may be recorded as given. */
const EARLY_WINDOW_MS = 2 * 60 * 60 * 1000;

const STATUS_STYLE: Record<DoseStatus, string> = {
  due: "",
  given: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  missed: "bg-rose-500/10 text-rose-700 dark:text-rose-300",
  skipped: "bg-amber-500/10 text-amber-700 dark:text-amber-300",
  refused: "bg-amber-500/10 text-amber-700 dark:text-amber-300",
};

function DoseRow({ dose, nowMs, onPick }: { dose: BoardDose; nowMs: number; onPick: () => void }) {
  const { formatClock } = useVetDates();
  const time = formatClock(dose.due_at);
  const pending = dose.status === "due" || dose.status === "missed";
  // A dose hours away is not offered for giving yet — tomorrow's board is for
  // planning, and a slip of the thumb there would record a dose never given.
  const early = dose.status === "due" && new Date(dose.due_at).getTime() - nowMs > EARLY_WINDOW_MS;
  return (
    <div
      className={cn(
        "flex items-center gap-3 border-b border-border px-4 py-3 last:border-0",
        dose.is_overdue && "bg-rose-500/5",
      )}
    >
      <div className={cn("w-20 shrink-0 whitespace-nowrap text-center font-mono text-sm font-semibold", dose.is_overdue ? "text-rose-600" : "text-foreground")}>
        {time}
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-foreground">
          {dose.animal.name}
          {dose.location && <span className="ml-1.5 text-xs font-normal text-muted-foreground">{dose.location}</span>}
        </p>
        <p className="truncate text-xs text-foreground">{formatDoseLine(dose)}</p>
        <p className="truncate text-[11px] text-muted-foreground">
          <Link href={`/veterinary/cases/${dose.case_id}`} className="font-mono hover:underline">{dose.case_number}</Link>
          {dose.instructions && ` · ${dose.instructions}`}
          {dose.given_by && ` · ${DOSE_STATUS_LABELS[dose.status].toLowerCase()} by ${dose.given_by.name}`}
        </p>
      </div>
      {early ? (
        <span className="flex shrink-0 items-center gap-1 rounded-full bg-muted px-2.5 py-1 text-xs text-muted-foreground">
          <Clock className="size-3.5" /> Scheduled
        </span>
      ) : pending ? (
        <PermissionGate
          appId="veterinary"
          action="record"
          fallback={<span className="text-xs text-muted-foreground">{DOSE_STATUS_LABELS[dose.status]}</span>}
        >
          <button
            type="button"
            onClick={onPick}
            className={cn(
              "flex h-10 shrink-0 items-center gap-1.5 rounded-lg px-4 text-sm font-semibold",
              dose.status === "missed"
                ? "border border-rose-500 text-rose-600 hover:bg-rose-500/10"
                : "bg-emerald-600 text-white hover:bg-emerald-700",
            )}
          >
            {dose.status === "missed" ? <Clock className="size-4" /> : <Check className="size-4" />}
            {dose.status === "missed" ? "Missed — record" : "Give"}
          </button>
        </PermissionGate>
      ) : (
        <button type="button" onClick={onPick} className={cn("flex shrink-0 items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium", STATUS_STYLE[dose.status])}>
          {dose.status === "given" ? <Check className="size-3.5" /> : <X className="size-3.5" />}
          {DOSE_STATUS_LABELS[dose.status]}
        </button>
      )}
    </div>
  );
}

function BoardInner() {
  const qc = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { today } = useVetDates();
  const day = filters.day || today;
  const [picked, setPicked] = useState<BoardDose | null>(null);
  // The board is left open on a tablet all shift; "too early to give" has to
  // move with the clock, not with the last render.
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 60_000);
    return () => clearInterval(t);
  }, []);

  const params = {
    day,
    room_id: filters.room_id || undefined,
    status: filters.status || undefined,
    q: filters.q.trim() || undefined,
  };
  const key = queryKeys.veterinary.doseBoard(params);
  const { data: doses = [], isLoading, error } = useQuery({
    queryKey: key,
    queryFn: () => fetchDoseBoard(params),
    refetchInterval: 60_000,
  });
  const { data: rooms = [] } = useQuery({ queryKey: queryKeys.veterinary.rooms(), queryFn: fetchRoomOptions, staleTime: 5 * 60_000 });

  const grouped = useMemo(() => {
    const map = new Map<string, { room: string; doses: BoardDose[] }>();
    for (const d of doses) {
      const k = d.room?.id ?? "none";
      if (!map.has(k)) map.set(k, { room: d.room?.name ?? "No room", doses: [] });
      map.get(k)!.doses.push(d);
    }
    // Rooms stay alphabetical; the chosen column sorts the doses in each.
    const order = { due: 0, missed: 1, given: 2, skipped: 3, refused: 4 } as const;
    return [...map.values()]
      .sort((a, b) => a.room.localeCompare(b.room))
      .map((g) => ({
        ...g,
        doses: sortRows(g.doses, filters, {
          time: (d) => d.due_at,
          animal: (d) => d.animal.name,
          drug: (d) => d.drug_name,
          status: (d) => order[d.status],
        }),
      }));
  }, [doses, filters]);
  const onSort = (field: string) =>
    setFilters(filters.sort === field ? { dir: filters.dir === "asc" ? "desc" : "asc" } : { sort: field, dir: "asc" });

  const counts = useMemo(() => {
    const c = { due: 0, overdue: 0, given: 0, missed: 0, other: 0 };
    for (const d of doses) {
      if (d.status === "due") {
        c.due += 1;
        if (d.is_overdue) c.overdue += 1;
      } else if (d.status === "given") c.given += 1;
      else if (d.status === "missed") c.missed += 1;
      else c.other += 1;
    }
    return c;
  }, [doses]);

  const isToday = day === today;

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Veterinary Care</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">Treatment Board</h1>
        </div>
        <div className="flex items-center gap-1">
          <button type="button" onClick={() => setFilters({ day: shiftDay(day, -1) })} className="rounded-md border border-border p-1.5 hover:bg-muted/50" aria-label="Previous day" title="Previous day">
            <ChevronLeft className="size-4" />
          </button>
          <input
            type="date"
            value={day}
            aria-label="Day"
            onChange={(e) => setFilters({ day: e.target.value === today ? "" : e.target.value })}
            className="h-8 rounded-md border border-border bg-card px-2 text-sm"
          />
          <button type="button" onClick={() => setFilters({ day: shiftDay(day, 1) === today ? "" : shiftDay(day, 1) })} className="rounded-md border border-border p-1.5 hover:bg-muted/50" aria-label="Next day" title="Next day">
            <ChevronRight className="size-4" />
          </button>
          {!isToday && (
            <button type="button" onClick={() => setFilters({ day: "" })} className="ml-1 rounded-md px-2 py-1 text-xs font-medium text-primary hover:bg-primary/5">
              Today
            </button>
          )}
        </div>
      </div>

      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-card px-4 py-2.5">
        <div className="relative min-w-[180px] flex-1 sm:max-w-xs">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            type="search"
            value={filters.q}
            maxLength={VET_LIMITS.search}
            onChange={(e) => setFilters({ q: e.target.value })}
            aria-label="Search doses"
            placeholder="Animal, drug, case…"
            className="h-8 w-full rounded-md border border-transparent bg-muted/70 pl-8 pr-3 text-sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none"
          />
        </div>
        <SearchableSelect
          className="sm:w-48"
          value={filters.room_id}
          onChange={(v) => setFilters({ room_id: v })}
          options={[{ value: "", label: "All rooms" }, ...rooms.map((r) => ({ value: r.id, label: r.name }))]}
          placeholder="All rooms"
        />
        <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-0.5">
          {([["", "All"], ["due", "To give"], ["given", "Given"], ["missed", "Missed"]] as const).map(([v, label]) => (
            <button
              type="button"
              key={v}
              onClick={() => setFilters({ status: v as DoseStatus | "" })}
              className={cn(
                "rounded-md px-2.5 py-1 text-xs font-medium",
                filters.status === v ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-3 text-xs text-muted-foreground">
          <span>Sort:</span>
          {SORT_FIELDS.map((f) => (
            <SortHeader key={f.field} field={f.field} state={filters} onSort={onSort}>
              {f.label}
            </SortHeader>
          ))}
        </div>
        <div className="ml-auto flex items-center gap-3 text-xs">
          <span className="text-muted-foreground">To give <strong className="font-mono text-foreground">{counts.due}</strong></span>
          {counts.overdue > 0 && <span className="font-medium text-rose-600">{counts.overdue} late</span>}
          <span className="text-muted-foreground">Given <strong className="font-mono text-emerald-600">{counts.given}</strong></span>
          {counts.missed > 0 && <span className="text-muted-foreground">Missed <strong className="font-mono text-rose-600">{counts.missed}</strong></span>}
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-4">
        {error && (
          <div className="mb-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4" /> {messageFor(error)}
          </div>
        )}
        {isLoading ? (
          <div className="space-y-2">{Array.from({ length: 4 }).map((_, i) => <div key={i} className="h-16 animate-pulse rounded-lg bg-muted/40" />)}</div>
        ) : grouped.length === 0 ? (
          <EmptyHint
            icon={Pill}
            title={filters.q ? "No doses match your search" : "No doses scheduled"}
            hint={filters.q ? "Try an animal ID, drug or case number." : "Doses appear here once a treatment is prescribed on a case."}
          />
        ) : (
          <div className="mx-auto max-w-4xl space-y-4">
            {grouped.map((g) => (
              <section key={g.room} className="rounded-xl border border-border bg-card">
                <header className="flex items-center justify-between rounded-t-xl border-b border-border bg-muted/20 px-4 py-2">
                  <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{g.room}</h2>
                  <span className="text-[11px] text-muted-foreground">
                    {g.doses.filter((d) => d.status === "given").length}/{g.doses.length} given
                  </span>
                </header>
                {g.doses.map((d) => (
                  <DoseRow key={d.id} dose={d} nowMs={nowMs} onPick={() => setPicked(d)} />
                ))}
              </section>
            ))}
          </div>
        )}
      </div>

      {picked && (
        <RecordDoseDialog
          dose={{ ...picked, default_dose: picked.dose, unit: picked.dose_unit }}
          label={`${picked.drug_name} — ${picked.animal.name}`}
          onClose={() => setPicked(null)}
          onDone={() => {
            qc.invalidateQueries({ queryKey: key });
            qc.invalidateQueries({ queryKey: queryKeys.veterinary.dashboard() });
          }}
        />
      )}
    </div>
  );
}

export function TreatmentBoardContent() {
  return (
    <PermissionGate appId="veterinary" action="read" fallback={<AccessDenied />}>
      <BoardInner />
    </PermissionGate>
  );
}
