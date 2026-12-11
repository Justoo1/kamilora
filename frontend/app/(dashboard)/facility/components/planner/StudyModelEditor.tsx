"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";

import {
  listProcedureLibrary,
  saveStudyModel,
  type DesignAnalysis,
  type PlanCohort,
  type PlanModel,
  type PlanProcedure,
  type PlanRegimen,
  type PlanRule,
  type PlanRuleKind,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { GhostButton, PrimaryButton } from "@/components/erp";
import { PermissionGate } from "@/components/shared/PermissionGate";

import { formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { Card, Pill, SectionHeader, daysText, inputCls, parseDays, parseNumbers, Quote } from "./parts";

// Ported from Alf Botchway's Study Scheduler model editor (lab-scheduling
// hand-over of 2026-11-27): the reviewer's editor for the study model the
// engine read. Saving makes a new version, re-runs the count checks and, if the
// model was approved, sends it back for approval.

const RULE_KINDS: { key: PlanRuleKind; label: string }[] = [
  { key: "days", label: "On study days" },
  { key: "daily", label: "Every day" },
  { key: "each_dose", label: "Around each dose" },
  { key: "weekly", label: "Once a week" },
  { key: "weeks", label: "In study weeks" },
  { key: "every", label: "Every N days" },
  { key: "pretest", label: "Pretest" },
  { key: "near_end_dosing", label: "Near the end of dosing" },
  { key: "necropsy", label: "At necropsy" },
  { key: "end", label: "At the end of the study" },
  { key: "after_day", label: "After a study day" },
  { key: "each_collection", label: "With each collection" },
  { key: "preparations", label: "Formulation preparations" },
  { key: "once", label: "Once" },
];
const COHORT_KINDS = ["main", "recovery", "tk", "satellite", "tissue", "spare", "other"];
const END_KINDS = ["necropsy", "euthanasia", "transfer", "none"];

function newRule(kind: PlanRuleKind = "days"): PlanRule {
  return {
    kind, days: kind === "days" ? [1] : [], anchor: "", of_phase: "", start: "day1", end: "end", slots: [], relation: "",
    timepoints: [], window: [], except_collection_days: false, every_dose: false, weeks: [], which: [], day_who: {},
    every_n: kind === "every" ? 7 : null, phase: "", assumed: false, text: "",
  };
}

const emptySource = { section: "added in review", text: "" };

// ── small inputs that keep what's typed until it can be read ───────────────

function ParsedInput<T>({
  value,
  format,
  parse,
  onChange,
  label,
  placeholder,
  className = "w-40",
}: {
  value: T;
  format: (v: T) => string;
  parse: (s: string) => T | undefined;
  onChange: (v: T) => void;
  label: string;
  placeholder?: string;
  className?: string;
}) {
  const [text, setText] = useState(format(value));
  const [bad, setBad] = useState(false);
  const shown = format(value);
  // A new value from outside (a save, a discard) replaces what's typed.
  const [prevShown, setPrevShown] = useState(shown);
  if (shown !== prevShown) {
    setPrevShown(shown);
    setText(shown);
    setBad(false);
  }
  return (
    <input
      aria-label={label}
      title={bad ? "Can't read this" : undefined}
      placeholder={placeholder}
      className={`${inputCls} ${className} ${bad ? "border-red-500" : ""}`}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => {
        const v = parse(text);
        if (v === undefined) {
          setBad(true);
          return;
        }
        setBad(false);
        onChange(v);
      }}
    />
  );
}

function NumInput({
  value,
  onChange,
  label,
  allowEmpty = true,
  decimals = false,
  className = "w-20",
}: {
  value: number | null;
  onChange: (v: number | null) => void;
  label: string;
  allowEmpty?: boolean;
  decimals?: boolean;
  className?: string;
}) {
  return (
    <ParsedInput<number | null>
      label={label}
      className={className}
      value={value}
      format={(v) => (v === null || v === undefined ? "" : String(v))}
      parse={(s) => {
        const t = s.trim();
        if (!t) return allowEmpty ? null : undefined;
        if (!(decimals ? /^-?\d+(\.\d+)?$/ : /^-?\d+$/).test(t)) return undefined;
        return Number(t);
      }}
      onChange={onChange}
    />
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-xs text-muted-foreground">
      {label}
      <span className="text-sm text-foreground">{children}</span>
    </label>
  );
}

// ── the editor ─────────────────────────────────────────────────────────────

export function StudyModelEditor({
  reservationId: id,
  analysis,
  editable,
}: {
  reservationId: string;
  analysis: DesignAnalysis;
  editable: boolean;
}) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<PlanModel>(() => structuredClone(analysis.model));
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const saved = useMemo(() => JSON.stringify(analysis.model), [analysis.model]);
  const dirty = JSON.stringify(draft) !== saved;

  useEffect(() => {
    setDraft(structuredClone(analysis.model));
    setStale(false);
  }, [analysis.version, analysis.model]);

  const edit = (fn: (m: PlanModel) => void) =>
    setDraft((d) => {
      const c = structuredClone(d);
      fn(c);
      return c;
    });

  const { guard, dialog } = useUnsavedChanges(dirty);

  const save = useMutation({
    mutationFn: () => saveStudyModel(id, draft, analysis.version, note.trim() || undefined),
    onSuccess: (plan) => {
      queryClient.setQueryData(queryKeys.facility.plan.detail(id), plan);
      void queryClient.invalidateQueries({ queryKey: queryKeys.facility.plan.history(id) });
      setNote("");
      setErr(null);
      toast(`Saved as version ${plan.analysis?.version}. The count checks have been run again.`);
    },
    onError: (e) => {
      const msg = formErrorFrom(e, "Couldn't save the study model.");
      setErr(msg);
      if (msg && /changed|version/i.test(msg)) setStale(true);
    },
  });

  const viewProc = new Map(analysis.view.procedures.map((p) => [p.id, p]));
  const groupNumbers = draft.groups.map((g) => g.number);

  return (
    <div className="space-y-6 pb-24">
      <p className="text-sm text-muted-foreground">
        Change what the engine read. Saving makes a new version, runs the count checks again and, if the model was
        approved, sends it back for approval.
      </p>

      {/* Study */}
      <section className="space-y-3">
        <SectionHeader title="Study" />
        <Card className="flex flex-wrap gap-4 p-4">
          <Field label="Title">
            <input aria-label="Title" className={`${inputCls} w-96 max-w-full`} value={draft.title} onChange={(e) => edit((m) => void (m.title = e.target.value))} />
          </Field>
          <Field label="Species (rat, mouse, dog, minipig, monkey, rabbit…)">
            <input
              aria-label="Species"
              className={`${inputCls} w-40`}
              value={draft.species.name ?? ""}
              onChange={(e) => edit((m) => void (m.species.name = e.target.value.trim().toLowerCase() || null))}
            />
          </Field>
          <Field label="Same animals in every group (crossover)">
            <input
              type="checkbox"
              aria-label="Same animals in every group"
              checked={draft.shared_animals}
              onChange={(e) => edit((m) => void (m.shared_animals = e.target.checked))}
            />
          </Field>
        </Card>
      </section>

      {/* Groups (read-only here) */}
      <section className="space-y-3">
        <SectionHeader title="Groups" hint="As read from the design's group table." />
        <Card className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-sm">
            <thead className="border-b bg-muted/40 text-left text-xs uppercase tracking-wide text-muted-foreground">
              <tr>
                <th className="px-3 py-2">Group</th>
                <th className="px-3 py-2">Article</th>
                <th className="px-3 py-2">Dose</th>
                <th className="px-3 py-2">Route</th>
                <th className="px-3 py-2">Dose days</th>
              </tr>
            </thead>
            <tbody>
              {analysis.view.groups.map((g) => (
                <tr key={g.number} className="border-b last:border-0">
                  <td className="px-3 py-2">{g.label || g.number}</td>
                  <td className="px-3 py-2">{g.article}</td>
                  <td className="px-3 py-2">
                    {g.dose}
                    {g.tbd ? <Pill tone="amber">to be decided</Pill> : null}
                  </td>
                  <td className="px-3 py-2">{g.route || g.method}</td>
                  <td className="px-3 py-2">{daysText(g.dose_days)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </section>

      {/* Animal sets */}
      <section className="space-y-3">
        <SectionHeader
          title="Animal sets"
          hint="Animals per group and sex, and the day each set ends."
          actions={
            <GhostButton
              type="button"
              onClick={() =>
                edit((m) => {
                  let n = m.cohorts.length + 1;
                  while (m.cohorts.some((c) => c.key === `set${n}`)) n++;
                  m.cohorts.push({ key: `set${n}`, label: "New set", kind: "other", counts: {}, end_day: null, end_kind: "necropsy", note: "", source: emptySource });
                })
              }
            >
              <Plus className="mr-1 inline h-4 w-4" aria-hidden /> Add a set
            </GhostButton>
          }
        />
        {draft.cohorts.map((c, ci) => (
          <CohortCard
            key={`${c.key}-${ci}`}
            cohort={c}
            groups={groupNumbers}
            onChange={(fn) => edit((m) => fn(m.cohorts[ci]))}
            onRemove={() => edit((m) => void m.cohorts.splice(ci, 1))}
          />
        ))}
      </section>

      {/* Dosing */}
      <section className="space-y-3">
        <SectionHeader title="Dosing" />
        {draft.regimens.length === 0 ? <p className="text-sm text-muted-foreground">No dosing was read.</p> : null}
        {draft.regimens.map((r, ri) => (
          <RegimenCard key={ri} regimen={r} onChange={(fn) => edit((m) => fn(m.regimens[ri]))} />
        ))}
      </section>

      {/* Procedures */}
      <section className="space-y-3">
        <SectionHeader title="Procedures" hint="Who each procedure is for, and when." actions={<AddProcedure onAdd={(p) => edit((m) => void m.procedures.push(p))} existing={draft.procedures} />} />
        {draft.procedures.map((p, pi) => (
          <ProcedureCard
            key={p.id}
            proc={p}
            described={viewProc.get(p.id)?.when ?? []}
            who={viewProc.get(p.id)?.who ?? ""}
            onChange={(fn) => edit((m) => fn(m.procedures[pi]))}
            onRemove={() => edit((m) => void m.procedures.splice(pi, 1))}
          />
        ))}
      </section>

      {/* Milestones */}
      {analysis.view.milestones.length > 0 ? (
        <section className="space-y-3">
          <SectionHeader title="Milestones" />
          <Card className="p-4">
            <ul className="space-y-1 text-sm">
              {analysis.view.milestones.map((x, i) => (
                <li key={i}>
                  <span className="font-medium">{x.name}</span>{" "}
                  <span className="text-muted-foreground">
                    {x.after === "day" && x.day !== null ? `Day ${x.day}` : x.after === "event" ? `after ${x.event}` : "after the in-life end"}
                    {x.offset_days ? `, +${x.offset_days} days` : ""}
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        </section>
      ) : null}

      {/* Save bar */}
      {dirty || err ? (
        <div className="fixed inset-x-0 bottom-0 z-20 border-t bg-card/95 p-3 shadow-lg backdrop-blur">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-2">
            <span className="text-sm font-medium">{dirty ? "Unsaved changes" : ""}</span>
            <input aria-label="Reason for the change" className={`${inputCls} w-80 max-w-full`} placeholder="Reason (kept in the history)" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
            <PermissionGate appId="facility" action="plan" fallback={<span className="text-xs text-muted-foreground">You can&apos;t save changes.</span>}>
              <PrimaryButton
                type="button"
                onClick={() => save.mutate()}
                disabled={!editable || !dirty || save.isPending || stale}
                title={!editable ? "The reservation is done or cancelled, so its study plan can't change." : undefined}
              >
                {save.isPending ? "Saving…" : "Save as a new version"}
              </PrimaryButton>
            </PermissionGate>
            <GhostButton
              type="button"
              onClick={() =>
                guard(() => {
                  setDraft(structuredClone(analysis.model));
                  setNote("");
                  setErr(null);
                })
              }
            >
              Discard changes
            </GhostButton>
            {stale ? (
              <GhostButton type="button" onClick={() => void queryClient.invalidateQueries({ queryKey: queryKeys.facility.plan.detail(id) })}>
                Load the latest version
              </GhostButton>
            ) : null}
            {err ? <span className="text-sm text-destructive">{err}</span> : null}
          </div>
        </div>
      ) : null}
      {dialog}
    </div>
  );
}

// ── animal sets ────────────────────────────────────────────────────────────

function CohortCard({
  cohort: c,
  groups,
  onChange,
  onRemove,
}: {
  cohort: PlanCohort;
  groups: number[];
  onChange: (fn: (c: PlanCohort) => void) => void;
  onRemove: () => void;
}) {
  const rows = [...new Set([...groups, ...Object.keys(c.counts).map(Number)])].sort((a, b) => a - b);
  const totals = Object.values(c.counts).reduce((t, x) => ({ M: t.M + (x.M || 0), F: t.F + (x.F || 0) }), { M: 0, F: 0 });
  return (
    <Card className="space-y-3 p-4">
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Name">
          <input aria-label="Set name" className={`${inputCls} w-48`} value={c.label} onChange={(e) => onChange((x) => void (x.label = e.target.value))} />
        </Field>
        <Field label="Kind">
          <select aria-label="Set kind" className={inputCls} value={c.kind} onChange={(e) => onChange((x) => void (x.kind = e.target.value))}>
            {COHORT_KINDS.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Last day">
          <NumInput label="Last day" value={c.end_day} onChange={(v) => onChange((x) => void (x.end_day = v))} />
        </Field>
        <Field label="Ends with">
          <select aria-label="Ends with" className={inputCls} value={c.end_kind} onChange={(e) => onChange((x) => void (x.end_kind = e.target.value))}>
            {END_KINDS.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
        </Field>
        <span className="text-sm text-muted-foreground">
          {totals.M} M, {totals.F} F
        </span>
        <button type="button" className="ml-auto text-muted-foreground hover:text-destructive" aria-label={`Remove ${c.label}`} onClick={onRemove}>
          <Trash2 className="h-4 w-4" aria-hidden />
        </button>
      </div>
      <div className="flex flex-wrap gap-2">
        {rows.map((g) => {
          const v = c.counts[String(g)] ?? { M: 0, F: 0 };
          const put = (sex: "M" | "F", n: number | null) =>
            onChange((x) => {
              const cur = x.counts[String(g)] ?? { M: 0, F: 0 };
              const next = { ...cur, [sex]: n ?? 0 };
              if (next.M === 0 && next.F === 0) delete x.counts[String(g)];
              else x.counts[String(g)] = next;
            });
          return (
            <div key={g} className="rounded-lg border px-2 py-1 text-xs">
              <div className="mb-1 font-medium">Group {g}</div>
              <div className="flex items-center gap-1">
                M <NumInput label={`Group ${g} males`} className="w-12" value={v.M} onChange={(n) => put("M", n)} />
                F <NumInput label={`Group ${g} females`} className="w-12" value={v.F} onChange={(n) => put("F", n)} />
              </div>
            </div>
          );
        })}
      </div>
      <Quote source={c.source} />
    </Card>
  );
}

// ── dosing ─────────────────────────────────────────────────────────────────

function RegimenCard({ regimen: r, onChange }: { regimen: PlanRegimen; onChange: (fn: (r: PlanRegimen) => void) => void }) {
  return (
    <Card className="space-y-3 p-4">
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Groups (blank = all)">
          <ParsedInput<number[] | null>
            label="Dosed groups"
            className="w-28"
            value={r.groups}
            format={(v) => (v ? v.join(", ") : "")}
            parse={(t) => parseNumbers(t) ?? undefined}
            onChange={(v) => onChange((x) => void (x.groups = v && v.length ? v : null))}
          />
        </Field>
        <Field label="Dose days">
          <ParsedInput<number[]>
            label="Dose days"
            className="w-44"
            placeholder="1 to 28"
            value={r.days}
            format={daysText}
            parse={(t) => parseDays(t) ?? undefined}
            onChange={(v) => onChange((x) => void (x.days = v))}
          />
        </Field>
        <Field label="Doses a day">
          <NumInput label="Doses a day" allowEmpty={false} value={r.per_day} onChange={(v) => onChange((x) => void (x.per_day = v ?? 1))} />
        </Field>
        <Field label="Hours apart">
          <NumInput label="Hours between doses" decimals value={r.interval_h} onChange={(v) => onChange((x) => void (x.interval_h = v))} />
        </Field>
        <Field label="Recovery days">
          <NumInput label="Recovery days" value={r.recovery_days} onChange={(v) => onChange((x) => void (x.recovery_days = v))} />
        </Field>
        <Field label="Method">
          <input aria-label="Dosing method" className={`${inputCls} w-32`} value={r.method} onChange={(e) => onChange((x) => void (x.method = e.target.value))} />
        </Field>
        {r.continuous ? <Pill tone="blue">in diet / water</Pill> : null}
        {r.phase ? <Pill tone="blue">phase {r.phase}</Pill> : null}
      </div>
      {r.infusion ? (
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Infusion hours each">
            <NumInput
              label="Infusion hours"
              decimals
              value={r.infusion.duration_h}
              onChange={(v) => onChange((x) => void (x.infusion && (x.infusion.duration_h = v)))}
            />
          </Field>
          <Field label="Continuous (24 h)">
            <input
              type="checkbox"
              aria-label="Continuous infusion"
              checked={r.infusion.continuous}
              onChange={(e) => onChange((x) => void (x.infusion && (x.infusion.continuous = e.target.checked)))}
            />
          </Field>
          {r.infusion.rate ? <span className="text-sm text-muted-foreground">Rate {r.infusion.rate}</span> : null}
        </div>
      ) : null}
      {r.steps.length > 0 ? (
        <div className="space-y-1">
          <div className="text-xs font-medium text-muted-foreground">
            Dose escalation{r.washout_days ? ` (washout ${r.washout_days} days)` : ""}
            {r.conditional ? ` — ${r.conditional}` : ""}
          </div>
          {r.steps.map((s, si) => (
            <div key={si} className="flex flex-wrap items-center gap-2 text-sm">
              Days
              <NumInput label={`Step ${si + 1} first day`} allowEmpty={false} className="w-16" value={s.first_day} onChange={(v) => onChange((x) => void (x.steps[si].first_day = v ?? s.first_day))} />
              to
              <NumInput label={`Step ${si + 1} last day`} allowEmpty={false} className="w-16" value={s.last_day} onChange={(v) => onChange((x) => void (x.steps[si].last_day = v ?? s.last_day))} />
              <input
                aria-label={`Step ${si + 1} dose`}
                className={`${inputCls} w-40`}
                value={s.dose.text}
                onChange={(e) => onChange((x) => void (x.steps[si].dose.text = e.target.value))}
              />
            </div>
          ))}
        </div>
      ) : null}
      <Quote source={r.source} />
    </Card>
  );
}

// ── procedures ─────────────────────────────────────────────────────────────

function AddProcedure({ onAdd, existing }: { onAdd: (p: PlanProcedure) => void; existing: PlanProcedure[] }) {
  const [key, setKey] = useState("");
  const { data } = useQuery({
    queryKey: queryKeys.facility.procedureLibrary(),
    queryFn: listProcedureLibrary,
    staleTime: 5 * 60 * 1000,
  });
  const entries = (data ?? []).filter((e) => e.category !== "meta").sort((a, b) => a.name.localeCompare(b.name));
  return (
    <div className="flex items-center gap-2">
      <select aria-label="Procedure to add" className={inputCls} value={key} onChange={(e) => setKey(e.target.value)}>
        <option value="">Add a procedure…</option>
        {entries.map((e) => (
          <option key={e.key} value={e.key}>
            {e.name}
          </option>
        ))}
      </select>
      <GhostButton
        type="button"
        disabled={!key}
        onClick={() => {
          const e = entries.find((x) => x.key === key);
          if (!e) return;
          let n = existing.length + 1;
          while (existing.some((p) => p.id === `added_${e.key}_${n}`)) n++;
          onAdd({
            id: `added_${e.key}_${n}`,
            key: e.key,
            name: e.name,
            rules: [newRule("days")],
            who: { groups: null, cohorts: null, exclude_cohorts: [], sexes: null, n_per_group: null, n_per_sex_group: null, text: "" },
            details: {},
            source: emptySource,
          });
          setKey("");
        }}
      >
        <Plus className="mr-1 inline h-4 w-4" aria-hidden /> Add
      </GhostButton>
    </div>
  );
}

function ProcedureCard({
  proc: p,
  described,
  who,
  onChange,
  onRemove,
}: {
  proc: PlanProcedure;
  described: string[];
  who: string;
  onChange: (fn: (p: PlanProcedure) => void) => void;
  onRemove: () => void;
}) {
  const assumed = p.rules.some((r) => r.assumed);
  return (
    <details className="group rounded-xl border bg-card shadow-sm">
      <summary className="flex cursor-pointer list-none flex-wrap items-center gap-2 p-3">
        <span className="font-medium">{p.name}</span>
        {assumed ? <Pill tone="amber" title="The design gave no timing: the library's usual timing is used">usual timing</Pill> : null}
        <span className="text-sm text-muted-foreground">{described.join("; ") || "no timing"}</span>
        {who ? <span className="text-xs text-muted-foreground">· {who}</span> : null}
      </summary>
      <div className="space-y-3 border-t p-3">
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Name">
            <input aria-label="Procedure name" className={`${inputCls} w-56`} value={p.name} onChange={(e) => onChange((x) => void (x.name = e.target.value))} />
          </Field>
          <Field label="Groups (blank = all)">
            <ParsedInput<number[] | null>
              label="Groups"
              className="w-28"
              value={p.who.groups}
              format={(v) => (v ? v.join(", ") : "")}
              parse={(t) => parseNumbers(t) ?? undefined}
              onChange={(v) => onChange((x) => void (x.who.groups = v && v.length ? v : null))}
            />
          </Field>
          <Field label="Animal sets (blank = all)">
            <input
              aria-label="Animal sets"
              className={`${inputCls} w-40`}
              placeholder="main, recovery"
              value={(p.who.cohorts ?? []).join(", ")}
              onChange={(e) =>
                onChange((x) => {
                  const v = e.target.value.split(",").map((s) => s.trim()).filter(Boolean);
                  x.who.cohorts = v.length ? v : null;
                })
              }
            />
          </Field>
          <Field label="Sex">
            <select
              aria-label="Sex"
              className={inputCls}
              value={(p.who.sexes ?? []).join("")}
              onChange={(e) => onChange((x) => void (x.who.sexes = e.target.value ? e.target.value.split("") : null))}
            >
              <option value="">Both</option>
              <option value="M">Males</option>
              <option value="F">Females</option>
            </select>
          </Field>
          <Field label="Animals per sex per group">
            <NumInput label="Animals per sex per group" value={p.who.n_per_sex_group} onChange={(v) => onChange((x) => void (x.who.n_per_sex_group = v))} />
          </Field>
          <button type="button" className="ml-auto text-sm text-muted-foreground hover:text-destructive" onClick={onRemove}>
            <Trash2 className="mr-1 inline h-4 w-4" aria-hidden />
            Remove procedure
          </button>
        </div>
        <div className="space-y-2">
          {p.rules.length > 1 ? (
            <p className="text-xs text-muted-foreground">
              The timings add up: the procedure is done at every time below. Remove a timing you don&apos;t want.
            </p>
          ) : null}
          {p.rules.map((r, ri) => (
            <RuleRow
              key={ri}
              index={ri + 1}
              rule={r}
              onChange={(fn) =>
                onChange((x) => {
                  fn(x.rules[ri]);
                  x.rules[ri].assumed = false;
                })
              }
              onRemove={() => onChange((x) => void x.rules.splice(ri, 1))}
            />
          ))}
          <GhostButton type="button" onClick={() => onChange((x) => void x.rules.push(newRule("days")))}>
            <Plus className="mr-1 inline h-4 w-4" aria-hidden /> Add another timing
          </GhostButton>
        </div>
        <Quote source={p.source} />
      </div>
    </details>
  );
}

function RuleRow({
  index,
  rule: r,
  onChange,
  onRemove,
}: {
  index: number;
  rule: PlanRule;
  onChange: (fn: (r: PlanRule) => void) => void;
  onRemove: () => void;
}) {
  const showDays = ["days", "after_day", "near_end_dosing"].includes(r.kind);
  const showStart = r.kind === "daily" || r.kind === "weekly";
  const showTimes = r.kind === "days" || r.kind === "each_dose";
  return (
    <div className="flex flex-wrap items-end gap-3 rounded-lg border p-2">
      <span className="self-center text-xs font-medium text-muted-foreground">Timing {index}</span>
      <Field label="When">
        <select aria-label="When" className={inputCls} value={r.kind} onChange={(e) => onChange((x) => void (x.kind = e.target.value as PlanRuleKind))}>
          {RULE_KINDS.map((k) => (
            <option key={k.key} value={k.key}>
              {k.label}
            </option>
          ))}
        </select>
      </Field>
      {showDays ? (
        <Field label={r.kind === "after_day" ? "After the collections of day" : r.kind === "near_end_dosing" ? "Day (blank = a few days before the last dose)" : "Study days"}>
          <ParsedInput<number[]> label="Study days" className="w-40" placeholder="1, 7, 28" value={r.days} format={daysText} parse={(t) => parseDays(t) ?? undefined} onChange={(v) => onChange((x) => void (x.days = v))} />
        </Field>
      ) : null}
      {r.kind === "weeks" ? (
        <Field label="Study weeks">
          <ParsedInput<number[]> label="Study weeks" className="w-32" value={r.weeks} format={(v) => v.join(", ")} parse={(t) => parseNumbers(t) ?? undefined} onChange={(v) => onChange((x) => void (x.weeks = v))} />
        </Field>
      ) : null}
      {r.kind === "every" ? (
        <Field label="Every N days">
          <NumInput label="Every N days" value={r.every_n} onChange={(v) => onChange((x) => void (x.every_n = v))} />
        </Field>
      ) : null}
      {showStart ? (
        <Field label="From">
          <select aria-label="From" className={inputCls} value={r.start} onChange={(e) => onChange((x) => void (x.start = e.target.value))}>
            <option value="day1">Day 1</option>
            {r.kind === "daily" ? <option value="arrival">Arrival</option> : <option value="after">Week 2</option>}
            {!["day1", "arrival", "after"].includes(r.start) ? <option value={r.start}>{r.start}</option> : null}
          </select>
        </Field>
      ) : null}
      {!["pretest", "necropsy", "end", "once", "preparations"].includes(r.kind) ? (
        <Field label="Phase">
          <select aria-label="Phase" className={inputCls} value={r.phase} onChange={(e) => onChange((x) => void (x.phase = e.target.value))}>
            <option value="">Whole study</option>
            <option value="dosing">Dosing only</option>
            <option value="recovery">Recovery only</option>
            <option value="pretest">Pretest only</option>
          </select>
        </Field>
      ) : null}
      {r.kind === "daily" || r.kind === "days" ? (
        <Field label="Times of day">
          <span className="flex items-center gap-2">
            {["AM", "PM"].map((s) => (
              <label key={s} className="flex items-center gap-1 text-sm">
                <input
                  type="checkbox"
                  checked={r.slots.includes(s)}
                  onChange={(e) =>
                    onChange((x) => void (x.slots = e.target.checked ? [...new Set([...x.slots, s])].sort() : x.slots.filter((y) => y !== s)))
                  }
                />
                {s}
              </label>
            ))}
          </span>
        </Field>
      ) : null}
      {showTimes ? (
        <>
          <Field label="Hours from dose (pre, 0.5, 1…)">
            <ParsedInput<(number | string)[]>
              label="Time points"
              className="w-48"
              value={r.timepoints}
              format={(v) => v.join(", ")}
              parse={(s) => {
                const out: (number | string)[] = [];
                for (const t of s.split(",").map((y) => y.trim()).filter(Boolean)) {
                  if (/^pre(dose)?$/i.test(t)) out.push("pre");
                  else if (!Number.isNaN(Number(t))) out.push(Number(t));
                  else return undefined;
                }
                return out;
              }}
              onChange={(v) => onChange((x) => void (x.timepoints = v))}
            />
          </Field>
          <Field label="Relative to dose">
            <select aria-label="Relative to dose" className={inputCls} value={r.relation} onChange={(e) => onChange((x) => void (x.relation = e.target.value))}>
              <option value="">—</option>
              <option value="predose">Before the dose</option>
              <option value="postdose">After the dose</option>
            </select>
          </Field>
          {r.kind === "each_dose" ? (
            <Field label="After every dose of the day">
              <input type="checkbox" aria-label="After every dose of the day" checked={r.every_dose} onChange={(e) => onChange((x) => void (x.every_dose = e.target.checked))} />
            </Field>
          ) : null}
        </>
      ) : null}
      {r.anchor === "end" ? <Pill tone="blue">from the end of infusion</Pill> : null}
      {r.text ? <span className="basis-full text-xs text-muted-foreground">Design: “{r.text}”</span> : null}
      <button type="button" className="ml-auto text-muted-foreground hover:text-destructive" aria-label={`Remove timing ${index}`} title="Remove this timing" onClick={onRemove}>
        <Trash2 className="h-4 w-4" aria-hidden />
      </button>
    </div>
  );
}
