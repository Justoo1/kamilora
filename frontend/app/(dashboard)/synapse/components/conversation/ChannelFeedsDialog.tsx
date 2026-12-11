"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Loader2 } from "lucide-react";

import {
  fetchChannelFeeds,
  fetchFeeds,
  subscribeFeed,
  unsubscribeFeed,
} from "@/lib/synapse";
import { queryKeys } from "@/lib/query-keys";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";

import { Modal } from "@/components/shared/Modal";

/** Which module feeds post into this channel (ADR 0001 D10). Channel admins
 *  only; each feed is offered only if you can read its module. */
export function ChannelFeedsDialog({
  channelId,
  onClose,
}: {
  channelId: string;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const { data: available = [], isLoading: loadingFeeds } = useQuery({
    queryKey: queryKeys.synapse.feeds(),
    queryFn: fetchFeeds,
  });
  const { data: subscribed = [], isLoading: loadingSubs } = useQuery({
    queryKey: queryKeys.synapse.channelFeeds(channelId),
    queryFn: () => fetchChannelFeeds(channelId),
  });
  const on = new Set(subscribed.map((f) => f.key));

  const mutation = useMutation({
    mutationFn: ({ key, enable }: { key: string; enable: boolean }) =>
      enable ? subscribeFeed(channelId, key) : unsubscribeFeed(channelId, key),
    onSuccess: (items) => {
      qc.setQueryData(queryKeys.synapse.channelFeeds(channelId), items);
      toast("Saved");
    },
  });
  const error = mutation.error
    ? (fieldErrorsFrom(mutation.error).key ?? formErrorFrom(mutation.error))
    : null;

  return (
    <Modal open onClose={onClose} title="Channel feeds">
      <p className="mb-3 text-xs text-muted-foreground">
        A feed posts updates from another module into this channel as system messages,
        each with a link to its record.
      </p>
      {loadingFeeds || loadingSubs ? (
        <div className="flex justify-center py-6 text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : available.length === 0 ? (
        <p className="py-4 text-center text-sm text-muted-foreground">
          No feeds are available to you. A feed is offered when you can open its module.
        </p>
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {available.map((f) => (
            <li key={f.key}>
              <label className="flex items-center gap-3 px-3 py-2.5">
                <input
                  type="checkbox"
                  checked={on.has(f.key)}
                  disabled={mutation.isPending}
                  onChange={(e) => mutation.mutate({ key: f.key, enable: e.target.checked })}
                />
                <span className="text-sm text-foreground">{f.label}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
      {error && (
        <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {error}
        </div>
      )}
      <div className="mt-4 flex justify-end">
        <button
          onClick={onClose}
          className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50"
        >
          Done
        </button>
      </div>
    </Modal>
  );
}
