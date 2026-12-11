"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  EyeOff,
  Loader2,
  Search,
  Settings,
} from "lucide-react";

import {
  CHECK_STATUS_LABELS,
  ROUND_PAGER_SCOPE,
  ROUND_STATUS_LABELS,
  VET_LIMITS,
  fetchRound,
  fetchRounds,
  recordRoundCheck,
  roundAllNormal,
  type CheckStatus,
  type Round,
  type RoundCheck,
} from "@/lib/veterinary";
import { isNotFound } from "@/lib/api-errors";
import { sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { rememberRecordIds } from "@/lib/record-pager";
import { toast } from "@/lib/toast";
import { useUrlFilters } from "@/lib/use-url-filters";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SortHeader } from "@/components/shared/SortHeader";

import { cn } from "@/lib/utils";

import { DialogButtons, DialogError } from "./CaseDialogs";
import { ObservationSheet, type SheetValue } from "./ObservationSheet";
import { EmptyHint, OverdueBadge, messageFor, useNow, useVetDates } from "./ui";

/** `from` shifted by `offset` days — date-only arithmetic in UTC, so no zone
 *  can move it. "Today" itself comes from the company zone (useVetDates). */
function shiftDay(from: string, offset: number) {
  const d = new Date(`${from}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);
}

const ROUND_FILTERS = { day: "", q: "", sort: "", dir: "asc" as SortDir };

const ROUND_SORT_FIELDS: { field: string; label: string }[] = [
  { field: "room", label: "Room" },
  { field: "due_at", label: "Due" },
  { field: "progress", label: "Progress" },
  { field: "status", label: "Status" },
];

const ROUND_STATUS_ORDER: Record<Round["status"], number> = { open: 0, missed: 1, completed: 2 };

const STATUS_TONE: Record<Round["status"], string> = {
  open: "bg-blue-500/10 text-blue-700 dark:text-blue-300",
  completed: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  missed: "bg-rose-500/15 text-rose-700 dark:text-rose-300",
};

// ── Day overview ─────────────────────────────────────────────────────────

function RoundsInner() {
  const { filters, setFilters } = useUrlFilters(ROUND_FILTERS);
  const { today, formatDateTime } = useVetDates();
  const day = filters.day || today;
  const q = filters.q.trim();
  const { data: fetched = [], isLoading, error } = useQuery({
    queryKey: queryKeys.veterinary.rounds.list(day, q),
    queryFn: () => fetchRounds(filters.day || undefined, q || undefined),
    refetchInterval: 60_000,
  });
  // The day's rounds come back whole (one per room), so they sort here.
  const rounds = sortRows(fetched, filters, {
    room: (r) => r.room.name,
    due_at: (r) => r.due_at,
    progress: (r) => (r.total ? r.checked / r.total : 0),
    status: (r) => ROUND_STATUS_ORDER[r.status],
  });
  const onSort = (field: string) =>
    setFilters(filters.sort === field ? { dir: filters.dir === "asc" ? "desc" : "asc" } : { sort: field, dir: "asc" });
  const now = useNow();

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Veterinary Care</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">Health Rounds</h1>
        </div>
        <div className="flex items-center gap-1">
          <button type="button" onClick={() => setFilters({ day: shiftDay(day, -1) })} className="rounded-md border border-border p-1.5 hover:bg-muted/50" aria-label="Previous day" title="Previous day">
            <ChevronLeft className="size-4" />
          </button>
          <input
            type="date"
            value={day}
            max={today}
            aria-label="Day"
            onChange={(e) => setFilters({ day: !e.target.value || e.target.value === today ? "" : e.target.value > today ? "" : e.target.value })}
            className="h-8 rounded-md border border-border bg-card px-2 text-sm"
          />
          <button
            type="button"
            disabled={day >= today}
            onClick={() => setFilters({ day: shiftDay(day, 1) >= today ? "" : shiftDay(day, 1) })}
            className="rounded-md border border-border p-1.5 hover:bg-muted/50 disabled:opacity-40"
            aria-label="Next day"
            title={day >= today ? "Rounds for future days don't exist yet" : "Next day"}
          >
            <ChevronRight className="size-4" />
          </button>
        </div>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-3 border-b border-border bg-card px-4 py-2.5">
        <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            type="search"
            value={filters.q}
            maxLength={VET_LIMITS.search}
            onChange={(e) => setFilters({ q: e.target.value })}
            aria-label="Search rooms"
            placeholder="Room…"
            className="h-8 w-full rounded-md border border-transparent bg-muted/70 pl-8 pr-3 text-sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none"
          />
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
          <span>Sort:</span>
          {ROUND_SORT_FIELDS.map((f) => (
            <SortHeader key={f.field} field={f.field} state={filters} onSort={onSort}>
              {f.label}
            </SortHeader>
          ))}
        </div>
      </div>
      <div className="flex-1 overflow-auto px-4 py-5">
        {error && (
          <div className="mb-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4" /> {messageFor(error)}
          </div>
        )}
        {isLoading ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{Array.from({ length: 3 }).map((_, i) => <div key={i} className="h-32 animate-pulse rounded-xl bg-muted/40" />)}</div>
        ) : rounds.length === 0 ? (
          <div className="space-y-3">
            <EmptyHint
              icon={ClipboardCheck}
              title={q ? "No rooms match your search" : "No rounds for this day"}
              hint={q ? "Try a different room name." : "Rooms get a daily round once they are added under Configuration."}
            />
            <PermissionGate appId="veterinary" action="configure">
              <div className="text-center">
                <Link href="/veterinary/settings/rounds" className="inline-flex items-center gap-1.5 text-xs font-medium text-primary hover:underline">
                  <Settings className="size-3.5" /> Configure round rooms
                </Link>
              </div>
            </PermissionGate>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {rounds.map((r) => {
              const pct = r.total ? Math.round((r.checked / r.total) * 100) : 0;
              return (
                <Link
                  key={r.id}
                  href={`/veterinary/rounds/${r.id}`}
                  // The day's rounds in the order shown, for the round page's ‹ ›.
                  onClick={() => rememberRecordIds(ROUND_PAGER_SCOPE, rounds.map((x) => x.id), r.id)}
                  className="rounded-xl border border-border bg-card p-4 transition-colors hover:border-primary/40"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-foreground" title={r.room.name}>{r.room.name}</p>
                      <p className="text-[11px] text-muted-foreground">Due {formatDateTime(r.due_at)}</p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      {r.status === "open" && r.due_at && new Date(r.due_at).getTime() < now && <OverdueBadge />}
                      <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-medium", STATUS_TONE[r.status])}>{ROUND_STATUS_LABELS[r.status]}</span>
                    </div>
                  </div>
                  <div className="mt-4 h-2 w-full rounded-full bg-muted">
                    <div className={cn("h-2 rounded-full", r.status === "missed" ? "bg-rose-500" : r.status === "completed" ? "bg-emerald-500" : "bg-primary")} style={{ width: `${pct}%` }} />
                  </div>
                  <div className="mt-2 flex items-center justify-between text-xs text-muted-foreground">
                    <span>{r.checked}/{r.total} animals checked</span>
                    {r.abnormal > 0 && (
                      <span className="inline-flex items-center gap-1 font-medium text-amber-600">
                        <AlertTriangle className="size-3" /> {r.abnormal} abnormal
                      </span>
                    )}
                  </div>
                  {r.completed_by && <p className="mt-1 text-[11px] text-muted-foreground">Completed by {r.completed_by.name}</p>}
                </Link>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

export function RoundsContent() {
  return (
    <PermissionGate appId="veterinary" action="read" fallback={<AccessDenied />}>
      <RoundsInner />
    </PermissionGate>
  );
}

// ── Cage-side checklist ──────────────────────────────────────────────────

function AbnormalDialog({ check, onClose, onDone }: { check: RoundCheck; onClose: () => void; onDone: (r: Round) => void }) {
  const [sheet, setSheet] = useState<SheetValue>({ signIds: [], severity: null, notes: "" });
  const [formError, setFormError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () =>
      recordRoundCheck(check.id, { status: "abnormal", sign_ids: sheet.signIds, severity: sheet.severity, note: sheet.notes.trim() || null }),
    onSuccess: (r) => {
      toast("Recorded as abnormal");
      onDone(r);
    },
  });
  return (
    <Modal open onClose={onClose} title={`Abnormal — ${check.animal.name}`} maxWidth="max-w-xl">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (sheet.signIds.length === 0 && !sheet.notes.trim()) return setFormError("Tap a sign or describe what you see.");
          setFormError(null);
          save.mutate();
        }}
      >
        <ObservationSheet value={sheet} onChange={setSheet} />
        <p className="text-[11px] text-muted-foreground">This files a cage-side report for the vets to triage.</p>
        <DialogError error={formError ?? save.error} />
        <DialogButtons onCancel={onClose} confirmLabel="Record abnormal" pending={save.isPending} destructive />
      </form>
    </Modal>
  );
}

const CHECK_STYLE: Record<CheckStatus, string> = {
  pending: "border-border",
  normal: "border-emerald-500/50 bg-emerald-500/5",
  abnormal: "border-rose-500/60 bg-rose-500/5",
  not_seen: "border-amber-500/50 bg-amber-500/5",
};

function CheckRow({
  check,
  disabled,
  onRecord,
  onAbnormal,
  busy,
}: {
  check: RoundCheck;
  disabled: boolean;
  onRecord: (status: "normal" | "not_seen") => void;
  onAbnormal: () => void;
  busy: boolean;
}) {
  const { formatDateTime } = useVetDates();
  return (
    <div className={cn("flex flex-wrap items-center gap-3 rounded-xl border bg-card px-4 py-3", CHECK_STYLE[check.status])}>
      <div className="min-w-0 flex-1">
        <p className="text-base font-semibold text-foreground">{check.animal.name}</p>
        <p className="truncate text-xs text-muted-foreground">
          {[check.animal.species, check.animal.sex, check.animal.study?.name].filter(Boolean).join(" · ")}
        </p>
        {check.checked_by && (
          <p className="text-[11px] text-muted-foreground">
            {CHECK_STATUS_LABELS[check.status]} · {check.checked_by.name} · {formatDateTime(check.checked_at)}
            {check.observation_id && (
              <Link href={`/veterinary/observations?focus=${check.observation_id}&status=all`} className="ml-1 text-primary hover:underline">report</Link>
            )}
          </p>
        )}
      </div>
      <div className="flex gap-2">
        <button
          type="button"
          disabled={disabled || busy}
          onClick={() => onRecord("normal")}
          className={cn(
            "flex h-11 items-center gap-1.5 rounded-lg px-4 text-sm font-semibold disabled:opacity-50",
            check.status === "normal" ? "bg-emerald-600 text-white" : "border border-border text-foreground hover:bg-emerald-500/10",
          )}
        >
          <Check className="size-4" /> Normal
        </button>
        <button
          type="button"
          disabled={disabled || busy}
          onClick={onAbnormal}
          className={cn(
            "flex h-11 items-center gap-1.5 rounded-lg px-4 text-sm font-semibold disabled:opacity-50",
            check.status === "abnormal" ? "bg-rose-600 text-white" : "border border-border text-foreground hover:bg-rose-500/10",
          )}
        >
          <AlertTriangle className="size-4" /> Abnormal
        </button>
        <button
          type="button"
          disabled={disabled || busy}
          onClick={() => onRecord("not_seen")}
          title="Not seen"
          aria-label="Not seen"
          className={cn(
            "flex h-11 w-11 items-center justify-center rounded-lg disabled:opacity-50",
            check.status === "not_seen" ? "bg-amber-500 text-white" : "border border-border text-muted-foreground hover:bg-amber-500/10",
          )}
        >
          <EyeOff className="size-4" />
        </button>
      </div>
    </div>
  );
}

function ChecklistInner({ id }: { id: string }) {
  const qc = useQueryClient();
  const key = queryKeys.veterinary.rounds.detail(id);
  const { data: round, isLoading, error } = useQuery({
    queryKey: key,
    queryFn: () => fetchRound(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });
  const { formatDate } = useVetDates();
  const now = useNow();
  const [abnormal, setAbnormal] = useState<RoundCheck | null>(null);

  const apply = (r: Round) => {
    qc.setQueryData(key, r);
    qc.invalidateQueries({ queryKey: queryKeys.veterinary.rounds.all() });
    qc.invalidateQueries({ queryKey: queryKeys.veterinary.dashboard() });
  };
  const record = useMutation({
    mutationFn: ({ checkId, status }: { checkId: string; status: "normal" | "not_seen" }) => recordRoundCheck(checkId, { status }),
    onSuccess: apply,
  });
  const allNormal = useMutation({
    mutationFn: () => roundAllNormal(id),
    onSuccess: (r) => {
      toast("Saved");
      apply(r);
    },
  });

  const byCage = useMemo(() => {
    const map = new Map<string, RoundCheck[]>();
    for (const c of round?.checks ?? []) {
      const k = c.location ?? "No cage";
      if (!map.has(k)) map.set(k, []);
      map.get(k)!.push(c);
    }
    return [...map.entries()];
  }, [round]);

  if (isLoading) return <div className="m-6 h-40 animate-pulse rounded-xl bg-muted/40" />;
  if (isNotFound(error)) return <RecordNotFound listHref="/veterinary/rounds" listLabel="Health Rounds" what="round" />;
  if (error || !round)
    return (
      <div className="m-6 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        <AlertCircle className="size-4" /> {error ? messageFor(error) : "Round not found."}
      </div>
    );

  const pending = round.total - round.checked;
  const closed = round.status === "missed";

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-border bg-card/50 px-5 py-3.5">
        <div className="flex min-w-0 items-center gap-3">
          <Link href="/veterinary/rounds" className="shrink-0 rounded-md p-1 text-muted-foreground hover:bg-muted" aria-label="Back to rounds">
            <ArrowLeft className="size-4" />
          </Link>
          <div className="min-w-0">
            <p className="text-[11px] text-muted-foreground">Health round · {formatDate(round.round_date)}</p>
            <h1 className="truncate text-base font-semibold leading-tight text-foreground" title={round.room.name}>{round.room.name}</h1>
          </div>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
          {round.status === "open" && round.due_at && new Date(round.due_at).getTime() < now && <OverdueBadge />}
          <span className={cn("rounded-full px-2.5 py-1 text-xs font-medium", STATUS_TONE[round.status])}>
            {ROUND_STATUS_LABELS[round.status]} · {round.checked}/{round.total}
          </span>
          <RecordPager scope={ROUND_PAGER_SCOPE} id={id} hrefFor={(roundId) => `/veterinary/rounds/${roundId}`} className="ml-1.5" />
        </div>
      </div>
      <div className="h-1.5 w-full shrink-0 bg-muted">
        <div className="h-1.5 bg-emerald-500 transition-all" style={{ width: `${round.total ? (round.checked / round.total) * 100 : 0}%` }} />
      </div>

      <div className="flex-1 overflow-auto px-4 py-4 pb-28">
        {(record.error || allNormal.error) && <div className="mx-auto mb-3 max-w-3xl"><DialogError error={record.error ?? allNormal.error} /></div>}
        {round.checks.length === 0 ? (
          <EmptyHint title="No animals housed in this room" hint="Animals are matched to the room through their cage." />
        ) : (
          <div className="mx-auto max-w-3xl space-y-5">
            {byCage.map(([cage, checks]) => (
              <section key={cage} className="space-y-2">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{cage}</h2>
                {checks.map((c) => (
                  <CheckRow
                    key={c.id}
                    check={c}
                    disabled={closed}
                    busy={record.isPending && record.variables?.checkId === c.id}
                    onRecord={(status) => record.mutate({ checkId: c.id, status })}
                    onAbnormal={() => setAbnormal(c)}
                  />
                ))}
              </section>
            ))}
          </div>
        )}
      </div>

      {pending > 0 && !closed && (
        <PermissionGate appId="veterinary" action="record">
          <div className="fixed inset-x-0 bottom-0 z-20 border-t border-border bg-card/95 p-3 backdrop-blur lg:static">
            <button
              type="button"
              onClick={() => allNormal.mutate()}
              disabled={allNormal.isPending}
              className="mx-auto flex h-12 w-full max-w-3xl items-center justify-center gap-2 rounded-xl bg-emerald-600 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
            >
              {allNormal.isPending ? <Loader2 className="size-4 animate-spin" /> : <CheckCheck className="size-4" />}
              Mark remaining {pending} normal
            </button>
          </div>
        </PermissionGate>
      )}

      {abnormal && (
        <AbnormalDialog
          check={abnormal}
          onClose={() => setAbnormal(null)}
          onDone={(r) => {
            setAbnormal(null);
            apply(r);
          }}
        />
      )}
    </div>
  );
}

export function RoundChecklistContent({ id }: { id: string }) {
  return (
    <PermissionGate appId="veterinary" action="read" fallback={<AccessDenied />}>
      <ChecklistInner id={id} />
    </PermissionGate>
  );
}
