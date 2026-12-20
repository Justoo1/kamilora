"use client";

/**
 * Generating a term's timetable (School Manager, `configure`).
 *
 * Three states, all on this page:
 * - **Set-up:** choose the classes and the rules, see what stops a run (a
 *   class with more lessons than periods, a teacher with too few free
 *   periods…) and what is only worth knowing, then Generate.
 * - **Generating:** the run waits for and then runs on the timetable worker;
 *   the page polls it.
 * - **Proposal:** the chosen classes' weeks (pinned lessons marked) and how
 *   well the soft rules were met, to Accept (every class's grid saved through
 *   the editor's own checks) or Discard.
 *
 * Pinned lessons and the lessons of classes not chosen are kept; the chosen
 * classes' other lessons in the term are replaced on accept.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Loader2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ErpInput, ErpSelect, Field, GhostButton, PageHeader, PrimaryButton, StatusPill } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  GENERATE_MAX_SECONDS,
  GENERATE_MIN_SECONDS,
  IMPORTANCE_LABELS,
  MAX_PER_DAY_LIMIT,
  RUN_STATE_LABELS,
  SOFT_RULES,
  SOFT_RULE_LABELS,
  acceptGenerate,
  defaultTermId,
  discardGenerate,
  fetchAcademicYears,
  fetchGenerateCheck,
  fetchGenerateRun,
  fetchPeriods,
  startGenerate,
  termOptions,
  type AcceptResult,
  type GenerateOptions,
  type Importance,
  type Period,
  type SoftRule,
  type TimetableRun,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { LessonCard, WeekGrid, gridDays, gridPeriods } from "./WeekGrid";

const FILTER_DEFAULTS = { term_id: "" };
const POLL_MS = 2000;

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// ── The set-up form as data (exported for the tests) ─────────────────────────

export interface SetupState extends Record<SoftRule, Importance> {
  /** null = every class of the year. */
  classIds: string[] | null;
  timeLimit: string;
  maxPerDay: string;
}

export const DEFAULT_SETUP: SetupState = {
  classIds: null,
  timeLimit: "60",
  maxPerDay: "2",
  doubles: "normal",
  spread: "normal",
  even_days: "normal",
  teacher_gaps: "normal",
  class_gaps: "normal",
};

/** The set-up a failed run was asked with, so "try again" starts from it. */
export function setupFromRun(run: TimetableRun | null | undefined): SetupState {
  if (!run) return DEFAULT_SETUP;
  const o = run.options;
  const out: SetupState = {
    ...DEFAULT_SETUP,
    classIds: run.classes.map((c) => c.id),
    timeLimit: o.time_limit != null ? String(o.time_limit) : DEFAULT_SETUP.timeLimit,
    maxPerDay: o.max_per_day != null ? String(o.max_per_day) : DEFAULT_SETUP.maxPerDay,
  };
  for (const rule of SOFT_RULES) if (o[rule]) out[rule] = o[rule] as Importance;
  return out;
}

const wholeIn = (value: string, min: number, max: number) => {
  const n = Number(value);
  return value.trim() !== "" && Number.isInteger(n) && n >= min && n <= max ? n : null;
};

/** Field messages for the set-up, all at once (CB-18). */
export function setupErrors(s: SetupState, classCount: number): FieldErrors {
  const errors: FieldErrors = {};
  if (wholeIn(s.timeLimit, GENERATE_MIN_SECONDS, GENERATE_MAX_SECONDS) === null)
    errors.time_limit = `A whole number of seconds from ${GENERATE_MIN_SECONDS} to ${GENERATE_MAX_SECONDS}.`;
  if (wholeIn(s.maxPerDay, 1, MAX_PER_DAY_LIMIT) === null)
    errors.max_per_day = `A whole number from 1 to ${MAX_PER_DAY_LIMIT}.`;
  if (s.classIds !== null && s.classIds.length === 0) errors.class_ids = "Pick at least one class.";
  else if (s.classIds === null && classCount === 0) errors.class_ids = "This year has no classes.";
  return errors;
}

export function toOptions(s: SetupState, allClassIds: string[], replace: boolean): GenerateOptions {
  return {
    class_ids: s.classIds ?? allClassIds,
    time_limit: Number(s.timeLimit),
    max_per_day: Number(s.maxPerDay),
    doubles: s.doubles,
    spread: s.spread,
    even_days: s.even_days,
    teacher_gaps: s.teacher_gaps,
    class_gaps: s.class_gaps,
    replace,
  };
}

// ── Set-up ───────────────────────────────────────────────────────────────────

function Setup({
  termId,
  failed,
  onStarted,
}: {
  termId: string;
  failed: TimetableRun | null;
  onStarted: (run: TimetableRun) => void;
}) {
  const [setup, setSetup] = useState<SetupState>(() => setupFromRun(failed));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [banner, setBanner] = useState<string | null>(null);

  const maxPerDay = wholeIn(setup.maxPerDay, 1, MAX_PER_DAY_LIMIT) ?? 2;
  const checkParams = { class_ids: setup.classIds, max_per_day: maxPerDay };
  const { data: check, error: checkError } = useQuery({
    queryKey: queryKeys.school.timetable.generateCheck(termId, checkParams),
    queryFn: () => fetchGenerateCheck(termId, checkParams),
    placeholderData: keepPreviousData,
  });
  const classes = check?.classes ?? [];
  const allIds = classes.map((c) => c.id);
  const chosen = new Set(setup.classIds ?? allIds);

  const mutation = useMutation({
    mutationFn: () => startGenerate(termId, toOptions(setup, allIds, failed !== null)),
    onSuccess: (run) => {
      setBanner(null);
      onStarted(run);
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setErrors(fields);
      setBanner(
        Object.keys(fields).length > 0 ? null : formErrorFrom(err, "Couldn't start generating."),
      );
    },
  });

  const change = (patch: Partial<SetupState>, field?: string) => {
    setSetup((prev) => ({ ...prev, ...patch }));
    if (field) setErrors((prev) => Object.fromEntries(Object.entries(prev).filter(([k]) => k !== field)));
    setBanner(null);
  };

  const toggleClass = (id: string) => {
    const next = new Set(chosen);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    change({ classIds: allIds.filter((c) => next.has(c)) }, "class_ids");
  };

  const generate = () => {
    const found = setupErrors(setup, classes.length);
    setErrors(found);
    if (Object.keys(found).length === 0) mutation.mutate();
  };

  const problems = check?.problems ?? [];
  const warnings = check?.warnings ?? [];
  const blockedWhy =
    chosen.size === 0
      ? "Pick at least one class."
      : problems.length > 0
        ? "Fix the problems listed first."
        : undefined;

  return (
    <div className="space-y-6">
      {failed && (
        <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm">
          <p className="font-medium text-destructive">{failed.error ?? "The last run failed."}</p>
          {failed.conflicts.length > 0 && (
            <>
              <p className="mt-2 text-foreground">These rules can&apos;t all hold together:</p>
              <ul className="mt-1 list-disc pl-5 text-foreground">
                {failed.conflicts.map((c) => (
                  <li key={c}>{c}</li>
                ))}
              </ul>
              <p className="mt-2 text-muted-foreground">
                Ease one of them (fewer times the teacher can&apos;t teach, a higher daily limit,
                fewer periods or pins) and generate again. Lessons already placed in classes not
                chosen and pinned lessons count too.
              </p>
            </>
          )}
        </div>
      )}
      {banner && (
        <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          {banner}
        </div>
      )}
      {checkError && (
        <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          {formErrorFrom(checkError, "Couldn't check the term.")}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <section className="min-w-0 rounded-lg border border-border">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5">
            <div>
              <h2 className="text-sm font-semibold">Classes</h2>
              <p className="text-xs text-muted-foreground">
                {chosen.size} of {classes.length} chosen. Their unpinned lessons this term are
                replaced; other classes keep theirs.
              </p>
            </div>
            <div className="flex gap-2 text-xs">
              <button type="button" className="text-primary hover:underline" onClick={() => change({ classIds: null }, "class_ids")}>
                All
              </button>
              <button type="button" className="text-primary hover:underline" onClick={() => change({ classIds: [] }, "class_ids")}>
                None
              </button>
            </div>
          </div>
          {errors.class_ids && <p className="px-4 pt-2 text-xs text-destructive">{errors.class_ids}</p>}
          {classes.length === 0 ? (
            <p className="px-4 py-8 text-center text-sm text-muted-foreground">
              {check ? "This term's year has no classes yet." : "Loading classes…"}
            </p>
          ) : (
            <ul className="max-h-[28rem] divide-y divide-border overflow-y-auto text-sm">
              {classes.map((c) => {
                const over = c.lessons > c.periods;
                return (
                  <li key={c.id}>
                    <label className="flex cursor-pointer items-center gap-3 px-4 py-2 hover:bg-muted/40">
                      <input
                        type="checkbox"
                        checked={chosen.has(c.id)}
                        onChange={() => toggleClass(c.id)}
                        className="size-3.5"
                        aria-label={`Generate for ${c.name}`}
                      />
                      <span className="min-w-0 flex-1 truncate font-medium" title={c.name}>
                        {c.name}
                      </span>
                      <span
                        className={cn("shrink-0 text-xs tabular-nums", over ? "text-destructive" : "text-muted-foreground")}
                        title="Lessons its subjects ask for a week, of the periods in its week"
                      >
                        {c.lessons} / {c.periods} periods
                      </span>
                      {c.pinned > 0 && <StatusPill tone="info">{plural(c.pinned, "pin")}</StatusPill>}
                      {c.placed > 0 && (
                        <span className="shrink-0 text-xs text-muted-foreground" title="Lessons it has in the term now">
                          {c.placed} placed now
                        </span>
                      )}
                    </label>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section className="space-y-4 rounded-lg border border-border p-4">
          <h2 className="text-sm font-semibold">Rules</h2>
          <Field
            label="Most lessons of one subject in a day"
            htmlFor="gen-max-per-day"
            help="A hard rule. A double period counts as two."
          >
            <ErpInput
              id="gen-max-per-day"
              type="number"
              inputMode="numeric"
              min={1}
              max={MAX_PER_DAY_LIMIT}
              step={1}
              value={setup.maxPerDay}
              onChange={(e) => change({ maxPerDay: e.target.value }, "max_per_day")}
            />
          </Field>
          {errors.max_per_day && <p className="-mt-3 text-xs text-destructive">{errors.max_per_day}</p>}
          <Field
            label="Time allowed (seconds)"
            htmlFor="gen-time"
            help="More time can make a better timetable. It stops sooner when nothing better is possible."
          >
            <ErpInput
              id="gen-time"
              type="number"
              inputMode="numeric"
              min={GENERATE_MIN_SECONDS}
              max={GENERATE_MAX_SECONDS}
              step={10}
              value={setup.timeLimit}
              onChange={(e) => change({ timeLimit: e.target.value }, "time_limit")}
            />
          </Field>
          {errors.time_limit && <p className="-mt-3 text-xs text-destructive">{errors.time_limit}</p>}
          <div className="space-y-2 border-t border-border pt-3">
            <p className="text-[13px] text-muted-foreground">How much each matters</p>
            {SOFT_RULES.map((rule) => (
              <div key={rule} className="flex items-center justify-between gap-3">
                <label htmlFor={`gen-${rule}`} className="min-w-0 text-[13px]">
                  {SOFT_RULE_LABELS[rule]}
                </label>
                <ErpSelect
                  id={`gen-${rule}`}
                  value={setup[rule]}
                  onChange={(e) => change({ [rule]: e.target.value as Importance } as Partial<SetupState>)}
                  className="w-28 shrink-0"
                >
                  {(Object.keys(IMPORTANCE_LABELS) as Importance[]).map((imp) => (
                    <option key={imp} value={imp}>
                      {IMPORTANCE_LABELS[imp]}
                    </option>
                  ))}
                </ErpSelect>
              </div>
            ))}
          </div>
        </section>
      </div>

      <section className="rounded-lg border border-border">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-2.5">
          <div>
            <h2 className="text-sm font-semibold">Before generating</h2>
            <p className="text-xs text-muted-foreground">
              {check
                ? problems.length === 0
                  ? "Nothing stops a run."
                  : `${plural(problems.length, "problem")} to fix first.`
                : "Checking…"}
            </p>
          </div>
          <PrimaryButton
            onClick={generate}
            disabled={Boolean(blockedWhy) || mutation.isPending || !check}
            title={blockedWhy}
          >
            {mutation.isPending ? "Starting…" : "Generate"}
          </PrimaryButton>
        </div>
        {problems.length === 0 && warnings.length === 0 ? (
          <p className="px-4 py-4 text-sm text-muted-foreground">
            {check ? "Every chosen class and teacher has room for its lessons." : ""}
          </p>
        ) : (
          <ul className="divide-y divide-border text-sm">
            {problems.map((p) => (
              <li key={p.message} className="flex items-start gap-2 px-4 py-2 text-destructive">
                <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span>{p.message}</span>
              </li>
            ))}
            {warnings.map((w) => (
              <li key={w.message} className="flex items-start gap-2 px-4 py-2 text-amber-800 dark:text-amber-300">
                <AlertTriangle className="mt-0.5 size-4 shrink-0 opacity-70" aria-hidden />
                <span>{w.message}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

// ── Generating ───────────────────────────────────────────────────────────────

function Progress({ run, onDiscard }: { run: TimetableRun; onDiscard: () => void }) {
  const { formatDateTime } = useSettings();
  const limit = run.options.time_limit ?? 60;
  return (
    <div className="mx-auto max-w-xl rounded-lg border border-border px-6 py-8 text-center">
      <Loader2 className="mx-auto size-8 animate-spin text-primary" aria-hidden />
      <p className="mt-3 font-medium" role="status">
        {RUN_STATE_LABELS[run.status]}: {plural(run.classes.length, "class", "classes")}
      </p>
      <p className="mt-1 text-sm text-muted-foreground">
        {run.status === "queued"
          ? "Waiting for the timetable worker to pick it up."
          : `Started ${run.started_at ? formatDateTime(run.started_at) : ""}. It takes at most ${plural(limit, "second")}; you can leave this page and come back.`}
      </p>
      <div className="mt-5 flex justify-center">
        <GhostButton onClick={onDiscard}>Stop and discard</GhostButton>
      </div>
    </div>
  );
}

// ── The proposal ─────────────────────────────────────────────────────────────

function Report({ run }: { run: TimetableRun }) {
  const r = run.report;
  if (!r) return null;
  const lines: { label: string; items: string[] }[] = [
    { label: "Double periods short", items: r.doubles_short },
    { label: "More than one lesson of a subject on a day", items: r.subjects_crowded },
    { label: "Classes with uneven days", items: r.uneven_days ?? [] },
    { label: "Teachers' longest gaps", items: r.teacher_gap_days },
    { label: "Classes' free periods between lessons", items: r.class_gap_days },
  ];
  return (
    <section className="rounded-lg border border-border">
      <div className="border-b border-border px-4 py-2.5">
        <h2 className="text-sm font-semibold">How it went</h2>
        <p className="text-xs text-muted-foreground">
          {r.best_possible
            ? "No better timetable exists for these rules."
            : "The best found in the time allowed."}
        </p>
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 px-4 py-3 text-sm">
        <dt className="text-muted-foreground">Lessons placed</dt>
        <dd className="text-right tabular-nums">{r.lessons_placed}</dd>
        <dt className="text-muted-foreground">Pinned lessons kept</dt>
        <dd className="text-right tabular-nums">{r.pinned_kept}</dd>
        <dt className="text-muted-foreground">Double periods</dt>
        <dd className="text-right tabular-nums">
          {r.doubles_asked === 0 ? "none asked" : `${r.doubles_given} of ${r.doubles_asked}`}
        </dd>
        <dt className="text-muted-foreground">Classes with uneven days</dt>
        <dd className="text-right tabular-nums">{(r.uneven_days ?? []).length}</dd>
        <dt className="text-muted-foreground">Gaps in teachers&apos; days</dt>
        <dd className="text-right tabular-nums">{r.teacher_gaps}</dd>
        <dt className="text-muted-foreground">Classes&apos; free periods between lessons</dt>
        <dd className="text-right tabular-nums">{r.class_gaps}</dd>
      </dl>
      {lines
        .filter((l) => l.items.length > 0)
        .map((l) => (
          <div key={l.label} className="border-t border-border px-4 py-2.5 text-sm">
            <p className="text-xs font-medium text-muted-foreground">{l.label}</p>
            <ul className="mt-1 space-y-0.5">
              {l.items.map((item) => (
                <li key={item} className="truncate" title={item}>
                  {item}
                </li>
              ))}
            </ul>
          </div>
        ))}
    </section>
  );
}

type ProposalView = "class" | "teacher";

function Proposal({ run, periods }: { run: TimetableRun; periods: Period[] }) {
  const [view, setView] = useState<ProposalView>("class");
  const [pick, setPick] = useState<string>("");

  const classOptions = run.classes.map((c) => ({ value: c.id, label: c.name }));
  const teacherOptions = useMemo(() => {
    const seen = new Map<string, string>();
    for (const s of run.slots) if (s.teacher_id && s.teacher_name) seen.set(s.teacher_id, s.teacher_name);
    return [...seen.entries()]
      .map(([value, label]) => ({ value, label }))
      .sort((a, b) => a.label.localeCompare(b.label));
  }, [run]);
  const options = view === "class" ? classOptions : teacherOptions;
  const current = options.some((o) => o.value === pick) ? pick : (options[0]?.value ?? "");
  const slots = run.slots.filter((s) =>
    view === "class" ? s.class_id === current : s.teacher_id === current,
  );
  const rows = gridPeriods(periods, slots);
  const days = gridDays(run.school_days, slots);

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="min-w-0 space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <div role="group" aria-label="Show the proposal of" className="flex items-center gap-0.5 rounded-md bg-muted p-0.5">
            {(["class", "teacher"] as ProposalView[]).map((v) => (
              <button
                key={v}
                type="button"
                aria-pressed={view === v}
                onClick={() => setView(v)}
                className={cn(
                  "rounded px-3 py-1 text-[13px]",
                  view === v ? "bg-card font-medium text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
                )}
              >
                {v === "class" ? "Class" : "Teacher"}
              </button>
            ))}
          </div>
          <SearchableSelect
            id="gen-pick"
            value={current}
            onChange={setPick}
            options={options}
            placeholder={view === "class" ? "Choose a class" : "Choose a teacher"}
            searchPlaceholder={view === "class" ? "Search classes…" : "Search teachers…"}
            className="w-full sm:w-64"
          />
          {view === "teacher" && (
            <span className="text-xs text-muted-foreground">
              Lessons in classes not chosen aren&apos;t shown.
            </span>
          )}
        </div>
        {rows.length === 0 ? (
          <p className="rounded-lg border border-dashed border-border px-6 py-12 text-center text-sm text-muted-foreground">
            No lessons to show.
          </p>
        ) : (
          <WeekGrid
            periods={rows}
            days={days}
            schoolDays={run.school_days}
            cellClassName="min-w-[9rem]"
            renderCell={(weekday, period) => {
              const here = slots.filter((s) => s.weekday === weekday && s.period_id === period.id);
              return (
                <div className="space-y-1">
                  {here.map((s) => (
                    <LessonCard key={s.id} slot={s} showClass={view === "teacher"} showTeacher={view === "class"} />
                  ))}
                </div>
              );
            }}
          />
        )}
      </div>
      <Report run={run} />
    </div>
  );
}

// ── The page ─────────────────────────────────────────────────────────────────

function GenerateInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const [confirm, setConfirm] = useState<"accept" | "discard" | null>(null);
  // What was accepted, for the term it was accepted in: another term starts afresh.
  const [acceptedIn, setAcceptedIn] = useState<{ termId: string; result: AcceptResult } | null>(null);

  const { data: years = [], isLoading: yearsLoading } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const termId = filters.term_id || defaultTermId(years);
  const year = years.find((y) => y.terms.some((t) => t.id === termId));
  const term = year?.terms.find((t) => t.id === termId);

  const { data: periods = [] } = useQuery({
    queryKey: queryKeys.school.periods(),
    queryFn: fetchPeriods,
  });
  const { data: run, error: runError, isLoading: runLoading } = useQuery({
    queryKey: queryKeys.school.timetable.generateRun(termId),
    queryFn: () => fetchGenerateRun(termId),
    enabled: Boolean(termId),
    refetchInterval: (q) => {
      const r = q.state.data as TimetableRun | null | undefined;
      return r && (r.status === "queued" || r.status === "running") ? POLL_MS : false;
    },
  });

  const accepted = acceptedIn?.termId === termId ? acceptedIn.result : null;

  const runKey = queryKeys.school.timetable.generateRun(termId);
  const acceptMutation = useMutation({
    mutationFn: () => acceptGenerate(termId, run!.id),
    onSuccess: (res) => {
      setConfirm(null);
      setAcceptedIn({ termId, result: res });
      queryClient.setQueryData(runKey, null);
      queryClient.invalidateQueries({ queryKey: queryKeys.school.timetable.all() });
      toast("Timetable accepted");
    },
    onError: () => queryClient.invalidateQueries({ queryKey: runKey }),
  });
  const discardMutation = useMutation({
    mutationFn: () => discardGenerate(termId),
    onSuccess: () => {
      setConfirm(null);
      queryClient.setQueryData(runKey, null);
      queryClient.invalidateQueries({ queryKey: ["school", "timetable", "generate", termId] });
      toast("Discarded");
    },
  });

  const done = run?.status === "done" ? run : null;
  const busy = run && (run.status === "queued" || run.status === "running") ? run : null;
  const failed = run?.status === "failed" ? run : null;

  const actions = done ? (
    <div className="flex flex-wrap items-center gap-2">
      <GhostButton onClick={() => setConfirm("discard")}>Discard</GhostButton>
      <PrimaryButton
        onClick={() => {
          acceptMutation.reset();
          setConfirm("accept");
        }}
        disabled={done.stale}
        title={done.stale ? "The timetable changed since this was generated: discard it and generate again." : undefined}
      >
        Accept
      </PrimaryButton>
    </div>
  ) : undefined;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "School", href: "/school" },
          { label: "Timetable", href: termId ? `/school/timetable?term_id=${termId}` : "/school/timetable" },
        ]}
        title={term ? `Generate timetable · ${term.name}` : "Generate timetable"}
        status={done ? <StatusPill tone={done.stale ? "warn" : "info"}>{done.stale ? "Out of date" : "Ready to review"}</StatusPill> : undefined}
        actions={actions}
      />
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-card px-4 py-2.5">
        <SearchableSelect
          id="gen-term"
          value={termId}
          onChange={(v) => setFilters({ term_id: v })}
          options={termOptions(years)}
          placeholder={yearsLoading ? "Loading terms…" : "Choose a term"}
          searchPlaceholder="Search terms…"
          className="w-full sm:w-64"
        />
        {done && (
          <span className="text-sm text-muted-foreground">
            Generated {done.finished_at ? formatDateTime(done.finished_at) : ""}
            {done.requested_by ? ` by ${done.requested_by.name}` : ""} ·{" "}
            {plural(done.classes.length, "class", "classes")}
          </span>
        )}
      </div>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-6">
        {accepted && (
          <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 px-4 py-3 text-sm">
            <p className="flex items-center gap-2 font-medium text-emerald-800 dark:text-emerald-300">
              <CheckCircle2 className="size-4" aria-hidden />
              Accepted: {plural(accepted.classes.reduce((n, c) => n + c.lessons, 0), "lesson")} placed in{" "}
              {plural(accepted.classes.length, "class", "classes")}.
            </p>
            {accepted.needs_publish && (
              <p className="mt-1 text-foreground">
                The term was on the teachers&apos; Calendars: publish it again from the timetable page.
              </p>
            )}
            <Link href={`/school/timetable?term_id=${termId}`} className="mt-1 inline-block text-primary hover:underline">
              View the timetable
            </Link>
          </div>
        )}
        {done?.stale && (
          <div role="alert" className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
            The term&apos;s lessons, these classes&apos; subjects or teachers&apos; times changed since this was
            generated, so it can&apos;t be accepted. Discard it and generate again.
          </div>
        )}
        {acceptMutation.error && confirm === null && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formErrorFrom(acceptMutation.error, "Couldn't accept the timetable.")}
          </div>
        )}
        {runError && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formErrorFrom(runError, "Couldn't load the generated timetable.")}
          </div>
        )}

        {!yearsLoading && years.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No academic years yet. Add one under{" "}
            <Link href="/school/config/academic-years" className="text-primary hover:underline">
              Academic Years
            </Link>
            .
          </p>
        ) : !termId || runLoading ? (
          <div className="h-40 animate-pulse rounded-lg bg-muted/40" />
        ) : busy ? (
          <Progress run={busy} onDiscard={() => setConfirm("discard")} />
        ) : done ? (
          <Proposal run={done} periods={periods} />
        ) : (
          <Setup
            key={`${termId}:${failed?.id ?? "new"}`}
            termId={termId}
            failed={failed}
            onStarted={(r) => {
              setAcceptedIn(null);
              queryClient.setQueryData(runKey, r);
            }}
          />
        )}
      </div>

      <ConfirmDialog
        open={confirm === "accept"}
        title="Accept the generated timetable?"
        message={`The unpinned lessons of ${plural(done?.classes.length ?? 0, "class", "classes")} in ${term?.name ?? "this term"} are replaced by these. Pinned lessons and other classes stay as they are. Each class's history notes what changed.`}
        confirmLabel="Accept"
        pending={acceptMutation.isPending}
        error={acceptMutation.error ?? undefined}
        onConfirm={() => acceptMutation.mutate()}
        onCancel={() => {
          acceptMutation.reset();
          setConfirm(null);
        }}
      />
      <ConfirmDialog
        open={confirm === "discard"}
        title={busy ? "Stop and discard this run?" : "Discard the generated timetable?"}
        message="Nothing in the timetable changes. You can generate again."
        confirmLabel="Discard"
        destructive
        pending={discardMutation.isPending}
        error={discardMutation.error ?? undefined}
        onConfirm={() => discardMutation.mutate()}
        onCancel={() => {
          discardMutation.reset();
          setConfirm(null);
        }}
      />
    </div>
  );
}

export function TimetableGenerateContent() {
  return (
    <PermissionGate appId="school" action="configure" fallback={<AccessDenied />}>
      <GenerateInner />
    </PermissionGate>
  );
}
