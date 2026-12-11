"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, CalendarCheck2, CalendarClock, Loader2, TriangleAlert } from "lucide-react";

import {
  NECROPSY_REASON_MAX,
  applyStudyPlan,
  getPlannerSettings,
  previewStudyPlan,
  type DesignAnalysis,
  type FirstDose,
  type PlanBlocker,
  type PlanBody,
  type PlanPins,
  type PlanPreview,
  type PlanSettings,
  type PlanTask,
  type StudyPlan,
  type TaskMove,
  type Wave,
  type WaveSummary,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { useSettings } from "@/context/settings-context";

import { fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, BUTTON_SMALL, Card, Pill, SectionHeader, inputCls } from "./parts";
import { StaffingPanel } from "./StaffingPanel";
import { WavesEditor } from "./WavesEditor";

// Dates for an approved study model, and applying the plan to the reservation
// (docs/FACILITY_STUDY_PLANNER_DESIGN.md, phase 2). Preview saves nothing;
// Apply writes schedule details, tasks and calendar entries, and applying
// again moves the same records instead of adding new ones.

const RESULT_LABELS: Record<string, string> = {
  tasks_created: "tasks added",
  tasks_moved: "tasks moved",
  tasks_unchanged: "tasks unchanged",
  tasks_removed: "tasks removed",
  kept_completed: "done tasks kept",
  schedules_created: "schedules added",
  schedules_updated: "schedules updated",
  schedules_removed: "schedules removed",
  schedules_kept: "schedules kept",
};

type Mode = "one" | "group" | "waves";

function initialDose(plan: StudyPlan): { mode: Mode; one: string; perGroup: Record<string, string> } {
  const fd = plan.applied?.first_dose;
  if (plan.applied?.settings.waves?.length) return { mode: "waves", one: "", perGroup: {} };
  if (fd && typeof fd === "object") return { mode: "group", one: "", perGroup: { ...fd } };
  return { mode: "one", one: typeof fd === "string" ? fd : "", perGroup: {} };
}

/** The settings the API takes (times, acclimation, moves); waves travel apart. */
function engineSettings(s: PlanSettings): PlanSettings {
  const { waves: _w, waves_spread: _s, ...rest } = s;
  void _w;
  void _s;
  return rest;
}

export function DatesPanel({ plan, analysis }: { plan: StudyPlan; analysis: DesignAnalysis }) {
  const qc = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const start = initialDose(plan);
  const [mode, setMode] = useState<Mode>(start.mode);
  const [waves, setWaves] = useState<Wave[]>(plan.applied?.settings.waves ?? []);
  const [waveSummary, setWaveSummary] = useState<WaveSummary | null>(null);
  const [moving, setMoving] = useState<PlanTask | null>(null);
  // People and rooms chosen by hand; null = the reservation's saved choices.
  const [pins, setPins] = useState<PlanPins | null>(null);
  const [one, setOne] = useState(start.one);
  const [perGroup, setPerGroup] = useState<Record<string, string>>(start.perGroup);
  const [settings, setSettings] = useState<PlanSettings>(engineSettings(plan.applied?.settings ?? {}));
  // The company's usual times fill the time boxes (a time box can't show a
  // placeholder; empty, the browser's picker starts at the current time).
  const { data: defaults } = useQuery({
    queryKey: queryKeys.facility.plannerSettings(),
    queryFn: getPlannerSettings,
    staleTime: 5 * 60 * 1000,
  });
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState<PlanPreview | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const groups = analysis.view.groups.map((g) => g.number);

  function firstDose(): FirstDose | null {
    if (mode === "waves") return null;
    if (mode === "one") return one || null;
    const missing = groups.filter((g) => !perGroup[String(g)]);
    if (missing.length) return null;
    return Object.fromEntries(groups.map((g) => [String(g), perGroup[String(g)]]));
  }

  function changed() {
    // The preview no longer matches the form.
    setPreview(null);
    setFormError(null);
  }

  const run = useMutation({
    mutationFn: (body: PlanBody) => previewStudyPlan(plan.reservation_id, body),
    onSuccess: (p) => {
      setPreview(p);
      setPins(p.pins);
      if (p.waves) setWaveSummary(p.waves);
      setErrors({});
      setFormError(null);
    },
    onError: (e) => {
      setErrors(fieldErrorsFrom(e));
      setFormError(formErrorFrom(e, "Couldn't work out the dates."));
    },
  });

  const apply = useMutation({
    mutationFn: () =>
      applyStudyPlan(plan.reservation_id, {
        first_dose: preview!.settings.waves ? null : preview!.first_dose,
        waves: preview!.settings.waves ?? null,
        waves_spread: preview!.settings.waves_spread ?? null,
        settings: engineSettings(preview!.settings),
        pins: preview!.pins,
        analysis_version: preview!.analysis_version,
        necropsy_reason: reason.trim() || undefined,
      }),
    onSuccess: (r) => {
      setConfirm(false);
      setReason("");
      void qc.invalidateQueries({ queryKey: queryKeys.facility.plan.all(plan.reservation_id) });
      void qc.invalidateQueries({ queryKey: queryKeys.facility.scheduleDetails.list(plan.reservation_id) });
      void qc.invalidateQueries({ queryKey: queryKeys.facility.reservationTasks.list(plan.reservation_id) });
      toast(
        `Plan applied: ${r.result.tasks_created ?? 0} added, ${r.result.tasks_moved ?? 0} moved, ${r.result.tasks_removed ?? 0} removed.`,
      );
    },
    onError: (e) => {
      setConfirm(false);
      const fields = fieldErrorsFrom(e);
      setErrors(fields);
      setFormError(Object.keys(fields).length ? null : formErrorFrom(e, "Couldn't apply the plan."));
    },
  });

  function doPreview(fd?: FirstDose, withSettings: PlanSettings = settings, withPins: PlanPins | null = pins) {
    const chosen = withPins ?? undefined;
    if (!fd && mode === "waves") {
      if (!waves.length) {
        setErrors({ waves: "Suggest the waves first." });
        return;
      }
      run.mutate({ waves, settings: withSettings, pins: chosen });
      return;
    }
    const value = fd ?? firstDose();
    if (!value) {
      setErrors({
        first_dose:
          mode === "one" ? "First dose is required." : "Give the first dose of every group.",
      });
      return;
    }
    run.mutate({ first_dose: value, settings: withSettings, pins: chosen });
  }

  /** Choose a person for a slot by hand (or clear it) and preview again. */
  function pinSlot(slotKey: string, userId: string | null) {
    const base = pins ?? preview?.pins ?? { staff: {}, rooms: {} };
    const staff = { ...base.staff };
    if (userId) staff[slotKey] = userId;
    else delete staff[slotKey];
    const next = { ...base, staff };
    setPins(next);
    doPreview(undefined, settings, next);
  }

  /** The previewed plan, as the candidates list needs it. */
  function previewBody(): PlanBody {
    if (!preview) return {};
    return {
      first_dose: preview.settings.waves ? null : preview.first_dose,
      waves: preview.settings.waves ?? null,
      waves_spread: preview.settings.waves_spread ?? null,
      settings: engineSettings(preview.settings),
      pins: preview.pins,
    };
  }

  /** Move one task by hand (or undo, with zero) and preview again. */
  function moveTask(uid: string, move: TaskMove | null) {
    const moves = { ...(settings.moves ?? {}) };
    if (move && (move.days || move.minutes)) moves[uid] = move;
    else delete moves[uid];
    const next = { ...settings, moves: Object.keys(moves).length ? moves : undefined };
    setSettings(next);
    setMoving(null);
    doPreview(undefined, next);
  }

  /** Take a suggested first dose and preview it. */
  function takeFirstDose(d: string) {
    setMode("one");
    setOne(d);
    doPreview(d);
  }

  const offdays = preview?.necropsy.offdays ?? [];
  const needsReason = offdays.length > 0 && !reason.trim();
  const applyWhy = !plan.editable
    ? "The reservation is done or cancelled."
    : !preview
      ? "Preview the plan first."
      : preview.model_status !== "approved"
        ? "Approve the study model first."
        : preview.blockers.length
          ? "Resolve what stands in the way first."
          : needsReason
            ? "Give a reason for the necropsy on a non-working day, or choose another first dose."
            : undefined;
  const staffTasks = preview ? preview.tasks.filter((t) => t.skill) : [];
  // Facility tasks: the same procedure at the same time for several groups is one.
  const facilityTasks = preview ? preview.staffing.events.length : 0;
  const timeField = (key: "dose_time" | "am" | "pm", label: string) => (
    <label className="flex flex-col gap-1 text-xs text-muted-foreground">
      {label}
      <input
        type="time"
        aria-label={label}
        className={inputCls}
        value={settings[key] ?? defaults?.[key] ?? ""}
        title={defaults ? `Company default: ${defaults[key]}` : undefined}
        onChange={(e) => {
          setSettings({ ...settings, [key]: e.target.value || undefined });
          setErrors({ ...errors, [key]: "" });
          changed();
        }}
      />
      {errors[key] ? <span className="text-destructive">{errors[key]}</span> : null}
    </label>
  );

  return (
    <div className="flex flex-col gap-5">
      {plan.applied ? (
        <Card className="flex flex-wrap items-center gap-x-4 gap-y-1 p-4 text-sm">
          <CalendarCheck2 className="size-5 text-emerald-600" aria-hidden />
          <span>
            Applied {plan.applied.applied_at ? formatDateTime(plan.applied.applied_at) : ""} by{" "}
            {plan.applied.created_by}, from study model version {plan.applied.analysis_version}:{" "}
            {plan.applied.tasks} tasks.
          </span>
          {plan.applied.outdated ? (
            <Pill tone="amber">The study model changed since: apply the plan again</Pill>
          ) : null}
          {plan.applied.necropsy_exception ? (
            <span className="text-xs text-muted-foreground">
              Necropsy on a non-working day: {plan.applied.necropsy_exception.reason}
            </span>
          ) : null}
        </Card>
      ) : null}
      {analysis.status !== "approved" ? (
        <p className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950 dark:bg-amber-950 dark:text-amber-100">
          The study model isn&apos;t approved yet. You can preview the dates; the plan can be applied once the model
          is approved.
        </p>
      ) : null}

      <Card className="flex flex-col gap-4 p-4">
        <SectionHeader
          title="First dose"
          hint="Day 1 is the first dose; there is no Day 0. Groups can start on different days."
        />
        <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 w-fit" role="radiogroup">
          {(
            [
              ["one", "One date for every group"],
              ["group", "A date per group"],
              ["waves", "Dosing in waves"],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={mode === value}
              onClick={() => {
                setMode(value);
                setErrors({});
                changed();
              }}
              className={cn(
                "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                mode === value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {label}
            </button>
          ))}
        </div>
        {mode === "waves" ? (
          <WavesEditor
            reservationId={plan.reservation_id}
            analysis={analysis}
            waves={waves}
            summary={waveSummary}
            onChange={(w, summary) => {
              setWaves(w);
              setWaveSummary(summary);
              setErrors({});
              changed();
            }}
          />
        ) : mode === "one" ? (
          <label className="flex flex-col gap-1 text-xs text-muted-foreground w-fit">
            First dose
            <input
              type="date"
              aria-label="First dose"
              className={inputCls}
              value={one}
              onChange={(e) => {
                setOne(e.target.value);
                setErrors({});
                changed();
              }}
            />
          </label>
        ) : (
          <div className="flex flex-wrap gap-3">
            {analysis.view.groups.map((g) => (
              <label key={g.number} className="flex flex-col gap-1 text-xs text-muted-foreground">
                <span className="truncate max-w-[180px]" title={g.label || `Group ${g.number}`}>
                  {g.label || `Group ${g.number}`}
                </span>
                <input
                  type="date"
                  aria-label={`First dose, group ${g.number}`}
                  className={inputCls}
                  value={perGroup[String(g.number)] ?? ""}
                  onChange={(e) => {
                    setPerGroup({ ...perGroup, [String(g.number)]: e.target.value });
                    setErrors({});
                    changed();
                  }}
                />
              </label>
            ))}
          </div>
        )}
        {errors.first_dose ? <p className="text-xs text-destructive">{errors.first_dose}</p> : null}
        {errors.waves ? <p className="text-xs text-destructive">{errors.waves}</p> : null}
        <div className="flex flex-wrap gap-4">
          {timeField("dose_time", "Dose time")}
          {timeField("am", "Morning checks")}
          {timeField("pm", "Afternoon checks")}
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Acclimation days
            <input
              type="number"
              min={0}
              max={90}
              step={1}
              aria-label="Acclimation days"
              className={cn(inputCls, "w-28")}
              placeholder="Default"
              title="Empty: the species' usual acclimation"
              value={settings.acclimation_days ?? ""}
              onChange={(e) => {
                const v = e.target.value;
                setSettings({ ...settings, acclimation_days: v === "" ? undefined : Number(v) });
                setErrors({ ...errors, acclimation_days: "" });
                changed();
              }}
            />
            {errors.acclimation_days ? <span className="text-destructive">{errors.acclimation_days}</span> : null}
          </label>
        </div>
        <PermissionGate appId="facility" action="plan" fallback={<p className="text-xs text-muted-foreground">A facility coordinator plans the dates.</p>}>
          <div>
            <button type="button" className={BUTTON_SECONDARY} onClick={() => doPreview()} disabled={run.isPending}>
              {run.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <CalendarClock className="size-3.5" />}
              {run.isPending ? "Working out the dates…" : "Preview the plan"}
            </button>
          </div>
        </PermissionGate>
        {preview?.span ? (
          <p className="text-xs text-muted-foreground">
            Animals arrive {formatDate(preview.span.arrive)}
            {preview.settings_used.acclimation_days != null
              ? ` (${preview.settings_used.acclimation_days} days before the first dose)`
              : " (acclimation before the first dose)"}
            ; last day of work on site {formatDate(preview.span.last)}: {daysInclusive(preview.span.arrive, preview.span.last)} days
            in all. The reservation must cover them.
          </p>
        ) : null}
        {formError ? (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError}
          </div>
        ) : null}
      </Card>

      {preview ? (
        <>
          {preview.blockers.length ? (
            <Card className="flex flex-col gap-2 border-destructive/40 p-4">
              <SectionHeader title="To resolve before applying" />
              <ul className="flex flex-col gap-1 text-sm text-destructive">
                {preview.blockers.map((b, i) => (
                  // Several blockers can share a code ("staffing"): each has its own key.
                  <li key={`${b.key ?? b.code}-${i}`} className="flex flex-wrap items-center gap-2">
                    <AlertCircle className="size-4 shrink-0" />
                    {b.code === "outside_reservation" && b.fit ? <FitMessage fit={b.fit} onUse={takeFirstDose} /> : b.message}
                    {b.code === "unmapped_kinds" ? (
                      <Link href="/facility/config/work-kinds" className="text-xs underline">
                        Kinds of work
                      </Link>
                    ) : null}
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
          {preview.warnings.length ? (
            <ul className="flex flex-col gap-1 text-sm text-amber-800 dark:text-amber-300">
              {preview.warnings.map((w, i) => (
                <li key={`${i}-${w}`} className="flex items-center gap-2">
                  <TriangleAlert className="size-4 shrink-0" />
                  {w}
                </li>
              ))}
            </ul>
          ) : null}

          <Card className="flex flex-col gap-3 p-4">
            <SectionHeader title="Necropsies on working days" />
            {offdays.length === 0 ? (
              <p className="text-sm text-emerald-700 dark:text-emerald-400">
                {preview.necropsy.safe?.necropsy_days === 0
                  ? "This study has no necropsy."
                  : "Every necropsy falls on a working day."}
              </p>
            ) : (
              <>
                <ul className="text-sm">
                  {offdays.map((o) => (
                    <li key={o.date}>
                      {formatDate(o.date)}: {o.why} ({o.tasks.join(", ")})
                    </li>
                  ))}
                </ul>
                {preview.necropsy.safe?.dates.length ? (
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="text-muted-foreground">
                      {preview.necropsy.safe.fits_reservation === false
                        ? preview.necropsy.safe.extend_to
                          ? `No first dose with every necropsy on a working day fits the reservation yet. Extend the check-out to ${formatDate(preview.necropsy.safe.extend_to)} (and the room lines) for ${formatDate(preview.necropsy.safe.dates[0])}. Working-day first doses:`
                          : "First doses with necropsies on working days (none fits the reservation's dates yet):"
                        : "First doses that work:"}
                    </span>
                    {preview.necropsy.safe.dates.map((d) => (
                      <button
                        key={d}
                        type="button"
                        className="rounded-md border border-border px-2 py-0.5 text-xs hover:bg-muted"
                        onClick={() => takeFirstDose(d)}
                      >
                        {formatDate(d)}
                      </button>
                    ))}
                  </div>
                ) : null}
                <label className="flex flex-col gap-1 text-xs text-muted-foreground">
                  Or the reason for the exception (kept on the reservation)
                  <textarea
                    aria-label="Reason for a necropsy on a non-working day"
                    rows={2}
                    maxLength={NECROPSY_REASON_MAX}
                    className={cn(inputCls, "w-full")}
                    value={reason}
                    onChange={(e) => {
                      setReason(e.target.value);
                      setErrors({ ...errors, necropsy_reason: "" });
                    }}
                  />
                  {errors.necropsy_reason ? <span className="text-destructive">{errors.necropsy_reason}</span> : null}
                </label>
              </>
            )}
          </Card>

          <section className="flex flex-col gap-3">
            <SectionHeader
              title={`${preview.lines.length} schedules, ${facilityTasks} tasks`}
              hint={
                preview.days.length
                  ? `From ${formatDate(preview.days[0].date)} to ${formatDate(preview.days[preview.days.length - 1].date)}. Each schedule's room is the one the planner chose for its first task; every task keeps its own room.`
                  : undefined
              }
            />
            <div className="rounded-xl border border-border bg-card overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[860px] text-sm">
                  <thead>
                    <tr className="border-b border-border bg-muted/30">
                      {["Procedure", "Task Type", "Room", "Time", "Dates", "Minutes", "Animals"].map((h) => (
                        <th
                          key={h}
                          className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap"
                        >
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {preview.lines.map((ln) => (
                      <tr key={ln.key} className="border-b border-border last:border-0 align-top">
                        <td className="px-4 py-3 max-w-[260px]">
                          <div className="truncate font-medium" title={ln.name}>
                            {ln.name}
                          </div>
                          {ln.detail ? (
                            <div className="truncate text-xs text-muted-foreground" title={ln.detail}>
                              {ln.detail}
                            </div>
                          ) : null}
                        </td>
                        <td className="px-4 py-3">
                          {ln.task_type_name ?? <Pill tone="red">{ln.skill}: not mapped</Pill>}
                        </td>
                        <td className="px-4 py-3">{ln.room_name ?? "Not set"}</td>
                        <td className="px-4 py-3 font-mono tabular-nums">{ln.time}</td>
                        <td className="px-4 py-3 whitespace-nowrap">
                          {ln.first_date === ln.last_date
                            ? formatDate(ln.first_date)
                            : `${formatDate(ln.first_date)} – ${formatDate(ln.last_date)}`}
                          <div className="text-xs text-muted-foreground">
                            {ln.days} day{ln.days === 1 ? "" : "s"}
                          </div>
                        </td>
                        <td className="px-4 py-3 font-mono tabular-nums">{ln.minutes}</td>
                        <td className="px-4 py-3 font-mono tabular-nums">{ln.animals}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
            {preview.not_staff.length ? (
              <p className="text-xs text-muted-foreground">
                Not booked as staff work:{" "}
                {preview.not_staff.map((t) => `${t.name} (${formatDate(t.date)})`).join("; ")}.
              </p>
            ) : null}
          </section>

          <TaskList
            tasks={staffTasks}
            moves={settings.moves ?? {}}
            editable={plan.editable}
            onMove={setMoving}
            onUndo={(uid) => moveTask(uid, null)}
          />

          {preview.staffing.events.length ? (
            <StaffingPanel
              reservationId={plan.reservation_id}
              staffing={preview.staffing}
              editable={plan.editable}
              body={previewBody()}
              onPin={pinSlot}
            />
          ) : null}

          <PermissionGate appId="facility" action="plan">
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                className={BUTTON_PRIMARY}
                disabled={!!applyWhy || apply.isPending}
                title={applyWhy}
                onClick={() => setConfirm(true)}
              >
                {apply.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <CalendarCheck2 className="size-3.5" />}
                {plan.applied ? "Apply the plan again" : "Apply the plan"}
              </button>
              {applyWhy ? <span className="text-xs text-muted-foreground">{applyWhy}</span> : null}
            </div>
          </PermissionGate>
        </>
      ) : null}

      {moving ? (
        <MoveDialog
          key={moving.uid}
          task={moving}
          current={settings.moves?.[moving.uid] ?? null}
          onCancel={() => setMoving(null)}
          onMove={(m) => moveTask(moving.uid, m)}
        />
      ) : null}

      <ConfirmDialog
        open={confirm}
        title={plan.applied ? "Apply the plan again?" : "Apply the plan?"}
        message={
          <>
            {preview?.lines.length ?? 0} schedules and {facilityTasks} tasks are written into this reservation, each
            with a calendar entry and the people chosen for it.
            {plan.applied
              ? " Tasks already in the plan move to their new dates, new ones are added and ones no longer in the plan are removed. Done tasks and schedules added by hand are never changed."
              : " Applying again later updates the same tasks instead of adding new ones."}
          </>
        }
        confirmLabel={plan.applied ? "Apply again" : "Apply"}
        pending={apply.isPending}
        error={apply.error}
        onConfirm={() => apply.mutate()}
        onCancel={() => {
          setConfirm(false);
          apply.reset();
        }}
      />

      {plan.applied && Object.keys(plan.applied.result).length ? (
        <p className="text-xs text-muted-foreground">
          Last apply:{" "}
          {Object.entries(plan.applied.result)
            .filter(([, n]) => n)
            .map(([k, n]) => `${n} ${RESULT_LABELS[k] ?? k}`)
            .join(", ")}
          .
        </p>
      ) : null}
    </div>
  );
}


// ── single tasks: listed by day, moved by hand ─────────────────────────────

function TaskList({
  tasks,
  moves,
  editable,
  onMove,
  onUndo,
}: {
  tasks: PlanTask[];
  moves: Record<string, TaskMove>;
  editable: boolean;
  onMove: (t: PlanTask) => void;
  onUndo: (uid: string) => void;
}) {
  const { formatDate } = useSettings();
  const [q, setQ] = useState("");
  const moved = Object.keys(moves).length;
  const t = q.trim().toLowerCase();
  const shown = tasks.filter((x) => !t || `${x.name} ${x.detail} ${x.date}`.toLowerCase().includes(t));
  return (
    <details className="rounded-xl border border-border bg-card p-3">
      <summary className="cursor-pointer text-sm font-medium">
        Every task ({tasks.length}){moved ? `, ${moved} moved by hand` : ""}: move a single task
      </summary>
      <div className="mt-3 flex flex-col gap-2">
        <input
          type="text"
          aria-label="Search tasks"
          placeholder="Search by name or date"
          maxLength={100}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className={cn(inputCls, "w-72 max-w-full text-xs")}
        />
        <div className="max-h-[420px] overflow-auto rounded-lg border border-border">
          <table className="w-full min-w-[640px] text-sm">
            <thead className="sticky top-0 bg-card">
              <tr className="border-b border-border bg-muted/30">
                {["Date", "Day", "Time", "Task", "Minutes", ""].map((h) => (
                  <th key={h} className="px-3 py-2 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {shown.map((x) => (
                <tr key={x.uid} className="border-b border-border last:border-0">
                  <td className="px-3 py-2 whitespace-nowrap">{formatDate(x.date)}</td>
                  <td className="px-3 py-2 font-mono tabular-nums">{x.day}</td>
                  <td className="px-3 py-2 font-mono tabular-nums">{x.time ?? ""}</td>
                  <td className="px-3 py-2 max-w-[320px]">
                    <div className="truncate" title={x.name}>
                      {x.name}
                    </div>
                    {x.detail ? (
                      <div className="truncate text-xs text-muted-foreground" title={x.detail}>
                        {x.detail}
                      </div>
                    ) : null}
                  </td>
                  <td className="px-3 py-2 font-mono tabular-nums">{x.minutes}</td>
                  <td className="px-3 py-2 text-right whitespace-nowrap">
                    {moves[x.uid] ? <Pill tone="blue">moved {x.moved}</Pill> : null}
                    <PermissionGate appId="facility" action="plan">
                      <button
                        type="button"
                        className={cn(BUTTON_SMALL, "ml-2")}
                        disabled={!editable}
                        title={!editable ? "The reservation is done or cancelled." : undefined}
                        onClick={() => onMove(x)}
                      >
                        Move
                      </button>
                      {moves[x.uid] ? (
                        <button type="button" className={cn(BUTTON_SMALL, "ml-1")} disabled={!editable} onClick={() => onUndo(x.uid)}>
                          Undo
                        </button>
                      ) : null}
                    </PermissionGate>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </details>
  );
}

function MoveDialog({
  task,
  current,
  onCancel,
  onMove,
}: {
  task: PlanTask;
  current: TaskMove | null;
  onCancel: () => void;
  onMove: (m: TaskMove) => void;
}) {
  const [days, setDays] = useState(String(current?.days ?? 0));
  const [minutes, setMinutes] = useState(String(current?.minutes ?? 0));
  const [err, setErr] = useState<string | null>(null);
  function submit() {
    const d = Number(days);
    const m = Number(minutes);
    if (!Number.isInteger(d) || Math.abs(d) > 366) return setErr("Days must be a whole number from -366 to 366.");
    if (!Number.isInteger(m) || Math.abs(m) > 1440) return setErr("Minutes must be a whole number from -1440 to 1440.");
    onMove({ days: d, minutes: m });
  }
  return (
    <Modal open onClose={onCancel} title="Move this task">
      <p className="text-sm">
        {task.name}
        {task.detail ? ` (${task.detail})` : ""}, study day {task.day}. Move it by:
      </p>
      <div className="mt-3 flex gap-4">
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Days (– earlier, + later)
          <input type="number" min={-366} max={366} step={1} aria-label="Days" className={cn(inputCls, "w-28")} value={days}
            onChange={(e) => { setDays(e.target.value); setErr(null); }} />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Minutes
          <input type="number" min={-1440} max={1440} step={5} aria-label="Minutes" className={cn(inputCls, "w-28")} value={minutes}
            onChange={(e) => { setMinutes(e.target.value); setErr(null); }} />
        </label>
      </div>
      {err ? <p className="mt-2 text-xs text-destructive">{err}</p> : null}
      <p className="mt-2 text-xs text-muted-foreground">
        The task keeps its place in the plan: applying again moves the same task in the calendar.
      </p>
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className={BUTTON_SECONDARY} onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className={BUTTON_PRIMARY} onClick={submit}>
          Move and preview
        </button>
      </div>
    </Modal>
  );
}

function daysInclusive(from: string, to: string): number {
  const [a, b] = [from, to].map((x) => {
    const [y, m, d] = x.split("-").map(Number);
    return Date.UTC(y, m - 1, d);
  });
  return Math.round((b - a) / 86400000) + 1;
}

/** "Outside the reservation", in the company's date format, with what fits. */
function FitMessage({ fit, onUse }: { fit: NonNullable<PlanBlocker["fit"]>; onUse: (d: string) => void }) {
  const { formatDate } = useSettings();
  return (
    <span>
      The plan runs from {formatDate(fit.arrive)} (animals arrive) to {formatDate(fit.last)}, {fit.span_days} days, but the
      reservation is from {formatDate(fit.checkin)} to {formatDate(fit.checkout)}, {fit.reservation_days} days.{" "}
      {fit.extend_to ? (
        <>
          Extend the check-out to at least {formatDate(fit.extend_to)} (and the room lines with it), then choose the first dose
          again.
        </>
      ) : fit.first_from ? (
        <>
          {fit.first_from === fit.first_until
            ? `Only a first dose on ${formatDate(fit.first_from)} fits.`
            : `A first dose from ${formatDate(fit.first_from)} to ${formatDate(fit.first_until ?? fit.first_from)} fits.`}{" "}
          <button
            type="button"
            className="rounded-md border border-destructive/40 px-2 py-0.5 text-xs hover:bg-destructive/5"
            onClick={() => onUse(fit.first_from!)}
          >
            Use {formatDate(fit.first_from)}
          </button>
        </>
      ) : (
        "Move the waves, or change the reservation's dates."
      )}
    </span>
  );
}
