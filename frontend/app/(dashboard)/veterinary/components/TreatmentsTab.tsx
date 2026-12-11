"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Ban, Check, ChevronDown, Loader2, Minus, Pill, Plus, X } from "lucide-react";

import {
  DEFAULT_DOSE_TIMES,
  DOSE_STATUS_LABELS,
  FREQUENCY_LABELS,
  PLAN_STATUS_LABELS,
  ROUTE_LABELS,
  VET_LIMITS,
  decimalPlaces,
  createPlan,
  discontinuePlan,
  fetchMedicineOptions,
  fetchPlanDoses,
  fetchPlans,
  formatDoseLine,
  recordDose,
  recordPrnDose,
  type Dose,
  type DoseStatus,
  type TreatmentFrequency,
  type TreatmentPlan,
  type TreatmentRoute,
  type VetCase,
} from "@/lib/veterinary";
import { clearField, fieldErrorsFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";

import { cn } from "@/lib/utils";

import { DialogButtons, DialogError, FieldError, FormError } from "./CaseDialogs";
import { EmptyHint, refreshTimeline, useVetDates } from "./ui";

const INPUT =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

const UNITS = ["mg/kg", "mg", "mL", "mL/kg", "µg/kg", "IU", "tablet", "drop"];

/** Calendar arithmetic on a date-only string, done in UTC so no time zone
 *  can shift it a day. */
function addDays(iso: string, days: number) {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** "0.5" → null; else the problem with a dose amount (mirrors the API). */
function doseProblem(value: string, label: string): string | null {
  if (!value) return null;
  const n = Number(value);
  if (!Number.isFinite(n)) return `${label} must be a number.`;
  if (n <= 0) return `${label} must be greater than zero.`;
  if (n > VET_LIMITS.maxDose) return `${label} is too large.`;
  if (decimalPlaces(value) > 4) return `${label} can have at most 4 decimal places.`;
  return null;
}

const MAX_COURSE_DAYS = 3650;

function PrescribeForm({ vetCase, onDone, onCancel }: { vetCase: VetCase; onDone: () => void; onCancel: () => void }) {
  const { today, formatDate } = useVetDates();
  const [animalId, setAnimalId] = useState(vetCase.animals.length === 1 ? vetCase.animals[0].id : "");
  const [drug, setDrug] = useState("");
  const [substanceId, setSubstanceId] = useState("");
  const [dose, setDose] = useState("");
  const [unit, setUnit] = useState("mg/kg");
  const [route, setRoute] = useState<TreatmentRoute>("po");
  const [frequency, setFrequency] = useState<TreatmentFrequency>("sid");
  const [times, setTimes] = useState<string[]>(DEFAULT_DOSE_TIMES.sid);
  const [intervalHours, setIntervalHours] = useState("8");
  const [start, setStart] = useState(today);
  const [days, setDays] = useState("5");
  const [instructions, setInstructions] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const clear = (...fields: string[]) => setErrors((e) => fields.reduce(clearField, e));
  const dirty = !!(drug || dose || instructions || substanceId);

  const { data: medicines = [] } = useQuery({
    queryKey: queryKeys.veterinary.medicines(""),
    queryFn: () => fetchMedicineOptions(),
    staleTime: 5 * 60_000,
  });

  const endDate =
    frequency === "once" ? start : days && Number(days) > 0 ? addDays(start, Number(days) - 1) : null;

  const save = useMutation({
    mutationFn: () =>
      createPlan(vetCase.id, {
        test_system_id: animalId,
        drug_name: drug.trim(),
        substance_id: substanceId || null,
        dose: dose || null,
        dose_unit: dose ? unit : null,
        route,
        frequency,
        interval_hours: frequency === "q_hours" ? Number(intervalHours) : null,
        dose_times: frequency === "prn" ? null : times,
        start_date: start,
        end_date: endDate,
        instructions: instructions.trim() || null,
      }),
    onSuccess: () => {
      toast("Treatment prescribed");
      onDone();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });
  const { guard, dialog } = useUnsavedChanges(dirty && !save.isPending && !save.isSuccess);

  function validate(): FieldErrors {
    const out: FieldErrors = {};
    if (!animalId) out.test_system_id = "Pick the animal.";
    if (!drug.trim()) out.drug_name = "Drug is required.";
    const doseErr = doseProblem(dose, "Dose");
    if (doseErr) out.dose = doseErr;
    if (!start) out.start_date = "Start date is required.";
    if (frequency === "q_hours") {
      const n = Number(intervalHours);
      if (!Number.isInteger(n) || n < 1 || n > 72) out.interval_hours = "Interval must be a whole number of hours, 1–72.";
    }
    if (frequency !== "once" && days) {
      const n = Number(days);
      if (!Number.isInteger(n) || n < 1 || n > MAX_COURSE_DAYS) out.end_date = `Course length must be a whole number of days, 1–${MAX_COURSE_DAYS}.`;
    }
    if (frequency !== "prn" && times.some((t) => !t)) out.dose_times = "Fill in every dose time.";
    return out;
  }

  function chooseFrequency(f: TreatmentFrequency) {
    setFrequency(f);
    setTimes(DEFAULT_DOSE_TIMES[f]);
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        const found = validate();
        setErrors(found);
        if (Object.keys(found).length) return;
        save.mutate();
      }}
      className="space-y-4 rounded-xl border border-primary/30 bg-primary/[0.02] p-4"
    >
      <p className="text-sm font-semibold text-foreground">Prescribe treatment</p>
      <div className="grid gap-3 sm:grid-cols-2">
        {vetCase.animals.length > 1 && (
          <label className="block sm:col-span-2">
            <span className="mb-1 block text-xs font-medium text-muted-foreground">Animal *</span>
            <SearchableSelect
              value={animalId}
              onChange={(v) => {
                setAnimalId(v);
                clear("test_system_id");
              }}
              options={vetCase.animals.map((a) => ({ value: a.id, label: a.name }))}
              placeholder="Which animal?"
            />
            <FieldError message={errors.test_system_id} />
          </label>
        )}
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-muted-foreground">Drug *</span>
          <input value={drug} maxLength={VET_LIMITS.drugName} onChange={(e) => { setDrug(e.target.value); setSubstanceId(""); clear("drug_name"); }} className={INPUT} placeholder="e.g. Meloxicam" />
          <FieldError message={errors.drug_name} />
        </label>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-muted-foreground">From pharmacy stock</span>
          <SearchableSelect
            value={substanceId}
            onChange={(id) => {
              setSubstanceId(id);
              const m = medicines.find((x) => x.id === id);
              if (m) setDrug(m.name);
            }}
            options={[{ value: "", label: "—" }, ...medicines.map((m) => ({ value: m.id, label: `${m.name} · ${m.number}` }))]}
            placeholder={medicines.length ? "Pick a veterinary medicine" : "No veterinary medicines registered"}
          />
        </label>
        <div className="grid grid-cols-[1fr_120px] gap-2">
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-muted-foreground">Dose</span>
            <input type="number" min={0.0001} max={VET_LIMITS.maxDose} step="0.0001" value={dose} onChange={(e) => { setDose(e.target.value); clear("dose"); }} className={INPUT} />
            <FieldError message={errors.dose} />
          </label>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-muted-foreground">Unit</span>
            <SearchableSelect
              value={unit}
              onChange={(u) => {
                setUnit(u || "mg/kg");
                clear("dose_unit");
              }}
              options={UNITS.map((u) => ({ value: u, label: u }))}
            />
            <FieldError message={errors.dose_unit} />
          </label>
        </div>
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-muted-foreground">Route</span>
          <SearchableSelect
            value={route}
            onChange={(v) => setRoute((v || "po") as TreatmentRoute)}
            options={(Object.keys(ROUTE_LABELS) as TreatmentRoute[]).map((r) => ({ value: r, label: ROUTE_LABELS[r] }))}
          />
        </label>
      </div>

      <div>
        <span className="mb-1.5 block text-xs font-medium text-muted-foreground">Frequency</span>
        <div className="flex flex-wrap gap-1.5">
          {(Object.keys(FREQUENCY_LABELS) as TreatmentFrequency[]).map((f) => (
            <button
              type="button"
              key={f}
              onClick={() => chooseFrequency(f)}
              className={cn(
                "rounded-full border px-3 py-1 text-xs font-medium transition-colors",
                frequency === f ? "border-primary bg-primary text-primary-foreground" : "border-border text-muted-foreground hover:bg-muted/40",
              )}
            >
              {FREQUENCY_LABELS[f]}
            </button>
          ))}
        </div>
      </div>

      {frequency !== "prn" && (
        <div className="flex flex-wrap items-end gap-3">
          {frequency === "q_hours" ? (
            <>
              <label className="block w-28">
                <span className="mb-1 block text-xs font-medium text-muted-foreground">Every (h)</span>
                <input type="number" min={1} max={72} step={1} value={intervalHours} onChange={(e) => { setIntervalHours(e.target.value); clear("interval_hours"); }} className={INPUT} />
                <FieldError message={errors.interval_hours} />
              </label>
              <label className="block w-32">
                <span className="mb-1 block text-xs font-medium text-muted-foreground">First dose</span>
                <input type="time" value={times[0] ?? "08:00"} onChange={(e) => setTimes([e.target.value])} className={INPUT} />
              </label>
            </>
          ) : (
            times.map((t, i) => (
              <label key={i} className="block w-28">
                <span className="mb-1 block text-xs font-medium text-muted-foreground">Dose {i + 1}</span>
                <input
                  type="time"
                  value={t}
                  onChange={(e) => setTimes((prev) => prev.map((p, j) => (j === i ? e.target.value : p)))}
                  className={INPUT}
                />
              </label>
            ))
          )}
          <FieldError message={errors.dose_times} />
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-3">
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-muted-foreground">Start</span>
          <input type="date" value={start} onChange={(e) => { setStart(e.target.value); clear("start_date", "end_date"); }} className={INPUT} />
          <FieldError message={errors.start_date} />
        </label>
        {frequency !== "once" && (
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-muted-foreground">For (days) — blank = until stopped</span>
            <input type="number" min={1} max={MAX_COURSE_DAYS} step={1} value={days} onChange={(e) => { setDays(e.target.value); clear("end_date"); }} className={INPUT} />
            <FieldError message={errors.end_date} />
          </label>
        )}
        <div className="flex items-end pb-2 text-xs text-muted-foreground">
          {endDate ? `Last day ${formatDate(endDate)}` : "Runs until discontinued"}
        </div>
      </div>

      <label className="block">
        <span className="mb-1 block text-xs font-medium text-muted-foreground">Instructions</span>
        <textarea value={instructions} maxLength={VET_LIMITS.longText} onChange={(e) => { setInstructions(e.target.value); clear("instructions"); }} rows={2} className={INPUT} placeholder="With food, monitor injection site…" />
        <FieldError message={errors.instructions} />
      </label>

      <p className="text-[11px] text-muted-foreground">
        Also written to the animal&apos;s treatment history. If it is on a study, the Study Director is told.
      </p>
      <FormError error={save.error} />
      <div className="flex justify-end gap-2">
        <button type="button" onClick={() => guard(onCancel)} className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50">
          Cancel
        </button>
        <button
          type="submit"
          disabled={save.isPending}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
        >
          {save.isPending && <Loader2 className="size-3.5 animate-spin" />}
          Prescribe
        </button>
      </div>
      {dialog}
    </form>
  );
}

const DOSE_STYLE: Record<DoseStatus, string> = {
  due: "border-border bg-card text-muted-foreground",
  given: "border-emerald-500 bg-emerald-500 text-white",
  missed: "border-rose-500 bg-rose-500/10 text-rose-600",
  skipped: "border-amber-500 bg-amber-500/10 text-amber-600",
  refused: "border-amber-500 bg-amber-500/10 text-amber-600",
};

/** The plan's MAR as a strip of dose chips, oldest first. */
export function DoseStrip({ doses, onPick }: { doses: Dose[]; onPick: (d: Dose) => void }) {
  const { formatDate, formatDateTime, formatClock } = useVetDates();
  if (doses.length === 0) return <p className="text-xs text-muted-foreground">No scheduled doses yet.</p>;
  return (
    <div className="flex flex-wrap gap-1.5">
      {doses.map((d) => (
        <button
          type="button"
          key={d.id}
          onClick={() => onPick(d)}
          title={`${formatDateTime(d.due_at)} · ${DOSE_STATUS_LABELS[d.status]}${d.given_by ? ` by ${d.given_by.name}` : ""}${d.note ? ` — ${d.note}` : ""}`}
          className={cn(
            "flex h-9 min-w-14 flex-col items-center justify-center rounded-md border px-1.5 text-[10px] leading-tight",
            DOSE_STYLE[d.status],
            d.is_overdue && "border-rose-500 ring-1 ring-rose-500/40",
          )}
        >
          <span className="font-mono">{formatClock(d.due_at)}</span>
          <span>{formatDate(d.due_at)}</span>
        </button>
      ))}
    </div>
  );
}

/** One-tap given / not-given, shared by the case and the treatment board. */
export function RecordDoseDialog({
  dose,
  label,
  onClose,
  onDone,
}: {
  dose: Pick<Dose, "id" | "status" | "due_at"> & { default_dose?: string | null; unit?: string | null };
  label: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const [note, setNote] = useState("");
  const [actual, setActual] = useState(dose.default_dose ?? "");
  const [notGiven, setNotGiven] = useState<"skipped" | "refused" | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const { formatDateTime } = useVetDates();
  const record = useMutation({
    mutationFn: (status: DoseStatus) =>
      recordDose(dose.id, { status, actual_dose: status === "given" ? actual || null : null, note: note.trim() || null }),
    onSuccess: (_d, status) => {
      toast(status === "due" ? "Dose record undone" : `Recorded as ${DOSE_STATUS_LABELS[status].toLowerCase()}`);
      onDone();
      onClose();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });
  const give = () => {
    const problem = doseProblem(actual, "Amount given");
    if (problem) return setErrors({ actual_dose: problem });
    record.mutate("given");
  };
  const recorded = dose.status !== "due" && dose.status !== "missed";
  return (
    <Modal open onClose={onClose} title={label}>
      <div className="space-y-4">
        <p className="text-xs text-muted-foreground">Due {formatDateTime(dose.due_at)}</p>
        {recorded ? (
          <>
            <p className="text-sm">
              Recorded as <strong>{DOSE_STATUS_LABELS[dose.status]}</strong>. You can undo your own entry within an hour;
              the undo is logged on the case.
            </p>
            <FormError error={record.error} />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={onClose} className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium">Close</button>
              <button
                type="button"
                onClick={() => record.mutate("due")}
                className="rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5"
              >
                Undo
              </button>
            </div>
          </>
        ) : notGiven ? (
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              record.mutate(notGiven);
            }}
          >
            <label className="block">
              <span className="mb-1 block text-xs font-medium text-muted-foreground">Why was it not given? *</span>
              <textarea autoFocus value={note} maxLength={VET_LIMITS.note} onChange={(e) => { setNote(e.target.value); setErrors((x) => clearField(x, "note")); }} rows={3} className={INPUT} />
              <FieldError message={errors.note} />
            </label>
            <FormError error={record.error} />
            <DialogButtons
              onCancel={() => setNotGiven(null)}
              confirmLabel={`Mark ${DOSE_STATUS_LABELS[notGiven].toLowerCase()}`}
              pending={record.isPending}
              disabled={!note.trim()}
            />
            {!note.trim() && <p className="text-right text-[11px] text-muted-foreground">Say why to continue.</p>}
          </form>
        ) : (
          <>
            <label className="block">
              <span className="mb-1 block text-xs font-medium text-muted-foreground">Amount given {dose.unit ? `(${dose.unit})` : ""}</span>
              <input type="number" min={0.0001} max={VET_LIMITS.maxDose} step="0.0001" value={actual} onChange={(e) => { setActual(e.target.value); setErrors((x) => clearField(x, "actual_dose")); }} className={INPUT} />
              <FieldError message={errors.actual_dose} />
            </label>
            <label className="block">
              <span className="mb-1 block text-xs font-medium text-muted-foreground">Note</span>
              <input value={note} maxLength={VET_LIMITS.note} onChange={(e) => setNote(e.target.value)} className={INPUT} placeholder="Optional" />
              <FieldError message={errors.note} />
            </label>
            <FormError error={record.error} />
            <div className="grid grid-cols-3 gap-2">
              <button
                type="button"
                onClick={give}
                disabled={record.isPending}
                className="col-span-3 flex items-center justify-center gap-1.5 rounded-lg bg-emerald-600 py-3 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
              >
                {record.isPending ? <Loader2 className="size-4 animate-spin" /> : <Check className="size-4" />}
                Given
              </button>
              <button type="button" onClick={() => setNotGiven("refused")} className="col-span-1 flex items-center justify-center gap-1 rounded-lg border border-border py-2 text-xs font-medium hover:bg-muted/50">
                <X className="size-3.5" /> Refused
              </button>
              <button type="button" onClick={() => setNotGiven("skipped")} className="col-span-1 flex items-center justify-center gap-1 rounded-lg border border-border py-2 text-xs font-medium hover:bg-muted/50">
                <Minus className="size-3.5" /> Skipped
              </button>
              <button type="button" onClick={onClose} className="col-span-1 rounded-lg border border-border py-2 text-xs font-medium hover:bg-muted/50">
                Cancel
              </button>
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}

function PlanCard({ plan, caseOpen, onChanged }: { plan: TreatmentPlan; caseOpen: boolean; onChanged: () => void }) {
  const [expanded, setExpanded] = useState(plan.status === "active");
  const [picked, setPicked] = useState<Dose | null>(null);
  const [stopOpen, setStopOpen] = useState(false);
  const [reason, setReason] = useState("");
  const doseKey = queryKeys.veterinary.planDoses(plan.id);
  const { data: doses = [] } = useQuery({ queryKey: doseKey, queryFn: () => fetchPlanDoses(plan.id), enabled: expanded });
  const qc = useQueryClient();
  const refresh = () => {
    qc.invalidateQueries({ queryKey: doseKey });
    onChanged();
  };
  const { formatDate } = useVetDates();
  const stop = useMutation({
    mutationFn: () => discontinuePlan(plan.id, reason.trim()),
    onSuccess: () => {
      setStopOpen(false);
      toast("Treatment discontinued");
      refresh();
    },
  });
  const prn = useMutation({
    mutationFn: () => recordPrnDose(plan.id, {}),
    onSuccess: () => {
      toast("Dose recorded");
      refresh();
    },
  });
  const decided = plan.doses_given + plan.doses_missed;
  const pct = plan.doses_total ? Math.round((plan.doses_given / plan.doses_total) * 100) : 0;

  return (
    <article className={cn("rounded-xl border bg-card", plan.status === "active" ? "border-border" : "border-dashed border-border opacity-80")}>
      <button type="button" onClick={() => setExpanded((e) => !e)} className="flex w-full items-start gap-3 p-4 text-left">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-violet-500/10 text-violet-600 dark:text-violet-300">
          <Pill className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-foreground">{formatDoseLine(plan)}</p>
          <p className="text-xs text-muted-foreground">
            {plan.animal.name} · {FREQUENCY_LABELS[plan.frequency]}
            {plan.frequency === "q_hours" && ` (${plan.interval_hours} h)`} · {formatDate(plan.start_date)}
            {plan.end_date ? ` → ${formatDate(plan.end_date)}` : " → until stopped"}
          </p>
          {plan.frequency !== "prn" && plan.doses_total > 0 && (
            <div className="mt-2 flex items-center gap-2">
              <div className="h-1.5 w-40 rounded-full bg-muted">
                <div className="h-1.5 rounded-full bg-emerald-500" style={{ width: `${pct}%` }} />
              </div>
              <span className="text-[11px] text-muted-foreground">
                {plan.doses_given}/{plan.doses_total} given
                {plan.doses_missed > 0 && <span className="ml-1 font-medium text-rose-600">· {plan.doses_missed} missed</span>}
                {decided === 0 && " · none due yet"}
              </span>
            </div>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <span
            className={cn(
              "rounded-full px-2 py-0.5 text-[11px] font-medium",
              plan.status === "active" && "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
              plan.status === "completed" && "bg-muted text-muted-foreground",
              plan.status === "discontinued" && "bg-rose-500/10 text-rose-700 dark:text-rose-300",
            )}
          >
            {PLAN_STATUS_LABELS[plan.status]}
          </span>
          <ChevronDown className={cn("size-4 text-muted-foreground transition-transform", expanded && "rotate-180")} />
        </div>
      </button>
      {expanded && (
        <div className="space-y-3 border-t border-border px-4 py-3">
          {plan.instructions && <p className="text-xs text-foreground"><span className="text-muted-foreground">Instructions:</span> {plan.instructions}</p>}
          {plan.discontinued_reason && <p className="text-xs text-rose-600">Stopped: {plan.discontinued_reason}</p>}
          <DoseStrip doses={doses} onPick={setPicked} />
          {prn.error && <DialogError error={prn.error} />}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-[11px] text-muted-foreground">Prescribed by {plan.prescribed_by?.name ?? "—"}</p>
            {plan.status === "active" && (
              <div className="flex gap-2">
                {plan.frequency === "prn" && (
                  <PermissionGate appId="veterinary" action="record">
                    <button
                      type="button"
                      onClick={() => prn.mutate()}
                      disabled={prn.isPending}
                      className="flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
                    >
                      <Check className="size-3.5" /> Record dose given now
                    </button>
                  </PermissionGate>
                )}
                {caseOpen && (
                  <PermissionGate appId="veterinary" action="treat">
                    <button
                      type="button"
                      onClick={() => {
                        setReason("");
                        stop.reset();
                        setStopOpen(true);
                      }}
                      className="flex items-center gap-1 rounded-lg border border-border px-2.5 py-1 text-xs font-medium text-muted-foreground hover:bg-muted/50"
                    >
                      <Ban className="size-3.5" /> Discontinue
                    </button>
                  </PermissionGate>
                )}
              </div>
            )}
          </div>
        </div>
      )}
      {picked && (
        <RecordDoseDialog
          dose={{ ...picked, default_dose: plan.dose, unit: plan.dose_unit }}
          label={`${plan.drug_name} — ${plan.animal.name}`}
          onClose={() => setPicked(null)}
          onDone={refresh}
        />
      )}
      <Modal open={stopOpen} onClose={() => setStopOpen(false)} title={`Discontinue ${plan.drug_name}?`}>
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (reason.trim()) stop.mutate();
          }}
        >
          <p className="text-xs text-muted-foreground">Remaining scheduled doses are removed. Given doses stay on the record.</p>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-muted-foreground">Reason *</span>
            <textarea autoFocus value={reason} maxLength={VET_LIMITS.reason} onChange={(e) => setReason(e.target.value)} rows={3} className={INPUT} placeholder="Course complete early, adverse reaction…" />
          </label>
          <DialogError error={stop.error} />
          <DialogButtons onCancel={() => setStopOpen(false)} confirmLabel="Discontinue" pending={stop.isPending} disabled={!reason.trim()} destructive />
        </form>
      </Modal>
    </article>
  );
}

export function TreatmentsTab({ vetCase }: { vetCase: VetCase }) {
  const qc = useQueryClient();
  const [prescribing, setPrescribing] = useState(false);
  const key = queryKeys.veterinary.cases.plans(vetCase.id);
  const { data: plans = [], isLoading } = useQuery({ queryKey: key, queryFn: () => fetchPlans(vetCase.id) });
  const caseOpen = vetCase.state !== "completed" && vetCase.state !== "cancelled";
  const refresh = () => {
    qc.invalidateQueries({ queryKey: key });
    qc.invalidateQueries({ queryKey: ["veterinary", "doses"] });
    // Active treatments and the delete blocker live on the case itself.
    qc.invalidateQueries({ queryKey: queryKeys.veterinary.cases.detail(vetCase.id) });
    refreshTimeline("veterinary_case", vetCase.id);
  };

  return (
    <div className="space-y-3">
      {prescribing ? (
        <PrescribeForm
          vetCase={vetCase}
          onCancel={() => setPrescribing(false)}
          onDone={() => {
            setPrescribing(false);
            refresh();
          }}
        />
      ) : (
        caseOpen && (
          <PermissionGate appId="veterinary" action="treat">
            <button
              type="button"
              onClick={() => setPrescribing(true)}
              className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-dashed border-border py-3 text-sm font-medium text-muted-foreground hover:border-primary/50 hover:text-primary"
            >
              <Plus className="size-4" /> Prescribe treatment
            </button>
          </PermissionGate>
        )
      )}
      {isLoading ? (
        <div className="h-20 animate-pulse rounded-xl bg-muted/40" />
      ) : plans.length === 0 ? (
        <EmptyHint icon={Pill} title="No treatments prescribed" hint="Each prescription builds a dose schedule that shows on the treatment board." />
      ) : (
        plans.map((p) => <PlanCard key={p.id} plan={p} caseOpen={caseOpen} onChanged={refresh} />)
      )}
    </div>
  );
}
