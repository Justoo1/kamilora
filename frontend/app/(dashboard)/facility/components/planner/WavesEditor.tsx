"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { Loader2, Sparkles } from "lucide-react";

import { suggestWaves, type DesignAnalysis, type Wave, type WaveSummary } from "@/lib/facility-planner";

import { useSettings } from "@/context/settings-context";

import { fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { cn } from "@/lib/utils";

import { BUTTON_SECONDARY, Pill, inputCls } from "./parts";

// Dosing in waves (Alf Botchway's Study Scheduler, waves.py): the study's
// animals split into waves started on different days. Every wave takes animals
// from every group, so each necropsy day has control and treated animals.
// Suggest builds waves for a size and limits; each wave's first dose can then
// be changed by hand, and the plan is previewed and applied as usual.

const MAX = 100_000;

export function WavesEditor({
  reservationId,
  analysis,
  waves,
  summary,
  onChange,
}: {
  reservationId: string;
  analysis: DesignAnalysis;
  waves: Wave[];
  /** The summary of the waves as last previewed or suggested. */
  summary: WaveSummary | null;
  onChange: (waves: Wave[], summary: WaveSummary | null) => void;
}) {
  const { formatDate } = useSettings();
  const cohorts = analysis.view.cohorts;
  const [perWave, setPerWave] = useState("");
  const [start, setStart] = useState(waves[0]?.first_dose ?? "");
  const [maxOnSite, setMaxOnSite] = useState("");
  const [suite, setSuite] = useState("40");
  // Short-stay sets are spread across the waves by default.
  const [spread, setSpread] = useState<string[]>(
    cohorts.filter((c) => c.kind === "tk" || c.kind === "satellite").map((c) => c.key),
  );
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const suggest = useMutation({
    mutationFn: () =>
      suggestWaves(reservationId, {
        per_wave: Number(perWave),
        start,
        max_on_site: maxOnSite ? Number(maxOnSite) : null,
        suite_per_day: suite ? Number(suite) : null,
        spread,
      }),
    onSuccess: (r) => {
      setErrors({});
      setFormError(null);
      onChange(r.waves, r.summary);
    },
    onError: (e) => {
      setErrors(fieldErrorsFrom(e));
      setFormError(formErrorFrom(e, "Couldn't suggest waves."));
    },
  });

  function submit() {
    const next: FieldErrors = {};
    const n = Number(perWave);
    if (!perWave) next.per_wave = "Animals per wave is required.";
    else if (!Number.isInteger(n) || n < 1 || n > MAX) next.per_wave = `Animals per wave must be a whole number from 1 to ${MAX}.`;
    if (!start) next.start = "Start date is required.";
    for (const [key, raw] of [["max_on_site", maxOnSite], ["suite_per_day", suite]] as const) {
      const v = Number(raw);
      if (raw && (!Number.isInteger(v) || v < 1 || v > MAX)) next[key] = `Must be a whole number from 1 to ${MAX}.`;
    }
    setErrors(next);
    if (Object.keys(next).length === 0) suggest.mutate();
  }

  const label = (key: string) => cohorts.find((c) => c.key === key)?.label ?? key;
  const number = (key: string, text: string, value: string, set: (v: string) => void, placeholder?: string) => (
    <label className="flex flex-col gap-1 text-xs text-muted-foreground">
      {text}
      <input
        type="number"
        min={1}
        max={MAX}
        step={1}
        aria-label={text}
        className={cn(inputCls, "w-32")}
        value={value}
        placeholder={placeholder}
        onChange={(e) => {
          set(e.target.value);
          setErrors({ ...errors, [key]: "" });
        }}
      />
      {errors[key] ? <span className="text-destructive">{errors[key]}</span> : null}
    </label>
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-4">
        {number("per_wave", "Animals per wave", perWave, setPerWave)}
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Waves start on or after
          <input
            type="date"
            aria-label="Waves start on or after"
            className={inputCls}
            value={start}
            onChange={(e) => {
              setStart(e.target.value);
              setErrors({ ...errors, start: "" });
            }}
          />
          {errors.start ? <span className="text-destructive">{errors.start}</span> : null}
        </label>
        {number("max_on_site", "Most animals on site", maxOnSite, setMaxOnSite, "No limit")}
        {number("suite_per_day", "Necropsy suite animals a day", suite, setSuite, "No limit")}
      </div>
      {cohorts.length > 1 ? (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span className="text-xs text-muted-foreground">Spread across the waves instead of their own waves:</span>
          {cohorts.map((c) => (
            <label key={c.key} className="inline-flex items-center gap-1">
              <input
                type="checkbox"
                checked={spread.includes(c.key)}
                onChange={(e) =>
                  setSpread(e.target.checked ? [...spread, c.key] : spread.filter((k) => k !== c.key))
                }
              />
              {c.label}
            </label>
          ))}
        </div>
      ) : null}
      <div>
        <button type="button" className={BUTTON_SECONDARY} onClick={submit} disabled={suggest.isPending}>
          {suggest.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Sparkles className="size-3.5" />}
          {suggest.isPending ? "Working out waves…" : waves.length ? "Suggest again" : "Suggest waves"}
        </button>
      </div>
      {formError ? <p className="text-sm text-destructive">{formError}</p> : null}

      {waves.length ? (
        <div className="flex flex-col gap-2">
          {summary ? (
            <div className="flex flex-wrap gap-2 text-xs">
              <Pill tone="slate">
                Most on site: {summary.main_peak}
                {summary.spread.length ? ` + ${summary.spread_peak} ${summary.spread.map(label).join(", ")}` : ""} (
                {summary.main_peak_cages + summary.spread_peak_cages} cages)
              </Pill>
              {summary.first_arrival && summary.last_end ? (
                <Pill tone="slate">
                  {formatDate(summary.first_arrival)} to {formatDate(summary.last_end)}
                </Pill>
              ) : null}
              <Pill tone="slate">Necropsy suite: at most {summary.suite_max} a day</Pill>
              {summary.weekend_terminal_days.length ? (
                <Pill tone="red">
                  {summary.weekend_terminal_days.length} last day(s) on a weekend or holiday
                </Pill>
              ) : null}
            </div>
          ) : null}
          <div className="rounded-xl border border-border bg-card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/30">
                    {["Wave", "Animals", "Delivery", "First dose", "Last days", "Cages"].map((h) => (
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
                  {waves.map((w, i) => {
                    const row = summary?.waves[i];
                    return (
                      <tr key={`${w.name}-${i}`} className="border-b border-border last:border-0 align-top">
                        <td className="px-4 py-3 font-medium max-w-[220px] truncate" title={w.name}>
                          {w.name}
                        </td>
                        <td className="px-4 py-3 font-mono tabular-nums">
                          {row ? (
                            <>
                              {row.main}
                              {row.spread ? <span className="text-muted-foreground"> + {row.spread}</span> : null}
                            </>
                          ) : (
                            ""
                          )}
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap">{row ? formatDate(row.arrive) : ""}</td>
                        <td className="px-4 py-3">
                          <input
                            type="date"
                            aria-label={`${w.name} first dose`}
                            className={cn(inputCls, row?.dose_on_weekend ? "border-destructive" : "")}
                            title={row?.dose_on_weekend ? "Doses on a weekend" : undefined}
                            value={w.first_dose}
                            onChange={(e) => {
                              if (!e.target.value) return;
                              // A changed date makes the old summary wrong until the next preview.
                              onChange(
                                waves.map((x, j) => (j === i ? { ...x, first_dose: e.target.value } : x)),
                                null,
                              );
                            }}
                          />
                        </td>
                        <td className="px-4 py-3">
                          {row?.terminal_days.map((t) => (
                            <div
                              key={t.date}
                              className={t.weekend || t.holiday ? "font-medium text-destructive" : ""}
                            >
                              {formatDate(t.date)} · {t.animals}
                              {t.weekend ? " (weekend)" : t.holiday ? " (holiday)" : ""}
                            </div>
                          ))}
                        </td>
                        <td className="px-4 py-3 font-mono tabular-nums">
                          {row ? (
                            <>
                              {row.main_cages}
                              {row.spread_cages ? (
                                <span className="text-muted-foreground"> + {row.spread_cages}</span>
                              ) : null}
                            </>
                          ) : (
                            ""
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
          <p className="text-xs text-muted-foreground">
            Change a wave&apos;s first dose to move that wave: its delivery, study days and necropsy move with it.
          </p>
        </div>
      ) : null}
    </div>
  );
}
