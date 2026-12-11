"use client";

import { useState } from "react";

import { Bell, BellOff, Pin, PinOff } from "lucide-react";

import { type ChannelSummary, setChannelMuted, setChannelPinned } from "@/lib/synapse";
import { formErrorFrom, fieldErrorsFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useSynapseStore } from "@/store/synapse-store";

import { cn } from "@/lib/utils";

/** Pin / mute toggles for one chat in a list (ADR 0001 D6). Rendered beside the
 *  row's button — not inside it, since a button can't hold buttons. */
export function ChatStateActions({
  chat,
  onChanged,
  className,
}: {
  chat: ChannelSummary;
  onChanged: (updated: ChannelSummary) => void;
  className?: string;
}) {
  const setMutedInStore = useSynapseStore((s) => s.setChannelMuted);
  const [busy, setBusy] = useState(false);

  const run = async (action: () => Promise<ChannelSummary>) => {
    setBusy(true);
    try {
      const updated = await action();
      setMutedInStore(updated.id, updated.is_muted);
      onChanged(updated);
    } catch (err) {
      toast(
        fieldErrorsFrom(err).pinned ?? formErrorFrom(err, "Couldn't update this chat.") ?? "",
        "error",
      );
    } finally {
      setBusy(false);
    }
  };

  const btn =
    "flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40";
  return (
    <div className={cn("flex items-center gap-0.5", className)}>
      <button
        type="button"
        disabled={busy}
        onClick={() => run(() => setChannelPinned(chat.id, !chat.is_pinned))}
        className={btn}
        aria-label={chat.is_pinned ? "Unpin chat" : "Pin chat"}
        title={chat.is_pinned ? "Unpin chat" : "Pin chat to the top"}
      >
        {chat.is_pinned ? <PinOff className="size-3.5" /> : <Pin className="size-3.5" />}
      </button>
      <button
        type="button"
        disabled={busy}
        onClick={() => run(() => setChannelMuted(chat.id, !chat.is_muted))}
        className={btn}
        aria-label={chat.is_muted ? "Unmute chat" : "Mute chat"}
        title={chat.is_muted ? "Unmute chat" : "Mute — no unread badge or reminder emails"}
      >
        {chat.is_muted ? <Bell className="size-3.5" /> : <BellOff className="size-3.5" />}
      </button>
    </div>
  );
}

/** Small pinned / muted / draft markers next to a chat's name. */
export function ChatStateMarkers({ chat }: { chat: ChannelSummary }) {
  return (
    <>
      {chat.is_pinned && (
        <Pin className="size-3 shrink-0 text-muted-foreground" aria-label="Pinned" />
      )}
      {chat.is_muted && (
        <BellOff className="size-3 shrink-0 text-muted-foreground" aria-label="Muted" />
      )}
      {chat.has_draft && (
        <span className="shrink-0 text-[10px] font-medium text-amber-600 dark:text-amber-400">
          Draft
        </span>
      )}
    </>
  );
}
