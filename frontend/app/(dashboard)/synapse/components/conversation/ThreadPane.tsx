"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Bell, BellOff, Loader2, X } from "lucide-react";

import {
  type ChannelMessage,
  type ReactionSummary,
  deleteMessage,
  editMessage,
  fetchThread,
  followThread,
  markThreadRead,
  postMessage,
  toggleReaction,
  unfollowThread,
} from "@/lib/synapse";
import {
  SYNAPSE_MESSAGE_UPDATED_EVENT,
  SYNAPSE_REACTION_EVENT,
  SYNAPSE_THREAD_REPLY_EVENT,
  type SynapseMessageEvent,
} from "@/lib/use-synapse-events";
import { formErrorFrom } from "@/lib/api-errors";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";

import { Composer, type MentionCandidate } from "./Composer";
import { useRecordCards } from "./RecordCards";
import { type AvatarUser, MessageItem } from "./MessageItem";
import { TypingIndicator, useTypingNames } from "./useTyping";

import { cn } from "@/lib/utils";

type ReactionDetail = {
  channel_id: string;
  message_id: string;
  reactions: ReactionSummary[];
};

/** What the thread is about, for its header: the post's subject, else the
 *  start of the message — so a reply's author knows which topic it lands in. */
function threadTopic(root: ChannelMessage | null): { text: string; isSubject: boolean } | null {
  if (!root) return null;
  if (root.deleted_at != null) return { text: "Message deleted", isSubject: false };
  if (root.subject) return { text: root.subject, isSubject: true };
  const body = (root.body ?? "").replace(/\s+/g, " ").trim();
  if (body) return { text: body, isSubject: false };
  const files = root.attachments?.length ?? 0;
  return files ? { text: files === 1 ? "1 file" : `${files} files`, isSubject: false } : null;
}

/**
 * A thread beside the timeline (ADR 0001 D4): the root, its replies, and a
 * composer that posts into the thread. Opening it marks the thread read; new
 * replies arrive live and keep it read while it's open.
 */
export function ThreadPane({
  channelId,
  rootId,
  myId,
  myUser,
  amAdmin,
  dayKey,
  timeLabel,
  onClose,
  onReplyPosted,
  onReplyChanged,
  enterToSend = true,
  members = [],
}: {
  channelId: string;
  rootId: string;
  myId: string | null;
  myUser: AvatarUser;
  amAdmin: boolean;
  dayKey: (iso: string) => string;
  timeLabel: (iso: string) => string;
  onClose: () => void;
  /** The current user posted a reply (live events skip the author). */
  onReplyPosted?: (reply: ChannelMessage) => void;
  /** The current user edited or deleted a reply (a post card's previews). */
  onReplyChanged?: (reply: ChannelMessage) => void;
  enterToSend?: boolean;
  members?: MentionCandidate[];
}) {
  const [root, setRoot] = useState<ChannelMessage | null>(null);
  const [replies, setReplies] = useState<ChannelMessage[]>([]);
  const [following, setFollowing] = useState(false);
  const [hasOlder, setHasOlder] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sendError, setSendError] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const typingNames = useTypingNames(channelId, rootId);
  const cards = useRecordCards(root ? [root, ...replies] : replies);

  const scrollToBottom = useCallback(() => {
    requestAnimationFrame(() => {
      const el = scrollRef.current;
      if (el) el.scrollTop = el.scrollHeight;
    });
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetchThread(channelId, rootId)
      .then((t) => {
        if (cancelled) return;
        setRoot(t.root);
        setReplies(t.replies);
        setFollowing(t.following);
        setHasOlder(t.has_older);
        scrollToBottom();
        markThreadRead(channelId, rootId).catch(() => {});
      })
      .catch((err) => !cancelled && setError(formErrorFrom(err, "Couldn't load the thread.")))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [channelId, rootId, scrollToBottom]);

  const patch = useCallback((id: string, fn: (m: ChannelMessage) => ChannelMessage) => {
    setRoot((r) => (r && r.id === id ? fn(r) : r));
    setReplies((prev) => (prev.some((m) => m.id === id) ? prev.map((m) => (m.id === id ? fn(m) : m)) : prev));
  }, []);

  // Live: new replies, edits/deletes, reactions.
  useEffect(() => {
    const onReply = (ev: Event) => {
      const reply = (ev as CustomEvent<ChannelMessage>).detail;
      if (reply.thread_root_id !== rootId) return;
      setReplies((prev) => (prev.some((m) => m.id === reply.id) ? prev : [...prev, reply]));
      scrollToBottom();
      markThreadRead(channelId, rootId).catch(() => {});
    };
    const onUpdated = (ev: Event) => {
      const { message } = (ev as CustomEvent<SynapseMessageEvent>).detail;
      patch(message.id, (m) => ({ ...m, ...message }));
    };
    const onReaction = (ev: Event) => {
      const d = (ev as CustomEvent<ReactionDetail>).detail;
      if (d.channel_id !== channelId) return;
      patch(d.message_id, (m) => ({ ...m, reactions: d.reactions }));
    };
    window.addEventListener(SYNAPSE_THREAD_REPLY_EVENT, onReply);
    window.addEventListener(SYNAPSE_MESSAGE_UPDATED_EVENT, onUpdated);
    window.addEventListener(SYNAPSE_REACTION_EVENT, onReaction);
    return () => {
      window.removeEventListener(SYNAPSE_THREAD_REPLY_EVENT, onReply);
      window.removeEventListener(SYNAPSE_MESSAGE_UPDATED_EVENT, onUpdated);
      window.removeEventListener(SYNAPSE_REACTION_EVENT, onReaction);
    };
  }, [channelId, rootId, patch, scrollToBottom]);

  const loadOlder = async () => {
    const first = replies[0];
    if (!first) return;
    setLoadingOlder(true);
    try {
      const t = await fetchThread(channelId, rootId, { created_at: first.created_at, id: first.id });
      setReplies((prev) => [...t.replies.filter((r) => !prev.some((p) => p.id === r.id)), ...prev]);
      setHasOlder(t.has_older);
    } catch {
      // Leave what's shown; the button stays for another try.
    } finally {
      setLoadingOlder(false);
    }
  };

  const send = async (body: string, attachmentIds: string[], mentionIds: string[]) => {
    try {
      const reply = await postMessage(channelId, body, null, {
        attachmentIds,
        threadRootId: rootId,
        mentionIds,
      });
      setSendError(null);
      setReplies((prev) => (prev.some((m) => m.id === reply.id) ? prev : [...prev, reply]));
      setFollowing(true); // replying follows the thread
      onReplyPosted?.(reply);
      scrollToBottom();
    } catch (err) {
      setSendError(formErrorFrom(err, "Failed to send the reply."));
      throw err;
    }
  };

  const saveEdit = useCallback(
    async (messageId: string, body: string) => {
      const updated = await editMessage(channelId, messageId, body);
      patch(messageId, (m) => ({ ...m, ...updated }));
      if (updated.thread_root_id) onReplyChanged?.(updated);
    },
    [channelId, patch, onReplyChanged],
  );

  const react = useCallback(
    (messageId: string, emoji: string) => {
      toggleReaction(channelId, messageId, emoji)
        .then((reactions) => patch(messageId, (m) => ({ ...m, reactions })))
        .catch(() => {});
    },
    [channelId, patch],
  );

  const toggleFollow = async () => {
    const next = !following;
    setFollowing(next);
    try {
      await (next ? followThread(channelId, rootId) : unfollowThread(channelId, rootId));
    } catch {
      setFollowing(!next);
    }
  };

  const topic = threadTopic(root);
  const noop = useCallback(() => {}, []);
  const noRef = useCallback(() => {}, []);

  return (
    <aside className="flex w-full min-w-0 flex-col border-l border-border bg-card md:w-96 md:shrink-0 lg:w-[30rem] xl:w-[34rem]">
      <div className="flex items-center gap-2 border-b border-border px-4 py-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold text-foreground">Thread</h2>
          {topic && (
            <p
              className={cn(
                "truncate text-xs",
                topic.isSubject ? "font-medium text-foreground" : "text-muted-foreground",
              )}
              title={topic.text}
            >
              {topic.text}
            </p>
          )}
        </div>
        <button
          onClick={toggleFollow}
          disabled={loading || !!error}
          className="flex items-center gap-1.5 rounded-lg border border-border px-2 py-1 text-xs text-muted-foreground hover:bg-muted disabled:opacity-40"
          title={following ? "Stop getting replies in your inbox" : "Get replies in your inbox"}
        >
          {following ? <BellOff className="size-3.5" /> : <Bell className="size-3.5" />}
          {following ? "Unfollow" : "Follow"}
        </button>
        <button
          onClick={onClose}
          className="flex size-7 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted"
          aria-label="Close thread"
          title="Close thread"
        >
          <X className="size-4" />
        </button>
      </div>

      <div ref={scrollRef} className="min-h-0 flex-1 space-y-1 overflow-y-auto px-3 py-3">
        {loading ? (
          <div className="flex justify-center py-8 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        ) : error || !root ? (
          <p className="py-8 text-center text-sm text-muted-foreground">{error ?? "Thread not found."}</p>
        ) : (
          <>
            <MessageItem
              message={root}
              mine={root.author?.id === myId}
              myUser={myUser}
              grouped={false}
              dayLabel={dayKey(root.created_at)}
              timeLabel={timeLabel(root.created_at)}
              highlighted={false}
              canDelete={false}
              onReply={noop}
              onSaveEdit={saveEdit}
              onRequestDelete={noop}
              myId={myId}
              onToggleReaction={react}
              cards={cards}
              registerRef={noRef}
            />
            <div className="my-2 flex items-center gap-2 text-[11px] text-muted-foreground">
              <span className="h-px flex-1 bg-border" />
              {replies.length === 0
                ? "No replies yet"
                : `${replies.length}${hasOlder ? "+" : ""} repl${replies.length === 1 ? "y" : "ies"}`}
              <span className="h-px flex-1 bg-border" />
            </div>
            {hasOlder && (
              <button
                onClick={loadOlder}
                disabled={loadingOlder}
                className="mx-auto mb-1 flex items-center gap-1.5 rounded-full border border-border px-3 py-1 text-xs text-muted-foreground hover:bg-muted"
              >
                {loadingOlder && <Loader2 className="size-3 animate-spin" />}
                Show earlier replies
              </button>
            )}
            {replies.map((m, idx) => {
              const prev = replies[idx - 1];
              const mine = m.author?.id === myId;
              const grouped =
                !!prev &&
                prev.author?.id === m.author?.id &&
                dayKey(prev.created_at) === dayKey(m.created_at);
              return (
                <MessageItem
                  key={m.id}
                  message={m}
                  mine={mine}
                  myUser={myUser}
                  grouped={grouped}
                  dayLabel={null}
                  timeLabel={timeLabel(m.created_at)}
                  highlighted={false}
                  canDelete={(mine || amAdmin) && m.deleted_at == null}
                  onReply={noop}
                  onSaveEdit={saveEdit}
                  onRequestDelete={setConfirmDeleteId}
                  myId={myId}
                  onToggleReaction={react}
                  cards={cards}
                  registerRef={noRef}
                />
              );
            })}
          </>
        )}
      </div>

      <TypingIndicator names={typingNames} />
      {root && root.deleted_at == null && (
        <Composer
          channelId={channelId}
          threadRootId={rootId}
          placeholder="Reply in thread"
          onSend={send}
          error={sendError}
          enterToSend={enterToSend}
          members={members}
        />
      )}

      <ConfirmDialog
        open={confirmDeleteId !== null}
        title="Delete reply"
        message="Delete this reply? Everyone in the thread will see “This message was deleted”."
        confirmLabel="Delete"
        destructive
        onConfirm={() => {
          const id = confirmDeleteId;
          setConfirmDeleteId(null);
          if (!id) return;
          patch(id, (m) => ({ ...m, deleted_at: new Date().toISOString(), body: null }));
          const gone = replies.find((m) => m.id === id);
          if (gone) {
            onReplyChanged?.({ ...gone, deleted_at: new Date().toISOString(), body: null });
          }
          deleteMessage(channelId, id).catch(() => {
            fetchThread(channelId, rootId)
              .then((t) => setReplies(t.replies))
              .catch(() => {});
          });
        }}
        onCancel={() => setConfirmDeleteId(null)}
      />
    </aside>
  );
}
