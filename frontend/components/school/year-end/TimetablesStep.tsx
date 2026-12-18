"use client";

/**
 * Step 2: fill each copied class's first term from the timetable its
 * original had in this year's last term with lessons (same clash checks as
 * any timetable copy).
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PrimaryButton, StatusPill } from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  copyYearEndTimetables,
  fetchYearEndTimetables,
  type YearEndTimetableResult,
  type YearEndTimetableStatus,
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

export const TIMETABLE_STATUS_LABELS: Record<YearEndTimetableStatus, string> = {
  copy: "Will be copied",
  exists: "Already has lessons",
  skip: "Nothing to copy",
};
const TONE: Record<YearEndTimetableStatus, "info" | "good" | "warn"> = {
  copy: "info",
  exists: "good",
  skip: "warn",
};

export function TimetablesStep({ years, fromName, toName }: StepProps) {
  const queryClient = useQueryClient();
  const key = `${years.from_year_id}|${years.to_year_id}`;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.school.yearEnd.timetables(years.from_year_id, years.to_year_id),
    queryFn: () => fetchYearEndTimetables(years),
  });
  const [runs, setRuns] = useState(0);
  const [picked, setPicked] = useState<{ key: string; ids: Set<string> } | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [result, setResult] = useState<{ key: string; value: YearEndTimetableResult } | null>(
    null,
  );

  const copyable = (data?.classes ?? []).filter((c) => c.status === "copy");
  const selKey = `${key}|${runs}`;
  const ticked =
    picked && picked.key === selKey ? picked.ids : new Set(copyable.map((c) => c.class_id));
  const toggle = (id: string) => {
    const next = new Set(ticked);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setPicked({ key: selKey, ids: next });
  };
  const allTicked = copyable.length > 0 && copyable.every((c) => ticked.has(c.class_id));

  const mutation = useMutation({
    mutationFn: () => copyYearEndTimetables(years, [...ticked]),
    onSuccess: (res) => {
      setConfirming(false);
      setResult({ key, value: res });
      setRuns((n) => n + 1);
      if (res.copied.length > 0) {
        toast(`${plural(res.copied.length, "timetable")} copied`);
      }
      invalidateAfterRun(queryClient);
    },
  });

  const noTerm = Boolean(data) && !data?.term_id;
  const why = noTerm
    ? `${toName} has no terms yet.`
    : copyable.length === 0
      ? "No class has a timetable to copy."
      : ticked.size === 0
        ? "Tick the classes to copy."
        : undefined;
  const shown = result && result.key === key ? result.value : null;

  return (
    <StepCard
      step={2}
      title="Timetables"
      description={
        data?.term
          ? `Fill each new class's ${data.term} timetable from the one its ${fromName} class had in the last term with lessons.`
          : `Fill each new class's first-term timetable from its ${fromName} class's last one.`
      }
      actions={
        <PrimaryButton
          onClick={() => {
            mutation.reset();
            setConfirming(true);
          }}
          disabled={Boolean(why) || mutation.isPending}
          title={why}
        >
          Copy {plural(ticked.size, "timetable")}
        </PrimaryButton>
      }
    >
      {shown && (
        <RunResult
          doneHeading={`Copied ${plural(shown.copied.length, "timetable")} into ${shown.term}`}
          done={shown.copied.map((c) => `${c.name} (${plural(c.lessons ?? 0, "lesson")})`)}
          skipped={shown.skipped}
          onDismiss={() => setResult(null)}
        />
      )}
      {noTerm && (
        <p className="rounded-md border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm text-amber-700 dark:text-amber-400">
          {toName} has no terms yet, so there is no first term to fill.{" "}
          <Link
            href={`/school/config/academic-years/${years.to_year_id}`}
            className="font-medium underline underline-offset-2"
          >
            Add its terms
          </Link>
        </p>
      )}
      {isLoading ? (
        <Muted>Loading timetables…</Muted>
      ) : error ? (
        <p className="text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the timetables.")}
        </p>
      ) : !data || data.classes.length === 0 ? (
        <Muted>No class of {toName} was copied from {fromName} yet: create next year&apos;s classes first.</Muted>
      ) : (
        <StepTable
          head={
            <>
              <Th className="w-8">
                <TickBox
                  checked={allTicked}
                  onChange={() =>
                    setPicked({
                      key: selKey,
                      ids: allTicked ? new Set() : new Set(copyable.map((c) => c.class_id)),
                    })
                  }
                  label="Tick every timetable to copy"
                  disabled={copyable.length === 0 || noTerm}
                />
              </Th>
              <Th>Class</Th>
              <Th>Copied from</Th>
              <Th>Term</Th>
              <Th className="text-right">Lessons</Th>
              <Th>Status</Th>
            </>
          }
        >
          {data.classes.map((c) => (
            <tr key={c.class_id}>
              <Td>
                <TickBox
                  checked={ticked.has(c.class_id)}
                  onChange={() => toggle(c.class_id)}
                  label={`Copy the timetable of ${c.name}`}
                  disabled={c.status !== "copy" || noTerm}
                  title={c.status !== "copy" ? (c.reason ?? undefined) : undefined}
                />
              </Td>
              <Td className="max-w-[12rem] truncate font-medium" title={c.name}>
                {c.name}
              </Td>
              <Td className="max-w-[12rem] truncate" title={c.from_class}>
                {c.from_class}
              </Td>
              <Td>{c.source_term ?? <span className="text-muted-foreground">—</span>}</Td>
              <Td className="text-right tabular-nums">{c.lessons}</Td>
              <Td>
                <StatusPill tone={TONE[c.status]}>{TIMETABLE_STATUS_LABELS[c.status]}</StatusPill>
                {c.status !== "copy" && c.reason && (
                  <div className="mt-1 text-xs text-muted-foreground">{c.reason}</div>
                )}
              </Td>
            </tr>
          ))}
        </StepTable>
      )}
      <ConfirmDialog
        open={confirming}
        title="Copy timetables"
        message={`Copy ${plural(ticked.size, "timetable")} into ${data?.term ?? "the first term"} of ${toName}?`}
        confirmLabel="Copy"
        destructive={false}
        pending={mutation.isPending}
        error={mutation.error ? formErrorFrom(mutation.error, "Couldn't copy the timetables.") : null}
        onConfirm={() => mutation.mutate()}
        onCancel={() => setConfirming(false)}
      />
    </StepCard>
  );
}
