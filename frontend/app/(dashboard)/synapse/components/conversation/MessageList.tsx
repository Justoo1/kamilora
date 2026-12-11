"use client";

import { type RefObject, useEffect, useRef } from "react";

import { ArrowDown, Loader2 } from "lucide-react";

import type { ChannelLayout, ChannelMessage, RecordCard } from "@/lib/synapse";

import { type AvatarUser, MessageItem, type SaveEdit } from "./MessageItem";
import { PostCard } from "./PostCard";

const GROUP_WINDOW_MS = 5 * 60 * 1000;

/** The scrolling timeline. Works out day separators and same-author grouping;
 *  each row renders through the memoised ``MessageItem`` — or, in a
 *  Posts-layout channel, a ``PostCard`` per post. */
export function MessageList({
  scrollRef,
  messages,
  hasOlder,
  loadingOlder,
  onLoadOlder,
  detached,
  onJumpToLatest,
  myId,
  myUser,
  amAdmin,
  highlightedId,
  dayKey,
  timeLabel,
  onReply,
  onSaveEdit,
  onRequestDelete,
  onShowHistory,
  onToggleReaction,
  onOpenThread,
  threadLabel,
  onTogglePin,
  cards,
  registerRef,
  layout = "chat",
  isChannel = false,
}: {
  scrollRef: RefObject<HTMLDivElement | null>;
  messages: ChannelMessage[];
  /** More history exists above the loaded window. */
  hasOlder: boolean;
  loadingOlder: boolean;
  onLoadOlder: () => void;
  /** The window is parked on old history and doesn't reach the newest message. */
  detached: boolean;
  onJumpToLatest: () => void;
  myId: string | null;
  myUser: AvatarUser;
  amAdmin: boolean;
  highlightedId: string | null;
  dayKey: (iso: string) => string;
  timeLabel: (iso: string) => string;
  onReply: (message: ChannelMessage) => void;
  onSaveEdit: SaveEdit;
  onRequestDelete: (messageId: string) => void;
  onShowHistory?: (message: ChannelMessage) => void;
  onToggleReaction?: (messageId: string, emoji: string) => void;
  onOpenThread?: (message: ChannelMessage) => void;
  /** "3 replies · 10:42" for a message with a thread, else null. */
  threadLabel?: (message: ChannelMessage) => string | null;
  onTogglePin?: (message: ChannelMessage) => void;
  cards?: Map<string, RecordCard>;
  registerRef: (id: string, el: HTMLDivElement | null) => void;
  layout?: ChannelLayout;
  /** A named channel: its top-level posts can carry a subject. */
  isChannel?: boolean;
}) {
  const posts = layout === "posts" && !!onOpenThread;
  // Load the next older page when the top of the timeline scrolls into view.
  const topSentinel = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const el = topSentinel.current;
    const root = scrollRef.current;
    if (!el || !root || !hasOlder || loadingOlder) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) onLoadOlder();
      },
      // Start fetching a little before the very top is reached.
      { root, rootMargin: "200px 0px 0px 0px" },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [scrollRef, hasOlder, loadingOlder, onLoadOlder]);

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      <div
        ref={scrollRef}
        className={posts ? "flex-1 overflow-y-auto bg-muted/20 px-4 py-4" : "flex-1 space-y-1 overflow-y-auto px-4 py-4"}
      >
        <div ref={topSentinel} aria-hidden="true" />
        {loadingOlder && (
          <div className="flex justify-center py-2 text-muted-foreground">
            <Loader2
              className="size-4 animate-spin"
              aria-label="Loading older messages"
            />
          </div>
        )}
        {!hasOlder && messages.length > 0 && (
          <p className="py-2 text-center text-[11px] text-muted-foreground">
            This is the beginning of the conversation.
          </p>
        )}
        {messages.length === 0 && (
          <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
            {posts ? "No posts yet — start one." : "No messages yet — say hello."}
          </div>
        )}
        {messages.map((message, idx) => {
          const prev = messages[idx - 1];
          const day = dayKey(message.created_at);
          const showDay = !prev || dayKey(prev.created_at) !== day;
          const mine = message.author?.id === myId;
          const deleted = message.deleted_at != null;
          if (posts && onOpenThread) {
            return (
              <PostCard
                key={message.id}
                message={message}
                mine={mine}
                myUser={myUser}
                myId={myId}
                dayLabel={showDay ? day : null}
                timeLabel={timeLabel}
                highlighted={highlightedId === message.id}
                canDelete={(mine || amAdmin) && !deleted}
                onSaveEdit={onSaveEdit}
                onRequestDelete={onRequestDelete}
                onShowHistory={onShowHistory}
                onToggleReaction={onToggleReaction}
                onOpenThread={onOpenThread}
                onTogglePin={onTogglePin}
                cards={cards}
                registerRef={registerRef}
                allowSubject={isChannel && message.kind !== "system"}
              />
            );
          }
          const grouped =
            !!prev &&
            !showDay &&
            !message.reply_to &&
            prev.author?.id === message.author?.id &&
            new Date(message.created_at).getTime() -
              new Date(prev.created_at).getTime() <
              GROUP_WINDOW_MS;
          return (
            <MessageItem
              key={message.id}
              message={message}
              mine={mine}
              myUser={myUser}
              grouped={grouped}
              dayLabel={showDay ? day : null}
              timeLabel={timeLabel(message.created_at)}
              highlighted={highlightedId === message.id}
              canDelete={(mine || amAdmin) && !deleted}
              onReply={onReply}
              onSaveEdit={onSaveEdit}
              onRequestDelete={onRequestDelete}
              onShowHistory={onShowHistory}
              myId={myId}
              onToggleReaction={onToggleReaction}
              onOpenThread={onOpenThread}
              threadLabel={threadLabel ? threadLabel(message) : null}
              onTogglePin={onTogglePin}
              cards={cards}
              registerRef={registerRef}
              allowSubject={isChannel && message.kind !== "system"}
            />
          );
        })}
      </div>
      {detached && (
        <button
          type="button"
          onClick={onJumpToLatest}
          className="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground shadow-md hover:bg-muted"
        >
          <ArrowDown className="size-3.5" /> Jump to latest messages
        </button>
      )}
    </div>
  );
}
