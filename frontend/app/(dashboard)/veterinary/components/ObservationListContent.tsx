"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, AlertTriangle, ArrowUpRight, Plus, ScanSearch, Search, XCircle } from "lucide-react";

import {
  OBSERVATION_STATUS_LABELS,
  PRIORITY_LABELS,
  PRIORITY_ORDER,
  SEVERITY_LABELS,
  VET_LIMITS,
  dismissObservation,
  escalateObservation,
  fetchCareTypes,
  fetchObservations,
  fetchVetOptions,
  type CasePriority,
  type Observation,
  type ObservationStatus,
  type Severity,
} from "@/lib/veterinary";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUrlFilters } from "@/lib/use-url-filters";

import { ErpSelect, FilterSelect, GhostButton, Pager } from "@/components/erp";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SortHeader } from "@/components/shared/SortHeader";

import { cn } from "@/lib/utils";

import { DialogButtons, DialogError } from "./CaseDialogs";
import { EmptyHint, SeverityBadge, timeAgo, messageFor, useVetDates } from "./ui";

const FILTER_DEFAULTS = {
  q: "",
  status: "open" as ObservationStatus | "all",
  severity: "" as Severity | "",
  sort: "",
  dir: "asc" as SortDir,
  page: 1,
};

/** The report cards have no table headings, so the sortable fields sit in a
 *  "Sort:" row with the same click-to-flip behaviour. */
const SORT_FIELDS: { field: string; label: string }[] = [
  { field: "observed_at", label: "Reported" },
  { field: "severity", label: "Severity" },
  { field: "animal", label: "Animal" },
  { field: "status", label: "Status" },
];

function EscalateDialog({ obs, onClose, onDone }: { obs: Observation; onClose: () => void; onDone: (caseId: string) => void }) {
  const severe = obs.severity === "severe" || obs.has_critical_sign;
  const { data: careTypes = [] } = useQuery({ queryKey: queryKeys.veterinary.careTypes(), queryFn: () => fetchCareTypes(), staleTime: 5 * 60_000 });
  const { data: vets = [] } = useQuery({ queryKey: queryKeys.veterinary.vets(), queryFn: fetchVetOptions, staleTime: 5 * 60_000 });
  const defaultCare = careTypes.find((c) => c.code === (severe ? "emergency" : "checkup"));
  const [careTypeId, setCareTypeId] = useState("");
  const [priority, setPriority] = useState<CasePriority>(obs.has_critical_sign ? "urgent" : obs.severity === "severe" ? "high" : obs.severity === "moderate" ? "medium" : "low");
  const [assignee, setAssignee] = useState("");
  const go = useMutation({
    mutationFn: () =>
      escalateObservation(obs.id, {
        care_type_id: careTypeId || defaultCare?.id || null,
        priority,
        assigned_to_id: assignee || null,
      }),
    onSuccess: (c) => {
      toast(`Case ${c.number} created`);
      onDone(c.id);
    },
  });
  return (
    <Modal open onClose={onClose} title="Escalate to a case">
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); go.mutate(); }}>
        <p className="text-xs text-muted-foreground">
          {obs.animals.map((a) => a.name).join(", ")} · {obs.signs.map((s) => s.name).join(", ") || obs.notes}
        </p>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-muted-foreground">Care type</span>
          <SearchableSelect
            value={careTypeId || defaultCare?.id || ""}
            onChange={setCareTypeId}
            options={careTypes.map((c) => ({ value: c.id, label: c.name }))}
          />
        </label>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-muted-foreground">Priority</span>
          <ErpSelect value={priority} onChange={(e) => setPriority(e.target.value as CasePriority)}>
            {PRIORITY_ORDER.map((p) => <option key={p} value={p}>{PRIORITY_LABELS[p]}</option>)}
          </ErpSelect>
        </label>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-muted-foreground">Assign to</span>
          <SearchableSelect
            value={assignee}
            onChange={setAssignee}
            options={[{ value: "", label: "— Triage queue —" }, ...vets.map((v) => ({ value: v.id, label: v.name }))]}
            placeholder="Triage queue"
          />
        </label>
        {obs.animals.length === 0 && (
          <p className="text-xs text-amber-600">This report names a cage, not an animal — a case needs at least one animal.</p>
        )}
        <DialogError error={go.error} />
        <DialogButtons onCancel={onClose} confirmLabel="Create case" pending={go.isPending} disabled={obs.animals.length === 0} />
      </form>
    </Modal>
  );
}

function DismissDialog({ ids, onClose, onDone }: { ids: string[]; onClose: () => void; onDone: () => void }) {
  const [note, setNote] = useState("");
  const go = useMutation({
    mutationFn: async () => {
      for (const id of ids) await dismissObservation(id, note || undefined);
    },
    onSuccess: () => {
      toast(ids.length === 1 ? "Marked as no action" : `${ids.length} reports marked as no action`);
      onDone();
    },
  });
  return (
    <Modal open onClose={onClose} title={ids.length === 1 ? "No action needed" : `Mark ${ids.length} reports as no action`}>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); go.mutate(); }}>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-muted-foreground">Why (optional)</span>
          <textarea value={note} maxLength={VET_LIMITS.note} onChange={(e) => setNote(e.target.value)} rows={3} className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm" placeholder="Normal barbering, already resolved…" />
        </label>
        <DialogError error={go.error} />
        <DialogButtons onCancel={onClose} confirmLabel="Confirm" pending={go.isPending} />
      </form>
    </Modal>
  );
}

function ObservationCard({
  obs,
  focused,
  selected,
  onToggle,
  onEscalate,
  onDismiss,
}: {
  obs: Observation;
  focused: boolean;
  selected: boolean;
  onToggle: () => void;
  onEscalate: () => void;
  onDismiss: () => void;
}) {
  const { formatDateTime } = useVetDates();
  return (
    <article
      id={`obs-${obs.id}`}
      className={cn(
        "flex gap-3 rounded-xl border bg-card p-4 transition-shadow",
        obs.has_critical_sign ? "border-rose-500" : obs.severity === "severe" ? "border-rose-300 dark:border-rose-800" : "border-border",
        focused && "ring-2 ring-primary",
        selected && "bg-primary/5",
      )}
    >
      {obs.status === "open" && (
        <input type="checkbox" checked={selected} onChange={onToggle} className="mt-1 size-4 shrink-0 cursor-pointer" aria-label="Select report" />
      )}
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <SeverityBadge severity={obs.severity} />
          {obs.has_critical_sign && (
            <span className="inline-flex items-center gap-1 rounded-full bg-rose-600 px-2 py-0.5 text-[11px] font-medium text-white">
              <AlertTriangle className="size-3" /> Critical sign
            </span>
          )}
          <span className="text-sm font-semibold text-foreground">
            {obs.animals.map((a) => a.name).join(", ") || obs.location?.name || "—"}
          </span>
          <span className="text-xs text-muted-foreground">
            {[obs.location?.name, obs.room?.name].filter(Boolean).join(" · ")}
          </span>
        </div>
        {obs.signs.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {obs.signs.map((s) => (
              <span key={s.id} className={cn("rounded-full px-2.5 py-0.5 text-xs", s.is_critical ? "bg-rose-600 text-white" : "bg-muted text-foreground")}>
                {s.name}
              </span>
            ))}
          </div>
        )}
        {obs.notes && <p className="mt-2 whitespace-pre-wrap text-sm text-foreground">{obs.notes}</p>}
        <p className="mt-2 text-[11px] text-muted-foreground">
          Reported <span title={formatDateTime(obs.observed_at)}>{formatDateTime(obs.observed_at)} ({timeAgo(obs.observed_at)})</span> by{" "}
          {obs.reported_by?.name ?? "—"}
          {obs.status !== "open" && (
            <>
              {" · "}
              {OBSERVATION_STATUS_LABELS[obs.status]} by {obs.resolved_by?.name ?? "—"} {formatDateTime(obs.resolved_at)}
              {obs.resolution_note && ` — ${obs.resolution_note}`}
            </>
          )}
        </p>
      </div>
      <div className="flex shrink-0 flex-col items-end gap-2">
        {obs.case ? (
          <Link href={`/veterinary/cases/${obs.case.id}`} className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline">
            {obs.case.name} <ArrowUpRight className="size-3" />
          </Link>
        ) : (
          obs.status === "open" && (
            <PermissionGate appId="veterinary" action="treat">
              <button type="button" onClick={onEscalate} className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90">
                Escalate to case
              </button>
              <button type="button" onClick={onDismiss} className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-muted-foreground hover:bg-muted/50">
                No action
              </button>
            </PermissionGate>
          )
        )}
      </div>
    </article>
  );
}

function ObservationListInner() {
  const router = useRouter();
  const qc = useQueryClient();
  const focus = useSearchParams().get("focus");
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [escalating, setEscalating] = useState<Observation | null>(null);
  const [dismissing, setDismissing] = useState<string[] | null>(null);

  const params = {
    q: filters.q.trim() || undefined,
    status: filters.status === "all" ? undefined : filters.status,
    severity: filters.severity || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: 25,
  };
  const onSort = (field: string) => {
    setSelected(new Set());
    setFilters({ ...nextSort(filters, field), page: 1 });
  };
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: queryKeys.veterinary.observations.list(params),
    queryFn: () => fetchObservations(params),
    refetchInterval: 60_000,
  });
  const rows = useMemo(() => data?.items ?? [], [data]);

  useEffect(() => {
    if (focus && rows.some((r) => r.id === focus)) {
      document.getElementById(`obs-${focus}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }, [focus, rows]);

  const refresh = () => {
    setSelected(new Set());
    qc.invalidateQueries({ queryKey: queryKeys.veterinary.observations.all() });
    qc.invalidateQueries({ queryKey: queryKeys.veterinary.dashboard() });
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Veterinary Care</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">Cage-side Reports</h1>
        </div>
        <div className="flex items-center gap-2">
          {selected.size > 0 && (
            <PermissionGate appId="veterinary" action="treat">
              <GhostButton onClick={() => setDismissing([...selected])}>
                <XCircle className="size-3.5" /> No action ({selected.size})
              </GhostButton>
            </PermissionGate>
          )}
          <PermissionGate appId="veterinary" action="record">
            <Link href="/veterinary/observations/new" className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90">
              <Plus className="size-3.5" /> Report sick animal
            </Link>
          </PermissionGate>
        </div>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-card px-4 py-2.5">
        <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            type="search"
            value={filters.q}
            maxLength={VET_LIMITS.search}
            onChange={(e) => {
              setSelected(new Set());
              setFilters({ q: e.target.value, page: 1 });
            }}
            aria-label="Search reports"
            placeholder="Animal, cage, sign, notes…"
            className="h-8 w-full rounded-md border border-transparent bg-muted/70 pl-8 pr-3 text-sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none"
          />
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-0.5">
          {([["open", "Awaiting triage"], ["escalated", "Escalated"], ["no_action", "No action"], ["all", "All"]] as const).map(([v, label]) => (
            <button
              type="button"
              key={v}
              onClick={() => { setSelected(new Set()); setFilters({ status: v, page: 1 }); }}
              className={cn(
                "rounded-md px-2.5 py-1 text-xs font-medium",
                filters.status === v ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {label}
            </button>
          ))}
        </div>
        <FilterSelect value={filters.severity} onChange={(e) => setFilters({ severity: e.target.value as Severity | "", page: 1 })} aria-label="Severity">
          <option value="">Any severity</option>
          {(Object.keys(SEVERITY_LABELS) as Severity[]).map((v) => (
            <option key={v} value={v}>{SEVERITY_LABELS[v]}</option>
          ))}
        </FilterSelect>
        <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
          <span>Sort:</span>
          {SORT_FIELDS.map((f) => (
            <SortHeader key={f.field} field={f.field} state={filters} onSort={onSort}>
              {f.label}
            </SortHeader>
          ))}
        </div>
      </div>
      <div className="flex-1 overflow-auto px-4 py-4">
        {error && (
          <div className="mb-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4" /> {messageFor(error)}
          </div>
        )}
        <div className="mx-auto max-w-4xl space-y-3">
          {isLoading ? (
            Array.from({ length: 3 }).map((_, i) => <div key={i} className="h-24 animate-pulse rounded-xl bg-muted/40" />)
          ) : rows.length === 0 ? (
            <EmptyHint icon={ScanSearch} title={filters.q ? "No reports match your search" : filters.status === "open" ? "Nothing awaiting triage" : "No reports"} hint="Reports filed from the cage side land here for the veterinary team." />
          ) : (
            rows.map((o) => (
              <ObservationCard
                key={o.id}
                obs={o}
                focused={o.id === focus}
                selected={selected.has(o.id)}
                onToggle={() =>
                  setSelected((prev) => {
                    const next = new Set(prev);
                    if (next.has(o.id)) next.delete(o.id);
                    else next.add(o.id);
                    return next;
                  })
                }
                onEscalate={() => setEscalating(o)}
                onDismiss={() => setDismissing([o.id])}
              />
            ))
          )}
        </div>
      </div>
      {data && (
        <div className="flex shrink-0 items-center justify-between gap-3 border-t border-border bg-card px-4 py-2.5">
          <Pager page={data.page} pages={data.pages} size={data.size} total={data.total} onPage={(page) => setFilters({ page })} busy={isFetching} noun="reports" />
        </div>
      )}
      {escalating && (
        <EscalateDialog obs={escalating} onClose={() => setEscalating(null)} onDone={(caseId) => { refresh(); router.push(`/veterinary/cases/${caseId}`); }} />
      )}
      {dismissing && (
        <DismissDialog ids={dismissing} onClose={() => setDismissing(null)} onDone={() => { setDismissing(null); refresh(); }} />
      )}
    </div>
  );
}

export function ObservationListContent() {
  return (
    <PermissionGate appId="veterinary" action="read" fallback={<AccessDenied />}>
      <ObservationListInner />
    </PermissionGate>
  );
}
