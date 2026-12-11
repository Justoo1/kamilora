"use client";

import { create } from "zustand";

export type ChannelKind = "dm" | "channel" | "group";

/**
 * Client-only Synapse UI state: unread badges (driven by the inbox fetch and live
 * SSE events) and per-channel composer drafts.
 *
 * Unread is tracked per channel plus its `kind`, so the sidebar can badge "Direct
 * Messages" and "Channels" separately. `extraUnread` holds the non-channel inbox
 * items (pending channel invites + Chatter notifications) so the aggregate "Inbox"
 * badge reflects everything the backend counts in `total_unread`.
 *
 * The top bar splits that total over two icons: `noticeUnread` (the part of
 * `extraUnread` that is invites + Chatter notifications) badges the bell; the
 * rest — chats, followed threads, mentions in muted chats — badges the chat icon.
 */
interface SynapseState {
  unreadByChannel: Record<string, number>;
  channelKind: Record<string, ChannelKind>;
  extraUnread: number;
  noticeUnread: number;

  /** Replace the unread snapshot from a fresh /inbox fetch. */
  seedFromInbox: (p: {
    byChannel: Record<string, number>;
    kinds: Record<string, ChannelKind>;
    extra: number;
    notices: number;
  }) => void;
  /** Increment a channel's unread count (a live message arrived). */
  bumpUnread: (channelId: string, kind?: ChannelKind) => void;
  /** Chats the user muted — live messages there don't raise a badge (D6). */
  mutedChannels: Set<string>;
  seedMuted: (ids: string[]) => void;
  setChannelMuted: (channelId: string, muted: boolean) => void;
  /** Zero a channel's unread count (the user opened/read it). */
  clearUnread: (channelId: string) => void;

  drafts: Record<string, string>;
  setDraft: (channelId: string, body: string) => void;

  /** User ids currently online (an open Synapse SSE connection). */
  onlineUserIds: Set<string>;
  /** Replace the whole set from a fresh /synapse/presence snapshot fetch. */
  seedPresence: (ids: string[]) => void;
  /** Live-patch a single user's online status from an SSE `presence` event. */
  setUserOnline: (userId: string, online: boolean) => void;
}

function sumValues(record: Record<string, number>): number {
  return Object.values(record).reduce((a, b) => a + b, 0);
}

// Stable fallback for `onlineUserIds` — guards against a hot-reloaded store
// instance momentarily missing this field (a known Zustand/Fast-Refresh
// pitfall when a new slice is added to an already-mounted store), so a stale
// module swap degrades to "nobody shows online" instead of crashing the page.
const EMPTY_ONLINE_IDS: ReadonlySet<string> = new Set();

export const useSynapseStore = create<SynapseState>((set) => ({
  unreadByChannel: {},
  channelKind: {},
  extraUnread: 0,
  noticeUnread: 0,

  seedFromInbox: ({ byChannel, kinds, extra, notices }) =>
    set((state) => ({
      unreadByChannel: byChannel,
      channelKind: { ...state.channelKind, ...kinds },
      extraUnread: extra,
      noticeUnread: Math.min(notices, extra),
    })),

  mutedChannels: new Set(),
  seedMuted: (ids) => set({ mutedChannels: new Set(ids) }),
  setChannelMuted: (channelId, muted) =>
    set((state) => {
      const next = new Set(state.mutedChannels);
      if (muted) next.add(channelId);
      else next.delete(channelId);
      const byChannel = { ...state.unreadByChannel };
      if (muted) delete byChannel[channelId];
      return { mutedChannels: next, unreadByChannel: byChannel };
    }),

  bumpUnread: (channelId, kind) =>
    set((state) => {
      // A muted chat raises no badge (ADR 0001 D6).
      if (state.mutedChannels?.has(channelId)) return state;
      return {
        unreadByChannel: {
          ...state.unreadByChannel,
          [channelId]: (state.unreadByChannel[channelId] ?? 0) + 1,
        },
        channelKind: kind
          ? { ...state.channelKind, [channelId]: kind }
          : state.channelKind,
      };
    }),

  clearUnread: (channelId) =>
    set((state) => {
      if (!state.unreadByChannel[channelId]) return state;
      const byChannel = { ...state.unreadByChannel };
      delete byChannel[channelId];
      return { unreadByChannel: byChannel };
    }),

  drafts: {},
  setDraft: (channelId, body) =>
    set((state) => ({ drafts: { ...state.drafts, [channelId]: body } })),

  onlineUserIds: new Set(),
  seedPresence: (ids) => set({ onlineUserIds: new Set(ids) }),
  setUserOnline: (userId, online) =>
    set((state) => {
      const next = new Set(state.onlineUserIds);
      if (online) next.add(userId);
      else next.delete(userId);
      return { onlineUserIds: next };
    }),
}));

// ── Derived selectors (pass to useSynapseStore for primitive subscriptions) ──

export const selectTotalUnread = (s: SynapseState): number =>
  sumValues(s.unreadByChannel) + s.extraUnread;

/** The bell: pending invites + unread Chatter notifications. */
export const selectNoticeUnread = (s: SynapseState): number => s.noticeUnread;

/** The chat icon: everything else — chats, followed threads, muted mentions. */
export const selectChatUnread = (s: SynapseState): number =>
  sumValues(s.unreadByChannel) + s.extraUnread - s.noticeUnread;

export const selectDmUnread = (s: SynapseState): number =>
  Object.entries(s.unreadByChannel).reduce(
    (acc, [id, n]) => acc + (s.channelKind[id] === "dm" ? n : 0),
    0,
  );

export const selectChannelUnread = (s: SynapseState): number =>
  Object.entries(s.unreadByChannel).reduce(
    (acc, [id, n]) => acc + (s.channelKind[id] !== "dm" ? n : 0),
    0,
  );

export const selectOnlineUserIds = (s: SynapseState): ReadonlySet<string> =>
  s.onlineUserIds ?? EMPTY_ONLINE_IDS;
