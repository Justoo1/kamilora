"use client";

/**
 * WIP & deferred-revenue posting settings (spec 7).
 *
 * One row for the whole company: the WIP account, the deferred-revenue
 * account, the revenue account a rebalance credits or debits, and the
 * journal it posts through. Single-account by design — this port has no
 * "invoice to a liability account" feature anywhere in Sales or Accounting,
 * so there is only ever one of each, not the legacy system's per-account
 * tracking. See `domain/revenue.py::WipPostingPlan`'s own docstring.
 *
 * The revenue account named here should be the same one customer invoices
 * post to — a rebalance's own revenue leg is only ever the balance of what
 * invoicing already posted, not the whole recognised figure by itself.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { fetchAccounts, fetchJournals } from "@/lib/accounting";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { fetchWipSettings, updateWipSettings, type WipSettings } from "@/lib/study-radar";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function AccountField({
  id,
  label,
  hint,
  value,
  onChange,
  options,
}: {
  id: string;
  label: string;
  hint?: string;
  value: string;
  onChange: (value: string) => void;
  options: { id: string; code: string; name: string }[];
}) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-xs font-medium text-muted-foreground">
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
      >
        <option value="">Not configured</option>
        {options.map((option) => (
          <option key={option.id} value={option.id}>
            {option.code} — {option.name}
          </option>
        ))}
      </select>
      {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

function SettingsContent() {
  const qc = useQueryClient();
  const { data: settings, isLoading } = useQuery({
    queryKey: queryKeys.studyRadar.wipSettings(),
    queryFn: fetchWipSettings,
  });
  const { data: journals = [] } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: fetchJournals,
  });
  const { data: accounts = [] } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: fetchAccounts,
  });
  const assetAccounts = accounts.filter((a) => a.type === "asset" && a.is_active);
  const liabilityAccounts = accounts.filter((a) => a.type === "liability" && a.is_active);
  const revenueAccounts = accounts.filter((a) => a.type === "income" && a.is_active);

  // Seeded once, the first time `settings` arrives -- see the identical
  // reasoning in pt-costing's settings page, which this mirrors: there is no
  // `version` field to tell "the server sent something new" apart from "the
  // local draft just changed", so a reference-equality reseed would snap
  // every keystroke back.
  const [seeded, setSeeded] = useState<WipSettings | null>(null);
  if (settings && !seeded) {
    setSeeded(settings);
  }
  const draft: WipSettings = seeded ?? {
    wip_account_id: null,
    deferred_revenue_account_id: null,
    default_revenue_account_id: null,
    journal_id: null,
  };
  function setField(field: keyof WipSettings, value: string) {
    setSeeded({ ...draft, [field]: value || null });
  }

  const save = useMutation({
    mutationFn: () => updateWipSettings(draft),
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.studyRadar.wipSettings(), updated);
      setSeeded(updated);
    },
  });

  if (isLoading) {
    return <div className="p-6 text-sm text-muted-foreground">Loading settings…</div>;
  }

  return (
    <div className="max-w-md p-6">
      <h1 className="mb-1 text-sm font-semibold text-foreground">
        WIP &amp; Deferred Revenue Settings
      </h1>
      <p className="mb-4 text-xs text-muted-foreground">
        The accounts a study&apos;s rebalance posts to. Every field must be set
        before any study can post.
      </p>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <AccountField
          id="sr-wip-account"
          label="WIP account"
          hint="Asset — earned, unbilled work."
          value={draft.wip_account_id ?? ""}
          onChange={(v) => setField("wip_account_id", v)}
          options={assetAccounts}
        />
        <AccountField
          id="sr-wip-deferred"
          label="Deferred revenue account"
          hint="Liability — billed, unearned revenue."
          value={draft.deferred_revenue_account_id ?? ""}
          onChange={(v) => setField("deferred_revenue_account_id", v)}
          options={liabilityAccounts}
        />
        <AccountField
          id="sr-wip-revenue"
          label="Revenue account"
          hint="Should match the account customer invoices post to."
          value={draft.default_revenue_account_id ?? ""}
          onChange={(v) => setField("default_revenue_account_id", v)}
          options={revenueAccounts}
        />
        <div>
          <label
            htmlFor="sr-wip-journal"
            className="mb-1 block text-xs font-medium text-muted-foreground"
          >
            Journal
          </label>
          <select
            id="sr-wip-journal"
            value={draft.journal_id ?? ""}
            onChange={(e) => setField("journal_id", e.target.value)}
            className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
          >
            <option value="">Not configured</option>
            {journals.map((journal) => (
              <option key={journal.id} value={journal.id}>
                {journal.code} — {journal.name}
              </option>
            ))}
          </select>
        </div>

        {save.error && (
          <p className="text-xs text-destructive">{messageFor(save.error)}</p>
        )}
        <div className="flex items-center gap-2">
          <Button type="submit" disabled={save.isPending}>
            {save.isPending ? "Saving…" : "Save"}
          </Button>
          {save.isSuccess && !save.isPending && (
            <span className="text-xs text-emerald-600 dark:text-emerald-400">Saved.</span>
          )}
        </div>
      </form>
    </div>
  );
}

export default function WipSettingsPage() {
  return (
    <PermissionGate appId="study_radar" action="manage_costing" fallback={<AccessDenied />}>
      <SettingsContent />
    </PermissionGate>
  );
}
