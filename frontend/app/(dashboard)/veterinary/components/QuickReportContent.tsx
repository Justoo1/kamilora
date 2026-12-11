"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, CheckCircle2, Loader2, Send } from "lucide-react";

import {
  createObservation,
  fetchLocationOptions,
  type AnimalOption,
  type Observation,
} from "@/lib/veterinary";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";

import { ObservationSheet, type SheetValue } from "./ObservationSheet";
import { AnimalPicker, messageFor } from "./ui";

/**
 * The cage-side sick-animal report. Built for a phone held in one gloved hand:
 * one column, big targets, three steps, one button. Whoever finds the animal
 * reports it in seconds; triage is the vets' job, not theirs.
 */
function QuickReportInner() {
  const qc = useQueryClient();
  const [animals, setAnimals] = useState<AnimalOption[]>([]);
  const [cageId, setCageId] = useState("");
  const [sheet, setSheet] = useState<SheetValue>({ signIds: [], severity: null, notes: "" });
  const [formError, setFormError] = useState<string | null>(null);
  const [sent, setSent] = useState<Observation | null>(null);

  const { data: cages = [] } = useQuery({
    queryKey: queryKeys.veterinary.locations(""),
    queryFn: () => fetchLocationOptions(),
    staleTime: 5 * 60_000,
  });

  const send = useMutation({
    mutationFn: () =>
      createObservation({
        animal_ids: animals.map((a) => a.id),
        location_id: cageId || null,
        sign_ids: sheet.signIds,
        severity: sheet.severity,
        notes: sheet.notes.trim() || null,
      }),
    onSuccess: (obs) => {
      toast("Report sent");
      setSent(obs);
      qc.invalidateQueries({ queryKey: queryKeys.veterinary.observations.all() });
      qc.invalidateQueries({ queryKey: queryKeys.veterinary.dashboard() });
    },
  });

  if (sent) {
    return (
      <div className="mx-auto flex max-w-md flex-col items-center gap-4 px-4 py-16 text-center">
        <CheckCircle2 className="size-14 text-emerald-500" />
        <div>
          <p className="text-lg font-semibold text-foreground">Report sent</p>
          <p className="mt-1 text-sm text-muted-foreground">
            {sent.status === "escalated"
              ? `A critical sign opened urgent case ${sent.case?.name}. The vets have been alerted.`
              : "The veterinary team has been notified and will triage it."}
          </p>
        </div>
        <div className="flex w-full flex-col gap-2">
          <button
            type="button"
            onClick={() => {
              setSent(null);
              setAnimals([]);
              setCageId("");
              setSheet({ signIds: [], severity: null, notes: "" });
              send.reset();
            }}
            className="h-12 rounded-xl bg-primary text-sm font-semibold text-primary-foreground"
          >
            Report another animal
          </button>
          {sent.case && (
            <Link href={`/veterinary/cases/${sent.case.id}`} className="h-12 rounded-xl border border-border pt-3.5 text-sm font-medium">
              Open case {sent.case.name}
            </Link>
          )}
          <Link href="/veterinary" className="py-2 text-sm text-muted-foreground hover:underline">Back to Veterinary Care</Link>
        </div>
      </div>
    );
  }

  return (
    <form
      className="mx-auto flex max-w-xl flex-col gap-5 px-4 py-5 pb-28"
      onSubmit={(e) => {
        e.preventDefault();
        if (animals.length === 0 && !cageId) return setFormError("Which animal or cage?");
        if (sheet.signIds.length === 0 && !sheet.notes.trim()) return setFormError("Tap at least one sign, or describe what you saw.");
        setFormError(null);
        send.mutate();
      }}
    >
      <div>
        <p className="text-[11px] text-muted-foreground">Veterinary Care</p>
        <h1 className="text-lg font-semibold text-foreground">Report a sick animal</h1>
      </div>

      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-foreground">1. Which animal?</h2>
        <AnimalPicker value={animals} onChange={setAnimals} placeholder="Scan or type the ID / chip…" autoFocus />
        {animals.length === 0 && (
          <div>
            <p className="mb-1 mt-2 text-xs text-muted-foreground">…or the whole cage, if you can&apos;t tell which one</p>
            <SearchableSelect
              value={cageId}
              onChange={setCageId}
              options={[{ value: "", label: "—" }, ...cages.map((c) => ({ value: c.id, label: c.name }))]}
              placeholder="Pick a cage"
            />
          </div>
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-foreground">2. What do you see?</h2>
        <ObservationSheet value={sheet} onChange={setSheet} />
      </section>

      {(formError || send.error) && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formError ?? messageFor(send.error)}
        </div>
      )}

      {/* Thumb-reach submit, pinned on a phone. */}
      <div className="fixed inset-x-0 bottom-0 z-20 border-t border-border bg-card/95 p-3 backdrop-blur sm:static sm:border-0 sm:bg-transparent sm:p-0">
        <button
          type="submit"
          disabled={send.isPending}
          className="mx-auto flex h-12 w-full max-w-xl items-center justify-center gap-2 rounded-xl bg-primary text-sm font-semibold text-primary-foreground disabled:opacity-60"
        >
          {send.isPending ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />}
          3. Send report
        </button>
      </div>
    </form>
  );
}

export function QuickReportContent() {
  return (
    <PermissionGate appId="veterinary" action="record" fallback={<AccessDenied />}>
      <div className="h-full overflow-auto">
        <QuickReportInner />
      </div>
    </PermissionGate>
  );
}
