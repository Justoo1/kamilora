"use client";

/**
 * Step 1: copy this year's classes into next year at the same grade level,
 * with their teacher, room, capacity and subjects (decided 2026-12-18).
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PrimaryButton, StatusPill } from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  copyYearEndClasses,
  fetchYearEndClasses,
  type YearEndClassesResult,
  type YearEndStatus,
} from "@/lib/school";
import { toast } from "@/lib/toast";

import {
  Muted,
  RunResult,
  StepCard,
  StepTable,
  Td,
  Th,
  TickBox,
  invalidateAfterRun,
  plural,
  type StepProps,
} from "./shared";

export const CLASS_STATUS_LABELS: Record<YearEndStatus, string> = {
  create: "Will be created",
  exists: "Already there",
  skip: "Skipped",
};
const CLASS_STATUS_TONE: Record<YearEndStatus, "info" | "good" | "warn"> = {
  create: "info",
  exists: "good",
  skip: "warn",
};

export function ClassesStep({ years, fromName, toName }: StepProps) {
  const queryClient = useQueryClient();
  const key = `${years.from_year_id}|${years.to_year_id}`;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.school.yearEnd.classes(years.from_year_id, years.to_year_id),
    queryFn: () => fetchYearEndClasses(years),
  });
  const [runs, setRuns] = useState(0);
  // The ticks the person changed, for these years and this run; until then
  // every class that can be created is ticked.
  const [picked, setPicked] = useState<{ key: string; ids: Set<string> } | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [result, setResult] = useState<{ key: string; value: YearEndClassesResult } | null>(null);

  const creatable = (data?.classes ?? []).filter((c) => c.status === "create");
  const selKey = `${key}|${runs}`;
  const ticked =
    picked && picked.key === selKey ? picked.ids : new Set(creatable.map((c) => c.class_id));
  const toggle = (id: string) => {
    const next = new Set(ticked);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setPicked({ key: selKey, ids: next });
  };
  const allTicked = creatable.length > 0 && creatable.every((c) => ticked.has(c.class_id));
  const toggleAll = () =>
    setPicked({
      key: selKey,
      ids: allTicked ? new Set() : new Set(creatable.map((c) => c.class_id)),
    });

  const mutation = useMutation({
    mutationFn: () => copyYearEndClasses(years, [...ticked]),
    onSuccess: (res) => {
      setConfirming(false);
      setResult({ key, value: res });
      setRuns((n) => n + 1);
      if (res.created.length > 0) toast(`${plural(res.created.length, "class", "classes")} created`);
      invalidateAfterRun(queryClient);
    },
  });

  const shown = result && result.key === key ? result.value : null;
  const count = ticked.size;
  const why =
    creatable.length === 0
      ? "Every class is already there or can't be copied."
      : count === 0
        ? "Tick the classes to copy."
        : undefined;

  return (
    <StepCard
      step={1}
      title="Next year's classes"
      description={`Copy ${fromName}'s classes into ${toName} at the same grade level, with their class teacher, room, capacity and subjects.`}
      actions={
        <PrimaryButton
          onClick={() => {
            mutation.reset();
            setConfirming(true);
          }}
          disabled={Boolean(why) || mutation.isPending}
          title={why}
        >
          Create {plural(count, "class", "classes")}
        </PrimaryButton>
      }
    >
      {shown && (
        <RunResult
          doneHeading={`Created ${plural(shown.created.length, "class", "classes")}`}
          done={shown.created.map((c) => c.name)}
          skipped={shown.skipped}
          onDismiss={() => setResult(null)}
        />
      )}
      {isLoading ? (
        <Muted>Loading classes…</Muted>
      ) : error ? (
        <p className="text-sm text-destructive">{formErrorFrom(error, "Couldn't load the classes.")}</p>
      ) : !data || data.classes.length === 0 ? (
        <Muted>{fromName} has no classes.</Muted>
      ) : (
        <StepTable
          head={
            <>
              <Th className="w-8">
                <TickBox
                  checked={allTicked}
                  onChange={toggleAll}
                  label="Tick every class to create"
                  disabled={creatable.length === 0}
                />
              </Th>
              <Th>Class</Th>
              <Th>Grade level</Th>
              <Th>Class teacher</Th>
              <Th className="text-right">Subjects</Th>
              <Th className="text-right">Students now</Th>
              <Th>Next year</Th>
            </>
          }
        >
          {data.classes.map((c) => (
            <tr key={c.class_id}>
              <Td>
                <TickBox
                  checked={ticked.has(c.class_id)}
                  onChange={() => toggle(c.class_id)}
                  label={`Create ${c.name}`}
                  disabled={c.status !== "create"}
                  title={c.status !== "create" ? (c.reason ?? undefined) : undefined}
                />
              </Td>
              <Td className="max-w-[14rem]" title={c.name}>
                <div className="truncate font-medium">{c.name}</div>
                {c.programme && (
                  <div className="truncate text-xs text-muted-foreground">{c.programme}</div>
                )}
                {c.notes.length > 0 && (
                  <ul className="mt-1 space-y-0.5 text-xs text-amber-700 dark:text-amber-400">
                    {c.notes.map((n) => (
                      <li key={n}>{n}</li>
                    ))}
                  </ul>
                )}
              </Td>
              <Td>{c.grade_level}</Td>
              <Td className="max-w-[10rem] truncate" title={c.class_teacher ?? undefined}>
                {c.class_teacher ?? <span className="text-muted-foreground">—</span>}
              </Td>
              <Td className="text-right tabular-nums">{c.subject_count}</Td>
              <Td className="text-right tabular-nums">{c.student_count}</Td>
              <Td>
                <StatusPill tone={CLASS_STATUS_TONE[c.status]}>
                  {CLASS_STATUS_LABELS[c.status]}
                </StatusPill>
                {c.status !== "create" && c.reason && (
                  <div className="mt-1 text-xs text-muted-foreground">{c.reason}</div>
                )}
              </Td>
            </tr>
          ))}
        </StepTable>
      )}
      <ConfirmDialog
        open={confirming}
        title="Create next year's classes"
        message={`Create ${plural(count, "class", "classes")} in ${toName}, copied from ${fromName}?`}
        confirmLabel="Create"
        destructive={false}
        pending={mutation.isPending}
        error={mutation.error ? formErrorFrom(mutation.error, "Couldn't create the classes.") : null}
        onConfirm={() => mutation.mutate()}
        onCancel={() => setConfirming(false)}
      />
    </StepCard>
  );
}
