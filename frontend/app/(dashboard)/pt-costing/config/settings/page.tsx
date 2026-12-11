"use client";

/** `cost_per_man_hour`/`margin_percentage` — snapshotted onto every new
 *  estimate at creation (§CostEstimate.man_hour_rate docstring), so changing
 *  these never retro-prices an estimate already in flight. */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchCostingSettings,
  updateCostingSettings,
  type CostingSettings,
} from "@/lib/pt-costing";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function SettingsContent() {
  const qc = useQueryClient();
  const { data: settings, isLoading } = useQuery({
    queryKey: queryKeys.ptCosting.settings(),
    queryFn: fetchCostingSettings,
  });

  // Seeds the draft once, the first time `settings` arrives — not on every
  // render reached while `settings` is already loaded. `CostingSettings`
  // carries no `version` field, so (unlike the estimate detail page) there's
  // no way to tell "the server sent something new" apart from "the local
  // draft just changed"; comparing `seeded !== settings` by reference (this
  // page's earlier, broken version) made every keystroke re-trigger the
  // reseed, since a freshly-typed draft object is never reference-equal to
  // the original fetched one — it snapped the field straight back on every
  // character. Guarding on `!seeded` instead means the reseed can only ever
  // fire once; the mutation's own `onSuccess` below re-seeds explicitly
  // after a save, which is the one other moment the draft should move.
  const [seeded, setSeeded] = useState<CostingSettings | null>(null);
  if (settings && !seeded) {
    setSeeded(settings);
  }
  const costPerManHour = seeded?.cost_per_man_hour ?? "0";
  const marginPercentage = seeded?.margin_percentage ?? "0";
  function setCostPerManHour(value: string) {
    setSeeded((current) => ({
      cost_per_man_hour: value,
      margin_percentage: current?.margin_percentage ?? "0",
    }));
  }
  function setMarginPercentage(value: string) {
    setSeeded((current) => ({
      cost_per_man_hour: current?.cost_per_man_hour ?? "0",
      margin_percentage: value,
    }));
  }

  const save = useMutation({
    mutationFn: () =>
      updateCostingSettings({
        cost_per_man_hour: costPerManHour,
        margin_percentage: marginPercentage,
      }),
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.ptCosting.settings(), updated);
      setSeeded(updated);
    },
  });

  if (isLoading) {
    return <div className="p-6 text-sm text-muted-foreground">Loading settings…</div>;
  }

  return (
    <div className="p-6 max-w-md">
      <h1 className="text-sm font-semibold text-foreground mb-4">Cost Estimate Settings</h1>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <div>
          <label htmlFor="pt-cost-per-man-hour" className="block text-xs font-medium text-muted-foreground mb-1">
            Cost per Man Hour
          </label>
          <input
            id="pt-cost-per-man-hour"
            value={costPerManHour}
            onChange={(e) => setCostPerManHour(e.target.value)}
            inputMode="decimal"
            className="w-full h-9 rounded-md border border-border bg-background px-3 text-sm"
          />
        </div>
        <div>
          <label htmlFor="pt-margin-percentage" className="block text-xs font-medium text-muted-foreground mb-1">
            Margin Percentage (%)
          </label>
          <input
            id="pt-margin-percentage"
            value={marginPercentage}
            onChange={(e) => setMarginPercentage(e.target.value)}
            inputMode="decimal"
            className="w-full h-9 rounded-md border border-border bg-background px-3 text-sm"
          />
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

export default function PtCostingSettingsPage() {
  return (
    <PermissionGate appId="pt_costing" action="configure" fallback={<AccessDenied />}>
      <SettingsContent />
    </PermissionGate>
  );
}
