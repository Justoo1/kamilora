"use client";

import { useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ChevronDown, Loader2, Send } from "lucide-react";

import {
  PRIORITY_LABELS,
  PRIORITY_ORDER,
  createCase,
  fetchAnimalOptions,
  fetchAnimalSummary,
  fetchCareTypes,
  fetchVetOptions,
  type AnimalOption,
  type CasePriority,
  VET_LIMITS,
  decimalPlaces,
} from "@/lib/veterinary";
import { clearField, fieldErrorsFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";

import { cn } from "@/lib/utils";

import { FieldError, FormError } from "./CaseDialogs";
import { AnimalCard, AnimalPicker, SectionCard, careColor, CareIcon, useVetDates } from "./ui";

const INPUT =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

const PRIORITY_ACTIVE: Record<CasePriority, string> = {
  low: "bg-card text-foreground shadow-sm",
  medium: "bg-blue-600 text-white shadow-sm",
  high: "bg-amber-500 text-white shadow-sm",
  urgent: "bg-rose-600 text-white shadow-sm",
};

function Label({ children, required }: { children: React.ReactNode; required?: boolean }) {
  return (
    <span className="mb-1.5 block text-xs font-medium text-muted-foreground">
      {children}
      {required && <span className="ml-0.5 text-destructive">*</span>}
    </span>
  );
}

function CaseFormInner() {
  const router = useRouter();
  const search = useSearchParams();
  const qc = useQueryClient();

  const [animals, setAnimals] = useState<AnimalOption[]>([]);
  const [careTypeId, setCareTypeId] = useState("");
  const [priority, setPriority] = useState<CasePriority | null>(null);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [moreOpen, setMoreOpen] = useState(false);
  const [assignee, setAssignee] = useState("");
  const [scheduledAt, setScheduledAt] = useState("");
  const [duration, setDuration] = useState("");
  const [requestDate, setRequestDate] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const clear = (field: string) => setErrors((e) => clearField(e, field));

  const { data: careTypes = [] } = useQuery({
    queryKey: queryKeys.veterinary.careTypes(),
    queryFn: () => fetchCareTypes(),
    staleTime: 5 * 60_000,
  });
  const { data: vets = [] } = useQuery({
    queryKey: queryKeys.veterinary.vets(),
    queryFn: fetchVetOptions,
    staleTime: 5 * 60_000,
  });

  // Deep links: ?animal=<id> from an animal's history, ?care_type=emergency.
  const prefillAnimal = search.get("animal");
  const prefillCare = search.get("care_type");
  const { data: prefilled } = useQuery({
    queryKey: queryKeys.veterinary.animals.options({ ids: [prefillAnimal] }),
    queryFn: () => fetchAnimalOptions({ ids: [prefillAnimal!] }),
    enabled: !!prefillAnimal,
  });
  useEffect(() => {
    if (prefilled && prefilled.length && animals.length === 0) setAnimals(prefilled);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefilled]);
  useEffect(() => {
    if (prefillCare && !careTypeId) {
      const match = careTypes.find((c) => c.code === prefillCare);
      if (match) setCareTypeId(match.id);
    }
  }, [prefillCare, careTypes, careTypeId]);

  const careType = careTypes.find((c) => c.id === careTypeId);
  const effectivePriority: CasePriority = priority ?? careType?.default_priority ?? "medium";

  const primary = animals[0];
  const { data: primarySummary } = useQuery({
    queryKey: queryKeys.veterinary.animals.summary(primary?.id ?? ""),
    queryFn: () => fetchAnimalSummary(primary!.id),
    enabled: !!primary,
  });

  const { today } = useVetDates();

  const save = useMutation({
    mutationFn: (submit: boolean) =>
      createCase({
        care_type_id: careTypeId,
        animal_ids: animals.map((a) => a.id),
        description: description.trim(),
        title: title.trim() || null,
        priority: effectivePriority,
        request_date: requestDate || null,
        assigned_to_id: assignee || null,
        expected_duration_hours: duration || null,
        scheduled_at: scheduledAt ? new Date(scheduledAt).toISOString() : null,
        submit,
      }),
    onSuccess: (created, submitted) => {
      toast(submitted ? `Request ${created.number} submitted` : `Draft ${created.number} saved`);
      qc.invalidateQueries({ queryKey: queryKeys.veterinary.cases.all() });
      qc.invalidateQueries({ queryKey: queryKeys.veterinary.dashboard() });
      router.push(`/veterinary/cases/${created.id}`);
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });
  const dirty = animals.length > 0 || !!careTypeId || !!title || !!description || !!assignee || !!scheduledAt || !!duration || !!requestDate;
  const { guard, dialog } = useUnsavedChanges(dirty && !save.isPending && !save.isSuccess);

  function submit(e: React.FormEvent | null, asSubmit: boolean) {
    e?.preventDefault();
    // Every problem at once, under its own field (CB-18).
    const found: FieldErrors = {};
    if (animals.length === 0) found.animal_ids = "Pick at least one animal.";
    if (!careTypeId) found.care_type_id = "Choose what kind of care is needed.";
    if (!description.trim()) found.description = "Description is required.";
    if (requestDate && requestDate > today) found.request_date = "Request date can't be in the future.";
    if (duration) {
      const n = Number(duration);
      if (!Number.isFinite(n)) found.expected_duration_hours = "Expected duration must be a number.";
      else if (n < 0) found.expected_duration_hours = "Expected duration can't be negative.";
      else if (n > VET_LIMITS.maxHours) found.expected_duration_hours = `Expected duration must be ${VET_LIMITS.maxHours} or less.`;
      else if (decimalPlaces(duration) > 2) found.expected_duration_hours = "Expected duration can have at most 2 decimal places.";
    }
    setErrors(found);
    if (Object.keys(found).length) {
      if (found.expected_duration_hours || found.request_date) setMoreOpen(true);
      return;
    }
    save.mutate(asSubmit);
  }

  return (
    <form onSubmit={(e) => submit(e, true)} className="flex h-full flex-col">
      <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Veterinary Care / Cases / New</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">New Care Request</h1>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => guard(() => router.back())}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={save.isPending}
            onClick={() => submit(null, false)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60"
          >
            Save draft
          </button>
          <button
            type="submit"
            disabled={save.isPending}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
          >
            {save.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Send className="size-3.5" />}
            Submit request
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-auto">
        <div className="mx-auto grid w-full max-w-5xl gap-5 px-4 py-5 lg:grid-cols-[1fr_300px]">
          <div className="flex flex-col gap-5">
            <FormError error={save.error} />

            <SectionCard title="1 · Which animal?" bodyClassName="py-4">
              <AnimalPicker
                value={animals}
                onChange={(a) => {
                  setAnimals(a);
                  clear("animal_ids");
                }}
                autoFocus={!prefillAnimal}
              />
              <FieldError message={errors.animal_ids} />
              <p className="mt-2 text-[11px] text-muted-foreground">
                Several animals with the same problem (a whole cage) go on one request.
              </p>
            </SectionCard>

            <SectionCard title="2 · What's needed?" bodyClassName="py-4 space-y-4">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {careTypes.map((ct) => {
                  const active = ct.id === careTypeId;
                  return (
                    <button
                      type="button"
                      key={ct.id}
                      onClick={() => {
                        setCareTypeId(ct.id);
                        setPriority(null);
                        clear("care_type_id");
                      }}
                      className={cn(
                        "flex flex-col items-start gap-2 rounded-xl border p-3 text-left transition-all",
                        active ? "border-primary bg-primary/5 ring-1 ring-primary/40" : "border-border hover:bg-muted/30",
                      )}
                    >
                      <span className={cn("flex size-8 items-center justify-center rounded-lg", careColor(ct.color).chip)}>
                        <CareIcon name={ct.icon} className="size-4" />
                      </span>
                      <span className="text-sm font-medium text-foreground">{ct.name}</span>
                    </button>
                  );
                })}
              </div>
              <FieldError message={errors.care_type_id} />
              <div>
                <Label>Priority</Label>
                <div className="inline-flex rounded-lg border border-border bg-muted/40 p-0.5">
                  {PRIORITY_ORDER.map((p) => (
                    <button
                      type="button"
                      key={p}
                      onClick={() => setPriority(p)}
                      className={cn(
                        "rounded-md px-3.5 py-1.5 text-xs font-medium transition-colors",
                        effectivePriority === p ? PRIORITY_ACTIVE[p] : "text-muted-foreground hover:text-foreground",
                      )}
                    >
                      {PRIORITY_LABELS[p]}
                    </button>
                  ))}
                </div>
                {careType && priority === null && (
                  <p className="mt-1.5 text-[11px] text-muted-foreground">
                    Default for {careType.name}
                    {careType.sla_hours ? ` · due within ${careType.sla_hours < 48 ? `${careType.sla_hours} h` : `${Math.round(careType.sla_hours / 24)} days`}` : ""}
                  </p>
                )}
              </div>
            </SectionCard>

            <SectionCard title="3 · Describe it" bodyClassName="py-4 space-y-4">
              <label className="block">
                <Label>Short summary</Label>
                <input value={title} onChange={(e) => { setTitle(e.target.value); clear("title"); }} className={INPUT} placeholder="e.g. Not eating, hunched" maxLength={VET_LIMITS.caseTitle} />
                <FieldError message={errors.title} />
              </label>
              <label className="block">
                <Label required>What have you seen or what&apos;s needed?</Label>
                <textarea
                  value={description}
                  onChange={(e) => {
                    setDescription(e.target.value);
                    clear("description");
                  }}
                  rows={5}
                  maxLength={VET_LIMITS.longText}
                  className={INPUT}
                  placeholder="Signs, when they started, anything already done…"
                />
                <FieldError message={errors.description} />
              </label>
            </SectionCard>

            <div className="rounded-xl border border-border bg-card">
              <button
                type="button"
                onClick={() => setMoreOpen((o) => !o)}
                className="flex w-full items-center justify-between rounded-xl px-4 py-3 text-left"
              >
                <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">More options</span>
                <ChevronDown className={cn("size-4 text-muted-foreground transition-transform", moreOpen && "rotate-180")} />
              </button>
              {moreOpen && (
                <div className="grid gap-4 border-t border-border px-4 py-4 sm:grid-cols-2">
                  <label className="block">
                    <Label>Assign to</Label>
                    <SearchableSelect
                      value={assignee}
                      onChange={(v) => {
                        setAssignee(v);
                        clear("assigned_to_id");
                      }}
                      options={[{ value: "", label: "— Triage queue —" }, ...vets.map((v) => ({ value: v.id, label: v.name }))]}
                      placeholder="Triage queue"
                    />
                    <FieldError message={errors.assigned_to_id} />
                  </label>
                  <label className="block">
                    <Label>Schedule for</Label>
                    <input type="datetime-local" value={scheduledAt} onChange={(e) => { setScheduledAt(e.target.value); clear("scheduled_at"); }} className={INPUT} />
                    <FieldError message={errors.scheduled_at} />
                  </label>
                  <label className="block">
                    <Label>Expected duration (hours)</Label>
                    <input
                      type="number"
                      min={0}
                      max={VET_LIMITS.maxHours}
                      step="0.01"
                      value={duration}
                      onChange={(e) => {
                        setDuration(e.target.value);
                        clear("expected_duration_hours");
                      }}
                      className={INPUT}
                      placeholder="Sets the due time"
                    />
                    <FieldError message={errors.expected_duration_hours} />
                  </label>
                  <label className="block">
                    <Label>Request date</Label>
                    <input type="date" max={today} value={requestDate} onChange={(e) => { setRequestDate(e.target.value); clear("request_date"); }} className={INPUT} />
                    <FieldError message={errors.request_date} />
                  </label>
                </div>
              )}
            </div>
          </div>

          <aside className="flex flex-col gap-3">
            {primarySummary ? (
              <AnimalCard animal={primarySummary} />
            ) : (
              <div className="rounded-xl border border-dashed border-border p-4 text-xs text-muted-foreground">
                Pick an animal to see its weight trend, housing, study and open cases here.
              </div>
            )}
            {primarySummary?.study && (
              <p className="rounded-lg bg-blue-500/10 px-3 py-2 text-[11px] text-blue-700 dark:text-blue-300">
                This animal is on study {primarySummary.study.name}. Its Study Director is told if a treatment starts.
              </p>
            )}
          </aside>
        </div>
      </div>
      {dialog}
    </form>
  );
}

export function CaseForm() {
  return (
    <PermissionGate appId="veterinary" action="create" fallback={<AccessDenied />}>
      <CaseFormInner />
    </PermissionGate>
  );
}
