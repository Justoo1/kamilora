"use client";

import { useEffect } from "react";
import { useAuth } from "@/context/auth-context";
import { type ChannelKind, useSynapseStore } from "@/store/synapse-store";
import { type ChannelMessage, synapseStreamUrl } from "@/lib/synapse";
import { getSupportSession } from "@/lib/support-session";
import {
  VOICE_ANSWERED_EVENT,
  VOICE_ENDED_EVENT,
  VOICE_RING_EVENT,
  VOICE_SIGNAL_EVENT,
  VOICE_UPDATE_EVENT,
} from "@/lib/voice-calls";

/**
 * Detail of the `synapse:message` DOM event dispatched when a live message
 * arrives. Conversation views listen for this to append in realtime.
 */
export interface SynapseMessageEvent {
  message: ChannelMessage & { channel_type?: string };
}

export const SYNAPSE_MESSAGE_EVENT = "synapse:message";
export const SYNAPSE_READ_EVENT = "synapse:read";
/** A message was edited or soft-deleted elsewhere — conversations patch in place. */
export const SYNAPSE_MESSAGE_UPDATED_EVENT = "synapse:message-updated";
/**
 * Messages were hard-deleted by the retention-purge job — the rows no longer
 * exist, so conversations must remove them by id rather than patch in place.
 */
export interface SynapseMessagesPurgedEvent {
  channel_id: string;
  message_ids: string[];
}
export const SYNAPSE_MESSAGES_PURGED_EVENT = "synapse:messages-purged";
/** Inbox contents changed (chatter notification or channel invite) — refetch. */
export const SYNAPSE_INBOX_REFRESH_EVENT = "synapse:inbox-refresh";
/** A Chatter notification arrived — detail carries { res_model, res_id, ... }. */
export const SYNAPSE_CHATTER_EVENT = "synapse:chatter";
/** A calendar invite, reminder, or update arrived — the calendar page (if
 * mounted) refetches its events/invitations; fires app-wide since this rides
 * the same always-on SSE connection as the rest of Synapse. */
export const CALENDAR_REFRESH_EVENT = "calendar:refresh";
/** The stream dropped and came back. Live events sent while it was down are
 *  lost, so an open conversation fetches what it missed (``after`` cursor). */
export const SYNAPSE_RECONNECTED_EVENT = "synapse:reconnected";
/** Someone reacted / un-reacted — detail: { channel_id, message_id, thread_root_id, reactions }. */
export const SYNAPSE_REACTION_EVENT = "synapse:reaction";
/** A reply was posted in a thread — detail: the reply + ``root_thread`` (new counts). */
export const SYNAPSE_THREAD_REPLY_EVENT = "synapse:thread-reply";
/** Someone is typing — detail: { channel_id, thread_root_id, user }. */
export const SYNAPSE_TYPING_EVENT = "synapse:typing";
/** You were added to or removed from a record's team chat (D11) —
 *  detail: { channel_id, member }. */
export const SYNAPSE_ACCESS_EVENT = "synapse:access";
/** A channel's settings or admins changed — detail: { channel_id }; an open
 *  conversation re-reads the channel. */
export const SYNAPSE_CHANNEL_UPDATED_EVENT = "synapse:channel-updated";
/** AI catch-up progress (D12) — detail: { request_id, channel_id, delta? | done+text? | error? }. */
export const SYNAPSE_CATCHUP_EVENT = "synapse:catchup";

/**
 * Opens the Synapse SSE stream for the authenticated user and fans events out
 * to the unread store + DOM CustomEvents. Mounted once (in the Synapse layout).
 * EventSource auto-reconnects on blips.
 */
export function useSynapseEvents(): void {
  const { state } = useAuth();
  const accessToken =
    state.status === "authenticated" ? state.accessToken : null;
  const bumpUnread = useSynapseStore((s) => s.bumpUnread);
  const setUserOnline = useSynapseStore((s) => s.setUserOnline);

  useEffect(() => {
    // A support session (lib/support-session.ts) reads the school as its
    // support account; the stream would be the operator's own.
    if (!accessToken || getSupportSession()) return;

    const es = new EventSource(synapseStreamUrl(accessToken));

    const parse = (ev: MessageEvent) => {
      try {
        return JSON.parse(ev.data);
      } catch {
        return null;
      }
    };

    const onMessage = (ev: MessageEvent) => {
      const payload = parse(ev);
      if (!payload) return;
      const message = payload.data as ChannelMessage & { channel_type?: string };
      bumpUnread(message.channel_id, message.channel_type as ChannelKind);
      window.dispatchEvent(
        new CustomEvent<SynapseMessageEvent>(SYNAPSE_MESSAGE_EVENT, {
          detail: { message },
        }),
      );
    };

    const onMessageUpdated = (ev: MessageEvent) => {
      const payload = parse(ev);
      if (!payload) return;
      window.dispatchEvent(
        new CustomEvent<SynapseMessageEvent>(SYNAPSE_MESSAGE_UPDATED_EVENT, {
          detail: { message: payload.data },
        }),
      );
    };

    const onMessagesPurged = (ev: MessageEvent) => {
      const payload = parse(ev);
      if (!payload) return;
      window.dispatchEvent(
        new CustomEvent<SynapseMessagesPurgedEvent>(SYNAPSE_MESSAGES_PURGED_EVENT, {
          detail: payload.data,
        }),
      );
    };

    const onRead = (ev: MessageEvent) => {
      const payload = parse(ev);
      if (!payload) return;
      window.dispatchEvent(
        new CustomEvent(SYNAPSE_READ_EVENT, { detail: payload.data }),
      );
    };

    const onInboxRefresh = () => {
      window.dispatchEvent(new CustomEvent(SYNAPSE_INBOX_REFRESH_EVENT));
    };

    // A chatter notification also fans out a record-scoped event so an open
    // Chatter widget can live-refresh its own thread.
    const onNotification = (ev: MessageEvent) => {
      onInboxRefresh();
      const payload = parse(ev);
      if (payload?.data) {
        window.dispatchEvent(
          new CustomEvent(SYNAPSE_CHATTER_EVENT, { detail: payload.data }),
        );
      }
    };

    const onCalendarEvent = () => {
      window.dispatchEvent(new CustomEvent(CALENDAR_REFRESH_EVENT));
    };

    // The server sends "hello" each time the stream opens; any hello after the
    // first means EventSource reconnected.
    let opened = false;
    const onHello = () => {
      if (opened) window.dispatchEvent(new CustomEvent(SYNAPSE_RECONNECTED_EVENT));
      opened = true;
    };

    // Forward a payload as-is to a DOM event the conversation views listen for.
    const forward = (name: string) => (ev: MessageEvent) => {
      const payload = parse(ev);
      if (payload?.data) window.dispatchEvent(new CustomEvent(name, { detail: payload.data }));
    };
    const onReaction = forward(SYNAPSE_REACTION_EVENT);
    const onTyping = forward(SYNAPSE_TYPING_EVENT);
    const onCatchup = forward(SYNAPSE_CATCHUP_EVENT);
    const onChannelUpdated = forward(SYNAPSE_CHANNEL_UPDATED_EVENT);
    const onAccess = (ev: MessageEvent) => {
      forward(SYNAPSE_ACCESS_EVENT)(ev);
      onInboxRefresh();
    };
    const onThreadReply = (ev: MessageEvent) => {
      forward(SYNAPSE_THREAD_REPLY_EVENT)(ev);
      onInboxRefresh(); // followed-thread unread lives in the inbox
    };

    // Voice calls (owner, 2026-12-02): ringing and call set-up ride this connection too.
    const onCallRing = forward(VOICE_RING_EVENT);
    const onCallAnswered = forward(VOICE_ANSWERED_EVENT);
    const onCallUpdate = forward(VOICE_UPDATE_EVENT);
    const onCallSignal = forward(VOICE_SIGNAL_EVENT);
    const onCallEnded = forward(VOICE_ENDED_EVENT);

    const onPresence = (ev: MessageEvent) => {
      const payload = parse(ev);
      if (!payload?.data) return;
      setUserOnline(payload.data.user_id, payload.data.online);
    };

    es.addEventListener("hello", onHello);
    // Someone @mentioned you — the inbox (Mentions) and badge refresh (D15).
    es.addEventListener("mention", onInboxRefresh as EventListener);
    es.addEventListener("reaction_changed", onReaction as EventListener);
    es.addEventListener("typing", onTyping as EventListener);
    es.addEventListener("catchup", onCatchup as EventListener);
    es.addEventListener("channel_updated", onChannelUpdated as EventListener);
    es.addEventListener("thread_reply", onThreadReply as EventListener);
    es.addEventListener("channel_access", onAccess as EventListener);
    es.addEventListener("message", onMessage as EventListener);
    es.addEventListener("message_edited", onMessageUpdated as EventListener);
    es.addEventListener("message_deleted", onMessageUpdated as EventListener);
    es.addEventListener("messages_purged", onMessagesPurged as EventListener);
    es.addEventListener("read", onRead as EventListener);
    es.addEventListener("notification", onNotification as EventListener);
    es.addEventListener("invite", onInboxRefresh as EventListener);
    es.addEventListener("calendar_invite", onCalendarEvent as EventListener);
    es.addEventListener("calendar_reminder", onCalendarEvent as EventListener);
    es.addEventListener("calendar_updated", onCalendarEvent as EventListener);
    es.addEventListener("presence", onPresence as EventListener);
    es.addEventListener("call_ring", onCallRing as EventListener);
    es.addEventListener("call_answered", onCallAnswered as EventListener);
    es.addEventListener("call_update", onCallUpdate as EventListener);
    es.addEventListener("call_signal", onCallSignal as EventListener);
    es.addEventListener("call_ended", onCallEnded as EventListener);
    es.onerror = () => {
      // Network blip / backend restart — EventSource retries on its own.
    };

    return () => {
      es.removeEventListener("hello", onHello);
      es.removeEventListener("mention", onInboxRefresh as EventListener);
      es.removeEventListener("reaction_changed", onReaction as EventListener);
      es.removeEventListener("typing", onTyping as EventListener);
      es.removeEventListener("catchup", onCatchup as EventListener);
      es.removeEventListener("channel_updated", onChannelUpdated as EventListener);
      es.removeEventListener("thread_reply", onThreadReply as EventListener);
      es.removeEventListener("channel_access", onAccess as EventListener);
      es.removeEventListener("message", onMessage as EventListener);
      es.removeEventListener("message_edited", onMessageUpdated as EventListener);
      es.removeEventListener("message_deleted", onMessageUpdated as EventListener);
      es.removeEventListener("messages_purged", onMessagesPurged as EventListener);
      es.removeEventListener("read", onRead as EventListener);
      es.removeEventListener("notification", onNotification as EventListener);
      es.removeEventListener("invite", onInboxRefresh as EventListener);
      es.removeEventListener("calendar_invite", onCalendarEvent as EventListener);
      es.removeEventListener("calendar_reminder", onCalendarEvent as EventListener);
      es.removeEventListener("calendar_updated", onCalendarEvent as EventListener);
      es.removeEventListener("presence", onPresence as EventListener);
      es.removeEventListener("call_ring", onCallRing as EventListener);
      es.removeEventListener("call_answered", onCallAnswered as EventListener);
      es.removeEventListener("call_update", onCallUpdate as EventListener);
      es.removeEventListener("call_signal", onCallSignal as EventListener);
      es.removeEventListener("call_ended", onCallEnded as EventListener);
      es.close();
    };
  }, [accessToken, bumpUnread, setUserOnline]);
}
