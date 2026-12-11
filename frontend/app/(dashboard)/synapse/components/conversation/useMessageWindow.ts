"use client";

import { useCallback, useRef, useState } from "react";

import {
  type ChannelMessage,
  type MessageCursor,
  MESSAGE_PAGE_SIZE,
  listMessages,
} from "@/lib/synapse";

/** Most pages fetched to close a gap (reconnect catch-up, jumping to an older
 *  search hit) before giving up and reloading around the target instead. */
const MAX_GAP_PAGES = 10;

const cursorOf = (m: ChannelMessage): MessageCursor => ({
  created_at: m.created_at,
  id: m.id,
});

const ZERO_UUID = "00000000-0000-0000-0000-000000000000";

const isFull = (page: ChannelMessage[]) => page.length >= MESSAGE_PAGE_SIZE;

/** Append ``incoming`` to ``prev`` without duplicates (live events can race a fetch). */
function mergeNewer(
  prev: ChannelMessage[],
  incoming: ChannelMessage[],
): ChannelMessage[] {
  if (incoming.length === 0) return prev;
  const seen = new Set(prev.map((m) => m.id));
  const fresh = incoming.filter((m) => !seen.has(m.id));
  return fresh.length ? [...prev, ...fresh] : prev;
}

/**
 * The slice of a conversation held in memory (D13). A conversation opens on the
 * newest page only; older pages load as the user scrolls up; a reconnect
 * fetches just what was missed. Nothing ever loads the whole history.
 *
 * ``detached`` is true while the window is parked on older history (after
 * jumping to an old search hit) and no longer reaches the newest message —
 * live messages are then not appended (they would leave a gap) and the UI
 * offers "Jump to latest" instead.
 */
export function useMessageWindow(channelId: string) {
  const [messages, setMessages] = useState<ChannelMessage[]>([]);
  const [hasOlder, setHasOlder] = useState(false);
  const [detached, setDetached] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  // Mirrors of state for async callbacks, so they never act on a stale window.
  const messagesRef = useRef<ChannelMessage[]>([]);
  const detachedRef = useRef(false);
  const loadingOlderRef = useRef(false);

  const commit = useCallback(
    (
      next: ChannelMessage[],
      opts: { hasOlder?: boolean; detached?: boolean } = {},
    ) => {
      messagesRef.current = next;
      setMessages(next);
      if (opts.hasOlder !== undefined) setHasOlder(opts.hasOlder);
      if (opts.detached !== undefined) {
        detachedRef.current = opts.detached;
        setDetached(opts.detached);
      }
    },
    [],
  );

  const update = useCallback(
    (fn: (prev: ChannelMessage[]) => ChannelMessage[]) => {
      const next = fn(messagesRef.current);
      if (next !== messagesRef.current) {
        messagesRef.current = next;
        setMessages(next);
      }
    },
    [],
  );

  /** Replace the window with the newest page. */
  const loadLatest = useCallback(async () => {
    const page = await listMessages(channelId, { limit: MESSAGE_PAGE_SIZE });
    commit(page, { hasOlder: isFull(page), detached: false });
    return page;
  }, [channelId, commit]);

  /** Prepend the page just older than the oldest loaded message. */
  const loadOlder = useCallback(async () => {
    const oldest = messagesRef.current[0];
    if (!oldest || loadingOlderRef.current) return;
    loadingOlderRef.current = true;
    setLoadingOlder(true);
    try {
      const page = await listMessages(channelId, {
        limit: MESSAGE_PAGE_SIZE,
        before: cursorOf(oldest),
      });
      const seen = new Set(messagesRef.current.map((m) => m.id));
      commit([...page.filter((m) => !seen.has(m.id)), ...messagesRef.current], {
        hasOlder: isFull(page),
      });
    } finally {
      loadingOlderRef.current = false;
      setLoadingOlder(false);
    }
  }, [channelId, commit]);

  /** A live message arrived: append it unless the window is parked on old history. */
  const appendLive = useCallback(
    (message: ChannelMessage) => {
      if (detachedRef.current) return false;
      update((prev) => mergeNewer(prev, [message]));
      return true;
    },
    [update],
  );

  /** After a reconnect: fetch only the messages newer than the newest loaded one. */
  const catchUp = useCallback(async () => {
    if (detachedRef.current) return;
    let newest = messagesRef.current[messagesRef.current.length - 1];
    if (!newest) {
      await loadLatest();
      return;
    }
    for (let i = 0; i < MAX_GAP_PAGES; i++) {
      const page = await listMessages(channelId, {
        limit: MESSAGE_PAGE_SIZE,
        after: cursorOf(newest),
      });
      update((prev) => mergeNewer(prev, page));
      if (!isFull(page)) return;
      newest = page[page.length - 1];
    }
    // Missed more than MAX_GAP_PAGES pages — the newest page is what matters.
    await loadLatest();
  }, [channelId, loadLatest, update]);

  /**
   * Make sure ``target`` is in the window. If it's older than what's loaded,
   * fill the gap page by page; if the gap is too wide, park the window on the
   * target's own page instead (``detached``).
   */
  const ensureLoaded = useCallback(
    async (target: Pick<ChannelMessage, "id" | "created_at">) => {
      if (messagesRef.current.some((m) => m.id === target.id)) return;
      // (target time, the smallest uuid): every message from that instant on,
      // so the first page fetched starts with the target itself.
      const fromTarget: MessageCursor = { created_at: target.created_at, id: ZERO_UUID };
      const oldest = messagesRef.current[0];
      if (oldest && Date.parse(target.created_at) < Date.parse(oldest.created_at)) {
        let gap: ChannelMessage[] = [];
        let from = fromTarget;
        for (let i = 0; i < MAX_GAP_PAGES; i++) {
          const page = await listMessages(channelId, { limit: MESSAGE_PAGE_SIZE, after: from });
          const reachedIdx = page.findIndex((m) => m.id === oldest.id);
          if (reachedIdx >= 0) {
            gap = [...gap, ...page.slice(0, reachedIdx)];
            commit([...gap, ...messagesRef.current]);
            // What's before the target is unknown, so older history may remain.
            setHasOlder(true);
            return;
          }
          gap = [...gap, ...page];
          if (!isFull(page)) break;
          from = cursorOf(page[page.length - 1]);
        }
      }
      // Too far back (or not before the window): show the target's own page.
      const page = await listMessages(channelId, { limit: MESSAGE_PAGE_SIZE, after: fromTarget });
      commit(page, { hasOlder: true, detached: true });
    },
    [channelId, commit],
  );

  return {
    messages,
    hasOlder,
    detached,
    loadingOlder,
    loadLatest,
    loadOlder,
    appendLive,
    catchUp,
    ensureLoaded,
    update,
  };
}
