"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { Modal } from "@/components/shared/Modal";
import { formatCurrency } from "@/lib/accounting";
import {
  fetchAppliedCredits,
  unreconcile,
  OUTSTANDING_SOURCE_LABELS,
  type AppliedCreditItem,
} from "@/lib/accounting-reconciliation";
import { queryKeys } from "@/lib/query-keys";
import { useSettings } from "@/context/settings-context";
import { toast } from "@/lib/toast";

/**
 * "Less payment" — every reconciliation partial already applied to this
 * document, with Unreconcile (spec 1.7). The reason is a recorded audit
 * value (CLAUDE.md), so it's a real form, never `window.prompt`.
 */
export function AppliedCreditsPanel({
  invoiceId,
  currency,
  canUnreconcile,
  onUnreconciled,
}: {
  invoiceId: string;
  currency: string;
  canUnreconcile: boolean;
  onUnreconciled: () => void;
}) {
  const { formatDate } = useSettings();
  const qc = useQueryClient();
  const [target, setTarget] = useState<AppliedCreditItem | null>(null);

  const { data: applied, isLoading } = useQuery({
    queryKey: queryKeys.accounting.appliedCredits(invoiceId),
    queryFn: () => fetchAppliedCredits(invoiceId),
  });

  if (isLoading) return null;
  if (!applied || applied.length === 0) return null;

  return (
    <div className="rounded-xl border border-border bg-card overflow-hidden">
      <div className="px-5 py-3 border-b border-border">
        <h2 className="text-sm font-semibold text-foreground">Less Payment</h2>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border bg-muted/30">
              {["Date", "Reference", "Source", "Matching", "Amount", ""].map((col, i) => (
                <th
                  key={col || i}
                  className={cn(
                    "px-4 py-2.5 text-xs font-medium text-muted-foreground uppercase tracking-wide",
                    i === 4 ? "text-right" : "text-left",
                  )}
                >
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {applied.map((row) => (
              <tr key={row.partial_id} className="border-b border-border last:border-0">
                <td className="px-4 py-3 text-muted-foreground tabular-nums text-xs whitespace-nowrap">
                  {formatDate(row.date)}
                </td>
                <td className="max-w-[14rem] px-4 py-3 text-foreground">
                  <span className="block truncate" title={row.ref ?? row.move_name ?? undefined}>
                    {row.move_name ?? "—"}
                  </span>
                </td>
                <td className="px-4 py-3 text-muted-foreground text-xs">
                  {OUTSTANDING_SOURCE_LABELS[row.source]}
                </td>
                <td className="px-4 py-3">
                  {row.matching_code ? (
                    <span
                      className="inline-flex items-center rounded-full border border-border bg-muted/40 px-2 py-0.5 font-mono text-xs"
                      title="Matching code"
                    >
                      {row.matching_code}
                    </span>
                  ) : (
                    <span className="text-muted-foreground text-xs">—</span>
                  )}
                </td>
                <td className="px-4 py-3 text-right font-medium tabular-nums text-emerald-600 dark:text-emerald-400">
                  {formatCurrency(row.amount, currency)}
                </td>
                <td className="px-4 py-3 text-right">
                  <button
                    type="button"
                    disabled={!canUnreconcile}
                    title={!canUnreconcile ? "You don't have permission to unreconcile" : undefined}
                    onClick={() => setTarget(row)}
                    className="rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
                  >
                    Unreconcile
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <UnreconcileDialog
        item={target}
        onClose={() => setTarget(null)}
        onDone={async () => {
          setTarget(null);
          toast("Saved");
          await qc.invalidateQueries({ queryKey: queryKeys.accounting.appliedCredits(invoiceId) });
          await qc.invalidateQueries({ queryKey: queryKeys.accounting.outstandingCredits(invoiceId) });
          onUnreconciled();
        }}
      />
    </div>
  );
}

function UnreconcileDialog({
  item,
  onClose,
  onDone,
}: {
  item: AppliedCreditItem | null;
  onClose: () => void;
  onDone: () => void | Promise<void>;
}) {
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!item) return null;

  async function submit() {
    if (!reason.trim()) {
      setError("A reason is required to unreconcile.");
      return;
    }
    setPending(true);
    setError(null);
    try {
      await unreconcile({ partial_ids: [item!.partial_id], reason: reason.trim() });
      setReason("");
      await onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not unreconcile this credit.");
    } finally {
      setPending(false);
    }
  }

  return (
    <Modal
      open
      onClose={() => {
        setReason("");
        setError(null);
        onClose();
      }}
      title="Unreconcile"
      maxWidth="max-w-md"
    >
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          This removes the match against {item.move_name ?? "this credit"}
          {item.matching_code ? ` and deletes matching code ${item.matching_code}` : ""}. The
          document returns to its earlier open amount.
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
            onClick={onClose}
            disabled={pending}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => void submit()}
            disabled={pending}
            className="flex items-center gap-1.5 rounded-lg bg-destructive px-3 py-1.5 text-xs font-medium text-destructive-foreground hover:bg-destructive/90 disabled:opacity-60 transition-colors"
          >
            {pending && <Loader2 className="size-3.5 animate-spin" />}
            {pending ? "Working…" : "Unreconcile"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
