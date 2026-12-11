"use client";

import { useCallback, useEffect } from "react";
import { getInbox, getPresence } from "@/lib/synapse";
import {
  SYNAPSE_INBOX_REFRESH_EVENT,
  useSynapseEvents,
} from "@/lib/use-synapse-events";
import { type ChannelKind, useSynapseStore } from "@/store/synapse-store";

/**
 * Headless component mounted in the Synapse layout: opens the realtime SSE
 * stream and seeds the unread store from the inbox (on entry and whenever a
 * chatter notification / channel invite tells us the inbox changed), plus a
 * one-time presence snapshot (live-patched afterward via SSE).
 */
export function SynapseRealtime() {
  useSynapseEvents();
  const seedFromInbox = useSynapseStore((s) => s.seedFromInbox);
  const seedPresence = useSynapseStore((s) => s.seedPresence);
  const seedMuted = useSynapseStore((s) => s.seedMuted);

  const refresh = useCallback(() => {
    getInbox()
      .then((inbox) => {
        const byChannel: Record<string, number> = {};
        const kinds: Record<string, ChannelKind> = {};
        for (const item of inbox.items) {
          byChannel[item.channel_id] = item.unread_count;
          kinds[item.channel_id] = item.channel_type;
        }
        // Everything the server counts that isn't a chat's own unread:
        // notifications, invites, followed threads, mentions in muted chats.
        const inChats = inbox.items.reduce((n, i) => n + i.unread_count, 0);
        const extra = Math.max(inbox.total_unread - inChats, 0);
        // Invites + Chatter notifications badge the bell; the rest, the chat icon.
        const notices =
          (inbox.notifications?.length ?? 0) + (inbox.invites?.length ?? 0);
        seedFromInbox({ byChannel, kinds, extra, notices });
        seedMuted(inbox.muted_channel_ids ?? []);
      })
      .catch(() => {});
  }, [seedFromInbox, seedMuted]);

  useEffect(() => {
    refresh();
    const onRefresh = () => refresh();
    window.addEventListener(SYNAPSE_INBOX_REFRESH_EVENT, onRefresh);
    return () => window.removeEventListener(SYNAPSE_INBOX_REFRESH_EVENT, onRefresh);
  }, [refresh]);

  useEffect(() => {
    getPresence()
      .then((r) => seedPresence(r.online_user_ids))
      .catch(() => {});
  }, [seedPresence]);

  return null;
}
