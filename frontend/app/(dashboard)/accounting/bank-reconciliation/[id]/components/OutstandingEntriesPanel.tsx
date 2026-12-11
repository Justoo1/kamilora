"use client";

import { useState, useMemo } from "react";
import { X, Check, AlertCircle } from "lucide-react";
import { cn } from "@/lib/utils";
import { Money } from "../../../components/ui/Money";
import { ledger } from "../../../components/ui/table-styles";
import type { OutstandingEntryResponse, AccountResponse, WriteOffInput } from "@/lib/accounting";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";

interface Props {
  entries: OutstandingEntryResponse[];
  lineAmount: number;
  accounts: AccountResponse[];
  onConfirm: (moveLineIds: string[], writeoff?: WriteOffInput) => Promise<void>;
  onClose: () => void;
}

export function OutstandingEntriesPanel({ entries, lineAmount, accounts, onConfirm, onClose }: Props) {
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [search, setSearch] = useState("");
  const [showWriteOff, setShowWriteOff] = useState(false);
  const [writeoffAccount, setWriteoffAccount] = useState("");
  const [writeoffDescription, setWriteoffDescription] = useState("Write-off difference");
  const [confirming, setConfirming] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const { formatDate } = useSettings();

  const filtered = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return entries;
    return entries.filter(
      (e) =>
        e.move_ref.toLowerCase().includes(q) ||
        (e.partner_name ?? "").toLowerCase().includes(q) ||
        e.account_name.toLowerCase().includes(q)
    );
  }, [entries, search]);

  const selectedSum = useMemo(() => {
    return entries
      .filter((e) => selected.has(e.move_line_id))
      .reduce((sum, e) => sum + Math.abs(parseFloat(e.net_amount || "0")), 0);
  }, [entries, selected]);

  const difference = Math.abs(lineAmount) - selectedSum;
  const needsWriteoff = Math.abs(difference) > 0.01 && selected.size > 0;

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function handleConfirm() {
    if (selected.size === 0) return;
    // The button is disabled until a write-off account is chosen; this is the backstop.
    if (needsWriteoff && !writeoffAccount) {
      setShowWriteOff(true);
      setConfirmError("Choose a write-off account to absorb the difference.");
      return;
    }
    if (needsWriteoff && !writeoffDescription.trim()) {
      setShowWriteOff(true);
      setConfirmError("Write-off description is required.");
      return;
    }
    setConfirming(true);
    setConfirmError(null);
    try {
      await onConfirm(
        Array.from(selected),
        needsWriteoff && writeoffAccount
          ? {
              account_id: writeoffAccount,
              amount: Math.abs(difference).toFixed(6),
              description: writeoffDescription.trim(),
            }
          : undefined
      );
    } catch (err) {
      setConfirmError(
        formErrorFrom(err, "Couldn't save the match. Please try again.") ??
          Object.values(fieldErrorsFrom(err)).join(" "),
      );
    } finally {
      setConfirming(false);
    }
  }

  // Expense accounts for write-off
  const writeoffAccounts = accounts.filter(
    (a) => a.type === "expense" || a.type === "income"
  );

  return (
    <div className="flex h-full flex-col">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-border px-4 py-3">
        <h3 className="text-sm font-semibold text-foreground">Outstanding GL Entries</h3>
        <button
          onClick={onClose}
          aria-label="Close outstanding entries"
          title="Close"
          className="rounded p-1 hover:bg-muted"
        >
          <X className="size-4 text-muted-foreground" />
        </button>
      </div>

      {/* Search */}
      <div className="border-b border-border px-3 py-2">
        <input
          type="text"
          placeholder="Search by reference, partner, account…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          maxLength={255}
          aria-label="Search outstanding entries"
          className="w-full rounded-lg border border-border bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary"
        />
      </div>

      {/* Entries list */}
      <div className="flex-1 overflow-auto">
        {filtered.length === 0 ? (
          <div className="p-6 text-center text-sm text-muted-foreground">
            No outstanding entries found for this journal
          </div>
        ) : (
          <table className="w-full text-xs">
            <thead>
              <tr>
                <th className={cn(ledger.th, "!text-[10px]")} />
                <th className={cn(ledger.th, "!text-[10px]")}>Reference</th>
                <th className={cn(ledger.th, "!text-[10px]")}>Date</th>
                <th className={cn(ledger.th, "!text-[10px]")}>Partner</th>
                <th className={cn(ledger.thRight, "!text-[10px]")}>Amount</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((entry) => {
                const isSelected = selected.has(entry.move_line_id);
                const net = parseFloat(entry.net_amount || "0");
                return (
                  <tr
                    key={entry.move_line_id}
                    className={cn(
                      ledger.row,
                      "cursor-pointer transition-colors",
                      isSelected ? "bg-primary/10" : "hover:bg-muted/30"
                    )}
                    onClick={() => { toggle(entry.move_line_id); setConfirmError(null); }}
                  >
                    <td className="w-8 px-3 py-2 text-center">
                      <div className={cn(
                        "size-4 rounded border transition-colors inline-flex items-center justify-center",
                        isSelected ? "border-primary bg-primary" : "border-border"
                      )}>
                        {isSelected && <Check className="size-2.5 text-primary-foreground" />}
                      </div>
                    </td>
                    <td className="px-3 py-2">
                      <span className={cn(ledger.ref, "!text-xs")} title={entry.move_ref}>{entry.move_ref}</span>
                    </td>
                    <td className={cn("px-3 py-2", ledger.muted)}>
                      {entry.date ? formatDate(entry.date) : "—"}
                    </td>
                    <td
                      className={cn("px-3 py-2 max-w-[100px] truncate", ledger.muted)}
                      title={entry.partner_name ?? undefined}
                    >
                      {entry.partner_name ?? "—"}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <Money value={net} sign />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {/* Summary */}
      {selected.size > 0 && (
        <div className="border-t border-border bg-muted/30 px-4 py-3 space-y-2.5">
          <div className="flex items-center justify-between text-xs">
            <span className="text-muted-foreground">Statement line</span>
            <Money value={lineAmount} sign strong />
          </div>
          <div className="flex items-center justify-between text-xs">
            <span className="text-muted-foreground">Selected GL entries ({selected.size})</span>
            <Money value={selectedSum} sign strong />
          </div>
          {needsWriteoff && (
            <div className="flex items-center justify-between text-xs">
              <span className="text-amber-600 font-medium">Difference</span>
              <Money value={difference} sign strong className="text-amber-600" />
            </div>
          )}

          {/* Write-off form */}
          {needsWriteoff && (
            <div className={cn(
              "rounded-lg border p-3 space-y-2 text-xs",
              showWriteOff ? "border-amber-200 bg-amber-50 dark:bg-amber-950/20" : "border-border"
            )}>
              <button
                type="button"
                onClick={() => setShowWriteOff((v) => !v)}
                className="font-medium text-amber-700 dark:text-amber-400 hover:underline"
              >
                {showWriteOff ? "▾" : "▸"} Write-off difference of {Math.abs(difference).toFixed(2)}
              </button>
              {showWriteOff && (
                <div className="space-y-2 pt-1">
                  <select
                    value={writeoffAccount}
                    onChange={(e) => { setWriteoffAccount(e.target.value); setConfirmError(null); }}
                    aria-label="Write-off account"
                    className="w-full rounded border border-border bg-background px-2 py-1 text-xs"
                  >
                    <option value="">Select write-off account…</option>
                    {writeoffAccounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.code} — {a.name}
                      </option>
                    ))}
                  </select>
                  <input
                    type="text"
                    value={writeoffDescription}
                    onChange={(e) => { setWriteoffDescription(e.target.value); setConfirmError(null); }}
                    placeholder="Write-off description"
                    maxLength={255}
                    aria-label="Write-off description"
                    className="w-full rounded border border-border bg-background px-2 py-1 text-xs"
                  />
                </div>
              )}
            </div>
          )}

          {confirmError && (
            <div className="flex items-start gap-1.5 rounded-md border border-destructive/30 bg-destructive/5 px-2.5 py-2 text-xs text-destructive">
              <AlertCircle className="mt-px size-3.5 shrink-0" />
              {confirmError}
            </div>
          )}

          <button
            onClick={handleConfirm}
            disabled={confirming || (needsWriteoff && !writeoffAccount)}
            title={
              needsWriteoff && !writeoffAccount
                ? "Choose a write-off account to absorb the difference first"
                : undefined
            }
            className="w-full rounded-lg bg-primary py-2 text-xs font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
          >
            {confirming ? "Saving…" : `Confirm Match${needsWriteoff && writeoffAccount ? " with Write-off" : ""}`}
          </button>
        </div>
      )}
    </div>
  );
}
