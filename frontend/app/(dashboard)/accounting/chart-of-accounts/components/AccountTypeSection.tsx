"use client";

import { Archive, Pencil, RefreshCw, Trash2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { type AccountResponse } from "@/lib/accounting";
import { SortHeader } from "@/components/shared/SortHeader";
import { ariaSort, type SortState } from "@/lib/list-sort";
import { AccountClassBadge } from "../../components/ui/AccountClassBadge";
import { Money } from "../../components/ui/Money";

export function AccountTypeSection({
  title,
  accounts,
  onRowClick,
  onArchive,
  onReactivate,
  onEdit,
  onDelete,
  canEdit = false,
  canToggle = false,
  canDelete = false,
  togglingId,
  sortState,
  onSort,
  subtotal,
  totalCount,
}: {
  title: string;
  /** The rows to show — already filtered by the search and sorted. */
  accounts: AccountResponse[];
  onRowClick?: (account: AccountResponse) => void;
  onArchive: (account: AccountResponse) => void;
  onReactivate: (id: string) => void;
  onEdit?: (account: AccountResponse) => void;
  onDelete?: (account: AccountResponse) => void;
  canEdit?: boolean;
  canToggle?: boolean;
  canDelete?: boolean;
  togglingId: string | null;
  sortState: SortState;
  onSort: (field: string) => void;
  /** Balance of every account of this type — not just the rows a search left
   *  on screen, so a filtered view never shows a misleading class total. */
  subtotal: number;
  /** How many accounts of this type exist before the search filter. */
  totalCount: number;
}) {
  if (accounts.length === 0) return null;

  const hasActions = canEdit || canToggle || canDelete;
  const isFiltered = accounts.length !== totalCount;
  const thBase = "py-2 pr-4 font-semibold";

  return (
    <section>
      <div className="flex items-center gap-2 border-b border-border pb-2">
        <h2 className="text-sm font-bold tracking-tight text-foreground">{title}</h2>
        <span className="text-xs font-medium text-muted-foreground">
          ({isFiltered ? `${accounts.length} of ${totalCount}` : accounts.length})
        </span>
      </div>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-[11px] uppercase tracking-wider text-muted-foreground">
            <th aria-sort={ariaSort("code", sortState)} className={cn("w-28 pl-3 text-left", thBase)}>
              <SortHeader field="code" state={sortState} onSort={onSort}>Code</SortHeader>
            </th>
            <th aria-sort={ariaSort("name", sortState)} className={cn("text-left", thBase)}>
              <SortHeader field="name" state={sortState} onSort={onSort}>Name</SortHeader>
            </th>
            <th aria-sort={ariaSort("type", sortState)} className={cn("w-28 text-left", thBase)}>
              <SortHeader field="type" state={sortState} onSort={onSort}>Type</SortHeader>
            </th>
            <th aria-sort={ariaSort("reconcilable", sortState)} className={cn("w-32 text-left", thBase)}>
              <SortHeader field="reconcilable" state={sortState} onSort={onSort}>Reconcilable</SortHeader>
            </th>
            <th aria-sort={ariaSort("balance", sortState)} className={cn("w-36 text-right", thBase)}>
              <SortHeader field="balance" state={sortState} onSort={onSort} align="right">Balance</SortHeader>
            </th>
            <th aria-sort={ariaSort("status", sortState)} className="w-20 py-2 pr-3 text-left font-semibold">
              <SortHeader field="status" state={sortState} onSort={onSort}>Status</SortHeader>
            </th>
            {hasActions && <th className="w-28 py-2 pr-3 text-right font-semibold" />}
          </tr>
        </thead>
        <tbody>
          {accounts.map((account) => {
            const isToggling = togglingId === account.id;
            return (
              <tr
                key={account.id}
                onClick={() => onRowClick?.(account)}
                className={cn(
                  "border-b border-border/50 transition-colors",
                  onRowClick && "cursor-pointer hover:bg-muted/30",
                  !account.is_active && "opacity-50",
                )}
              >
                <td className="py-2.5 pl-3 pr-4 font-mono text-xs font-medium text-muted-foreground">
                  {account.code}
                </td>
                <td className="max-w-[320px] truncate py-2.5 pr-4 font-medium text-foreground" title={account.name}>
                  {account.name}
                </td>
                <td className="py-2.5 pr-4">
                  <AccountClassBadge type={account.type} />
                </td>
                <td className="py-2.5 pr-4">
                  {account.is_reconcilable && (
                    <span className="inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">
                      Reconcilable
                    </span>
                  )}
                </td>
                <td className="py-2.5 pr-4 text-right">
                  <Money value={account.balance ?? "0"} sign />
                </td>
                <td className="py-2.5 pr-3">
                  <span
                    className={cn(
                      "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
                      account.is_active
                        ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400"
                        : "bg-muted text-muted-foreground",
                    )}
                  >
                    {account.is_active ? "Active" : "Archived"}
                  </span>
                </td>
                {hasActions && (
                  <td className="py-2.5 pr-3 text-right" onClick={(e) => e.stopPropagation()}>
                    <div className="flex items-center justify-end gap-1">
                      {canEdit && (
                        <button
                          type="button"
                          onClick={() => onEdit?.(account)}
                          className="inline-flex size-7 items-center justify-center rounded-md border border-border text-muted-foreground transition-colors hover:bg-muted/50 hover:text-foreground"
                          title="Edit account"
                          aria-label={`Edit ${account.code} ${account.name}`}
                        >
                          <Pencil className="size-3.5" />
                        </button>
                      )}
                      {canToggle && (
                        account.is_active ? (
                          <button
                            type="button"
                            disabled={isToggling}
                            onClick={() => onArchive(account)}
                            className="inline-flex size-7 items-center justify-center rounded-md border border-border text-muted-foreground transition-colors hover:bg-amber-50 hover:text-amber-600 disabled:cursor-not-allowed disabled:opacity-50 dark:hover:bg-amber-900/20"
                            title="Archive account (mark inactive)"
                            aria-label={`Archive ${account.code} ${account.name}`}
                          >
                            <Archive className="size-3.5" />
                          </button>
                        ) : (
                          <button
                            type="button"
                            disabled={isToggling}
                            onClick={() => onReactivate(account.id)}
                            className="inline-flex size-7 items-center justify-center rounded-md border border-border text-muted-foreground transition-colors hover:bg-emerald-50 hover:text-emerald-600 disabled:cursor-not-allowed disabled:opacity-50 dark:hover:bg-emerald-900/20"
                            title="Restore account"
                            aria-label={`Restore ${account.code} ${account.name}`}
                          >
                            <RefreshCw className="size-3.5" />
                          </button>
                        )
                      )}
                      {canDelete && (
                        <button
                          type="button"
                          onClick={() => onDelete?.(account)}
                          className="inline-flex size-7 items-center justify-center rounded-md border border-border text-muted-foreground transition-colors hover:bg-destructive/10 hover:text-destructive disabled:cursor-not-allowed disabled:opacity-50"
                          title="Delete account permanently"
                          aria-label={`Delete ${account.code} ${account.name}`}
                        >
                          <Trash2 className="size-3.5" />
                        </button>
                      )}
                    </div>
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
        <tfoot>
          <tr className="border-t border-border">
            <td colSpan={4} className="py-2.5 pl-3 pr-4 text-right text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              {isFiltered ? `Subtotal (all ${totalCount} accounts)` : "Subtotal"}
            </td>
            <td className="py-2.5 pr-4 text-right">
              <Money value={subtotal} strong sign />
            </td>
            <td className="py-2.5 pr-3" />
            {hasActions && <td className="py-2.5 pr-3" />}
          </tr>
        </tfoot>
      </table>
    </section>
  );
}
