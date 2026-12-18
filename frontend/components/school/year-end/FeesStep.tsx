"use client";

/**
 * Step 4: copy every fee structure of this year that next year doesn't have.
 * The Fees app's own route does it (School never reaches into Fees), so the
 * card shows only for someone who may configure Fees.
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PrimaryButton, StatusPill } from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import {
  copyYearStructures,
  fetchYearCopyPreview,
  formatMoney,
  getSettings as getFeeSettings,
  type YearCopyItem,
  type YearCopyResult,
} from "@/lib/fees";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

import {
  Muted,
  RunResult,
  StepCard,
  StepTable,
  Td,
  Th,
  invalidateAfterRun,
  plural,
  type StepProps,
} from "./shared";

export const FEE_STATUS_LABELS: Record<YearCopyItem["status"], string> = {
  copy: "Will be copied",
  exists: "Already there",
  skip: "Skipped",
};
const TONE: Record<YearCopyItem["status"], "info" | "good" | "warn"> = {
  copy: "info",
  exists: "good",
  skip: "warn",
};

export function FeesStep({ years, fromName, toName }: StepProps) {
  const queryClient = useQueryClient();
  const key = `${years.from_year_id}|${years.to_year_id}`;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.fees.structures.copyYear(years.from_year_id, years.to_year_id),
    queryFn: () => fetchYearCopyPreview(years.from_year_id, years.to_year_id),
  });
  const { data: feeSettings } = useQuery({
    queryKey: queryKeys.fees.settings(),
    queryFn: getFeeSettings,
  });
  const currency = feeSettings?.currency;
  const [confirming, setConfirming] = useState(false);
  const [result, setResult] = useState<{ key: string; value: YearCopyResult } | null>(null);
  const copyable = (data?.structures ?? []).filter((s) => s.status === "copy");

  const mutation = useMutation({
    mutationFn: () => copyYearStructures(years.from_year_id, years.to_year_id),
    onSuccess: (res) => {
      setConfirming(false);
      setResult({ key, value: res });
      if (res.copied.length > 0) toast(`${plural(res.copied.length, "fee structure")} copied`);
      invalidateAfterRun(queryClient, [queryKeys.fees.structures.all()]);
    },
  });

  const why = copyable.length === 0 ? "No fee structure to copy." : undefined;
  const shown = result && result.key === key ? result.value : null;

  return (
    <StepCard
      step={4}
      title="Fee structures"
      description={
        <>
          Copy {fromName}&apos;s fee structures to {toName}, amounts unchanged; edit them
          afterwards in{" "}
          <Link href="/fees/config/structures" className="underline underline-offset-2">
            Fees
          </Link>
          .
        </>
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
          Copy {plural(copyable.length, "structure")}
        </PrimaryButton>
      }
    >
      {shown && (
        <RunResult
          doneHeading={`Copied ${plural(shown.copied.length, "fee structure")}`}
          done={shown.copied.map((c) => c.name)}
          skipped={shown.skipped}
          onDismiss={() => setResult(null)}
        />
      )}
      {isLoading ? (
        <Muted>Loading fee structures…</Muted>
      ) : error ? (
        <p className="text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the fee structures.")}
        </p>
      ) : !data || data.structures.length === 0 ? (
        <Muted>{fromName} has no fee structures.</Muted>
      ) : (
        <StepTable
          head={
            <>
              <Th>Structure</Th>
              <Th className="text-right">Lines</Th>
              <Th className="text-right">Total of lines</Th>
              <Th>Next year</Th>
            </>
          }
        >
          {data.structures.map((s) => (
            <tr key={s.structure_id}>
              <Td className="max-w-[14rem] truncate font-medium" title={s.name}>
                {s.name}
              </Td>
              <Td className="text-right tabular-nums">{s.lines}</Td>
              <Td className="text-right tabular-nums">{formatMoney(s.total, currency)}</Td>
              <Td>
                <StatusPill tone={TONE[s.status]}>{FEE_STATUS_LABELS[s.status]}</StatusPill>
                {s.status !== "copy" && s.reason && (
                  <div className="mt-1 text-xs text-muted-foreground">{s.reason}</div>
                )}
              </Td>
            </tr>
          ))}
        </StepTable>
      )}
      <ConfirmDialog
        open={confirming}
        title="Copy fee structures"
        message={`Copy ${plural(copyable.length, "fee structure")} from ${fromName} to ${toName}?`}
        confirmLabel="Copy"
        destructive={false}
        pending={mutation.isPending}
        error={
          mutation.error ? formErrorFrom(mutation.error, "Couldn't copy the fee structures.") : null
        }
        onConfirm={() => mutation.mutate()}
        onCancel={() => setConfirming(false)}
      />
    </StepCard>
  );
}
