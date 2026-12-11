"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation } from "@tanstack/react-query";

import { ClipboardPlus, Loader2 } from "lucide-react";

import { startPlanning } from "@/lib/facility-planner";

import { StudyCombobox, type StudyRef } from "@/components/shared/StudyCombobox";

import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, SectionCard } from "./parts";

// New Planning (Alf, 2026-12-01): a study is planned first, and its reservation
// is made for it. Choose the Projects study; the reservation takes its
// sponsor, study number and team now, and its dates, housing rooms and number
// of test systems from the plan when it is applied.

export function NewPlanningContent() {
  const router = useRouter();
  const [study, setStudy] = useState<StudyRef | null>(null);
  const [error, setError] = useState<string | null>(null);
  const start = useMutation({
    mutationFn: () => startPlanning(study!.id),
    onSuccess: (r) => {
      toast(r.new ? `Reservation ${r.reservation_no} made for this plan.` : `Opening the plan on ${r.reservation_no}.`);
      router.push(`/facility/reservations/${r.reservation_id}/plan`);
    },
    onError: (e) => setError(fieldErrorsFrom(e).study_id ?? formErrorFrom(e, "Couldn't start the plan.")),
  });
  const sponsor = study?.sponsor_name ?? study?.client_name;
  const facts: [string, string | null | undefined][] = study
    ? [
        ["Sponsor", sponsor],
        ["Study Director", study.study_director_name],
        ["Coordinator", study.study_coordinator_name],
        ["Lead Technician", study.lead_technician_name],
        ["Species", study.species_name ?? study.study_species_name],
      ]
    : [];

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">Facility / Reservations</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">New Planning</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className={BUTTON_SECONDARY} onClick={() => router.push("/facility/reservations")}>
            Cancel
          </button>
          <button
            type="button"
            className={BUTTON_PRIMARY}
            disabled={!study || !sponsor || start.isPending}
            title={!study ? "Choose a study first." : !sponsor ? "This study has no sponsor in Projects." : undefined}
            onClick={() => {
              setError(null);
              start.mutate();
            }}
          >
            {start.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <ClipboardPlus className="size-3.5" />}
            Start planning
          </button>
        </div>
      </div>
      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-3xl mx-auto w-full">
        <SectionCard title="Which study?">
          <div className="flex flex-col gap-3">
            <p className="text-sm text-muted-foreground">
              Choose the study from Projects. You then read its design (from its sales order or a file), answer the
              planner&apos;s questions and choose the dates. The reservation is made for you: no form to fill in.
            </p>
            <StudyCombobox
              value={study}
              onChange={(s) => {
                setStudy(s);
                setError(null);
              }}
              error={error ?? undefined}
              placeholder="Search studies by number or title…"
            />
            {study && !sponsor ? (
              <p className="text-xs text-destructive">This study has no sponsor or client in Projects. Add one there first.</p>
            ) : null}
          </div>
        </SectionCard>
        {study ? (
          <SectionCard title="The reservation will take">
            <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-3 text-sm">
              <div>
                <dt className="text-xs text-muted-foreground">Study</dt>
                <dd className="truncate" title={study.title}>
                  {study.study_number ? `${study.study_number} · ` : ""}
                  {study.title}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Study type</dt>
                <dd>In-life</dd>
              </div>
              {facts.map(([label, value]) => (
                <div key={label}>
                  <dt className="text-xs text-muted-foreground">{label}</dt>
                  <dd className="truncate" title={value ?? undefined}>
                    {value || <span className="text-muted-foreground">Not set in Projects</span>}
                  </dd>
                </div>
              ))}
              <div className="sm:col-span-2">
                <dt className="text-xs text-muted-foreground">Check-in, check-out, housing rooms, test systems</dt>
                <dd className="text-muted-foreground">Set from the plan when you apply it.</dd>
              </div>
            </dl>
          </SectionCard>
        ) : null}
      </div>
    </div>
  );
}
