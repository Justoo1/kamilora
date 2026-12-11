"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { AlertTriangle, HeartPulse } from "lucide-react";

import {
  ENDPOINT_PARAMETERS,
  createEndpointScore,
  type EndpointParameterKey,
  type EndpointScore,
  VET_LIMITS,
  decimalPlaces,
  needsWeightConfirmation,
} from "@/lib/veterinary";
import { fieldErrorsFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";

import { Modal } from "@/components/shared/Modal";

import { cn } from "@/lib/utils";

import { DialogButtons, FieldError, FormError, WeightConfirm } from "./CaseDialogs";

const SCORE_COLORS = [
  "border-emerald-500 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  "border-amber-400 bg-amber-400/10 text-amber-700 dark:text-amber-300",
  "border-orange-500 bg-orange-500/10 text-orange-700 dark:text-orange-300",
  "border-rose-600 bg-rose-600/10 text-rose-700 dark:text-rose-300",
];

/**
 * The humane-endpoint score sheet: five observed parameters scored 0–3 with
 * the meaning of each level written next to it, plus weight (scored by the
 * server from the colony's own weights) and the hard stops. A critical result
 * escalates server-side — this dialog only says so.
 */
export function EndpointScoreDialog({
  open,
  animal,
  caseId,
  onClose,
  onScored,
}: {
  open: boolean;
  animal: { id: string; name: string };
  caseId?: string | null;
  onClose: () => void;
  onScored: (score: EndpointScore) => void;
}) {
  const [scores, setScores] = useState<Record<EndpointParameterKey, number>>({
    appearance: 0,
    behaviour: 0,
    hydration: 0,
    respiration: 0,
    body_condition: 0,
  });
  const [weight, setWeight] = useState("");
  const [moribund, setMoribund] = useState(false);
  const [cannotReach, setCannotReach] = useState(false);
  const [notes, setNotes] = useState("");
  const [result, setResult] = useState<EndpointScore | null>(null);
  const [weightError, setWeightError] = useState<string | null>(null);
  // The API flags a weight far from the animal's last one; it is saved once
  // the person confirms it.
  const [weightDoubt, setWeightDoubt] = useState<string | null>(null);
  const [confirmWeight, setConfirmWeight] = useState(false);

  const observed = Object.values(scores).reduce((a, b) => a + b, 0);

  const save = useMutation({
    mutationFn: () =>
      createEndpointScore({
        test_system_id: animal.id,
        case_id: caseId ?? null,
        ...scores,
        current_weight_grams: weight || null,
        moribund,
        cannot_reach_food_water: cannotReach,
        notes: notes.trim() || null,
        confirm_weight: confirmWeight,
      }),
    onSuccess: (score) => {
      toast("Score recorded");
      setResult(score);
      onScored(score);
    },
    onError: (err) => {
      if (needsWeightConfirmation(err)) {
        setWeightDoubt((err as Error).message);
        setWeightError(null);
        return;
      }
      setWeightError(fieldErrorsFrom(err).current_weight_grams ?? null);
    },
  });
  function weightProblem(): string | null {
    if (!weight) return null;
    const n = Number(weight);
    if (!Number.isFinite(n)) return "Weight must be a number.";
    if (n <= 0) return "Weight must be greater than zero.";
    if (n > VET_LIMITS.maxGrams) return "Weight is too large.";
    if (decimalPlaces(weight) > 4) return "Weight can have at most 4 decimal places.";
    if (weightDoubt && !confirmWeight) return "Check the weight, or confirm it is correct.";
    return null;
  }

  if (result) {
    const critical = result.level === "critical";
    return (
      <Modal open={open} onClose={onClose} title={`Score recorded — ${animal.name}`}>
        <div className="space-y-4">
          <div
            className={cn(
              "flex items-center gap-3 rounded-xl px-4 py-3",
              critical
                ? "bg-rose-600 text-white"
                : result.level === "warn"
                  ? "bg-amber-500/15 text-amber-800 dark:text-amber-200"
                  : "bg-emerald-500/10 text-emerald-800 dark:text-emerald-200",
            )}
          >
            {critical ? <AlertTriangle className="size-6" /> : <HeartPulse className="size-6" />}
            <div>
              <p className="text-sm font-semibold">
                {critical ? "Critical — humane endpoint" : result.level === "warn" ? "Above watch threshold" : "Within normal limits"}
              </p>
              <p className="text-xs opacity-90">
                Total {result.total}
                {result.weight_loss_pct != null && ` · weight ${Number(result.weight_loss_pct) > 0 ? "−" : "+"}${Math.abs(Number(result.weight_loss_pct))}% vs. peak`}
              </p>
            </div>
          </div>
          {critical && (
            <p className="text-sm text-muted-foreground">
              {result.study_director_alerted
                ? `The veterinary team and the Study Director (${result.study_director_alerted.name}) have been alerted`
                : "The veterinary team has been alerted"}
              {result.escalated_case ? ` on urgent case ${result.escalated_case.name}` : ""}.
              {!result.study_director_alerted && " No Study Director was told: the animal is not on a study with one."}
            </p>
          )}
          <div className="flex justify-end">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90"
            >
              Done
            </button>
          </div>
        </div>
      </Modal>
    );
  }

  return (
    <Modal open={open} onClose={onClose} title={`Endpoint score — ${animal.name}`} maxWidth="max-w-2xl">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          const problem = weightProblem();
          setWeightError(problem);
          if (!problem) save.mutate();
        }}
      >
        <div className="space-y-3">
          {ENDPOINT_PARAMETERS.map((p) => (
            <div key={p.key}>
              <p className="mb-1 text-xs font-medium text-foreground">{p.label}</p>
              <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4">
                {p.levels.map((text, level) => (
                  <button
                    type="button"
                    key={level}
                    onClick={() => setScores((s) => ({ ...s, [p.key]: level }))}
                    className={cn(
                      "rounded-lg border px-2.5 py-2 text-left text-[11px] leading-tight transition-colors",
                      scores[p.key] === level ? SCORE_COLORS[level] : "border-border text-muted-foreground hover:bg-muted/40",
                    )}
                  >
                    <span className="mr-1 font-mono font-semibold">{level}</span>
                    {text}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-muted-foreground">Weight today (g) — optional</span>
            <input
              type="number"
              min={0}
              max={VET_LIMITS.maxGrams}
              step="0.1"
              value={weight}
              onChange={(e) => {
                setWeight(e.target.value);
                setWeightError(null);
                setWeightDoubt(null);
                setConfirmWeight(false);
              }}
              className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
              placeholder="Recorded on the colony record"
            />
            <FieldError message={weightError} />
            <span className="mt-1 block text-[11px] text-muted-foreground">Weight loss is scored against the 60-day peak.</span>
          </label>
          <div className="space-y-2">
            <span className="block text-xs font-medium text-muted-foreground">Hard stops (euthanasia criteria)</span>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={moribund} onChange={(e) => setMoribund(e.target.checked)} className="size-4" />
              Moribund / unresponsive
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={cannotReach} onChange={(e) => setCannotReach(e.target.checked)} className="size-4" />
              Cannot reach food or water
            </label>
          </div>
        </div>

        <WeightConfirm
          doubt={weightDoubt}
          confirmed={confirmWeight}
          onConfirmedChange={(v) => {
            setConfirmWeight(v);
            setWeightError(null);
          }}
        />

        <label className="block">
          <span className="mb-1 block text-xs font-medium text-muted-foreground">Notes</span>
          <textarea value={notes} maxLength={VET_LIMITS.longText} onChange={(e) => setNotes(e.target.value)} rows={2} className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm" />
        </label>

        <div className="flex items-center justify-between rounded-lg bg-muted/40 px-3 py-2 text-xs">
          <span className="text-muted-foreground">Observed subtotal (weight scored on save)</span>
          <span className="font-mono text-base font-semibold text-foreground">{observed}</span>
        </div>
        {(moribund || cannotReach) && (
          <p className="flex items-center gap-1.5 text-xs font-medium text-rose-600">
            <AlertTriangle className="size-3.5" /> A hard stop is critical whatever the total — the vets will be alerted.
          </p>
        )}

        <FormError error={save.error} />
        <DialogButtons onCancel={onClose} confirmLabel="Record score" pending={save.isPending} destructive={moribund || cannotReach} />
      </form>
    </Modal>
  );
}
