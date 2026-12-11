"use client";

import { memo, useState } from "react";

import {
  Bot,
  History,
  Megaphone,
  MessageSquare,
  Pencil,
  Pin,
  PinOff,
  Reply,
  SmilePlus,
  Trash2,
} from "lucide-react";

import {
  type ChannelMessage,
  MAX_SUBJECT_LENGTH,
  type RecordCard,
  appLabel,
} from "@/lib/synapse";

const NO_CARDS: Map<string, RecordCard> = new Map();

import { UserAvatar } from "@/components/shared/UserAvatar";

import { AttachmentList } from "./AttachmentView";
import { MentionText } from "./MentionText";
import { RecordCardList } from "./RecordCards";
import { EmojiPicker, ReactionBar } from "./ReactionBar";

import { cn } from "@/lib/utils";

export type AvatarUser = {
  full_name?: string | null;
  email?: string | null;
  picture?: string | null;
} | null;

/** Saves an edit. ``subject`` is passed only when the editor offered one
 *  (null clears it). Rejects with an Error whose message is shown. */
export type SaveEdit = (
  messageId: string,
  body: string,
  subject?: string | null,
) => Promise<void>;

/** The inline editor's state — kept in the row so typing re-renders that row only. */
export function useMessageEdit(
  message: ChannelMessage,
  onSaveEdit: SaveEdit,
  allowSubject: boolean,
) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [subject, setSubject] = useState("");
  const [error, setError] = useState<string | null>(null);

  const start = () => {
    setEditing(true);
    setDraft(message.body ?? "");
    setSubject(message.subject ?? "");
    setError(null);
  };
  const cancel = () => {
    setEditing(false);
    setError(null);
  };
  const save = async () => {
    const body = draft.trim();
    const nextSubject = subject.trim();
    if (!body) {
      setError("Message can't be empty.");
      return;
    }
    if (message.is_announcement && !nextSubject) {
      setError("An announcement needs a subject.");
      return;
    }
    try {
      await onSaveEdit(
        message.id,
        body,
        allowSubject ? nextSubject || null : undefined,
      );
    } catch (err) {
      // Keep the editor open and say why, instead of failing silently.
      setError(err instanceof Error ? err.message : "Couldn't save the edit.");
      return;
    }
    setEditing(false);
    setDraft("");
    setError(null);
  };
  return {
    editing,
    draft,
    setDraft: (v: string) => {
      setDraft(v);
      setError(null);
    },
    subject,
    setSubject: (v: string) => {
      setSubject(v);
      setError(null);
    },
    error,
    allowSubject,
    start,
    cancel,
    save,
  };
}

type EditState = ReturnType<typeof useMessageEdit>;

function MessageEditor({ edit, wide = false }: { edit: EditState; wide?: boolean }) {
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      edit.save();
    }
    if (e.key === "Escape") edit.cancel();
  };
  return (
    <div className="flex flex-col gap-1.5">
      {edit.allowSubject && (
        <input
          value={edit.subject}
          onChange={(e) => edit.setSubject(e.target.value)}
          onKeyDown={onKeyDown}
          maxLength={MAX_SUBJECT_LENGTH}
          placeholder="Subject"
          aria-label="Edit subject"
          className={cn(
            "rounded-lg border border-border bg-background px-2 py-1 text-sm font-semibold outline-none focus:border-primary",
            wide ? "w-full" : "w-56",
          )}
        />
      )}
      <textarea
        value={edit.draft}
        onChange={(e) => edit.setDraft(e.target.value)}
        aria-label="Edit message"
        onKeyDown={onKeyDown}
        rows={2}
        autoFocus
        className={cn(
          "resize-none rounded-lg border border-border bg-background px-2 py-1 text-sm outline-none focus:border-primary",
          wide ? "w-full" : "w-56",
        )}
      />
      <div className="flex items-center gap-2 text-xs">
        <button onClick={edit.save} className="font-medium text-primary">
          Save
        </button>
        <button onClick={edit.cancel} className="text-muted-foreground">
          Cancel
        </button>
      </div>
      {edit.error && (
        <p role="alert" className="text-xs text-destructive">
          {edit.error}
        </p>
      )}
    </div>
  );
}

/** What a message says: quoted reply, subject, text (or the editor), files
 *  and record cards. Shared by the chat bubble and the post card. */
export function MessageContent({
  message,
  edit,
  cards,
  showSubject = true,
  wide = false,
}: {
  message: ChannelMessage;
  edit: EditState;
  cards?: Map<string, RecordCard>;
  /** Off when the subject is already shown as an announcement banner. */
  showSubject?: boolean;
  wide?: boolean;
}) {
  const deleted = message.deleted_at != null;
  return (
    <>
      {message.reply_to && !deleted && (
        <div className="mb-1 border-l-2 border-primary/40 pl-2 text-xs text-muted-foreground">
          <span className="font-medium">{message.reply_to.author_name || "Unknown"}</span>
          <p className="truncate">
            {message.reply_to.is_deleted ? "message deleted" : message.reply_to.snippet}
          </p>
        </div>
      )}

      {deleted ? (
        "This message was deleted"
      ) : edit.editing ? (
        <MessageEditor edit={edit} wide={wide} />
      ) : (
        <>
          {showSubject && message.subject && (
            <p className="mb-0.5 break-words font-semibold text-foreground">{message.subject}</p>
          )}
          {(message.body || message.edited_at) && (
            <span className="whitespace-pre-wrap break-words">
              <MentionText body={message.body ?? ""} mentions={message.mentions ?? []} />
              {message.edited_at && (
                <span className="ml-1 text-[10px] text-muted-foreground">(edited)</span>
              )}
            </span>
          )}
          <AttachmentList attachments={message.attachments ?? []} />
          <RecordCardList refs={message.record_refs ?? []} cards={cards ?? NO_CARDS} />
        </>
      )}
    </>
  );
}

/** The hover toolbar: reply, react, pin, thread, edit, delete. */
export function MessageActions({
  message,
  edit,
  canEdit,
  canDelete,
  emojiAlign,
  onReply,
  onToggleReaction,
  onTogglePin,
  onOpenThread,
  onRequestDelete,
}: {
  message: ChannelMessage;
  edit: EditState;
  canEdit: boolean;
  canDelete: boolean;
  emojiAlign: "left" | "right";
  onReply?: (message: ChannelMessage) => void;
  onToggleReaction?: (messageId: string, emoji: string) => void;
  onTogglePin?: (message: ChannelMessage) => void;
  onOpenThread?: (message: ChannelMessage) => void;
  onRequestDelete: (messageId: string) => void;
}) {
  const [picking, setPicking] = useState(false);
  return (
    <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition group-hover:opacity-100 focus-within:opacity-100">
      {onReply && (
        <button
          onClick={() => onReply(message)}
          className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
          aria-label="Reply"
          title="Reply"
        >
          <Reply className="size-3.5" />
        </button>
      )}
      {onToggleReaction && (
        <span className="relative">
          <button
            onClick={() => setPicking((p) => !p)}
            className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
            aria-label="Add reaction"
            title="Add reaction"
          >
            <SmilePlus className="size-3.5" />
          </button>
          {picking && (
            <EmojiPicker
              align={emojiAlign}
              onPick={(emoji) => onToggleReaction(message.id, emoji)}
              onClose={() => setPicking(false)}
            />
          )}
        </span>
      )}
      {onTogglePin && (
        <button
          onClick={() => onTogglePin(message)}
          className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
          aria-label={message.pinned_at ? "Unpin message" : "Pin message"}
          title={message.pinned_at ? "Unpin message" : "Pin message"}
        >
          {message.pinned_at ? <PinOff className="size-3.5" /> : <Pin className="size-3.5" />}
        </button>
      )}
      {onOpenThread && (
        <button
          onClick={() => onOpenThread(message)}
          className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
          aria-label="Reply in thread"
          title="Reply in thread"
        >
          <MessageSquare className="size-3.5" />
        </button>
      )}
      {canEdit && message.body && (
        <button
          onClick={edit.start}
          className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
          aria-label="Edit message"
          title="Edit message"
        >
          <Pencil className="size-3.5" />
        </button>
      )}
      {canDelete && (
        <button
          onClick={() => onRequestDelete(message.id)}
          className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-destructive"
          aria-label="Delete message"
          title="Delete message"
        >
          <Trash2 className="size-3.5" />
        </button>
      )}
    </div>
  );
}

export function HistoryButton({
  message,
  onShowHistory,
}: {
  message: ChannelMessage;
  onShowHistory: (message: ChannelMessage) => void;
}) {
  return (
    <button
      onClick={() => onShowHistory(message)}
      className="shrink-0 rounded p-1 text-muted-foreground opacity-0 transition hover:bg-muted hover:text-foreground group-hover:opacity-100"
      aria-label="View message history"
      title="View message history"
    >
      <History className="size-3.5" />
    </button>
  );
}

/** "System · App", "You", or the author's name. */
export function authorLabel(message: ChannelMessage, mine: boolean): string {
  if (message.kind === "system") return `System · ${appLabel(message.source_app)}`;
  if (mine) return "You";
  return message.author?.full_name || message.author?.email || "Unknown";
}

export function MessageAvatar({
  message,
  mine,
  myUser,
}: {
  message: ChannelMessage;
  mine: boolean;
  myUser: AvatarUser;
}) {
  return message.kind === "system" ? (
    <div className="flex size-8 items-center justify-center rounded-full bg-muted text-muted-foreground">
      <Bot className="size-4" aria-label="System" />
    </div>
  ) : (
    <UserAvatar user={mine ? myUser : message.author} size="sm" />
  );
}

export function PinnedNote({ message }: { message: ChannelMessage }) {
  if (!message.pinned_at || message.deleted_at != null) return null;
  return (
    <p className="mb-0.5 flex items-center gap-1 text-[10px] font-medium text-amber-600 dark:text-amber-400">
      <Pin className="size-3" />
      Pinned{message.pinned_by ? ` by ${message.pinned_by.full_name}` : ""}
    </p>
  );
}

/** The headline band an announcement opens with. */
export function AnnouncementBanner({
  subject,
  className,
}: {
  subject: string | null;
  /** Rounds the top corners to the card's (no overflow-hidden on cards). */
  className?: string;
}) {
  return (
    <div className={cn("flex items-center gap-2 bg-primary/10 px-3.5 py-2.5 text-primary", className)}>
      <Megaphone className="size-4 shrink-0" aria-hidden="true" />
      <span className="sr-only">Announcement:</span>
      <span className="min-w-0 break-words text-base font-semibold text-foreground">
        {subject}
      </span>
    </div>
  );
}

/** One message row: day separator, avatar/name header (unless grouped with the
 *  previous message), the bubble, and hover actions. */
export const MessageItem = memo(function MessageItem({
  message,
  mine,
  myUser,
  grouped,
  dayLabel,
  timeLabel,
  highlighted,
  canDelete,
  onReply,
  onSaveEdit,
  onRequestDelete,
  onShowHistory,
  myId = null,
  onToggleReaction,
  onOpenThread,
  threadLabel,
  onTogglePin,
  cards,
  registerRef,
  allowSubject = false,
}: {
  message: ChannelMessage;
  mine: boolean;
  myUser: AvatarUser;
  grouped: boolean;
  /** Set when this message starts a new day. */
  dayLabel: string | null;
  timeLabel: string;
  highlighted: boolean;
  canDelete: boolean;
  onReply: (message: ChannelMessage) => void;
  onSaveEdit: SaveEdit;
  onRequestDelete: (messageId: string) => void;
  /** Set for Synapse auditors: opens the message's edit/delete history. */
  onShowHistory?: (message: ChannelMessage) => void;
  myId?: string | null;
  onToggleReaction?: (messageId: string, emoji: string) => void;
  /** Set in the main timeline (not inside a thread): opens the thread pane. */
  onOpenThread?: (message: ChannelMessage) => void;
  /** "3 replies · 10:42" for a message with a thread. */
  threadLabel?: string | null;
  /** Pin / unpin to the channel's Pinned panel (D7). */
  onTogglePin?: (message: ChannelMessage) => void;
  /** Resolved record cards for the window, keyed by refKey (D9). */
  cards?: Map<string, RecordCard>;
  registerRef: (id: string, el: HTMLDivElement | null) => void;
  /** A top-level post in a named channel: its editor offers the subject. */
  allowSubject?: boolean;
}) {
  const edit = useMessageEdit(message, onSaveEdit, allowSubject);
  const deleted = message.deleted_at != null;
  const announcement = message.is_announcement && !deleted;

  return (
    <div
      ref={(el) => registerRef(message.id, el)}
      className={cn(
        "rounded-lg transition-colors duration-700",
        highlighted && "bg-amber-100/70 dark:bg-amber-900/20",
      )}
    >
      {dayLabel && (
        <div className="my-3 flex items-center justify-center">
          <span className="rounded-full bg-muted px-3 py-0.5 text-[11px] font-medium text-muted-foreground">
            {dayLabel}
          </span>
        </div>
      )}
      <div
        className={cn(
          "group flex items-end gap-2",
          grouped ? "mt-0.5" : "mt-2.5",
          mine ? "flex-row-reverse" : "flex-row",
        )}
      >
        <div className="w-8 shrink-0">
          {!grouped && <MessageAvatar message={message} mine={mine} myUser={myUser} />}
        </div>
        <div className={cn("flex max-w-[78%] flex-col", mine ? "items-end" : "items-start")}>
          {!grouped && (
            <div className={cn("mb-0.5 flex items-baseline gap-2", mine && "flex-row-reverse")}>
              <span className="text-xs font-medium text-foreground">
                {authorLabel(message, mine)}
              </span>
              <span className="text-[11px] text-muted-foreground">{timeLabel}</span>
            </div>
          )}

          <PinnedNote message={message} />

          <div className={cn("flex items-center gap-1.5", mine ? "flex-row-reverse" : "flex-row")}>
            <div
              className={cn(
                "min-w-0 text-sm",
                announcement
                  ? "rounded-2xl border border-primary/30 bg-card"
                  : "rounded-2xl px-3.5 py-2",
                deleted
                  ? "bg-muted/50 italic text-muted-foreground"
                  : announcement
                    ? "text-foreground"
                    : mine
                      ? "rounded-tr-sm bg-primary/10 text-foreground"
                      : "rounded-tl-sm bg-muted text-foreground",
              )}
            >
              {announcement && !edit.editing && (
                <AnnouncementBanner subject={message.subject} className="rounded-t-2xl" />
              )}
              <div className={cn(announcement && "px-3.5 py-2")}>
                <MessageContent
                  message={message}
                  edit={edit}
                  cards={cards}
                  showSubject={!announcement}
                />
              </div>
            </div>

            {/* Auditors: edit/delete history (D1) */}
            {onShowHistory && !edit.editing && (message.edited_at || deleted) && (
              <HistoryButton message={message} onShowHistory={onShowHistory} />
            )}

            {!edit.editing && !deleted && (
              <MessageActions
                message={message}
                edit={edit}
                canEdit={mine}
                canDelete={canDelete}
                emojiAlign={mine ? "right" : "left"}
                onReply={onReply}
                onToggleReaction={onToggleReaction}
                onTogglePin={onTogglePin}
                onOpenThread={onOpenThread}
                onRequestDelete={onRequestDelete}
              />
            )}
          </div>

          {!deleted && onToggleReaction && (
            <ReactionBar
              reactions={message.reactions ?? []}
              myId={myId}
              onToggle={(emoji) => onToggleReaction(message.id, emoji)}
              align={mine ? "right" : "left"}
            />
          )}

          {threadLabel && onOpenThread && (
            <button
              type="button"
              onClick={() => onOpenThread(message)}
              className="mt-1 flex items-center gap-1 text-xs font-medium text-primary hover:underline"
            >
              <MessageSquare className="size-3.5" />
              {threadLabel}
            </button>
          )}
        </div>
      </div>
    </div>
  );
});
