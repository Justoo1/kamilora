"use client";

import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { SlideOver } from "@/components/shared/SlideOver";
import type { AccountResponse } from "@/lib/accounting";
import { AccountSummary } from "./AccountSummary";
import { AccountJournalItems } from "./AccountJournalItems";
import { useAccountLedger } from "./useAccountLedger";

/**
 * Right slide-over showing an account's journal items (running balance), opened
 * from a Chart-of-Accounts row. Reuses the shared SlideOver chrome (scrim + X +
 * Escape). Pass `account = null` to keep it closed.
 */
export function AccountJournalItemsDrawer({
  account,
  onClose,
  onOpenFullPage,
}: {
  account: AccountResponse | null;
  onClose: () => void;
  /** Called as "Open full page" is followed — lets the list remember its order for the record pager. */
  onOpenFullPage?: (account: AccountResponse) => void;
}) {
  const { ledger, partnerNames, loading, error } = useAccountLedger(account?.id ?? null);

  return (
    <SlideOver
      open={!!account}
      onClose={onClose}
      title={account ? `${account.code} · ${account.name}` : ""}
      width="w-full sm:w-[min(64vw,900px)]"
    >
      {account && (
        <div className="space-y-5">
          <div className="flex items-center justify-between gap-3">
            <p className="flex items-center gap-2 text-xs text-muted-foreground">
              <span>Chart of Accounts</span>
              <span className="opacity-40">/</span>
              <span className="text-foreground/70">Journal Items</span>
            </p>
            <Link
              href={`/accounting/chart-of-accounts/${account.id}`}
              onClick={() => onOpenFullPage?.(account)}
              className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
            >
              Open full page <ArrowUpRight className="size-3.5" />
            </Link>
          </div>

          <AccountSummary account={account} ledger={ledger} />
          <AccountJournalItems
            ledger={ledger}
            partnerNames={partnerNames}
            loading={loading}
            error={error}
          />
        </div>
      )}
    </SlideOver>
  );
}
