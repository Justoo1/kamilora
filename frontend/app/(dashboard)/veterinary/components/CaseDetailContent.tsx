"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import {
  AlertCircle,
  Ban,
  CalendarClock,
  Check,
  CheckCircle2,
  ChevronRight,
  HeartPulse,
  Loader2,
  Pencil,
  Play,
  RotateCcw,
  Send,
  Trash2,
  UserCheck,
} from "lucide-react";

import {
  CASE_PAGER_SCOPE,
  OUTCOME_LABELS,
  PRIORITY_LABELS,
  PRIORITY_ORDER,
  SOURCE_LABELS,
  fetchAnimalSummary,
  fetchCareTypes,
  fetchCase,
  fetchCasePagerPage,
  fetchEndpointScores,
  fetchSettings,
  fetchVetOptions,
  takeCase,
  transitionCase,
  updateCase,
  deleteCase,
  decimalPlaces,
  isClosedCase,
  VET_LIMITS,
  type CasePriority,
  type CaseState,
  type VetCase,
} from "@/lib/veterinary";
import { clearField, fieldErrorsFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { ErpSelect, TabRow } from "@/components/erp";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SearchableSelect } from "@/components/shared/SearchableSelect";

import { cn } from "@/lib/utils";

import { CompleteCaseDialog, FieldError, FormError, ReasonDialog } from "./CaseDialogs";
import { EndpointScoreDialog } from "./EndpointScoreDialog";
import { AnimalRecords, recordPathForCareType } from "./AnimalRecords";
import { ExamNotesTab } from "./ExamNotesTab";
import { TreatmentsTab } from "./TreatmentsTab";
import {
  AnimalCard,
  CareTypeChip,
  EndpointBadge,
  EmptyHint,
  OverdueBadge,
  PriorityBadge,
  SectionCard,
  StateBadge,
  messageFor,
  refreshTimeline,
  timeAgo,
  useVetDates,
} from "./ui";

const INPUT =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

type Tab = "overview" | "notes" | "treatments" | "endpoints" | "records";

const STEPS: { state: CaseState; label: string }[] = [
  { state: "draft", label: "Draft" },
  { state: "submitted", label: "Submitted" },
  { state: "in_progress", label: "In progress" },
  { state: "completed", label: "Completed" },
];

function Stepper({ vetCase }: { vetCase: VetCase }) {
  const { formatDateTime } = useVetDates();
  if (vetCase.state === "cancelled") {
    return (
      <div className="flex items-center gap-2 border-b border-border bg-muted/40 px-6 py-2 text-xs text-muted-foreground">
        <Ban className="size-3.5" /> This case was cancelled.
      </div>
    );
  }
  const current = STEPS.findIndex((s) => s.state === vetCase.state);
  const stamps: Record<string, string | null> = {
    draft: vetCase.created_at,
    submitted: vetCase.submitted_at,
    in_progress: vetCase.started_at,
    completed: vetCase.completed_at,
  };
  return (
    <ol className="flex items-center gap-1 overflow-x-auto border-b border-border bg-card px-6 py-2.5">
      {STEPS.map((s, i) => {
        const done = i < current || vetCase.state === "completed";
        const active = i === current;
        return (
          <li key={s.state} className="flex items-center gap-1">
            <div
              className={cn(
                "flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium",
                active && vetCase.state !== "completed" && "bg-primary text-primary-foreground",
                done && "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
                !done && !active && "text-muted-foreground",
              )}
            >
              {done ? <Check className="size-3" /> : <span className="font-mono">{i + 1}</span>}
              {s.label}
              {stamps[s.state] && (done || active) && (
                <span className="font-normal opacity-75">· {formatDateTime(stamps[s.state])}</span>
              )}
            </div>
            {i < STEPS.length - 1 && <ChevronRight className="size-3.5 text-muted-foreground/50" />}
          </li>
        );
      })}
    </ol>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 py-2 text-sm">
      <span className="shrink-0 text-xs text-muted-foreground">{label}</span>
      <span className="min-w-0 text-right text-foreground">{children}</span>
    </div>
  );
}

function OverviewTab({ vetCase, onSaved }: { vetCase: VetCase; onSaved: (c: VetCase) => void }) {
  const perms = useAppPermissions("veterinary");
  const { formatDate, formatDateTime } = useVetDates();
  const [editing, setEditing] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [draft, setDraft] = useState({
    title: vetCase.title ?? "",
    description: vetCase.description,
    priority: vetCase.priority,
    care_type_id: vetCase.care_type.id,
    scheduled_at: vetCase.scheduled_at ? vetCase.scheduled_at.slice(0, 16) : "",
    expected_duration_hours: vetCase.expected_duration_hours ?? "",
  });
  const [progress, setProgress] = useState(vetCase.progress_notes ?? "");
  const [diagnosis, setDiagnosis] = useState(vetCase.diagnosis ?? "");
  const { data: careTypes = [] } = useQuery({
    queryKey: queryKeys.veterinary.careTypes(),
    queryFn: () => fetchCareTypes(),
    staleTime: 5 * 60_000,
    enabled: editing,
  });

  const save = useMutation({
    mutationFn: (payload: Parameters<typeof updateCase>[1]) => updateCase(vetCase.id, payload),
    onSuccess: (c) => {
      setErrors({});
      toast("Saved");
      onSaved(c);
      setEditing(false);
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const initialDraft = {
    title: vetCase.title ?? "",
    description: vetCase.description,
    priority: vetCase.priority,
    care_type_id: vetCase.care_type.id,
    scheduled_at: vetCase.scheduled_at ? vetCase.scheduled_at.slice(0, 16) : "",
    expected_duration_hours: vetCase.expected_duration_hours ?? "",
  };
  const draftDirty = editing && (Object.keys(initialDraft) as (keyof typeof initialDraft)[]).some((k) => draft[k] !== initialDraft[k]);
  const clinicalDirty = progress !== (vetCase.progress_notes ?? "") || diagnosis !== (vetCase.diagnosis ?? "");
  // Leaving with an unsaved edit asks first (CB-22).
  const { guard, dialog } = useUnsavedChanges((draftDirty || clinicalDirty) && !save.isPending);
  const set = (patch: Partial<typeof draft>) => {
    setDraft({ ...draft, ...patch });
    let next = errors;
    for (const k of Object.keys(patch)) next = clearField(next, k);
    setErrors(next);
  };
  const cancelEdit = () =>
    guard(() => {
      setDraft(initialDraft);
      setErrors({});
      setEditing(false);
    });

  function validateDraft(): FieldErrors {
    const out: FieldErrors = {};
    if (!draft.description.trim()) out.description = "Description is required.";
    if (!draft.care_type_id) out.care_type_id = "Care type is required.";
    const hours = draft.expected_duration_hours;
    if (hours !== "") {
      const n = Number(hours);
      if (!Number.isFinite(n)) out.expected_duration_hours = "Expected duration must be a number.";
      else if (n < 0) out.expected_duration_hours = "Expected duration can't be negative.";
      else if (n > VET_LIMITS.maxHours) out.expected_duration_hours = `Expected duration must be ${VET_LIMITS.maxHours} or less.`;
      else if (decimalPlaces(hours) > 2) out.expected_duration_hours = "Expected duration can have at most 2 decimal places.";
    }
    return out;
  }

  return (
    <div className="space-y-4">
      <SectionCard
        title="Request"
        action={
          vetCase.can_edit &&
          !editing && (
            <button type="button" onClick={() => { setErrors({}); setEditing(true); }} className="flex items-center gap-1 text-xs text-primary hover:underline">
              <Pencil className="size-3" /> Edit
            </button>
          )
        }
        bodyClassName="py-4"
      >
        {editing ? (
          <form
            className="space-y-3"
            onKeyDown={(e) => {
              if (e.key === "Escape" && !e.defaultPrevented) cancelEdit();
            }}
            onSubmit={(e) => {
              e.preventDefault();
              const found = validateDraft();
              setErrors(found);
              if (Object.keys(found).length) return;
              save.mutate({
                title: draft.title.trim() || null,
                description: draft.description.trim(),
                priority: draft.priority,
                care_type_id: draft.care_type_id,
                scheduled_at: draft.scheduled_at ? new Date(draft.scheduled_at).toISOString() : null,
                expected_duration_hours: draft.expected_duration_hours || null,
              });
            }}
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block sm:col-span-2">
                <span className="mb-1 block text-xs text-muted-foreground">Summary</span>
                <input value={draft.title} maxLength={VET_LIMITS.caseTitle} onChange={(e) => set({ title: e.target.value })} className={INPUT} />
                <FieldError message={errors.title} />
              </label>
              <label className="block">
                <span className="mb-1 block text-xs text-muted-foreground">Care type</span>
                <SearchableSelect
                  value={draft.care_type_id}
                  onChange={(v) => v && set({ care_type_id: v })}
                  options={careTypes.map((c) => ({ value: c.id, label: c.name }))}
                />
                <FieldError message={errors.care_type_id} />
              </label>
              <label className="block">
                <span className="mb-1 block text-xs text-muted-foreground">Priority</span>
                <ErpSelect value={draft.priority} onChange={(e) => set({ priority: e.target.value as CasePriority })}>
                  {PRIORITY_ORDER.map((p) => <option key={p} value={p}>{PRIORITY_LABELS[p]}</option>)}
                </ErpSelect>
              </label>
              <label className="block">
                <span className="mb-1 block text-xs text-muted-foreground">Scheduled for</span>
                <input type="datetime-local" value={draft.scheduled_at} onChange={(e) => set({ scheduled_at: e.target.value })} className={INPUT} />
                <FieldError message={errors.scheduled_at} />
              </label>
              <label className="block">
                <span className="mb-1 block text-xs text-muted-foreground">Expected duration (h)</span>
                <input
                  type="number"
                  min={0}
                  max={VET_LIMITS.maxHours}
                  step="0.01"
                  value={draft.expected_duration_hours}
                  onChange={(e) => set({ expected_duration_hours: e.target.value })}
                  className={INPUT}
                />
                <FieldError message={errors.expected_duration_hours} />
              </label>
              <label className="block sm:col-span-2">
                <span className="mb-1 block text-xs text-muted-foreground">Description *</span>
                <textarea rows={4} value={draft.description} maxLength={VET_LIMITS.longText} onChange={(e) => set({ description: e.target.value })} className={INPUT} />
                <FieldError message={errors.description} />
              </label>
            </div>
            <FormError error={save.error} />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={cancelEdit} className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium">Cancel</button>
              <button
                type="submit"
                disabled={save.isPending || !draftDirty}
                title={!draftDirty ? "Nothing has changed yet" : undefined}
                className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60"
              >
                {save.isPending && <Loader2 className="size-3.5 animate-spin" />} Save
              </button>
            </div>
          </form>
        ) : (
          <div className="space-y-2">
            {vetCase.title && <p className="text-sm font-semibold text-foreground">{vetCase.title}</p>}
            <p className="whitespace-pre-wrap text-sm text-foreground">{vetCase.description}</p>
            <p className="text-[11px] text-muted-foreground">
              {SOURCE_LABELS[vetCase.source]} · requested {formatDate(vetCase.request_date)} by {vetCase.requested_by?.name ?? "—"}
            </p>
          </div>
        )}
      </SectionCard>

      {vetCase.state === "completed" && (
        <SectionCard title="Outcome" bodyClassName="py-4 space-y-2">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="size-4 text-emerald-600" />
            <span className="text-sm font-semibold text-foreground">{vetCase.outcome ? OUTCOME_LABELS[vetCase.outcome] : "Completed"}</span>
            <span className="text-xs text-muted-foreground">
              by {vetCase.completed_by?.name ?? "—"} · {formatDateTime(vetCase.completed_at)}
            </span>
          </div>
          {vetCase.diagnosis && <p className="text-sm"><span className="text-muted-foreground">Diagnosis:</span> {vetCase.diagnosis}</p>}
          {vetCase.completion_notes && <p className="whitespace-pre-wrap text-sm text-foreground">{vetCase.completion_notes}</p>}
        </SectionCard>
      )}

      {vetCase.state !== "completed" && (
        <SectionCard title="Progress" bodyClassName="py-4 space-y-3">
          <label className="block">
            <span className="mb-1 block text-xs text-muted-foreground">Progress notes</span>
            <textarea
              rows={3}
              value={progress}
              maxLength={VET_LIMITS.longText}
              onChange={(e) => {
                setProgress(e.target.value);
                setErrors(clearField(errors, "progress_notes"));
              }}
              disabled={!vetCase.can_edit}
              className={INPUT}
              placeholder="Updates as the case moves — the timeline below records every change."
            />
            <FieldError message={errors.progress_notes} />
          </label>
          {perms.has("treat") && (
            <label className="block">
              <span className="mb-1 block text-xs text-muted-foreground">Working diagnosis</span>
              <input
                value={diagnosis}
                maxLength={VET_LIMITS.longText}
                onChange={(e) => {
                  setDiagnosis(e.target.value);
                  setErrors(clearField(errors, "diagnosis"));
                }}
                disabled={!vetCase.can_edit}
                className={INPUT}
              />
              <FieldError message={errors.diagnosis} />
            </label>
          )}
          {clinicalDirty && (
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() =>
                  guard(() => {
                    setProgress(vetCase.progress_notes ?? "");
                    setDiagnosis(vetCase.diagnosis ?? "");
                    setErrors({});
                  })
                }
                className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium"
              >
                Discard
              </button>
              <button
                type="button"
                disabled={save.isPending}
                onClick={() =>
                  save.mutate({
                    progress_notes: progress.trim() || null,
                    ...(perms.has("treat") ? { diagnosis: diagnosis.trim() || null } : {}),
                  })
                }
                className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60"
              >
                Save
              </button>
            </div>
          )}
        </SectionCard>
      )}
      {dialog}
    </div>
  );
}

/**
 * The colony records this case's work produces: a vaccination, a physical
 * exam, a blood draw. Entered here, they are the animal's own records (read
 * on its page in Test System Management) and are linked to this case.
 */
function RecordsPanel({ vetCase }: { vetCase: VetCase }) {
  const [animalId, setAnimalId] = useState(vetCase.animals[0]?.id ?? "");
  const closed = !["draft", "submitted", "in_progress"].includes(vetCase.state);
  if (!animalId) return null;
  return (
    <div>
      {vetCase.animals.length > 1 && (
        <div className="mb-4 flex flex-wrap items-center gap-1.5">
          {vetCase.animals.map((animal) => (
            <button
              type="button"
              key={animal.id}
              onClick={() => setAnimalId(animal.id)}
              aria-pressed={animal.id === animalId}
              className={cn(
                "max-w-[14rem] truncate rounded-lg border px-3 py-1.5 text-xs font-medium",
                animal.id === animalId
                  ? "border-primary bg-primary/10 text-foreground"
                  : "border-border text-muted-foreground hover:bg-muted/40",
              )}
              title={animal.name}
            >
              {animal.name}
            </button>
          ))}
        </div>
      )}
      <AnimalRecords
        key={animalId}
        animalId={animalId}
        // A closed case takes nothing more; the animal's record stays open,
        // so what is added then is not filed under this case.
        caseId={closed ? undefined : vetCase.id}
        initialPath={recordPathForCareType(vetCase.care_type?.code)}
      />
    </div>
  );
}

function EndpointsTab({ vetCase }: { vetCase: VetCase }) {
  const qc = useQueryClient();
  const { formatDate, formatDateTime } = useVetDates();
  const [scoring, setScoring] = useState<{ id: string; name: string } | null>(null);
  const { data: settings } = useQuery({ queryKey: queryKeys.veterinary.settings(), queryFn: fetchSettings, staleTime: 5 * 60_000 });
  const results = useQueries({
    queries: vetCase.animals.map((a) => ({
      queryKey: queryKeys.veterinary.animals.scores(a.id),
      queryFn: () => fetchEndpointScores(a.id),
    })),
  });
  const open = vetCase.state !== "completed" && vetCase.state !== "cancelled";
  return (
    <div className="space-y-4">
      {vetCase.animals.map((animal, i) => {
        const scores = results[i]?.data ?? [];
        const latest = scores[scores.length - 1];
        return (
          <SectionCard
            key={animal.id}
            title={animal.name}
            action={
              <div className="flex items-center gap-2">
                {latest && <EndpointBadge level={latest.level} total={latest.total} />}
                {open && (
                  <PermissionGate appId="veterinary" action="record">
                    <button
                      type="button"
                      onClick={() => setScoring({ id: animal.id, name: animal.name })}
                      className="flex items-center gap-1 rounded-md bg-primary px-2 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90"
                    >
                      <HeartPulse className="size-3.5" /> Score now
                    </button>
                  </PermissionGate>
                )}
              </div>
            }
            bodyClassName="py-3"
          >
            {scores.length === 0 ? (
              <EmptyHint icon={HeartPulse} title="Not scored yet" hint="Score daily while an animal is unwell; a critical score alerts the vets." />
            ) : (
              <>
                <div className="h-44">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart
                      data={scores.map((s) => ({ at: formatDate(s.scored_at), total: s.total }))}
                      margin={{ top: 6, right: 8, left: -24, bottom: 0 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" vertical={false} className="stroke-border" />
                      <XAxis dataKey="at" tick={{ fontSize: 11 }} />
                      <YAxis allowDecimals={false} domain={[0, 18]} tick={{ fontSize: 11 }} />
                      <Tooltip contentStyle={{ fontSize: 12, borderRadius: 8, background: "var(--card)", border: "1px solid var(--border)" }} />
                      {settings && (
                        <>
                          <ReferenceLine y={settings.endpoint_warn_score} strokeDasharray="4 4" stroke="var(--chart-3)" label={{ value: "watch", fontSize: 10, position: "right" }} />
                          <ReferenceLine y={settings.endpoint_critical_score} strokeDasharray="4 4" stroke="var(--destructive)" label={{ value: "critical", fontSize: 10, position: "right" }} />
                        </>
                      )}
                      <Line type="monotone" dataKey="total" stroke="var(--primary)" strokeWidth={2} dot={{ r: 3 }} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
                <table className="mt-2 w-full text-xs">
                  <thead>
                    <tr className="text-left text-muted-foreground">
                      <th className="py-1.5 font-medium">When</th>
                      <th className="py-1.5 font-medium">App · Beh · Hyd · Resp · BC · Wt</th>
                      <th className="py-1.5 font-medium">Total</th>
                      <th className="py-1.5 font-medium">By</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {[...scores].reverse().slice(0, 8).map((s) => (
                      <tr key={s.id}>
                        <td className="py-1.5">{formatDateTime(s.scored_at)}</td>
                        <td className="py-1.5 font-mono">
                          {[s.appearance, s.behaviour, s.hydration, s.respiration, s.body_condition, s.weight_loss].join(" · ")}
                          {(s.moribund || s.cannot_reach_food_water) && <span className="ml-1.5 font-sans font-semibold text-rose-600">hard stop</span>}
                        </td>
                        <td className="py-1.5"><EndpointBadge level={s.level} total={s.total} /></td>
                        <td className="py-1.5 text-muted-foreground">{s.scored_by?.name ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
          </SectionCard>
        );
      })}
      {scoring && (
        <EndpointScoreDialog
          open
          animal={scoring}
          caseId={vetCase.id}
          onClose={() => setScoring(null)}
          onScored={() => {
            qc.invalidateQueries({ queryKey: queryKeys.veterinary.animals.scores(scoring.id) });
            qc.invalidateQueries({ queryKey: queryKeys.veterinary.animals.summary(scoring.id) });
            qc.invalidateQueries({ queryKey: queryKeys.veterinary.cases.detail(vetCase.id) });
            refreshTimeline("veterinary_case", vetCase.id);
          }}
        />
      )}
    </div>
  );
}

function CaseDetailInner({ id }: { id: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const perms = useAppPermissions("veterinary");
  const [tab, setTab] = useState<Tab>("overview");
  const [completeOpen, setCompleteOpen] = useState(false);
  const [confirm, setConfirm] = useState<"cancel" | "reset" | "delete" | null>(null);
  const { formatDate, formatDateTime } = useVetDates();

  const key = queryKeys.veterinary.cases.detail(id);
  const { data: vetCase, isLoading, error } = useQuery({
    queryKey: key,
    queryFn: () => fetchCase(id),
    staleTime: 0,
    // A deleted / unknown case shows "not found" at once, not after retries (CB-23).
    retry: (count, err) => !isNotFound(err) && count < 2,
  });
  const { data: vets = [] } = useQuery({
    queryKey: queryKeys.veterinary.vets(),
    queryFn: fetchVetOptions,
    staleTime: 5 * 60_000,
    enabled: perms.has("treat"),
  });
  const summaries = useQueries({
    queries: (vetCase?.animals ?? []).map((a) => ({
      queryKey: queryKeys.veterinary.animals.summary(a.id),
      queryFn: () => fetchAnimalSummary(a.id),
    })),
  });

  const apply = (c: VetCase) => {
    qc.setQueryData(key, c);
    qc.invalidateQueries({ queryKey: queryKeys.veterinary.cases.all() });
    qc.invalidateQueries({ queryKey: queryKeys.veterinary.dashboard() });
    refreshTimeline("veterinary_case", c.id);
  };

  const ACTION_DONE: Record<string, string> = {
    submit: "Case submitted",
    start: "Case started",
    take: "Case taken",
    cancel: "Case cancelled",
    reset: "Case reopened as draft",
  };
  const act = useMutation({
    mutationFn: ({ action, reason }: { action: "submit" | "start" | "cancel" | "reset" | "take"; reason?: string }) =>
      action === "take" ? takeCase(id) : transitionCase(id, { action, reason: reason ?? null }),
    onSuccess: (c, vars) => {
      setConfirm(null);
      toast(ACTION_DONE[vars.action] ?? "Saved");
      apply(c);
    },
  });
  const assign = useMutation({
    mutationFn: (userId: string | null) => updateCase(id, { assigned_to_id: userId }),
    onSuccess: (c) => {
      toast("Saved");
      apply(c);
    },
  });
  const del = useMutation({
    mutationFn: () => deleteCase(id),
    onSuccess: () => {
      toast("Case deleted");
      qc.removeQueries({ queryKey: key });
      qc.invalidateQueries({ queryKey: queryKeys.veterinary.cases.all() });
      router.push("/veterinary/cases");
    },
  });

  const tabs = useMemo(
    () => [
      { key: "overview" as Tab, label: "Overview" },
      { key: "notes" as Tab, label: "Clinical notes" },
      { key: "treatments" as Tab, label: "Treatments" },
      { key: "endpoints" as Tab, label: "Endpoint scores" },
      { key: "records" as Tab, label: "Records" },
    ],
    [],
  );

  if (isLoading) {
    return (
      <div className="space-y-3 p-6">
        <div className="h-6 w-60 animate-pulse rounded bg-muted" />
        <div className="h-40 animate-pulse rounded-xl bg-muted/40" />
      </div>
    );
  }
  if (isNotFound(error)) {
    return <RecordNotFound listHref="/veterinary/cases" listLabel="Cases" what="case" />;
  }
  if (error || !vetCase) {
    return (
      <div className="m-6 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        <AlertCircle className="size-4" /> {error ? messageFor(error) : "Case not found."}
      </div>
    );
  }

  const actions = vetCase.available_actions;
  const canAssign = perms.has("treat") && vetCase.can_edit;

  return (
    <div className="flex h-full flex-col">
      {/* Header */}
      <div className="flex shrink-0 flex-wrap items-start justify-between gap-3 border-b border-border bg-card/50 px-5 py-3.5">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">
            <Link href="/veterinary" className="hover:underline">Veterinary Care</Link> /{" "}
            <Link href="/veterinary/cases" className="hover:underline">Cases</Link>
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="font-mono text-base font-semibold text-foreground">{vetCase.number}</h1>
            <span className="text-sm text-foreground">{vetCase.animals.map((a) => a.name).join(", ")}</span>
            <CareTypeChip careType={vetCase.care_type} />
            <PriorityBadge priority={vetCase.priority} />
            <StateBadge state={vetCase.state} />
            {vetCase.is_overdue && <OverdueBadge />}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {actions.includes("submit") && (
            <button type="button" onClick={() => act.mutate({ action: "submit" })} disabled={act.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60">
              <Send className="size-3.5" /> Submit
            </button>
          )}
          {actions.includes("take") && (
            <button type="button" onClick={() => act.mutate({ action: "take" })} disabled={act.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60">
              <UserCheck className="size-3.5" /> Take &amp; start
            </button>
          )}
          {actions.includes("start") && (
            <button type="button" onClick={() => act.mutate({ action: "start" })} disabled={act.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60">
              <Play className="size-3.5" /> Start
            </button>
          )}
          {actions.includes("complete") && (
            <button type="button" onClick={() => setCompleteOpen(true)}
              className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700">
              <CheckCircle2 className="size-3.5" /> Complete
            </button>
          )}
          {actions.includes("cancel") && (
            <button type="button" onClick={() => setConfirm("cancel")}
              className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50">
              <Ban className="size-3.5" /> Cancel case
            </button>
          )}
          {actions.includes("reset") && (
            <button type="button" onClick={() => setConfirm("reset")}
              className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50">
              <RotateCcw className="size-3.5" /> Reset to draft
            </button>
          )}
          <PermissionGate appId="veterinary" action="delete">
            {/* Disabled, with the reason, once the case carries clinical record. */}
            <button
              type="button"
              onClick={() => setConfirm("delete")}
              disabled={!!vetCase.delete_blocker}
              aria-label="Delete case"
              title={vetCase.delete_blocker ?? "Delete case"}
              className="rounded-lg border border-border p-1.5 text-muted-foreground hover:border-destructive/40 hover:text-destructive disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:border-border disabled:hover:text-muted-foreground"
            >
              <Trash2 className="size-3.5" />
            </button>
          </PermissionGate>
          <RecordPager
            scope={CASE_PAGER_SCOPE}
            id={id}
            fetchPage={fetchCasePagerPage}
            hrefFor={(caseId) => `/veterinary/cases/${caseId}`}
            className="ml-1"
          />
        </div>
      </div>

      <Stepper vetCase={vetCase} />
      {act.error && !confirm && (
        <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-2 text-sm text-destructive">
          <AlertCircle className="size-4" /> {messageFor(act.error)}
        </div>
      )}

      <div className="flex-1 overflow-auto">
        <div className="grid gap-5 px-4 py-5 xl:grid-cols-[1fr_340px]">
          <div className="min-w-0">
            <div className="-mx-4 mb-4 xl:mx-0">
              <TabRow tabs={tabs} value={tab} onChange={setTab} />
            </div>
            {tab === "overview" && <OverviewTab key={vetCase.updated_at} vetCase={vetCase} onSaved={apply} />}
            {tab === "notes" && <ExamNotesTab vetCase={vetCase} />}
            {tab === "treatments" && <TreatmentsTab vetCase={vetCase} />}
            {tab === "endpoints" && <EndpointsTab vetCase={vetCase} />}
            {tab === "records" && <RecordsPanel vetCase={vetCase} />}

            <div className="mt-6">
              <Chatter resModel="veterinary_case" resId={vetCase.id} activities />
            </div>
          </div>

          <aside className="flex flex-col gap-3">
            <SectionCard title="Case" bodyClassName="divide-y divide-border">
              <Fact label="Assigned to">
                {canAssign ? (
                  <SearchableSelect
                    className="w-44"
                    value={vetCase.assigned_to?.id ?? ""}
                    onChange={(v) => assign.mutate(v || null)}
                    options={[{ value: "", label: "— Unassigned —" }, ...vets.map((v) => ({ value: v.id, label: v.name }))]}
                    placeholder="Unassigned"
                  />
                ) : (
                  vetCase.assigned_to?.name ?? <span className="text-amber-600">Unassigned</span>
                )}
              </Fact>
              <Fact label="Requested by">{vetCase.requested_by?.name ?? "—"}</Fact>
              <Fact label="Request date">
                {formatDate(vetCase.request_date)} <span className="text-xs text-muted-foreground">({vetCase.days_since_request} d)</span>
              </Fact>
              <Fact label="Due">
                <span className={cn(vetCase.is_overdue && "font-medium text-rose-600")}>
                  {!vetCase.due_at
                    ? "—"
                    : isClosedCase(vetCase.state)
                      ? formatDateTime(vetCase.due_at)
                      : `${formatDateTime(vetCase.due_at)} · ${timeAgo(vetCase.due_at)}`}
                </span>
              </Fact>
              {vetCase.scheduled_at && (
                <Fact label="Scheduled">
                  <span className="inline-flex items-center gap-1"><CalendarClock className="size-3.5" />{formatDateTime(vetCase.scheduled_at)}</span>
                </Fact>
              )}
              <Fact label="Study">{vetCase.study?.name ?? "—"}</Fact>
              <Fact label="Room">{vetCase.room?.name ?? "—"}</Fact>
              {vetCase.animal_source && <Fact label="Source">{vetCase.animal_source}</Fact>}
              {assign.error && <p className="py-2 text-xs text-destructive">{messageFor(assign.error)}</p>}
            </SectionCard>
            {summaries.map((s, i) =>
              s.data ? <AnimalCard key={s.data.id} animal={s.data} /> : <div key={i} className="h-40 animate-pulse rounded-xl bg-muted/40" />,
            )}
          </aside>
        </div>
      </div>

      <CompleteCaseDialog key={`${completeOpen}`} vetCase={vetCase} open={completeOpen} onClose={() => setCompleteOpen(false)} onDone={apply} />
      {(confirm === "cancel" || confirm === "reset") && (
        <ReasonDialog
          key={confirm}
          open
          title={confirm === "cancel" ? `Cancel ${vetCase.number}?` : `Reopen ${vetCase.number} as draft?`}
          message={
            confirm === "cancel"
              ? `The case stays on the record as cancelled. Its To-do and calendar reminder are closed${
                  vetCase.active_treatments.length ? `, and ${vetCase.active_treatments.length} active treatment(s) are discontinued` : ""
                }. The reason is kept on the case timeline.`
              : "The case returns to draft so it can be corrected and submitted again. The reason is kept on the case timeline."
          }
          placeholder={confirm === "cancel" ? "e.g. Filed twice; animal moved to another facility" : "e.g. Cancelled in error"}
          confirmLabel={confirm === "cancel" ? "Cancel case" : "Reopen"}
          destructive={confirm === "cancel"}
          pending={act.isPending}
          error={act.error}
          onConfirm={(reason) => act.mutate({ action: confirm, reason })}
          onCancel={() => {
            setConfirm(null);
            act.reset();
          }}
        />
      )}
      <ConfirmDialog
        open={confirm === "delete"}
        title={`Delete ${vetCase.number}?`}
        message="This permanently removes the case with its notes and treatment plans. Cancel it instead to keep the record."
        confirmLabel="Delete"
        destructive
        pending={del.isPending}
        error={del.error ? messageFor(del.error) : undefined}
        onConfirm={() => del.mutate()}
        onCancel={() => {
          setConfirm(null);
          del.reset();
        }}
      />
    </div>
  );
}

export function CaseDetailContent({ id }: { id: string }) {
  return (
    <PermissionGate appId="veterinary" action="read" fallback={<AccessDenied />}>
      <CaseDetailInner id={id} />
    </PermissionGate>
  );
}
