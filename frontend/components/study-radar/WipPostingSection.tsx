"use client";

/**
 * WIP & deferred-revenue posting, on one study (spec 7).
 *
 * The Revenue block above shows `wip`/`deferred`, recomputed live on every
 * read; this is what turns that figure into a posted journal entry, through
 * the same accounts-and-journal-named-once-in-Settings shape
 * `WipSettingsPage` configures. Rebalancing is idempotent — calling it twice
 * with nothing changed in between posts once, then nothing — so the button
 * never needs to ask "are you sure nothing changed."
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw, ScrollText } from "lucide-react";
import Link from "next/link";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { fetchAccounts } from "@/lib/accounting";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchStudyWipEntries,
  formatMoney,
  rebalanceStudyWip,
  updateStudy,
  type Study,
} from "@/lib/study-radar";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function isUnconfigured(err: unknown): boolean {
  return err instanceof ApiError && err.code === "wip.settings_incomplete";
}

function signed(value: string, currency: string): string {
  const n = Number(value);
  const text = formatMoney(value, currency);
  return n > 0 ? `+${text}` : text;
}

export function WipPostingSection({
  study,
  currency,
}: {
  study: Study;
  currency: string;
}) {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);

  const { data: entries = [] } = useQuery({
    queryKey: queryKeys.studyRadar.wipEntries(study.id),
    queryFn: () => fetchStudyWipEntries(study.id),
  });
  const { data: accounts = [] } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: fetchAccounts,
  });
  const revenueAccounts = accounts.filter((a) => a.type === "income" && a.is_active);

  const rebalance = useMutation({
    mutationFn: () => rebalanceStudyWip(study.id),
    onSuccess: (entry) => {
      setConfirming(false);
      setBanner(
        entry
          ? "WIP/deferred rebalanced and posted."
          : "Already matches the current revenue figures — nothing posted.",
      );
      for (const key of [
        queryKeys.studyRadar.wipEntries(study.id),
        queryKeys.studyRadar.revenue(study.id),
      ]) {
        queryClient.invalidateQueries({ queryKey: key });
      }
    },
  });

  const setRevenueAccount = useMutation({
    mutationFn: (accountId: string) =>
      updateStudy(study.id, { financials: { revenue_account_id: accountId } }),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: queryKeys.studyRadar.studies.detail(study.id),
      });
    },
  });

  return (
    <div>
      <div className="mb-1 flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-foreground">
          WIP &amp; deferred-revenue posting
        </h3>
        <PermissionGate appId="study_radar" action="manage_costing">
          <Button
            size="sm"
            variant="outline"
            disabled={rebalance.isPending}
            onClick={() => {
              rebalance.reset();
              setConfirming(true);
            }}
          >
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
            Rebalance now
          </Button>
        </PermissionGate>
      </div>
      <div className="mb-4 border-b border-border" />

      <div className="mb-4 max-w-sm">
        <label
          htmlFor="sr-wip-revenue-account"
          className="mb-1 block text-xs font-medium text-muted-foreground"
        >
          Revenue account for this study
        </label>
        <PermissionGate
          appId="study_radar"
          action="manage_costing"
          fallback={
            <p className="text-sm text-muted-foreground">
              {study.financials?.revenue_account_id
                ? (revenueAccounts.find(
                    (a) => a.id === study.financials?.revenue_account_id,
                  )?.name ?? "Overridden")
                : "Company default"}
            </p>
          }
        >
          <select
            id="sr-wip-revenue-account"
            value={study.financials?.revenue_account_id ?? ""}
            disabled={setRevenueAccount.isPending}
            onChange={(e) => setRevenueAccount.mutate(e.target.value)}
            className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
          >
            <option value="">Company default</option>
            {revenueAccounts.map((account) => (
              <option key={account.id} value={account.id}>
                {account.code} — {account.name}
              </option>
            ))}
          </select>
        </PermissionGate>
        <p className="mt-1 text-xs text-muted-foreground">
          Leave on company default unless this study bills to a different
          income account — a rebalance always credits or debits whichever
          account is shown here.
        </p>
        {setRevenueAccount.error != null && (
          <p className="mt-1 text-xs text-destructive">
            {messageFor(setRevenueAccount.error)}
          </p>
        )}
      </div>

      {banner && (
        <div className="mb-3 flex items-start justify-between gap-3 rounded-md border border-border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
          <span>{banner}</span>
          <button
            type="button"
            onClick={() => setBanner(null)}
            className="text-xs underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {rebalance.error && !confirming && (
        <div className="mb-3 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {messageFor(rebalance.error)}
          {isUnconfigured(rebalance.error) && (
            <>
              {" "}
              <Link
                href="/study-radar/config/wip-settings"
                className="underline"
              >
                Configure the posting accounts.
              </Link>
            </>
          )}
        </div>
      )}

      {entries.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-1 py-10 text-center">
          <ScrollText className="mb-1 h-5 w-5 text-muted-foreground" />
          <p className="text-sm text-foreground">No entries posted yet</p>
          <p className="text-xs text-muted-foreground">
            Rebalancing posts one entry that brings the ledger to the current
            WIP/deferred figures above.
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full">
            <thead className="bg-muted/40">
              <tr className="border-b border-border">
                {["As of", "WIP", "Deferred", "Revenue"].map((h) => (
                  <th
                    key={h}
                    scope="col"
                    className="px-3 py-2 text-left text-xs font-semibold text-muted-foreground"
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr
                  key={entry.id}
                  className="border-b border-border last:border-0"
                >
                  <td className="px-3 py-2 text-sm text-muted-foreground">
                    {entry.as_of_date}
                  </td>
                  <td className="px-3 py-2 text-sm tabular-nums text-foreground">
                    {signed(entry.wip_delta, currency)}
                  </td>
                  <td className="px-3 py-2 text-sm tabular-nums text-foreground">
                    {signed(entry.deferred_delta, currency)}
                  </td>
                  <td className="px-3 py-2 text-sm tabular-nums text-foreground">
                    {signed(entry.revenue_delta, currency)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <ConfirmDialog
        open={confirming}
        title="Rebalance WIP & deferred revenue"
        message="Posts one journal entry bringing the ledger to this study's current WIP/deferred figures. If nothing has changed since the last rebalance, nothing posts."
        confirmLabel="Rebalance"
        destructive={false}
        pending={rebalance.isPending}
        error={rebalance.error}
        onConfirm={() => rebalance.mutate()}
        onCancel={() => {
          rebalance.reset();
          setConfirming(false);
        }}
      />
    </div>
  );
}
