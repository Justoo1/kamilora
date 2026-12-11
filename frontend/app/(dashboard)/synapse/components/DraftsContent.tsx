"use client";

import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";

import { AlertCircle, Hash, Loader2, PencilLine } from "lucide-react";

import { useSettings } from "@/context/settings-context";
import { channelTitle, conversationHref, fetchDrafts } from "@/lib/synapse";
import { queryKeys } from "@/lib/query-keys";
import { formErrorFrom } from "@/lib/api-errors";

import { UserAvatar } from "@/components/shared/UserAvatar";

/** Every chat with unsent text (ADR 0001 D6, Teams' Drafts view). Drafts are
 *  kept on the server, so this follows you across devices. */
export function DraftsContent() {
  const router = useRouter();
  const { formatDateTime } = useSettings();
  const { data: drafts = [], isLoading, error } = useQuery({
    queryKey: queryKeys.synapse.drafts(),
    queryFn: fetchDrafts,
    staleTime: 0,
  });

  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-border bg-card/50 px-5 py-3.5">
        <p className="text-[11px] text-muted-foreground">Synapse</p>
        <h1 className="text-base font-semibold leading-tight text-foreground">Drafts</h1>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {error ? (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formErrorFrom(error, "Couldn't load your drafts.")}
          </div>
        ) : isLoading ? (
          <div className="flex justify-center py-16 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        ) : drafts.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 py-24 text-center">
            <PencilLine className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">No drafts</p>
            <p className="text-xs text-muted-foreground">
              Anything you type and don&apos;t send is kept here.
            </p>
          </div>
        ) : (
          <div className="overflow-hidden rounded-xl border border-border bg-card">
            {drafts.map((d, idx) => {
              const title = channelTitle({
                name: d.channel_name,
                channel_type: d.channel_type,
                counterpart: d.counterpart,
              });
              return (
                <button
                  key={d.channel_id}
                  type="button"
                  onClick={() => router.push(conversationHref(d.channel_id, d.channel_type))}
                  className={`flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-muted/60 ${
                    idx > 0 ? "border-t border-border" : ""
                  }`}
                >
                  {d.channel_type === "dm" ? (
                    <UserAvatar user={d.counterpart} size="md" />
                  ) : (
                    <div className="flex size-9 items-center justify-center rounded-full bg-primary/10 text-primary">
                      <Hash className="size-4" />
                    </div>
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-medium text-foreground" title={title}>
                        {title}
                      </span>
                      {d.updated_at && (
                        <span className="shrink-0 text-[11px] text-muted-foreground">
                          {formatDateTime(d.updated_at)}
                        </span>
                      )}
                    </div>
                    <p className="truncate text-xs text-muted-foreground">
                      <span className="font-medium text-amber-600 dark:text-amber-400">Draft: </span>
                      {d.preview}
                    </p>
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
