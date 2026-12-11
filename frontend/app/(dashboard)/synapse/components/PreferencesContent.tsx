"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Loader2 } from "lucide-react";

import { fetchMySettings, updateMySettings } from "@/lib/synapse";
import { queryKeys } from "@/lib/query-keys";
import { formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";

/** Your own Synapse preferences (ADR 0001 D6). Each toggle saves on change. */
export function PreferencesContent() {
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.synapse.mySettings(),
    queryFn: fetchMySettings,
  });
  const mutation = useMutation({
    mutationFn: updateMySettings,
    onSuccess: (saved) => {
      qc.setQueryData(queryKeys.synapse.mySettings(), saved);
      toast("Saved");
    },
  });
  const enterToSend = data?.enter_to_send ?? true;

  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-border bg-card/50 px-5 py-3.5">
        <p className="text-[11px] text-muted-foreground">Synapse</p>
        <h1 className="text-base font-semibold leading-tight text-foreground">Preferences</h1>
      </div>
      <div className="mx-auto w-full max-w-2xl px-4 py-5">
        {(error || mutation.error) && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formErrorFrom(error ?? mutation.error)}
          </div>
        )}
        <div className="rounded-xl border border-border bg-card">
          <div className="rounded-t-xl border-b border-border bg-muted/20 px-4 py-3">
            <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              Writing messages
            </h2>
          </div>
          <label className="flex items-start gap-3 px-4 py-4">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={enterToSend}
              disabled={isLoading || mutation.isPending}
              onChange={(e) => mutation.mutate({ enter_to_send: e.target.checked })}
            />
            <span>
              <span className="flex items-center gap-2 text-sm font-medium text-foreground">
                Enter sends the message
                {mutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
              </span>
              <span className="mt-0.5 block text-xs text-muted-foreground">
                {enterToSend
                  ? "Shift+Enter starts a new line."
                  : "Enter starts a new line; Ctrl+Enter (⌘+Enter on Mac) sends."}
              </span>
            </span>
          </label>
        </div>
        <p className="mt-4 text-xs text-muted-foreground">
          Tip: press Shift+Esc anywhere in Synapse to mark every chat and thread as read.
        </p>
      </div>
    </div>
  );
}
