"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { X, AlertCircle, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { Modal } from "@/components/shared/Modal";
import { formatCurrency } from "@/lib/accounting";
import {
  fetchJournalItemMatchingGroup,
  unreconcile,
  type MatchingGroupLine,
} from "@/lib/accounting-reconciliation";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

/**
 * Every line connected to one through a partial (spec 6.3): the matching
 * code's whole story, with Unreconcile. Codes are copyable text, not
 * interactive beyond that.
 */
export function MatchingGroupDrawer({
  lineId,
  matchingCode,
  canUnreconcile,
  onClose,
  onChanged,
}: {
  lineId: string;
  matchingCode: string | null;
  canUnreconcile: boolean;
  onClose: () => void;
  onChanged: () => void;
}) {
  const qc = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { data: group, isLoading } = useQuery({
    queryKey: queryKeys.accounting.journalItems.matchingGroup(lineId),
    queryFn: () => fetchJournalItemMatchingGroup(lineId),
  });

  async function submitUnreconcile() {
    if (!reason.trim()) {
      setError("A reason is required to unreconcile.");
      return;
    }
    setPending(true);
    setError(null);
    try {
      await unreconcile({ line_ids: [lineId], reason: reason.trim() });
      toast("Saved");
      await qc.invalidateQueries({ queryKey: queryKeys.accounting.journalItems.all() });
      onChanged();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not unreconcile this group.");
    } finally {
      setPending(false);
    }
  }

  const total = (group ?? []).reduce(
    (acc, line) => acc + parseFloat(line.debit) - parseFloat(line.credit),
    0,
  );

  return (
    <>
      <div className="fixed inset-0 z-40 bg-black/40" onClick={onClose} aria-hidden="true" />
      <div
        className="fixed inset-y-0 right-0 z-50 flex w-full flex-col bg-card shadow-xl sm:w-[min(56vw,760px)]"
        role="dialog"
        aria-modal="true"
      >
        <div className="flex shrink-0 items-center justify-between border-b border-border px-6 py-4">
          <div className="flex items-center gap-3">
            <span className="text-base font-semibold text-foreground">Matching group</span>
            {matchingCode && (
              <span className="inline-flex items-center rounded-full border border-border bg-muted/40 px-2 py-0.5 font-mono text-xs">
                {matchingCode}
              </span>
            )}
          </div>
          <button
            onClick={onClose}
            className="rounded-md p-1 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            aria-label="Close panel"
          >
            <X className="size-4" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-6 py-5">
          {isLoading ? (
            <div className="h-40 animate-pulse rounded-xl bg-muted" />
          ) : !group || group.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              This line has no partial matches yet.
            </p>
          ) : (
            <div className="overflow-hidden rounded-xl border border-border">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/30">
                    {["Debit", "Credit", "Open amount", "Status"].map((col, i) => (
                      <th
                        key={col}
                        className={cn(
                          "px-4 py-2.5 text-xs font-medium text-muted-foreground uppercase tracking-wide",
                          i < 3 ? "text-right" : "text-left",
                        )}
                      >
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {group.map((line: MatchingGroupLine) => (
                    <tr key={line.id} className="border-b border-border last:border-0">
                      <td className="px-4 py-3 text-right tabular-nums">
                        {formatCurrency(line.debit, "USD")}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums">
                        {formatCurrency(line.credit, "USD")}
                      </td>
                      <td className="px-4 py-3 text-right font-medium tabular-nums">
                        {formatCurrency(line.amount_residual, "USD")}
                      </td>
                      <td className="px-4 py-3">
                        {line.reconciled ? (
                          <span className="text-xs font-medium text-emerald-600 dark:text-emerald-400">
                            Settled
                          </span>
                        ) : (
                          <span className="text-xs text-muted-foreground">Open</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="border-t border-border bg-muted/40">
                    <td colSpan={2} className="px-4 py-2.5 text-right text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Net
                    </td>
                    <td className="px-4 py-2.5 text-right font-semibold tabular-nums" colSpan={2}>
                      {formatCurrency(total, "USD")}
                    </td>
                  </tr>
                </tfoot>
              </table>
            </div>
          )}

          {canUnreconcile && group && group.length > 1 && (
            <button
              type="button"
              onClick={() => setConfirming(true)}
              className="rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
            >
              Unreconcile
            </button>
          )}
        </div>
      </div>

      <Modal
        open={confirming}
        onClose={() => {
          setConfirming(false);
          setReason("");
          setError(null);
        }}
        title="Unreconcile"
        maxWidth="max-w-md"
      >
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">
            {matchingCode
              ? `This removes the match and deletes matching code ${matchingCode}. Every line in the group returns to its earlier open amount.`
              : "This removes the match between these lines."}
          </p>
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-foreground">Reason</label>
            <textarea
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={2000}
              rows={3}
              className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
              placeholder="Why is this being unreconciled?"
            />
          </div>
          {error && (
            <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setConfirming(false)}
              disabled={pending}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-50 transition-colors"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={() => void submitUnreconcile()}
              disabled={pending}
              className="flex items-center gap-1.5 rounded-lg bg-destructive px-3 py-1.5 text-xs font-medium text-destructive-foreground hover:bg-destructive/90 disabled:opacity-60 transition-colors"
            >
              {pending && <Loader2 className="size-3.5 animate-spin" />}
              {pending ? "Working…" : "Unreconcile"}
            </button>
          </div>
        </div>
      </Modal>
    </>
  );
}
