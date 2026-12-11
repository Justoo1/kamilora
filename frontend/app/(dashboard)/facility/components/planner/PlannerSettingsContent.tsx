"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Loader2 } from "lucide-react";

import {
  WEIGHT_LEVEL_LABELS,
  getPlannerSettings,
  savePlannerSettings,
  type PlannerSettings,
  type WeightLevel,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { ErpSelect } from "@/components/erp";
import { PermissionGate } from "@/components/shared/PermissionGate";

import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, SectionCard, inputCls } from "./parts";

// The study planner's settings for the whole company. A plan can still set its
// own dose and check times on the Dates & apply tab.

type NumberKey =
  | "room_turnaround_days"
  | "necropsy_suite_daily_limit"
  | "animals_per_prosector"
  | "routine_block_minutes"
  | "procedure_block_minutes"
  | "max_task_minutes_per_person";

const NUMBERS: { key: NumberKey; label: string; hint: string; min: number; max: number }[] = [
  { key: "room_turnaround_days", label: "Room turnaround (days)", hint: "Kept free in a housing room between two studies.", min: 0, max: 60 },
  { key: "necropsy_suite_daily_limit", label: "Necropsy suite, animals a day", hint: "When a suite room has no capacity of its own.", min: 1, max: 1000 },
  { key: "animals_per_prosector", label: "Animals per prosector", hint: "One prosector per this many animals at a necropsy.", min: 1, max: 100 },
  { key: "routine_block_minutes", label: "Routine work per person (min)", hint: "Daily checks: one person per this many minutes of work.", min: 15, max: 1440 },
  { key: "procedure_block_minutes", label: "Procedure work per person (min)", hint: "Other work: one person per this many minutes.", min: 15, max: 1440 },
  { key: "max_task_minutes_per_person", label: "Longest share of one task (min)", hint: "Nobody's share of a task is longer than this.", min: 60, max: 1440 },
];

const TIMES: { key: "dose_time" | "am" | "pm"; label: string }[] = [
  { key: "dose_time", label: "Dose time" },
  { key: "am", label: "Morning checks" },
  { key: "pm", label: "Afternoon checks" },
];

const WEIGHTS: { key: "fairness" | "stability" | "continuity" | "preferences"; label: string; hint: string }[] = [
  { key: "fairness", label: "Even workloads", hint: "The busiest person as little busier than the rest as possible." },
  { key: "stability", label: "Keep the plan already applied", hint: "People are moved only when clearly worth it." },
  { key: "continuity", label: "Same person on a daily routine", hint: "One technician keeps a routine for a run of days." },
  { key: "preferences", label: "Staff day preferences", hint: "Days people asked for or asked to avoid." },
];

export function PlannerSettingsContent() {
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.plannerSettings(),
    queryFn: getPlannerSettings,
  });
  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Planner settings</h1>
        </div>
      </div>
      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {error ? (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formErrorFrom(error, "Couldn't load the planner settings.")}
          </div>
        ) : null}
        {isLoading || !data ? (
          <div className="h-40 animate-pulse rounded-xl border border-border bg-card" />
        ) : (
          <SettingsForm key={JSON.stringify(data)} initial={data} />
        )}
      </div>
    </div>
  );
}

function SettingsForm({ initial }: { initial: PlannerSettings }) {
  const qc = useQueryClient();
  const [values, setValues] = useState<PlannerSettings>(initial);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const dirty = JSON.stringify(values) !== JSON.stringify(initial);
  const { guard, dialog } = useUnsavedChanges(dirty);
  const save = useMutation({
    mutationFn: () => savePlannerSettings(values),
    onSuccess: (s) => {
      qc.setQueryData(queryKeys.facility.plannerSettings(), s);
      setErrors({});
      setFormError(null);
      toast("Saved");
    },
    onError: (e) => {
      const f = fieldErrorsFrom(e);
      setErrors(f);
      setFormError(Object.keys(f).length ? null : formErrorFrom(e, "Couldn't save the settings."));
    },
  });

  function submit() {
    const next: FieldErrors = {};
    for (const n of NUMBERS) {
      const v = values[n.key];
      if (!Number.isInteger(v) || v < n.min || v > n.max) next[n.key] = `Must be a whole number from ${n.min} to ${n.max}.`;
    }
    for (const t of TIMES) if (!/^\d{2}:\d{2}$/.test(values[t.key] ?? "")) next[t.key] = "Give a time as HH:MM.";
    setErrors(next);
    if (!Object.keys(next).length) save.mutate();
  }

  const set = <K extends keyof PlannerSettings>(key: K, value: PlannerSettings[K]) => {
    setValues({ ...values, [key]: value });
    setErrors(clearField(errors, key));
  };

  return (
    <PermissionGate
      appId="facility"
      action="manage_config"
      fallback={<p className="text-sm text-muted-foreground">Only a facility manager changes the planner settings.</p>}
    >
      <SectionCard title="Rooms and work">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {NUMBERS.map((n) => (
            <label key={n.key} className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              {n.label}
              <input
                type="number"
                min={n.min}
                max={n.max}
                step={1}
                aria-label={n.label}
                className={cn(inputCls, "w-40")}
                value={Number.isNaN(values[n.key]) ? "" : values[n.key]}
                onChange={(e) => set(n.key, e.target.value === "" ? Number.NaN : Number(e.target.value))}
              />
              <span className="font-normal">{n.hint}</span>
              {errors[n.key] ? <span className="text-destructive">{errors[n.key]}</span> : null}
            </label>
          ))}
        </div>
      </SectionCard>
      <SectionCard title="Usual times">
        <div className="flex flex-wrap gap-4">
          {TIMES.map((t) => (
            <label key={t.key} className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              {t.label}
              <input
                type="time"
                aria-label={t.label}
                className={inputCls}
                value={values[t.key]}
                onChange={(e) => set(t.key, e.target.value)}
              />
              {errors[t.key] ? <span className="text-destructive">{errors[t.key]}</span> : null}
            </label>
          ))}
        </div>
        <p className="mt-2 text-xs text-muted-foreground">A plan can set its own times on its Dates &amp; apply tab.</p>
      </SectionCard>
      <SectionCard title="What the planner aims for">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {WEIGHTS.map((w) => (
            <label key={w.key} className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              {w.label}
              <ErpSelect
                aria-label={w.label}
                value={values[w.key]}
                onChange={(e) => set(w.key, e.target.value as WeightLevel)}
              >
                {(Object.keys(WEIGHT_LEVEL_LABELS) as WeightLevel[]).map((lv) => (
                  <option key={lv} value={lv}>
                    {WEIGHT_LEVEL_LABELS[lv]}
                  </option>
                ))}
              </ErpSelect>
              <span className="font-normal">{w.hint}</span>
              {errors[w.key] ? <span className="text-destructive">{errors[w.key]}</span> : null}
            </label>
          ))}
        </div>
        <p className="mt-2 text-xs text-muted-foreground">
          These never break a rule: training, leave, clashes and hours are always kept.
        </p>
      </SectionCard>
      <SectionCard title="Who counts as trained">
        <label className="flex items-start gap-2 text-sm text-foreground">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={values.train_counts}
            onChange={(e) => set("train_counts", e.target.checked)}
          />
          <span>
            Count HR&apos;s &ldquo;approved to train&rdquo; as trained
            <span className="block text-xs text-muted-foreground">
              On: someone approved to train in a kind of work can be planned on it, after everyone competent to perform it.
              Off: only &ldquo;competent to perform&rdquo; counts, as when a task is assigned by hand.
            </span>
          </span>
        </label>
        {errors.train_counts ? <p className="mt-1 text-xs text-destructive">{errors.train_counts}</p> : null}
      </SectionCard>
      {formError ? (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formError}
        </div>
      ) : null}
      <div className="flex justify-end gap-2">
        <button
          type="button"
          className={BUTTON_SECONDARY}
          disabled={!dirty}
          onClick={() =>
            guard(() => {
              setValues(initial);
              setErrors({});
            })
          }
        >
          Discard changes
        </button>
        <button
          type="button"
          className={BUTTON_PRIMARY}
          disabled={!dirty || save.isPending}
          title={!dirty ? "Nothing has changed yet." : undefined}
          onClick={submit}
        >
          {save.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
          Save
        </button>
      </div>
      {dialog}
    </PermissionGate>
  );
}
