"use client";

/**
 * Step 5: make next year (and its first term) the school's current year.
 * Registers, the dashboard and offline mode follow the current year, so this
 * is the switch to throw once the year has turned.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PrimaryButton, StatusPill } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { setCurrentTerm, setCurrentYear, type AcademicYear } from "@/lib/school";
import { toast } from "@/lib/toast";

import { Muted, StepCard, invalidateAfterRun } from "./shared";

export function CurrentStep({ toYear }: { toYear: AcademicYear }) {
  const queryClient = useQueryClient();
  const { formatDate } = useSettings();
  const [confirming, setConfirming] = useState(false);
  const firstTerm = [...toYear.terms].sort((a, b) => a.sequence - b.sequence)[0] ?? null;
  const done = toYear.is_current && (!firstTerm || firstTerm.is_current);

  const mutation = useMutation({
    // Making a term current makes its year current too.
    mutationFn: () => (firstTerm ? setCurrentTerm(firstTerm.id) : setCurrentYear(toYear.id)),
    onSuccess: () => {
      setConfirming(false);
      toast(`${toYear.name} is now the current year`);
      invalidateAfterRun(queryClient);
    },
  });

  return (
    <StepCard
      step={5}
      title="Make it current"
      description={`Registers, the dashboard and offline mode follow the current year. Switch to ${toYear.name} once it has begun.`}
      actions={
        <PrimaryButton
          onClick={() => {
            mutation.reset();
            setConfirming(true);
          }}
          disabled={done || mutation.isPending}
          title={done ? `${toYear.name} is already current.` : undefined}
        >
          Make {toYear.name} current
        </PrimaryButton>
      }
    >
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">{toYear.name}</span>
        <span className="text-muted-foreground">
          {formatDate(toYear.start_date)} – {formatDate(toYear.end_date)}
        </span>
        <StatusPill tone={toYear.is_current ? "good" : "neutral"}>
          {toYear.is_current ? "Current" : "Not current"}
        </StatusPill>
      </div>
      {firstTerm ? (
        <Muted>
          Its first term, {firstTerm.name} ({formatDate(firstTerm.start_date)} –{" "}
          {formatDate(firstTerm.end_date)}), becomes the current term
          {firstTerm.is_current ? " (it already is)" : ""}.
        </Muted>
      ) : (
        <Muted>{toYear.name} has no terms yet; only the year becomes current.</Muted>
      )}
      <ConfirmDialog
        open={confirming}
        title={`Make ${toYear.name} current`}
        message={
          firstTerm
            ? `Make ${toYear.name} and ${firstTerm.name} current? The year before stops being current.`
            : `Make ${toYear.name} current? The year before stops being current.`
        }
        confirmLabel="Make current"
        destructive={false}
        pending={mutation.isPending}
        error={mutation.error ? formErrorFrom(mutation.error, "Couldn't switch the year.") : null}
        onConfirm={() => mutation.mutate()}
        onCancel={() => setConfirming(false)}
      />
    </StepCard>
  );
}
