"use client";

import { useQuery } from "@tanstack/react-query";

import { Loader2, Pin, X } from "lucide-react";

import { type ChannelMessage, fetchPins } from "@/lib/synapse";
import { queryKeys } from "@/lib/query-keys";

import { UserAvatar } from "@/components/shared/UserAvatar";

/** The channel's pinned messages (ADR 0001 D7). Picking one jumps to it. */
export function PinnedPanel({
  channelId,
  timeLabel,
  onJump,
  onClose,
}: {
  channelId: string;
  timeLabel: (iso: string) => string;
  onJump: (message: ChannelMessage) => void;
  onClose: () => void;
}) {
  const { data: pins = [], isLoading } = useQuery({
    queryKey: queryKeys.synapse.pins(channelId),
    queryFn: () => fetchPins(channelId),
    staleTime: 0,
  });

  return (
    <div className="border-b border-border bg-card/50 px-4 py-2.5">
      <div className="mb-1.5 flex items-center gap-2">
        <Pin className="size-3.5 text-muted-foreground" />
        <h2 className="flex-1 text-xs font-semibold text-foreground">Pinned messages</h2>
        <button
          onClick={onClose}
          className="rounded p-0.5 text-muted-foreground hover:bg-muted"
          aria-label="Close pinned messages"
          title="Close pinned messages"
        >
          <X className="size-3.5" />
        </button>
      </div>
      {isLoading ? (
        <div className="flex justify-center py-3 text-muted-foreground">
          <Loader2 className="size-4 animate-spin" />
        </div>
      ) : pins.length === 0 ? (
        <p className="py-2 text-xs text-muted-foreground">
          Nothing pinned yet. Pin a message from its hover menu.
        </p>
      ) : (
        <div className="max-h-56 space-y-1 overflow-y-auto">
          {pins.map((m) => (
            <button
              key={m.id}
              type="button"
              onClick={() => onJump(m)}
              className="flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left hover:bg-muted/50"
            >
              <UserAvatar user={m.author} size="sm" />
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5">
                  <span className="truncate text-xs font-medium text-foreground">
                    {m.author?.full_name || m.author?.email || "Former member"}
                  </span>
                  <span className="shrink-0 text-[10px] text-muted-foreground">
                    {timeLabel(m.created_at)}
                  </span>
                </div>
                <p className="truncate text-xs text-muted-foreground">
                  {m.body || (m.attachments.length ? `${m.attachments.length} file(s)` : "")}
                </p>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
