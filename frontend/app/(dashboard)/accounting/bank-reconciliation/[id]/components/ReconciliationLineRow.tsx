"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight, Trash2, Undo2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { Money } from "../../../components/ui/Money";
import { ledger } from "../../../components/ui/table-styles";
import type { BankStatementLineResponse } from "@/lib/accounting";
import { useSettings } from "@/context/settings-context";

interface Props {
  line: BankStatementLineResponse;
  isActive: boolean;
  onSelect: () => void;
  onRequestUndo: () => void;
  onRequestDelete: () => void;
  canEdit: boolean;
}

export function ReconciliationLineRow({ line, isActive, onSelect, onRequestUndo, onRequestDelete, canEdit }: Props) {
  const [expanded, setExpanded] = useState(false);
  const { formatDate } = useSettings();
  const amount = parseFloat(line.amount || "0");

  function handleUndo(e: React.MouseEvent) {
    e.stopPropagation();
    onRequestUndo();
  }

  function handleDelete(e: React.MouseEvent) {
    e.stopPropagation();
    onRequestDelete();
  }

  return (
    <>
      <tr
        className={cn(
          ledger.row,
          "cursor-pointer transition-colors",
          line.is_reconciled
            ? "bg-emerald-50/60 dark:bg-emerald-950/20 hover:bg-emerald-50 dark:hover:bg-emerald-950/30"
            : isActive
            ? "bg-primary/8 shadow-[inset_3px_0_0_hsl(var(--primary))]"
            : "hover:bg-muted/30"
        )}
        onClick={line.is_reconciled ? () => setExpanded((v) => !v) : onSelect}
      >
        {/* Expand / status indicator */}
        <td className="w-8 pl-3 pr-1 py-3 text-center">
          {line.is_reconciled ? (
            <button
              onClick={(e) => { e.stopPropagation(); setExpanded((v) => !v); }}
              aria-label={expanded ? "Hide matched entries" : "Show matched entries"}
              aria-expanded={expanded}
              title={expanded ? "Hide matched entries" : "Show matched entries"}
              className="text-muted-foreground hover:text-foreground"
            >
              {expanded ? (
                <ChevronDown className="size-3.5" />
              ) : (
                <ChevronRight className="size-3.5" />
              )}
            </button>
          ) : (
            <div className={cn(
              "mx-auto size-2 rounded-full",
              isActive ? "bg-primary" : "bg-muted-foreground/30"
            )} />
          )}
        </td>

        {/* Date */}
        <td className={cn(ledger.cell, ledger.muted, "whitespace-nowrap text-xs w-[100px]")}>
          {line.date ? formatDate(line.date) : "—"}
        </td>

        {/* Reference */}
        <td className={cn(ledger.cell, "max-w-[180px]")}>
          <span className="block truncate text-xs font-medium text-foreground" title={line.payment_ref ?? undefined}>
            {line.payment_ref ?? "—"}
          </span>
          {line.narration && (
            <span className="block truncate text-[10px] text-muted-foreground" title={line.narration}>
              {line.narration}
            </span>
          )}
        </td>

        {/* Partner */}
        <td className={cn(ledger.cell, ledger.muted, "max-w-[120px] text-xs hidden lg:table-cell")}>
          <span className="block truncate" title={line.partner_name ?? undefined}>{line.partner_name ?? "—"}</span>
        </td>

        {/* Amount */}
        <td className={cn(ledger.cell, "text-right w-[110px]")}>
          <Money value={amount} sign strong />
        </td>

        {/* Running balance */}
        <td className={cn(ledger.cell, "text-right w-[110px] hidden xl:table-cell")}>
          {line.running_balance != null ? (
            <Money value={line.running_balance} />
          ) : (
            <span className="text-muted-foreground/50">—</span>
          )}
        </td>

        {/* Status / actions */}
        <td className={cn(ledger.cell, "text-right w-[100px]")}>
          {line.is_reconciled ? (
            <div className="flex items-center justify-end gap-2">
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400">
                ✓ Done
              </span>
              {canEdit && (
                <button
                  onClick={handleUndo}
                  className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40"
                  title="Undo reconciliation"
                  aria-label="Undo reconciliation"
                >
                  <Undo2 className="size-3.5" />
                </button>
              )}
            </div>
          ) : (
            <div className="flex items-center justify-end gap-1.5">
              <button
                onClick={(e) => { e.stopPropagation(); onSelect(); }}
                className={cn(
                  "rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                  isActive
                    ? "bg-primary text-primary-foreground"
                    : "bg-muted text-muted-foreground hover:bg-primary/10 hover:text-primary"
                )}
              >
                {isActive ? "Matching…" : "Match"}
              </button>
              {canEdit && (
                <button
                  onClick={handleDelete}
                  className="rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive disabled:opacity-40"
                  title="Delete line"
                  aria-label="Delete line"
                >
                  <Trash2 className="size-3.5" />
                </button>
              )}
            </div>
          )}
        </td>
      </tr>

      {/* Expanded matched entries */}
      {line.is_reconciled && expanded && line.matched_move_lines.length > 0 && (
        line.matched_move_lines.map((m) => (
          <tr key={m.move_line_id} className="bg-emerald-50/40 dark:bg-emerald-950/10">
            <td />
            <td colSpan={2} className="px-4 py-1.5 text-[11px] text-muted-foreground">
              <span className="font-mono font-medium text-primary" title={m.move_ref}>{m.move_ref}</span>
              {m.partner_name && (
                <span className="ml-2 text-muted-foreground">{m.partner_name}</span>
              )}
            </td>
            <td className="hidden lg:table-cell" />
            <td className="px-4 py-1.5 text-right">
              <Money value={m.amount} sign className="text-[11px]" />
            </td>
            <td className="hidden xl:table-cell" />
            <td />
          </tr>
        ))
      )}
    </>
  );
}
