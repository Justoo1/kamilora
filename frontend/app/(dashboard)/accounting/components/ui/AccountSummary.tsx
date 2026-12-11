import { Link2 } from "lucide-react";
import { cn } from "@/lib/utils";
import type { AccountLedger } from "@/lib/accounting";
import { AccountClassBadge } from "./AccountClassBadge";
import { Money } from "./Money";

export interface AccountMeta {
  code: string;
  name: string;
  type: string;
  is_reconcilable: boolean;
}

function Stat({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{label}</p>
      <p className="mt-0.5 font-mono text-lg font-bold tabular-nums">{children}</p>
    </div>
  );
}

/** Header strip for an account drill-down: identity + debit/credit/balance/items. */
export function AccountSummary({
  account,
  ledger,
  currency = "USD",
}: {
  account: AccountMeta;
  ledger: AccountLedger | null;
  currency?: string;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-8 gap-y-4 rounded-xl border border-border bg-card px-5 py-4 shadow-sm">
      <div className="min-w-0 flex-1">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">Account</p>
        <div className="mt-1 flex flex-wrap items-center gap-2.5">
          <span className="font-mono text-base text-muted-foreground">{account.code}</span>
          <span className="text-base font-semibold text-foreground">{account.name}</span>
          <AccountClassBadge type={account.type} />
          {account.is_reconcilable && (
            <span className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
              <Link2 className="size-3" />
              Reconcilable
            </span>
          )}
        </div>
      </div>
      <Stat label="Total Debit">
        {ledger ? <Money value={ledger.totalDebit} currency={currency} /> : "—"}
      </Stat>
      <Stat label="Total Credit">
        {ledger ? <Money value={ledger.totalCredit} currency={currency} /> : "—"}
      </Stat>
      <Stat label="Balance">
        {ledger ? (
          <span className={cn(ledger.balance < 0 && "text-destructive")}>
            <Money value={ledger.balance} currency={currency} sign />
          </span>
        ) : (
          "—"
        )}
      </Stat>
      <Stat label="Items">{ledger ? ledger.count : "—"}</Stat>
    </div>
  );
}
