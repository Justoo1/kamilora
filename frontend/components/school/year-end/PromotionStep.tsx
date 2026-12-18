"use client";

/**
 * Step 3: promote the whole school at once. Each class goes up to the class
 * the server suggests (its name with the level swapped, or the only one at
 * the next level), or completes the school at the last level; each student
 * can be set to promote, repeat, complete or stay as they are. The server
 * applies the same rules as the class page's Promote and lists anyone it
 * skipped.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { FilterSelect, GhostButton, PrimaryButton } from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchYearEndPromotion,
  promoteSchool,
  type PromotionAction,
  type PromotionResult,
  type YearEndMove,
  type YearEndPromotionClass,
  type YearEndTargetClass,
} from "@/lib/school";
import { toast } from "@/lib/toast";

import { ClassFailureList } from "../ClassFailureList";
import { Muted, StepCard, invalidateAfterRun, plural, type StepProps } from "./shared";

export type StudentChoice = PromotionAction | "leave";

export const CHOICE_LABELS: Record<StudentChoice, string> = {
  promote: "Promote",
  repeat: "Repeat",
  complete: "Completed the school",
  leave: "Leave as is",
};

export const CLASS_ACTION_LABELS: Record<"promote" | "complete", string> = {
  promote: "Promote",
  complete: "Completed the school",
};

export interface ClassPlan {
  action: "promote" | "complete";
  target: string;
  repeat: string;
}

function defaultPlan(c: YearEndPromotionClass): ClassPlan {
  return {
    action: c.action === "complete" ? "complete" : "promote",
    target: c.target_class_id ?? "",
    repeat: c.repeat_class_id ?? "",
  };
}

/** The moves to send, and what stops them being sent. */
export function buildMoves(
  classes: YearEndPromotionClass[],
  plans: Record<string, ClassPlan>,
  choices: Record<string, StudentChoice>,
): { moves: YearEndMove[]; problems: string[] } {
  const moves: YearEndMove[] = [];
  const problems: string[] = [];
  for (const c of classes) {
    const plan = plans[c.class_id] ?? defaultPlan(c);
    let missingTarget = false;
    let missingRepeat = false;
    for (const s of c.students) {
      const choice = choices[s.student_id] ?? plan.action;
      if (choice === "leave") continue;
      let target: string | null = null;
      if (choice === "promote") {
        if (!plan.target) missingTarget = true;
        target = plan.target || null;
      } else if (choice === "repeat") {
        if (!plan.repeat) missingRepeat = true;
        target = plan.repeat || null;
      }
      moves.push({
        student_id: s.student_id,
        class_id: c.class_id,
        action: choice,
        target_class_id: target,
      });
    }
    if (missingTarget) problems.push(`Pick the class ${c.name} is promoted to.`);
    if (missingRepeat) problems.push(`Pick the class ${c.name}'s repeating students join.`);
  }
  return { moves, problems };
}

/** Targets that more students would join than they have room for. */
export function capacityWarnings(
  moves: YearEndMove[],
  targets: YearEndTargetClass[],
): Record<string, string> {
  const incoming: Record<string, number> = {};
  for (const m of moves) {
    if (m.target_class_id) incoming[m.target_class_id] = (incoming[m.target_class_id] ?? 0) + 1;
  }
  const out: Record<string, string> = {};
  for (const t of targets) {
    const n = incoming[t.id] ?? 0;
    if (!n || t.capacity == null) continue;
    const free = Math.max(t.capacity - t.student_count, 0);
    if (n > free) {
      out[t.id] =
        `${t.name} has ${plural(free, "free place")} (capacity ${t.capacity}) and ${n} would join.`;
    }
  }
  return out;
}

function targetLabel(t: YearEndTargetClass) {
  const room = t.capacity != null ? ` of ${t.capacity}` : "";
  return `${t.name} · ${t.grade_level} (${t.student_count}${room})`;
}

export function PromotionStep({ years, fromName, toName }: StepProps) {
  const queryClient = useQueryClient();
  const key = `${years.from_year_id}|${years.to_year_id}`;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.school.yearEnd.promotion(years.from_year_id, years.to_year_id),
    queryFn: () => fetchYearEndPromotion(years),
  });
  const [runs, setRuns] = useState(0);
  const stateKey = `${key}|${runs}`;
  // What the person changed, for these years and this run.
  const [edits, setEdits] = useState<{
    key: string;
    plans: Record<string, ClassPlan>;
    choices: Record<string, StudentChoice>;
  } | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [confirming, setConfirming] = useState(false);
  const [result, setResult] = useState<{ key: string; value: PromotionResult } | null>(null);

  const classes = useMemo(() => data?.classes ?? [], [data]);
  const targets = useMemo(() => data?.targets ?? [], [data]);
  const current = edits && edits.key === stateKey ? edits : null;
  const plans = useMemo(() => {
    const out: Record<string, ClassPlan> = {};
    for (const c of classes) out[c.class_id] = current?.plans[c.class_id] ?? defaultPlan(c);
    return out;
  }, [classes, current]);
  const choices = useMemo(() => current?.choices ?? {}, [current]);

  const setPlan = (classId: string, patch: Partial<ClassPlan>) =>
    setEdits({
      key: stateKey,
      plans: { ...plans, [classId]: { ...plans[classId], ...patch } },
      choices,
    });
  const setChoice = (studentId: string, choice: StudentChoice) =>
    setEdits({ key: stateKey, plans, choices: { ...choices, [studentId]: choice } });

  const { moves, problems } = useMemo(
    () => buildMoves(classes, plans, choices),
    [classes, plans, choices],
  );
  const warnings = useMemo(() => capacityWarnings(moves, targets), [moves, targets]);
  const counts = useMemo(() => {
    const out = { promote: 0, repeat: 0, complete: 0 };
    for (const m of moves) out[m.action] += 1;
    return out;
  }, [moves]);

  const mutation = useMutation({
    mutationFn: () => promoteSchool(years, moves),
    onSuccess: (res) => {
      setConfirming(false);
      setResult({ key, value: res });
      setRuns((n) => n + 1);
      if (res.moved > 0) toast(`${plural(res.moved, "student")} moved on`);
      invalidateAfterRun(queryClient);
    },
  });

  const why =
    problems[0] ?? (moves.length === 0 ? "Nobody is set to move on." : undefined);
  const shown = result && result.key === key ? result.value : null;

  return (
    <StepCard
      step={3}
      title="Promote the school"
      description={`Move every class of ${fromName} on to ${toName} in one go. Students left as is stay where they are.`}
      actions={
        <PrimaryButton
          onClick={() => {
            mutation.reset();
            setConfirming(true);
          }}
          disabled={Boolean(why) || mutation.isPending}
          title={why}
        >
          Move {plural(moves.length, "student")} on
        </PrimaryButton>
      }
    >
      {shown && (
        <div className="space-y-2" role="status">
          <div className="flex items-start justify-between gap-3 rounded-lg border border-emerald-500/30 bg-emerald-500/5 px-4 py-3 text-sm">
            <p className="font-medium text-emerald-700 dark:text-emerald-400">
              {plural(shown.moved, "student")} moved on.
            </p>
            <button
              type="button"
              onClick={() => setResult(null)}
              className="text-xs text-muted-foreground hover:text-foreground"
            >
              Dismiss
            </button>
          </div>
          <ClassFailureList heading={`${shown.failed.length} skipped`} failures={shown.failed} />
        </div>
      )}
      {why && moves.length > 0 && (
        <p className="text-sm text-destructive" role="alert">
          {problems.join(" ")}
        </p>
      )}
      {Object.values(warnings).length > 0 && (
        <ul className="space-y-1 rounded-md border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm text-amber-700 dark:text-amber-400">
          {Object.values(warnings).map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      {isLoading ? (
        <Muted>Loading classes…</Muted>
      ) : error ? (
        <p className="text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the promotion.")}
        </p>
      ) : classes.length === 0 ? (
        <Muted>No class of {fromName} has students to move on.</Muted>
      ) : (
        <div className="divide-y divide-border rounded-md border border-border">
          {classes.map((c) => {
            const plan = plans[c.class_id];
            const higher = targets.filter((t) => t.grade_sequence > c.grade_sequence);
            const same = targets.filter((t) => t.grade_sequence === c.grade_sequence);
            const canPromote = higher.length > 0 || Boolean(c.next_grade_level);
            const studentChoices = c.students.map(
              (s) => choices[s.student_id] ?? plan.action,
            );
            const anyRepeat = studentChoices.includes("repeat");
            const anyPromote = studentChoices.includes("promote");
            const isOpen = open.has(c.class_id);
            const warning =
              [plan.target, plan.repeat]
                .filter(Boolean)
                .map((id) => warnings[id])
                .filter(Boolean)
                .join(" ") || null;
            return (
              <div key={c.class_id} className="space-y-3 px-3 py-3 sm:px-4">
                <div className="flex flex-wrap items-start gap-3">
                  <div className="min-w-0 flex-1 basis-40">
                    <div className="truncate text-sm font-medium" title={c.name}>
                      {c.name}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {c.grade_level} · {plural(c.students.length, "student")}
                    </div>
                  </div>
                  <label className="flex w-full flex-col gap-1 text-xs text-muted-foreground sm:w-44">
                    What happens
                    <FilterSelect
                      value={plan.action}
                      aria-label={`What happens to ${c.name}`}
                      className="sm:w-44"
                      onChange={(e) =>
                        setPlan(c.class_id, { action: e.target.value as ClassPlan["action"] })
                      }
                    >
                      {canPromote && <option value="promote">{CLASS_ACTION_LABELS.promote}</option>}
                      <option value="complete">{CLASS_ACTION_LABELS.complete}</option>
                    </FilterSelect>
                  </label>
                  {anyPromote && (
                    <div className="flex w-full flex-col gap-1 text-xs text-muted-foreground sm:w-64">
                      <span>Promoted to</span>
                      <SearchableSelect
                        value={plan.target}
                        onChange={(v) => setPlan(c.class_id, { target: v })}
                        options={higher.map((t) => ({ value: t.id, label: targetLabel(t) }))}
                        placeholder={
                          higher.length ? "Pick a class…" : `No ${c.next_grade_level ?? "higher"} class yet`
                        }
                      />
                    </div>
                  )}
                  {anyRepeat && (
                    <div className="flex w-full flex-col gap-1 text-xs text-muted-foreground sm:w-64">
                      <span>Repeating students join</span>
                      <SearchableSelect
                        value={plan.repeat}
                        onChange={(v) => setPlan(c.class_id, { repeat: v })}
                        options={same.map((t) => ({ value: t.id, label: targetLabel(t) }))}
                        placeholder={same.length ? "Pick a class…" : `No ${c.grade_level} class yet`}
                      />
                    </div>
                  )}
                </div>
                {c.note && !plan.target && anyPromote && (
                  <p className="text-xs text-amber-700 dark:text-amber-400">{c.note}</p>
                )}
                {warning && (
                  <p className="text-xs text-amber-700 dark:text-amber-400">{warning}</p>
                )}
                <GhostButton
                  onClick={() => {
                    const next = new Set(open);
                    if (next.has(c.class_id)) next.delete(c.class_id);
                    else next.add(c.class_id);
                    setOpen(next);
                  }}
                >
                  {isOpen ? (
                    <ChevronDown className="size-3.5" aria-hidden />
                  ) : (
                    <ChevronRight className="size-3.5" aria-hidden />
                  )}
                  {isOpen ? "Hide students" : `Students (${c.students.length})`}
                </GhostButton>
                {isOpen && (
                  <ul className="divide-y divide-border rounded-md border border-border">
                    {c.students.map((s, i) => (
                      <li
                        key={s.student_id}
                        className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 text-sm"
                      >
                        <span className="min-w-0 truncate" title={s.full_name}>
                          {s.full_name}{" "}
                          <span className="font-mono text-xs text-muted-foreground">
                            {s.student_number}
                          </span>
                        </span>
                        <FilterSelect
                          value={studentChoices[i]}
                          aria-label={`What happens to ${s.full_name}`}
                          onChange={(e) =>
                            setChoice(s.student_id, e.target.value as StudentChoice)
                          }
                        >
                          {canPromote && <option value="promote">{CHOICE_LABELS.promote}</option>}
                          <option value="repeat">{CHOICE_LABELS.repeat}</option>
                          <option value="complete">{CHOICE_LABELS.complete}</option>
                          <option value="leave">{CHOICE_LABELS.leave}</option>
                        </FilterSelect>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            );
          })}
        </div>
      )}
      <ConfirmDialog
        open={confirming}
        title="Promote the school"
        message={
          `Move ${plural(moves.length, "student")} on from ${fromName}: ` +
          `${counts.promote} promoted, ${counts.repeat} repeating, ` +
          `${counts.complete} completing the school (marked graduated). ` +
          "Students left as is stay in their class."
        }
        confirmLabel="Move on"
        destructive={false}
        pending={mutation.isPending}
        error={mutation.error ? formErrorFrom(mutation.error, "Couldn't move the students on.") : null}
        onConfirm={() => mutation.mutate()}
        onCancel={() => setConfirming(false)}
      />
    </StepCard>
  );
}
