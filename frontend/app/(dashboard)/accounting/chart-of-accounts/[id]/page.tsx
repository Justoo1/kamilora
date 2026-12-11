"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import Link from "next/link";
import { ArrowLeft, BookOpen, AlertCircle } from "lucide-react";
import {
  fetchAccountsFiltered,
  ACCOUNT_PAGER_SCOPE,
} from "@/lib/accounting";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import {
  AccountingPageHeader,
  AccountSummary,
  AccountJournalItems,
  useAccountLedger,
} from "../../components/ui";

function AccountDetailContent({ accountId }: { accountId: string }) {
  const { ledger, partnerNames, loading, error } = useAccountLedger(accountId);

  const { data: allAccounts = [], error: accountsError, isSuccess: accountsLoaded } = useQuery({
    queryKey: ["accounting", "accounts", "all"],
    queryFn: () => fetchAccountsFiltered(),
    staleTime: 30_000,
  });
  const account = useMemo(
    () => allAccounts.find((a) => a.id === accountId) ?? null,
    [allAccounts, accountId],
  );
  const accountError = accountsError
    ? (accountsError instanceof Error ? accountsError.message : "Failed to load account")
    : null;

  // The account list loaded but this id isn't in it — deleted or never existed (CB-23).
  if (accountsLoaded && !account) {
    return (
      <div className="mx-auto flex w-full max-w-370 flex-col gap-5 p-6">
        <AccountingPageHeader
          crumb={[
            { label: "Accounting", href: "/accounting" },
            { label: "Chart of Accounts", href: "/accounting/chart-of-accounts" },
            { label: "Account" },
          ]}
          title="Account"
        />
        <RecordNotFound
          listHref="/accounting/chart-of-accounts"
          listLabel="Chart of Accounts"
          what="account"
        />
      </div>
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-370 flex-col gap-5 p-6">
      <AccountingPageHeader
        crumb={[
          { label: "Accounting", href: "/accounting" },
          { label: "Chart of Accounts", href: "/accounting/chart-of-accounts" },
          { label: account ? `${account.code} ${account.name}` : "Account" },
        ]}
        title={
          account ? (
            <span className="flex min-w-0 items-center gap-3">
              <span className="shrink-0 font-mono text-xl text-muted-foreground">{account.code}</span>
              <span className="truncate" title={account.name}>{account.name}</span>
            </span>
          ) : (
            "Account"
          )
        }
        actions={
          <>
            <RecordPager
              scope={ACCOUNT_PAGER_SCOPE}
              id={accountId}
              hrefFor={(rid) => `/accounting/chart-of-accounts/${rid}`}
              className="mr-1"
            />
            <Link
              href="/accounting/chart-of-accounts"
              className="inline-flex h-9 items-center gap-1.5 rounded-md border border-border px-3 text-sm font-medium text-muted-foreground hover:bg-muted/50 hover:text-foreground"
            >
              <ArrowLeft className="size-4" />
              Back to accounts
            </Link>
          </>
        }
      />

      {accountError && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {accountError}
        </div>
      )}

      {account && <AccountSummary account={account} ledger={ledger} />}

      <h2 className="flex items-center gap-2 text-base font-semibold text-foreground">
        <BookOpen className="size-4 text-muted-foreground" />
        Journal Items
        {ledger && (
          <span className="rounded-md bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">
            {ledger.count}
          </span>
        )}
      </h2>
      <AccountJournalItems
        ledger={ledger}
        partnerNames={partnerNames}
        loading={loading}
        error={error}
      />
    </div>
  );
}

export default function AccountDetailPage() {
  const params = useParams<{ id: string }>();
  return (
    <PermissionGate appId="accounts" action="read" fallback={<AccessDenied />}>
      <AccountDetailContent accountId={params.id} />
    </PermissionGate>
  );
}
