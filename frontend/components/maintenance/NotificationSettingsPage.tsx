"use client";

/** Due-date notification thresholds (spec §3.3) — days before `next_action_date`
 * at which the technician/owner/notification-recipient group get notified. */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, X } from "lucide-react";

import {
  fetchMaintenanceSettings,
  updateMaintenanceSettings,
  type MaintenanceSettings,
} from "@/lib/maintenance";
import { queryKeys } from "@/lib/query-keys";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

export function NotificationSettingsPage() {
  return (
    <PermissionGate appId="maintenance" action="configure" fallback={<AccessDenied />}>
      <NotificationSettingsContent />
    </PermissionGate>
  );
}

function NotificationSettingsContent() {
  const qc = useQueryClient();
  const [newValue, setNewValue] = useState("");

  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.maintenance.settings(),
    queryFn: fetchMaintenanceSettings,
  });

  // Re-seed the editable list whenever the server hands back a new
  // settings object (initial load or after a save) — adjusted during
  // render, not in an effect, so a save never paints one stale frame first.
  const [seeded, setSeeded] = useState<{ source: MaintenanceSettings; thresholds: number[] } | null>(
    null,
  );
  if (data && seeded?.source !== data) {
    setSeeded({ source: data, thresholds: data.notification_thresholds });
  }
  const thresholds = seeded?.thresholds ?? [];
  const setThresholds = (next: number[]) =>
    setSeeded((current) => (current ? { ...current, thresholds: next } : current));

  const { mutate: save, isPending: saving, error: saveError, isSuccess } = useMutation({
    mutationFn: () => updateMaintenanceSettings(thresholds),
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.maintenance.settings(), updated);
    },
  });

  function addThreshold() {
    const value = Number(newValue);
    if (!Number.isFinite(value) || value < 0) return;
    if (!thresholds.includes(value)) {
      setThresholds([...thresholds, value].sort((a, b) => b - a));
    }
    setNewValue("");
  }

  function removeThreshold(value: number) {
    setThresholds(thresholds.filter((t) => t !== value));
  }

  return (
    <div className="flex flex-col h-full">
      <div className="px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <p className="text-[11px] text-muted-foreground">Maintenance / Configuration</p>
        <h1 className="text-base font-semibold text-foreground leading-tight">
          Notification Settings
        </h1>
        <p className="text-xs text-muted-foreground mt-0.5">
          Days before a piece of equipment&apos;s next maintenance date to send a
          notice. 0 means &quot;due today&quot;.
        </p>
      </div>

      <div className="flex-1 overflow-auto px-5 py-5 lg:pl-[12%] xl:pl-[16%]">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive mb-4">
            <AlertCircle className="size-4 shrink-0" />
            {messageFor(error)}
          </div>
        )}

        {isLoading ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : (
          <>
            <div className="flex flex-wrap gap-2 mb-4">
              {thresholds.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  No thresholds — due-date notices are off.
                </p>
              ) : (
                thresholds.map((t) => (
                  <span
                    key={t}
                    className="flex items-center gap-1.5 rounded-full bg-muted px-3 py-1 text-xs font-medium text-foreground"
                  >
                    {t} day{t === 1 ? "" : "s"}
                    <button
                      onClick={() => removeThreshold(t)}
                      aria-label={`Remove ${t} days`}
                      className="text-muted-foreground hover:text-destructive"
                    >
                      <X className="size-3" />
                    </button>
                  </span>
                ))
              )}
            </div>

            <div className="flex items-center gap-2 mb-5">
              <input
                type="number"
                min={0}
                value={newValue}
                onChange={(e) => setNewValue(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && addThreshold()}
                placeholder="Days"
                className="w-28 rounded-lg border border-border bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
              <button
                onClick={addThreshold}
                disabled={!newValue.trim()}
                className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-50 transition-colors"
              >
                Add
              </button>
            </div>

            {saveError && (
              <p className="mb-3 text-xs text-destructive">{messageFor(saveError)}</p>
            )}
            {isSuccess && !saving && (
              <p className="mb-3 text-xs text-emerald-600 dark:text-emerald-400">Saved.</p>
            )}
            <button
              onClick={() => save()}
              disabled={saving || thresholds.length === 0}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-xs font-medium text-primary-foreground disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </>
        )}
      </div>
    </div>
  );
}
