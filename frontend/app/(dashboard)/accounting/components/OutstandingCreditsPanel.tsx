"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { formatCurrency, cleanDecimalInput } from "@/lib/accounting";
import {
  fetchOutstandingCredits,
  applyOutstandingCredits,
  OUTSTANDING_SOURCE_LABELS,
} from "@/lib/accounting-reconciliation";
import { queryKeys } from "@/lib/query-keys";
import { useSettings } from "@/context/settings-context";
import { toast } from "@/lib/toast";

/**
 * "Show me a credit I can apply to this document" — spec 1.1/1.9.2. Unlike
 * Odoo, each row offers an editable "amount to apply" instead of always
 * taking the pairing algorithm's full suggestion.
 */
export function OutstandingCreditsPanel({
  invoiceId,
  canApply,
  onApplied,
}: {
  invoiceId: string;
  canApply: boolean;
  onApplied: () => void;
}) {
  const { formatDate } = useSettings();
  const qc = useQueryClient();
  const [amounts, setAmounts] = useState<Record<string, string>>({});
  const [applyingId, setApplyingId] = useState<string | null>(null);
  const [rowError, setRowError] = useState<{ id: string; message: string } | null>(null);

  const { data: credits, isLoading } = useQuery({
    queryKey: queryKeys.accounting.outstandingCredits(invoiceId),
    queryFn: () => fetchOutstandingCredits(invoiceId),
  });

  if (isLoading) return null;
  if (!credits || credits.length === 0) return null;

  async function apply(lineId: string, suggestedAmount: string) {
    const raw = (amounts[lineId] ?? suggestedAmount).trim();
    const value = parseFloat(raw);
    if (raw === "" || !isFinite(value) || value <= 0) {
      setRowError({ id: lineId, message: "Enter an amount greater than 0." });
      return;
    }
    setRowError(null);
    setApplyingId(lineId);
    try {
      await applyOutstandingCredits(invoiceId, { line_ids: [lineId], amount: raw });
      toast("Saved");
      await qc.invalidateQueries({ queryKey: queryKeys.accounting.outstandingCredits(invoiceId) });
      await qc.invalidateQueries({ queryKey: queryKeys.accounting.appliedCredits(invoiceId) });
      onApplied();
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not apply this credit.";
      setRowError({ id: lineId, message });
    } finally {
      setApplyingId(null);
    }
  }

  return (
    <div className="rounded-xl border border-border bg-card overflow-hidden">
      <div className="px-5 py-3 border-b border-border">
        <h2 className="text-sm font-semibold text-foreground">Outstanding Credits</h2>
        <p className="text-xs text-muted-foreground mt-0.5">
          Unapplied payments and credit notes that can settle this document.
        </p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border bg-muted/30">
              {["Date", "Reference", "Source", "Open amount", "Apply", ""].map((col, i) => (
                <th
                  key={col || i}
                  className={cn(
                    "px-4 py-2.5 text-xs font-medium text-muted-foreground uppercase tracking-wide",
                    i === 3 ? "text-right" : "text-left",
                  )}
                >
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {credits.map((credit) => (
              <tr key={credit.line_id} className="border-b border-border last:border-0 align-top">
                <td className="px-4 py-3 text-muted-foreground tabular-nums text-xs whitespace-nowrap">
                  {formatDate(credit.date)}
                </td>
                <td className="max-w-[14rem] px-4 py-3 text-foreground">
                  <span className="block truncate" title={credit.ref ?? credit.move_name}>
                    {credit.move_name}
                  </span>
                </td>
                <td className="px-4 py-3 text-muted-foreground text-xs">
                  {OUTSTANDING_SOURCE_LABELS[credit.source]}
                </td>
                <td className="px-4 py-3 text-right font-medium tabular-nums">
                  {formatCurrency(credit.open_amount, credit.currency)}
                </td>
                <td className="px-4 py-3">
                  <input
                    type="number"
                    min={0}
                    step="0.01"
                    disabled={!canApply || applyingId === credit.line_id}
                    value={amounts[credit.line_id] ?? cleanDecimalInput(credit.suggested_amount)}
                    onChange={(e) =>
                      setAmounts((prev) => ({ ...prev, [credit.line_id]: e.target.value }))
                    }
                    className="h-8 w-28 rounded-md border border-input bg-background px-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-60"
                  />
                </td>
                <td className="px-4 py-3">
                  <button
                    type="button"
                    disabled={!canApply || applyingId === credit.line_id}
                    title={!canApply ? "You don't have permission to apply credits" : undefined}
                    onClick={() => void apply(credit.line_id, credit.suggested_amount)}
                    className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
                  >
                    {applyingId === credit.line_id && <Loader2 className="size-3.5 animate-spin" />}
                    Apply
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {rowError && (
          <div className="flex items-center gap-2 px-4 py-3 text-sm text-destructive border-t border-border">
            <AlertCircle className="size-4 shrink-0" />
            {rowError.message}
          </div>
        )}
      </div>
    </div>
  );
}
