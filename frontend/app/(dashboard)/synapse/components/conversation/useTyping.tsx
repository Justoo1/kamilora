"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { signalTyping } from "@/lib/synapse";
import { SYNAPSE_TYPING_EVENT } from "@/lib/use-synapse-events";

/** How long one typing signal keeps a name on screen (ADR 0001 D5). */
const SHOW_MS = 5000;
/** At most one signal per this long while typing (the server dedupes at 3 s). */
const SEND_EVERY_MS = 3000;

type TypingDetail = {
  channel_id: string;
  thread_root_id: string | null;
  user: { id: string; full_name: string | null; email: string | null } | null;
};

/** Names of people typing in this channel (or this thread), expiring after 5 s. */
export function useTypingNames(channelId: string, threadRootId: string | null): string[] {
  const [typing, setTyping] = useState<Record<string, { name: string; until: number }>>({});

  useEffect(() => {
    const onTyping = (ev: Event) => {
      const d = (ev as CustomEvent<TypingDetail>).detail;
      if (d.channel_id !== channelId || (d.thread_root_id ?? null) !== threadRootId || !d.user)
        return;
      const name = d.user.full_name || d.user.email || "Someone";
      const id = d.user.id;
      setTyping((prev) => ({ ...prev, [id]: { name, until: Date.now() + SHOW_MS } }));
    };
    window.addEventListener(SYNAPSE_TYPING_EVENT, onTyping);
    return () => window.removeEventListener(SYNAPSE_TYPING_EVENT, onTyping);
  }, [channelId, threadRootId]);

  // Drop expired names once a second while anyone is shown.
  const anyone = Object.keys(typing).length > 0;
  useEffect(() => {
    if (!anyone) return;
    const t = setInterval(() => {
      const now = Date.now();
      setTyping((prev) => {
        const next = Object.fromEntries(Object.entries(prev).filter(([, v]) => v.until > now));
        return Object.keys(next).length === Object.keys(prev).length ? prev : next;
      });
    }, 1000);
    return () => clearInterval(t);
  }, [anyone]);

  return Object.values(typing).map((v) => v.name);
}

/** Call on every keystroke; sends at most one typing signal per 3 s. */
export function useTypingSignal(channelId: string, threadRootId: string | null) {
  const last = useRef(0);
  return useCallback(() => {
    const now = Date.now();
    if (now - last.current < SEND_EVERY_MS) return;
    last.current = now;
    signalTyping(channelId, threadRootId).catch(() => {});
  }, [channelId, threadRootId]);
}

export function TypingIndicator({ names }: { names: string[] }) {
  if (names.length === 0) return <div className="h-4" aria-hidden="true" />;
  const text =
    names.length === 1
      ? `${names[0]} is typing…`
      : names.length === 2
        ? `${names[0]} and ${names[1]} are typing…`
        : "Several people are typing…";
  return (
    <p className="h-4 truncate px-4 text-[11px] italic text-muted-foreground" aria-live="polite">
      {text}
    </p>
  );
}
