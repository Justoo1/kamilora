"use client";

/**
 * Veterinary Care's own primitives — the badges, chips and cards every page in
 * the module shares, so a priority or a state reads the same colour on the
 * list, the board, the dashboard and the case itself.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { formatDistanceToNowStrict } from "date-fns";

import {
  ArrowUpRight,
  AlertTriangle,
  CheckCircle2,
  ClipboardList,
  Clock,
  FlaskConical,
  HeartPulse,
  Loader2,
  MapPin,
  Scissors,
  Search,
  Siren,
  Smile,
  Sparkles,
  Stethoscope,
  Syringe,
  X,
  type LucideIcon,
} from "lucide-react";

import {
  ENDPOINT_LEVEL_LABELS,
  PRIORITY_LABELS,
  SEVERITY_LABELS,
  STATE_LABELS,
  fetchAnimalOptions,
  formatAge,
  formatGrams,
  isClosedCase,
  type AnimalOption,
  type AnimalSummary,
  type CaseCareType,
  type CasePriority,
  type CaseState,
  type EndpointLevel,
  type Severity,
} from "@/lib/veterinary";
import { queryKeys } from "@/lib/query-keys";
import { ApiError } from "@/lib/api-client";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";
import { todayIsoInZone } from "@/lib/format";
import { useSettings } from "@/context/settings-context";

import { cn } from "@/lib/utils";
import { PermissionGate } from "@/components/shared/PermissionGate";

/**
 * An error's whole message, for places with no fields to put it under (a
 * banner on a list, a row action). Forms that show per-field errors use
 * `fieldErrorsFrom` + `formErrorFrom` instead, so nothing is printed twice.
 */
export function messageFor(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status >= 500) return "Something went wrong on our side. Please try again.";
    return err.message || "Something went wrong. Please try again.";
  }
  if (err instanceof Error && err.message) return err.message;
  return "Something went wrong. Please try again.";
}

/**
 * Reload a record's Chatter panel after a mutation that logged to it (CB-25).
 * The panel already listens for this event (pushed by the Synapse stream for
 * other users' changes); firing it locally covers the actor's own change.
 */
export function refreshTimeline(resModel: string, resId: string) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent(SYNAPSE_CHATTER_EVENT, { detail: { res_model: resModel, res_id: resId } }));
}

/** The current time, refreshed every minute — for "is this round overdue"
 *  without reading the clock during render. */
export function useNow(intervalMs = 60_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(t);
  }, [intervalMs]);
  return now;
}

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "—";
  return formatDistanceToNowStrict(new Date(iso), { addSuffix: true });
}

/**
 * Dates and times in the company's format and time zone (CB-04/05) — every
 * date this module shows goes through here, never `toLocaleString()`.
 * `today` is today's date in the company zone, for `max` on past-only inputs.
 */
export function useVetDates() {
  const { settings, formatDate, formatDateTime, formatTime } = useSettings();
  return useMemo(
    () => ({
      timezone: settings.timezone,
      today: todayIsoInZone(settings.timezone),
      formatDate: (iso: string | null | undefined) => (iso ? formatDate(iso) : "—"),
      formatDateTime: (iso: string | null | undefined) => (iso ? formatDateTime(iso) : "—"),
      /** "08:00" — the clock time of a timestamp, in the company zone. */
      formatClock: (iso: string | null | undefined) => (iso ? formatTime(new Date(iso)) : "—"),
    }),
    [settings.timezone, formatDate, formatDateTime, formatTime],
  );
}

// ── Badges ───────────────────────────────────────────────────────────────

const PILL = "inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium";

const PRIORITY_CLASSES: Record<CasePriority, string> = {
  low: "bg-muted text-muted-foreground",
  medium: "bg-blue-500/10 text-blue-700 dark:text-blue-300",
  high: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  urgent: "bg-rose-500/15 text-rose-700 dark:text-rose-300",
};

export function PriorityBadge({ priority }: { priority: CasePriority }) {
  return (
    <span className={cn(PILL, PRIORITY_CLASSES[priority])}>
      {priority === "urgent" && <Siren className="size-3" />}
      {PRIORITY_LABELS[priority]}
    </span>
  );
}

const STATE_CLASSES: Record<CaseState, string> = {
  draft: "bg-muted text-muted-foreground",
  submitted: "bg-blue-500/10 text-blue-700 dark:text-blue-300",
  in_progress: "bg-violet-500/10 text-violet-700 dark:text-violet-300",
  completed: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  cancelled: "bg-muted text-muted-foreground line-through",
};

export function StateBadge({ state }: { state: CaseState }) {
  return <span className={cn(PILL, STATE_CLASSES[state])}>{STATE_LABELS[state]}</span>;
}

/**
 * The Overdue pill for a record whose *server-computed* `is_overdue` flag is
 * set (CB-03). Veterinary due times are hour-precise (an urgent case is due
 * 24 h after the request), which the shared date-granular
 * `components/shared/OverdueBadge` can't express — so the flag comes from the
 * API and this badge only draws it, in the same style.
 */
export function OverdueBadge() {
  return (
    <span className={cn(PILL, "bg-rose-500/15 text-rose-700 dark:text-rose-300")}>
      <Clock className="size-3" />
      Overdue
    </span>
  );
}

const SEVERITY_CLASSES: Record<Severity, string> = {
  mild: "bg-muted text-muted-foreground",
  moderate: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  severe: "bg-rose-500/15 text-rose-700 dark:text-rose-300",
};

export function SeverityBadge({ severity }: { severity: Severity }) {
  return <span className={cn(PILL, SEVERITY_CLASSES[severity])}>{SEVERITY_LABELS[severity]}</span>;
}

const ENDPOINT_CLASSES: Record<EndpointLevel, string> = {
  normal: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  warn: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  critical: "bg-rose-600 text-white",
};

export function EndpointBadge({ level, total }: { level: EndpointLevel; total?: number | null }) {
  return (
    <span className={cn(PILL, ENDPOINT_CLASSES[level])}>
      <HeartPulse className="size-3" />
      {ENDPOINT_LEVEL_LABELS[level]}
      {total != null && <span className="font-mono">· {total}</span>}
    </span>
  );
}

// ── Care types ───────────────────────────────────────────────────────────

export const CARE_ICON_NAMES = [
  "stethoscope",
  "syringe",
  "scissors",
  "smile",
  "sparkles",
  "siren",
  "flask-conical",
  "clipboard-list",
  "heart-pulse",
];

/** A care type's icon by the name the backend stores. A switch over static
 *  components rather than a lookup table, so nothing is "created" at render. */
export function CareIcon({ name, className }: { name: string | null | undefined; className?: string }) {
  switch (name) {
    case "stethoscope":
      return <Stethoscope className={className} />;
    case "syringe":
      return <Syringe className={className} />;
    case "scissors":
      return <Scissors className={className} />;
    case "smile":
      return <Smile className={className} />;
    case "sparkles":
      return <Sparkles className={className} />;
    case "siren":
      return <Siren className={className} />;
    case "flask-conical":
      return <FlaskConical className={className} />;
    case "heart-pulse":
      return <HeartPulse className={className} />;
    default:
      return <ClipboardList className={className} />;
  }
}

/** Tailwind needs literal class names, so the colour words the backend stores
 *  map to fixed classes rather than being interpolated. */
const CARE_COLORS: Record<string, { chip: string; dot: string }> = {
  blue: { chip: "bg-blue-500/10 text-blue-700 dark:text-blue-300", dot: "bg-blue-500" },
  teal: { chip: "bg-teal-500/10 text-teal-700 dark:text-teal-300", dot: "bg-teal-500" },
  violet: { chip: "bg-violet-500/10 text-violet-700 dark:text-violet-300", dot: "bg-violet-500" },
  cyan: { chip: "bg-cyan-500/10 text-cyan-700 dark:text-cyan-300", dot: "bg-cyan-500" },
  pink: { chip: "bg-pink-500/10 text-pink-700 dark:text-pink-300", dot: "bg-pink-500" },
  red: { chip: "bg-rose-500/10 text-rose-700 dark:text-rose-300", dot: "bg-rose-500" },
  amber: { chip: "bg-amber-500/10 text-amber-700 dark:text-amber-300", dot: "bg-amber-500" },
  emerald: { chip: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300", dot: "bg-emerald-500" },
  slate: { chip: "bg-muted text-muted-foreground", dot: "bg-slate-400" },
};

export const CARE_COLOR_NAMES = Object.keys(CARE_COLORS);

export function careColor(name: string | null | undefined) {
  return (name && CARE_COLORS[name]) || CARE_COLORS.slate;
}

export function CareTypeChip({ careType }: { careType: Pick<CaseCareType, "name" | "icon" | "color"> }) {
  return (
    <span className={cn(PILL, careColor(careType.color).chip)}>
      <CareIcon name={careType.icon} className="size-3" />
      {careType.name}
    </span>
  );
}

// ── Layout bits ──────────────────────────────────────────────────────────

export function SectionCard({
  title,
  action,
  children,
  className,
  bodyClassName,
}: {
  title: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  bodyClassName?: string;
}) {
  return (
    <div className={cn("rounded-xl border border-border bg-card", className)}>
      <div className="flex items-center justify-between gap-2 rounded-t-xl border-b border-border bg-muted/20 px-4 py-2.5">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{title}</h2>
        {action}
      </div>
      <div className={cn("px-4", bodyClassName)}>{children}</div>
    </div>
  );
}

const TILE_TONES = {
  neutral: "bg-primary/10 text-primary",
  danger: "bg-rose-500/10 text-rose-600 dark:text-rose-400",
  warn: "bg-amber-500/10 text-amber-600 dark:text-amber-400",
  good: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
  info: "bg-blue-500/10 text-blue-600 dark:text-blue-400",
} as const;

export function StatTile({
  icon: Icon,
  label,
  value,
  href,
  tone = "neutral",
  hint,
  loading,
}: {
  icon: LucideIcon;
  label: string;
  value: number | string;
  href?: string;
  tone?: keyof typeof TILE_TONES;
  hint?: string;
  loading?: boolean;
}) {
  const body = (
    <div
      className={cn(
        "flex h-full flex-col rounded-xl border border-border bg-card px-4 py-3.5 shadow-sm transition-colors",
        href && "hover:border-primary/40 hover:bg-muted/20",
      )}
    >
      <div className="flex items-center gap-2">
        <span className={cn("flex size-7 items-center justify-center rounded-lg", TILE_TONES[tone])}>
          <Icon className="size-4" />
        </span>
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
      </div>
      <p className="mt-2.5 font-mono text-2xl font-bold tabular-nums tracking-tight text-foreground">
        {loading ? <span className="inline-block h-7 w-10 animate-pulse rounded bg-muted" /> : value}
      </p>
      {hint && <p className="mt-0.5 text-[11px] text-muted-foreground">{hint}</p>}
    </div>
  );
  return href ? (
    <Link href={href} className="block">
      {body}
    </Link>
  ) : (
    body
  );
}

/** A tiny inline weight trend. No axes — the card next to it carries the
 *  numbers; this only answers "up, flat or down?". */
export function Sparkline({
  values,
  className,
  tone = "neutral",
}: {
  values: number[];
  className?: string;
  tone?: "neutral" | "warn" | "danger";
}) {
  if (values.length < 2) return null;
  const w = 96;
  const h = 28;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const points = values
    .map((v, i) => `${(i / (values.length - 1)) * w},${h - 2 - ((v - min) / span) * (h - 4)}`)
    .join(" ");
  const stroke =
    tone === "danger" ? "stroke-rose-500" : tone === "warn" ? "stroke-amber-500" : "stroke-primary";
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className={cn("h-7 w-24", className)} aria-hidden>
      <polyline points={points} fill="none" strokeWidth={1.75} className={stroke} strokeLinejoin="round" />
    </svg>
  );
}

// ── Animal card ──────────────────────────────────────────────────────────

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <p className="text-[11px] text-muted-foreground">{label}</p>
      <p className="truncate text-[13px] text-foreground">{children}</p>
    </div>
  );
}

/** Back to the animal's page in Test System Management (user feedback,
 *  2026-11-19), for whoever may read it there. */
export function TestSystemShortcut({ id, name }: { id: string; name: string }) {
  return (
    <PermissionGate appId="test_management" action="read">
      <Link
        href={`/tests/test-systems/${id}`}
        aria-label={`Open ${name} in Test System Management`}
        title="Open in Test System Management"
        className="shrink-0 rounded-md p-0.5 text-muted-foreground hover:bg-muted hover:text-primary"
      >
        <ArrowUpRight className="size-3.5" />
      </Link>
    </PermissionGate>
  );
}

/** Everything a vet wants to know about the animal before touching it. */
export function AnimalCard({ animal, compact = false }: { animal: AnimalSummary; compact?: boolean }) {
  const weights = animal.weights.map((w) => Number(w.grams));
  const change = animal.weight_change_pct != null ? Number(animal.weight_change_pct) : null;
  const tone =
    animal.weight_alert === "critical" ? "danger" : animal.weight_alert === "warn" ? "warn" : "neutral";
  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <Link
              href={`/veterinary/animals/${animal.id}`}
              className="truncate text-sm font-semibold text-foreground hover:text-primary hover:underline"
            >
              {animal.name}
            </Link>
            <TestSystemShortcut id={animal.id} name={animal.name} />
          </div>
          <p className="truncate text-xs text-muted-foreground">
            {[animal.species, animal.strain, animal.sex, formatAge(animal.age_days)].filter(Boolean).join(" · ")}
          </p>
        </div>
        <div className="flex flex-wrap justify-end gap-1">
          {animal.endpoint_level && animal.endpoint_level !== "normal" && (
            <EndpointBadge level={animal.endpoint_level} total={animal.endpoint_total} />
          )}
          {animal.weight_alert !== "normal" && (
            <span
              className={cn(
                PILL,
                animal.weight_alert === "critical"
                  ? "bg-rose-600 text-white"
                  : "bg-amber-500/15 text-amber-700 dark:text-amber-300",
              )}
            >
              <AlertTriangle className="size-3" /> Weight loss
            </span>
          )}
          {!animal.is_active && <span className={cn(PILL, "bg-muted text-muted-foreground")}>Inactive</span>}
        </div>
      </div>

      <div className="mt-3 flex items-end justify-between gap-3">
        <div>
          <p className="text-[11px] text-muted-foreground">Current weight</p>
          <p className="font-mono text-lg font-semibold tabular-nums text-foreground">
            {formatGrams(animal.current_weight_grams)}
            {change != null && (
              <span
                className={cn(
                  "ml-1.5 text-xs font-medium",
                  change < 0 ? (tone === "neutral" ? "text-muted-foreground" : "text-rose-600") : "text-emerald-600",
                )}
              >
                {change > 0 ? "+" : ""}
                {change.toFixed(1)}%
              </span>
            )}
          </p>
          {animal.latest_bcs && <p className="text-[11px] text-muted-foreground">BCS {Number(animal.latest_bcs)}</p>}
        </div>
        <Sparkline values={weights} tone={tone} />
      </div>

      {!compact && (
        <div className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 border-t border-border pt-3">
          <Fact label="Housing">
            <span className="inline-flex items-center gap-1">
              <MapPin className="size-3 text-muted-foreground" />
              {[animal.location, animal.room].filter(Boolean).join(" · ") || "—"}
            </span>
          </Fact>
          <Fact label="Study">{animal.study?.name ?? "Not on study"}</Fact>
          <Fact label="Study Director">{animal.study_director?.name ?? "—"}</Fact>
          <Fact label="Source">{animal.source ?? "—"}</Fact>
          <Fact label="Open cases">{animal.open_case_count}</Fact>
          <Fact label="Active treatments">{animal.active_treatment_count}</Fact>
        </div>
      )}
    </div>
  );
}

// ── Animal picker ────────────────────────────────────────────────────────

function AnimalOptionRow({ animal }: { animal: AnimalOption }) {
  return (
    <div className="min-w-0">
      <p className="truncate text-sm font-medium text-foreground">
        {animal.name}
        {animal.chip_id && <span className="ml-1.5 font-mono text-[11px] text-muted-foreground">#{animal.chip_id}</span>}
      </p>
      <p className="truncate text-[11px] text-muted-foreground">
        {[animal.species, animal.sex, [animal.location, animal.room].filter(Boolean).join(" · ")]
          .filter(Boolean)
          .join(" · ")}
        {animal.study && <span className="ml-1 text-blue-600 dark:text-blue-400">· {animal.study.name}</span>}
      </p>
    </div>
  );
}

/**
 * Search-as-you-type multi-select. Selected animals show as removable chips;
 * "Add whole cage" picks every animal sharing the first pick's cage, because a
 * cage of five with diarrhoea is one request, not five.
 */
export function AnimalPicker({
  value,
  onChange,
  single = false,
  placeholder = "Search by ID or chip…",
  autoFocus,
}: {
  value: AnimalOption[];
  onChange: (animals: AnimalOption[]) => void;
  single?: boolean;
  placeholder?: string;
  autoFocus?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const t = setTimeout(() => setDebounced(query.trim()), 200);
    return () => clearTimeout(t);
  }, [query]);

  useEffect(() => {
    function onDoc(e: MouseEvent) {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  const params = { q: debounced, limit: 20 };
  const { data: options = [], isFetching } = useQuery({
    queryKey: queryKeys.veterinary.animals.options(params),
    queryFn: () => fetchAnimalOptions(params),
    enabled: open,
    staleTime: 30_000,
  });

  const selectedIds = useMemo(() => new Set(value.map((a) => a.id)), [value]);
  const visible = options.filter((o) => !selectedIds.has(o.id));

  const firstLocation = value[0]?.location;
  const { data: cageMates = [] } = useQuery({
    queryKey: queryKeys.veterinary.animals.options({ cage: firstLocation, room: value[0]?.room_id }),
    queryFn: () => fetchAnimalOptions({ q: "", room_id: value[0]?.room_id ?? undefined, limit: 100 }),
    enabled: !single && !!value[0]?.room_id,
    staleTime: 30_000,
  });
  const sameCage = cageMates.filter((a) => a.location === firstLocation && !selectedIds.has(a.id));

  function pick(animal: AnimalOption) {
    onChange(single ? [animal] : [...value, animal]);
    setQuery("");
    setActive(0);
    if (single) setOpen(false);
  }

  return (
    <div ref={boxRef} className="relative">
      {value.length > 0 && (
        <div className="mb-2 flex flex-wrap gap-1.5">
          {value.map((a) => (
            <span
              key={a.id}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-muted/40 py-1 pl-2.5 pr-1 text-xs"
            >
              <span className="font-medium text-foreground">{a.name}</span>
              {a.location && <span className="text-muted-foreground">{a.location}</span>}
              <button
                type="button"
                onClick={() => onChange(value.filter((v) => v.id !== a.id))}
                className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                aria-label={`Remove ${a.name}`}
              >
                <X className="size-3" />
              </button>
            </span>
          ))}
          {!single && sameCage.length > 0 && (
            <button
              type="button"
              onClick={() => onChange([...value, ...sameCage])}
              className="inline-flex items-center gap-1 rounded-lg border border-dashed border-primary/40 px-2.5 py-1 text-xs font-medium text-primary hover:bg-primary/5"
            >
              + Whole cage ({sameCage.length} more in {firstLocation})
            </button>
          )}
        </div>
      )}
      {(!single || value.length === 0) && (
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            value={query}
            autoFocus={autoFocus}
            onFocus={() => setOpen(true)}
            onChange={(e) => {
              setQuery(e.target.value);
              setOpen(true);
              setActive(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setActive((i) => Math.min(i + 1, visible.length - 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActive((i) => Math.max(i - 1, 0));
              } else if (e.key === "Enter" && visible[active]) {
                e.preventDefault();
                pick(visible[active]);
              } else if (e.key === "Escape") {
                setOpen(false);
              }
            }}
            placeholder={placeholder}
            className="h-10 w-full rounded-lg border border-border bg-background pl-8 pr-8 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
          {isFetching && (
            <Loader2 className="absolute right-3 top-1/2 size-3.5 -translate-y-1/2 animate-spin text-muted-foreground" />
          )}
        </div>
      )}
      {open && (!single || value.length === 0) && (
        <ul
          role="listbox"
          className="absolute z-30 mt-1 max-h-72 w-full overflow-auto rounded-lg border border-border bg-card py-1 shadow-lg"
        >
          {visible.length === 0 ? (
            <li className="px-3 py-3 text-xs text-muted-foreground">
              {isFetching ? "Searching…" : debounced ? "No matching animals." : "Type an ID or chip number."}
            </li>
          ) : (
            visible.map((a, i) => (
              <li
                key={a.id}
                role="option"
                aria-selected={i === active}
                onMouseDown={(e) => {
                  e.preventDefault();
                  pick(a);
                }}
                onMouseEnter={() => setActive(i)}
                className={cn("cursor-pointer px-3 py-2", i === active && "bg-muted/60")}
              >
                <AnimalOptionRow animal={a} />
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}

export function EmptyHint({
  icon: Icon = CheckCircle2,
  title,
  hint,
}: {
  icon?: LucideIcon;
  title: string;
  hint?: string;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-10 text-center">
      <Icon className="size-10 text-primary/20" />
      <p className="text-sm font-semibold text-foreground">{title}</p>
      {hint && <p className="max-w-xs text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

/** A case row as it appears in queues on the dashboard. */
export function CaseQueueRow({ item }: { item: import("@/lib/veterinary").CaseListItem }) {
  return (
    <Link
      href={`/veterinary/cases/${item.id}`}
      className="flex items-center gap-3 border-b border-border py-2.5 last:border-0 hover:bg-muted/20"
    >
      <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-lg", careColor(item.care_type.color).chip)}>
        <CareIcon name={item.care_type.icon} className="size-4" />
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm text-foreground">
          <span className="font-mono text-xs text-muted-foreground">{item.number}</span>{" "}
          <span className="font-medium">{item.animals.map((a) => a.name).join(", ")}</span>
          {item.title && <span className="text-muted-foreground"> — {item.title}</span>}
        </p>
        <p className="truncate text-[11px] text-muted-foreground">
          {item.care_type.name} · {item.assigned_to?.name ?? "Unassigned"}
          {isClosedCase(item.state) ? ` · ${STATE_LABELS[item.state]}` : ` · due ${timeAgo(item.due_at)}`}
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-1">
        {item.is_overdue && <OverdueBadge />}
        <PriorityBadge priority={item.priority} />
      </div>
    </Link>
  );
}
