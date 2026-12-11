"use client";

import { memo } from "react";

import { CornerDownRight, MessageSquare } from "lucide-react";

import type { ChannelMessage, RecordCard } from "@/lib/synapse";

import { UserAvatar } from "@/components/shared/UserAvatar";

import {
  AnnouncementBanner,
  type AvatarUser,
  HistoryButton,
  MessageActions,
  MessageAvatar,
  MessageContent,
  PinnedNote,
  type SaveEdit,
  authorLabel,
  useMessageEdit,
} from "./MessageItem";
import { ReactionBar } from "./ReactionBar";

import { cn } from "@/lib/utils";

/** One post in a Posts-layout channel (Teams' channel posts): a card with
 *  the subject (or an announcement banner), the text, and its latest replies
 *  under it. Replying opens the thread pane. */
export const PostCard = memo(function PostCard({
  message,
  mine,
  myUser,
  myId,
  dayLabel,
  timeLabel,
  highlighted,
  canDelete,
  onSaveEdit,
  onRequestDelete,
  onShowHistory,
  onToggleReaction,
  onOpenThread,
  onTogglePin,
  cards,
  registerRef,
  allowSubject,
}: {
  message: ChannelMessage;
  mine: boolean;
  myUser: AvatarUser;
  myId: string | null;
  /** Set when this post starts a new day. */
  dayLabel: string | null;
  /** Formats any timestamp (the post's and its replies'). */
  timeLabel: (iso: string) => string;
  highlighted: boolean;
  canDelete: boolean;
  onSaveEdit: SaveEdit;
  onRequestDelete: (messageId: string) => void;
  onShowHistory?: (message: ChannelMessage) => void;
  onToggleReaction?: (messageId: string, emoji: string) => void;
  onOpenThread: (message: ChannelMessage) => void;
  onTogglePin?: (message: ChannelMessage) => void;
  cards?: Map<string, RecordCard>;
  registerRef: (id: string, el: HTMLDivElement | null) => void;
  allowSubject: boolean;
}) {
  const edit = useMessageEdit(message, onSaveEdit, allowSubject);
  const deleted = message.deleted_at != null;
  const announcement = message.is_announcement && !deleted;
  const thread = message.thread;
  const recent = thread?.recent_replies ?? [];
  const hidden = (thread?.reply_count ?? 0) - recent.length;

  return (
    <div ref={(el) => registerRef(message.id, el)}>
      {dayLabel && (
        <div className="my-3 flex items-center justify-center">
          <span className="rounded-full bg-muted px-3 py-0.5 text-[11px] font-medium text-muted-foreground">
            {dayLabel}
          </span>
        </div>
      )}
      <article
        className={cn(
          "group mt-3 rounded-xl border bg-card transition-colors duration-700",
          announcement ? "border-primary/40" : "border-border",
          highlighted && "bg-amber-100/70 dark:bg-amber-900/20",
        )}
        aria-label={message.subject ? `Post: ${message.subject}` : "Post"}
      >
        {announcement && !edit.editing && (
          <AnnouncementBanner subject={message.subject} className="rounded-t-xl px-4 py-3" />
        )}
        <div className="flex gap-3 px-4 py-3">
          <div className="shrink-0">
            <MessageAvatar message={message} mine={mine} myUser={myUser} />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex min-w-0 items-center gap-2">
              <span className="truncate text-xs font-medium text-foreground">
                {authorLabel(message, mine)}
              </span>
              <span className="shrink-0 text-[11px] text-muted-foreground">
                {timeLabel(message.created_at)}
              </span>
              <div className="ml-auto flex items-center">
                {onShowHistory && !edit.editing && (message.edited_at || deleted) && (
                  <HistoryButton message={message} onShowHistory={onShowHistory} />
                )}
                {!edit.editing && !deleted && (
                  <MessageActions
                    message={message}
                    edit={edit}
                    canEdit={mine}
                    canDelete={canDelete}
                    emojiAlign="right"
                    onToggleReaction={onToggleReaction}
                    onTogglePin={onTogglePin}
                    onRequestDelete={onRequestDelete}
                  />
                )}
              </div>
            </div>
            <PinnedNote message={message} />
            <div
              className={cn(
                "text-sm text-foreground",
                deleted && "italic text-muted-foreground",
              )}
            >
              <MessageContent
                message={message}
                edit={edit}
                cards={cards}
                showSubject={!announcement}
                wide
              />
            </div>
            {!deleted && onToggleReaction && (
              <ReactionBar
                reactions={message.reactions ?? []}
                myId={myId}
                onToggle={(emoji) => onToggleReaction(message.id, emoji)}
                align="left"
              />
            )}
          </div>
        </div>

        {(recent.length > 0 || !deleted) && (
          <div className="rounded-b-xl border-t border-border bg-muted/20 px-4 py-2">
            {hidden > 0 && (
              <button
                type="button"
                onClick={() => onOpenThread(message)}
                className="mb-1 text-xs font-medium text-primary hover:underline"
              >
                See all {thread?.reply_count} replies
              </button>
            )}
            {recent.map((r) => (
              <div key={r.id} className="flex gap-2 py-1">
                <UserAvatar user={r.author?.id === myId ? myUser : r.author} size="sm" />
                <div className="min-w-0 flex-1 text-xs">
                  <span className="font-medium text-foreground">
                    {r.author?.id === myId
                      ? "You"
                      : r.author?.full_name || r.author?.email || "Former member"}
                  </span>
                  <span className="ml-2 text-[11px] text-muted-foreground">
                    {timeLabel(r.created_at)}
                  </span>
                  <p
                    className={cn(
                      "line-clamp-2 whitespace-pre-wrap break-words text-foreground",
                      r.is_deleted && "italic text-muted-foreground",
                    )}
                  >
                    {r.is_deleted ? "This reply was deleted" : r.snippet}
                  </p>
                </div>
              </div>
            ))}
            {!deleted && (
              <button
                type="button"
                onClick={() => onOpenThread(message)}
                className="mt-0.5 flex items-center gap-1.5 rounded-md px-1 py-1 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                {recent.length > 0 ? (
                  <CornerDownRight className="size-3.5" />
                ) : (
                  <MessageSquare className="size-3.5" />
                )}
                Reply
              </button>
            )}
          </div>
        )}
      </article>
    </div>
  );
});
