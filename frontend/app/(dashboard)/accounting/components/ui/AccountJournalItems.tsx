"use client";

import { useRouter } from "next/navigation";
import { AlertCircle } from "lucide-react";
import { cn } from "@/lib/utils";
import type { AccountLedger } from "@/lib/accounting";
import { richTextToPlain } from "@/lib/rich-text";
import { useSettings } from "@/context/settings-context";
import { Money } from "./Money";
import { ledger as t } from "./table-styles";

/**
 * Running-balance journal-items table for one account. Each row links to its
 * journal entry's slide-over (deep-link param on the journal-entries page).
 */
export function AccountJournalItems({
  ledger,
  partnerNames,
  loading,
  error,
  currency = "USD",
}: {
  ledger: AccountLedger | null;
  partnerNames: Map<string, string>;
  loading: boolean;
  error: string | null;
  currency?: string;
}) {
  const router = useRouter();
  // Company date format (CB-04/05) — never the browser's locale.
  const { formatDate } = useSettings();

  if (error) {
    return (
      <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        <AlertCircle className="size-4 shrink-0" />
        {error}
      </div>
    );
  }

  return (
    <div className={t.card}>
      <div className={t.scroll}>
        <table className={t.table}>
          <thead>
            <tr>
              <th className={t.th} style={{ width: 110 }}>Date</th>
              <th className={t.th} style={{ width: 150 }}>Entry</th>
              <th className={t.th}>Journal</th>
              <th className={t.th}>Label / Partner</th>
              <th className={t.thRight} style={{ width: 120 }}>Debit</th>
              <th className={t.thRight} style={{ width: 120 }}>Credit</th>
              <th className={t.thRight} style={{ width: 130 }}>Balance</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              Array.from({ length: 6 }).map((_, i) => (
                <tr key={i} className="animate-pulse border-b border-border">
                  {Array.from({ length: 7 }).map((__, j) => (
                    <td key={j} className="px-4 py-3"><div className="h-3 w-full rounded bg-muted" /></td>
                  ))}
                </tr>
              ))
            ) : !ledger || ledger.lines.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-14 text-center text-sm text-muted-foreground">
                  No journal items posted to this account yet.
                </td>
              </tr>
            ) : (
              ledger.lines.map((line) => (
                <tr
                  key={line.id}
                  onClick={() => router.push(`/accounting/journal-entries?entry=${line.moveId}`)}
                  className={cn(t.row, t.rowClickable)}
                >
                  <td className={cn(t.cell, "font-mono text-xs", t.muted)}>{formatDate(line.date)}</td>
                  <td className={t.cell}><span className={t.ref}>{line.ref}</span></td>
                  <td className={cn(t.cell, t.muted)}>{line.journalName || "—"}</td>
                  <td className={t.cell}>
                    <div className="font-medium text-foreground">{richTextToPlain(line.label)}</div>
                    {line.partnerId && partnerNames.get(line.partnerId) && (
                      <div className="text-xs text-muted-foreground">{partnerNames.get(line.partnerId)}</div>
                    )}
                  </td>
                  <td className={cn(t.cell, "text-right")}>
                    <Money value={line.debit} currency={currency} dashZero />
                  </td>
                  <td className={cn(t.cell, "text-right")}>
                    <Money value={line.credit} currency={currency} dashZero />
                  </td>
                  <td className={cn(t.cell, "text-right")}>
                    <Money value={line.runningBalance} currency={currency} strong />
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
