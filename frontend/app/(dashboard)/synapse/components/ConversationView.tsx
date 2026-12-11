"use client";

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { usePathname, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Loader2 } from "lucide-react";

import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { isNotFound } from "@/lib/api-errors";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useSynapseStore } from "@/store/synapse-store";
import {
  SYNAPSE_MESSAGE_EVENT,
  SYNAPSE_MESSAGE_UPDATED_EVENT,
  SYNAPSE_MESSAGES_PURGED_EVENT,
  SYNAPSE_ACCESS_EVENT,
  SYNAPSE_CHANNEL_UPDATED_EVENT,
  SYNAPSE_REACTION_EVENT,
  SYNAPSE_RECONNECTED_EVENT,
  SYNAPSE_THREAD_REPLY_EVENT,
  type SynapseMessageEvent,
  type SynapseMessagesPurgedEvent,
} from "@/lib/use-synapse-events";
import {
  type ChannelDetail,
  type ChannelMessage,
  channelTitle,
  deleteChannel,
  deleteMessage,
  editMessage,
  getChannel,
  conversationHref,
  markRead,
  postMessage,
  POST_PREVIEW_REPLIES,
  type ReactionSummary,
  type ThreadInfo,
  type ThreadReplyPreview,
  fetchMySettings,
  fetchSynapseFeatures,
  pinMessage,
  toggleReaction,
  unpinMessage,
} from "@/lib/synapse";
import { queryKeys } from "@/lib/query-keys";
import { formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";

import { ChannelHeader } from "./conversation/ChannelHeader";
import { ChannelSettingsDialog } from "./conversation/ChannelSettingsDialog";
import { ChannelSearch } from "./conversation/ChannelSearch";
import { LegalHoldDialog, RevisionHistoryDialog } from "./conversation/ComplianceDialogs";
import { Composer, type PostOptions } from "./conversation/Composer";
import {
  DeleteChannelDialog,
  InvitePeopleDialog,
  ManageMembersDialog,
} from "./conversation/MemberDialogs";
import { MessageList } from "./conversation/MessageList";
import { PinnedPanel } from "./conversation/PinnedPanel";
import { CatchupPanel } from "./conversation/CatchupPanel";
import { SharedFilesPanel } from "./conversation/SharedFilesPanel";
import { ThreadPane } from "./conversation/ThreadPane";
import { TypingIndicator, useTypingNames } from "./conversation/useTyping";
import { useRecordCards } from "./conversation/RecordCards";
import { ChannelFeedsDialog } from "./conversation/ChannelFeedsDialog";
import { useMessageWindow } from "./conversation/useMessageWindow";

/** A thread reply as its post card shows it (Posts layout). */
function replyPreview(reply: ChannelMessage): ThreadReplyPreview {
  const deleted = reply.deleted_at != null;
  return {
    id: reply.id,
    author: reply.author,
    snippet: deleted ? null : (reply.body ?? "").slice(0, 280),
    is_deleted: deleted,
    created_at: reply.created_at,
  };
}

export function ConversationView({ channelId }: { channelId: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const { state } = useAuth();
  const myId = state.status === "authenticated" ? state.user.id : null;
  const authUser = state.status === "authenticated" ? state.user : null;
  const myUser = useMemo(
    () =>
      authUser
        ? {
            full_name: authUser.full_name,
            email: authUser.email,
            picture: authUser.profile?.picture ?? null,
          }
        : null,
    [authUser],
  );
  const clearUnread = useSynapseStore((s) => s.clearUnread);
  const canAudit = useAppPermissions("synapse").has("audit");
  // Company date format + time zone (CB-04/05), not the browser's locale.
  const { formatDate, formatTime } = useSettings();
  const dayKey = useCallback((iso: string) => formatDate(iso), [formatDate]);
  const timeLabel = useCallback(
    (iso: string) => formatTime(new Date(iso)),
    [formatTime],
  );

  const [channel, setChannel] = useState<ChannelDetail | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const {
    messages,
    hasOlder,
    detached,
    loadingOlder,
    loadLatest,
    loadOlder,
    appendLive,
    catchUp,
    ensureLoaded,
    update: updateMessages,
  } = useMessageWindow(channelId);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [replyTo, setReplyTo] = useState<ChannelMessage | null>(null);
  const [inviteOpen, setInviteOpen] = useState(false);
  const [manageMembersOpen, setManageMembersOpen] = useState(false);
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [holdOpen, setHoldOpen] = useState(false);
  const [pinsOpen, setPinsOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const qc = useQueryClient();
  const { data: mySettings } = useQuery({
    queryKey: queryKeys.synapse.mySettings(),
    queryFn: fetchMySettings,
    staleTime: 5 * 60 * 1000,
  });
  const enterToSend = mySettings?.enter_to_send ?? true;
  const { data: features } = useQuery({
    queryKey: queryKeys.synapse.features(),
    queryFn: fetchSynapseFeatures,
    staleTime: 5 * 60 * 1000,
  });
  // The server already checks the AI switches and the person's AI access.
  const canAiCatchup = !!features?.ai_catchup;
  const [catchupKey, setCatchupKey] = useState(0);
  // Opening the chat marks it read; keep what was unread at that moment so
  // "Catch me up" can still summarise it (D12).
  const [openedWith, setOpenedWith] = useState<{ since: string | null; unread: number } | null>(
    null,
  );
  // Which tab, and which thread is open, live in the URL so an inbox link can
  // open a thread directly and Back/Forward behave.
  const { filters: view, setFilters: setView } = useUrlFilters({
    tab: "chat",
    thread: "",
    // A search hit: scroll to this message (id + time), then drop the params.
    m: "",
    mt: "",
  });
  const typingNames = useTypingNames(channelId, null);
  const cards = useRecordCards(messages);
  const [feedsOpen, setFeedsOpen] = useState(false);
  const [historyFor, setHistoryFor] = useState<ChannelMessage | null>(null);
  const [highlightedId, setHighlightedId] = useState<string | null>(null);
  const highlightTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const messageRefs = useRef<Map<string, HTMLDivElement>>(new Map());

  const scrollRef = useRef<HTMLDivElement | null>(null);

  const scrollToBottom = useCallback(() => {
    requestAnimationFrame(() => {
      const el = scrollRef.current;
      if (el) el.scrollTop = el.scrollHeight;
    });
  }, []);

  const patchMessage = useCallback(
    (updated: ChannelMessage) => {
      updateMessages((prev) =>
        prev.some((m) => m.id === updated.id)
          ? prev.map((m) => (m.id === updated.id ? { ...m, ...updated } : m))
          : prev,
      );
    },
    [updateMessages],
  );

  /** A reply landed in a thread: refresh the root's "N replies" in the timeline. */
  const bumpThread = useCallback(
    (rootId: string, info: ThreadInfo, followingNow?: boolean) => {
      updateMessages((prev) =>
        prev.some((m) => m.id === rootId)
          ? prev.map((m) =>
              m.id === rootId
                ? {
                    ...m,
                    thread: {
                      ...info,
                      following: followingNow ?? m.thread?.following ?? null,
                    },
                  }
                : m,
            )
          : prev,
      );
    },
    [updateMessages],
  );

  /** A reply was edited or deleted: refresh it where its post card previews it. */
  const patchReplyPreview = useCallback(
    (reply: ChannelMessage) => {
      const rootId = reply.thread_root_id;
      if (!rootId) return;
      updateMessages((prev) =>
        prev.map((m) =>
          m.id === rootId && m.thread?.recent_replies?.some((r) => r.id === reply.id)
            ? {
                ...m,
                thread: {
                  ...m.thread,
                  recent_replies: m.thread.recent_replies.map((r) =>
                    r.id === reply.id ? replyPreview(reply) : r,
                  ),
                },
              }
            : m,
        ),
      );
    },
    [updateMessages],
  );

  const react = useCallback(
    (messageId: string, emoji: string) => {
      toggleReaction(channelId, messageId, emoji)
        .then((reactions) =>
          updateMessages((prev) =>
            prev.map((m) => (m.id === messageId ? { ...m, reactions } : m)),
          ),
        )
        .catch(() => {});
    },
    [channelId, updateMessages],
  );

  const togglePin = useCallback(
    (message: ChannelMessage) => {
      (message.pinned_at ? unpinMessage : pinMessage)(channelId, message.id)
        .then((updated) => {
          patchMessage(updated);
          qc.invalidateQueries({ queryKey: queryKeys.synapse.pins(channelId) });
        })
        .catch((err) => toast(formErrorFrom(err, "Couldn't change the pin.") ?? "", "error"));
    },
    [channelId, patchMessage, qc],
  );

  const removePurgedMessages = useCallback(
    (ids: Set<string>) => {
      updateMessages((prev) =>
        prev.some((m) => ids.has(m.id))
          ? prev.filter((m) => !ids.has(m.id))
          : prev,
      );
    },
    [updateMessages],
  );

  // Prepending an older page must not move what the user is looking at: keep
  // the distance from the bottom constant across the re-render.
  const restoreFromBottom = useRef<number | null>(null);
  const loadOlderKeepingPosition = useCallback(async () => {
    const el = scrollRef.current;
    if (el) restoreFromBottom.current = el.scrollHeight - el.scrollTop;
    try {
      await loadOlder();
    } catch {
      restoreFromBottom.current = null;
    }
  }, [loadOlder]);
  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (el && restoreFromBottom.current != null) {
      el.scrollTop = el.scrollHeight - restoreFromBottom.current;
      restoreFromBottom.current = null;
    }
  }, [messages]);

  const jumpToLatest = useCallback(async () => {
    try {
      await loadLatest();
      scrollToBottom();
    } catch {
      // Leave the window as it is; the user can try again.
    }
  }, [loadLatest, scrollToBottom]);

  const registerMessageRef = useCallback(
    (id: string, el: HTMLDivElement | null) => {
      if (el) messageRefs.current.set(id, el);
      else messageRefs.current.delete(id);
    },
    [],
  );

  const highlight = useCallback((messageId: string) => {
    // Two frames: the first lets React commit any freshly merged history, the
    // second runs after layout so the row exists to scroll to.
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        const el = messageRefs.current.get(messageId);
        if (!el) return;
        el.scrollIntoView({ behavior: "smooth", block: "center" });
        setHighlightedId(messageId);
        if (highlightTimer.current) clearTimeout(highlightTimer.current);
        highlightTimer.current = setTimeout(() => setHighlightedId(null), 2000);
      }),
    );
  }, []);

  useEffect(
    () => () => {
      if (highlightTimer.current) clearTimeout(highlightTimer.current);
    },
    [],
  );

  const jumpToMessage = useCallback(
    async (message: ChannelMessage) => {
      setSearchOpen(false);
      try {
        await ensureLoaded(message);
      } catch {
        // Best-effort — if this fails, leave the conversation as-is.
      }
      highlight(message.id);
    },
    [ensureLoaded, highlight],
  );

  // Arriving from search: bring the hit into the window and highlight it.
  const jumpedTo = useRef<string | null>(null);
  useEffect(() => {
    if (loading || !view.m || !view.mt || jumpedTo.current === view.m) return;
    jumpedTo.current = view.m;
    const target = { id: view.m, created_at: view.mt };
    ensureLoaded(target)
      .catch(() => {})
      .then(() => {
        highlight(target.id);
        setView({ m: "", mt: "" });
      });
  }, [loading, view.m, view.mt, ensureLoaded, highlight, setView]);

  // Load channel + history.
  useEffect(() => {
    // The page keys this component by channel, so a fresh mount (loading=true,
    // no error) is the starting state — nothing to reset here.
    let cancelled = false;
    // Only the newest page — older history loads as the user scrolls up (D13).
    Promise.all([getChannel(channelId), loadLatest()])
      .then(([ch]) => {
        if (cancelled) return;
        setChannel(ch);
        // Opened at the wrong section (an old link, a notification)? Put the
        // address right so the sidebar highlights DMs vs Channels correctly.
        const home = conversationHref(ch.id, ch.channel_type);
        if (!pathname.startsWith(home)) {
          router.replace(`${home}${window.location.search}`);
        }
        setOpenedWith({ since: ch.last_read_at, unread: ch.unread_count });
        scrollToBottom();
        markRead(channelId).catch(() => {});
        clearUnread(channelId);
      })
      .catch((err) => {
        if (!cancelled) {
          setNotFound(isNotFound(err));
          setError(
            err instanceof Error ? err.message : "Failed to load conversation",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [channelId, clearUnread, scrollToBottom, loadLatest, pathname, router]);

  // The layout changed (here or by another admin): a Posts card needs each
  // post's latest replies, which the chat layout's page didn't carry.
  const layout = channel?.layout;
  const shownLayout = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!layout) return;
    if (shownLayout.current && shownLayout.current !== layout) {
      loadLatest()
        .then(scrollToBottom)
        .catch(() => {});
    }
    shownLayout.current = layout;
  }, [layout, loadLatest, scrollToBottom]);

  // Live new messages for this channel.
  useEffect(() => {
    const onMessage = (ev: Event) => {
      const { message } = (ev as CustomEvent<SynapseMessageEvent>).detail;
      if (message.channel_id !== channelId) return;
      if (!appendLive(message)) return; // parked on old history; "Jump to latest" shows
      scrollToBottom();
      markRead(channelId).catch(() => {});
      clearUnread(channelId);
    };
    const onReconnected = () => {
      catchUp().catch(() => {});
    };
    const onUpdated = (ev: Event) => {
      const { message } = (ev as CustomEvent<SynapseMessageEvent>).detail;
      if (message.channel_id !== channelId) return;
      if (message.thread_root_id) patchReplyPreview(message);
      else patchMessage(message);
    };
    // Settings or admins changed elsewhere: layout, moderation, can_post.
    const onChannelUpdated = (ev: Event) => {
      const d = (ev as CustomEvent<{ channel_id: string }>).detail;
      if (d.channel_id !== channelId) return;
      getChannel(channelId)
        .then(setChannel)
        .catch(() => {});
    };
    const onPurged = (ev: Event) => {
      const detail = (ev as CustomEvent<SynapseMessagesPurgedEvent>).detail;
      if (detail.channel_id !== channelId) return;
      removePurgedMessages(new Set(detail.message_ids));
    };
    const onReaction = (ev: Event) => {
      const d = (ev as CustomEvent<{
        channel_id: string;
        message_id: string;
        reactions: ReactionSummary[];
      }>).detail;
      if (d.channel_id !== channelId) return;
      updateMessages((prev) =>
        prev.some((m) => m.id === d.message_id)
          ? prev.map((m) => (m.id === d.message_id ? { ...m, reactions: d.reactions } : m))
          : prev,
      );
    };
    // Taken off the record's team (D11): access ends now, not at next reload.
    const onAccess = (ev: Event) => {
      const d = (ev as CustomEvent<{ channel_id: string; member: boolean }>).detail;
      if (d.channel_id !== channelId || d.member) return;
      toast("You're no longer on this team, so this chat was closed.", "info");
      router.push("/synapse/channels");
    };
    const onThreadReply = (ev: Event) => {
      const d = (ev as CustomEvent<ChannelMessage & { root_thread: ThreadInfo }>).detail;
      if (d.channel_id !== channelId || !d.thread_root_id) return;
      bumpThread(d.thread_root_id, d.root_thread);
    };
    window.addEventListener(SYNAPSE_MESSAGE_EVENT, onMessage);
    window.addEventListener(SYNAPSE_MESSAGE_UPDATED_EVENT, onUpdated);
    window.addEventListener(SYNAPSE_MESSAGES_PURGED_EVENT, onPurged);
    window.addEventListener(SYNAPSE_RECONNECTED_EVENT, onReconnected);
    window.addEventListener(SYNAPSE_REACTION_EVENT, onReaction);
    window.addEventListener(SYNAPSE_ACCESS_EVENT, onAccess);
    window.addEventListener(SYNAPSE_THREAD_REPLY_EVENT, onThreadReply);
    window.addEventListener(SYNAPSE_CHANNEL_UPDATED_EVENT, onChannelUpdated);
    return () => {
      window.removeEventListener(SYNAPSE_CHANNEL_UPDATED_EVENT, onChannelUpdated);
      window.removeEventListener(SYNAPSE_REACTION_EVENT, onReaction);
      window.removeEventListener(SYNAPSE_ACCESS_EVENT, onAccess);
      window.removeEventListener(SYNAPSE_THREAD_REPLY_EVENT, onThreadReply);
      window.removeEventListener(SYNAPSE_RECONNECTED_EVENT, onReconnected);
      window.removeEventListener(SYNAPSE_MESSAGE_EVENT, onMessage);
      window.removeEventListener(SYNAPSE_MESSAGE_UPDATED_EVENT, onUpdated);
      window.removeEventListener(SYNAPSE_MESSAGES_PURGED_EVENT, onPurged);
    };
  }, [
    channelId,
    clearUnread,
    scrollToBottom,
    patchMessage,
    patchReplyPreview,
    removePurgedMessages,
    appendLive,
    catchUp,
    updateMessages,
    bumpThread,
    router,
  ]);

  const send = useCallback(
    async (body: string, attachmentIds: string[], mentionIds: string[], post?: PostOptions) => {
      try {
        const message = await postMessage(channelId, body, replyTo?.id ?? null, {
          attachmentIds,
          mentionIds,
          subject: post?.subject ?? null,
          isAnnouncement: post?.isAnnouncement ?? false,
        });
        setError(null);
        setReplyTo(null);
        if (detached) {
          // Sending from old history: return to the live end, which includes it.
          await loadLatest();
        } else {
          appendLive(message);
        }
        scrollToBottom();
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to send message");
        throw err;
      }
    },
    [channelId, replyTo, scrollToBottom, detached, loadLatest, appendLive],
  );

  const saveEdit = useCallback(
    async (messageId: string, body: string, subject?: string | null) => {
      patchMessage(await editMessage(channelId, messageId, body, subject));
    },
    [channelId, patchMessage],
  );

  const removeMessage = useCallback(
    async (messageId: string) => {
      // Optimistic soft-delete.
      patchMessage({
        id: messageId,
        deleted_at: new Date().toISOString(),
        body: null,
      } as ChannelMessage);
      try {
        await deleteMessage(channelId, messageId);
      } catch {
        // Reconcile on failure: reload the newest page, not the whole history.
        loadLatest().catch(() => {});
      }
    },
    [channelId, patchMessage, loadLatest],
  );

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <Loader2 className="size-5 animate-spin" />
      </div>
    );
  }

  if (notFound && !channel) {
    return (
      <RecordNotFound
        listHref="/synapse/channels"
        listLabel="Channels"
        what="conversation"
      />
    );
  }

  if (error && !channel) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 text-sm text-muted-foreground">
        <p>{error}</p>
        <button
          onClick={() => router.push("/synapse")}
          className="rounded-lg border border-border px-3 py-1.5 hover:bg-muted"
        >
          Back to inbox
        </button>
      </div>
    );
  }

  if (!channel) return null;

  const title = channelTitle(channel);
  const isDm = channel.channel_type === "dm";
  const amAdmin =
    !!myId && channel.members.some((m) => m.id === myId && m.is_admin);
  const isChannel = channel.channel_type === "channel";
  const postsLayout = isChannel && channel.layout === "posts";
  const memberIds = new Set(channel.members.map((m) => m.id));
  const mentionable = channel.members.filter((m) => m.id !== myId);

  const threadLabel = (m: ChannelMessage) =>
    m.thread && m.thread.reply_count > 0
      ? `${m.thread.reply_count} repl${m.thread.reply_count === 1 ? "y" : "ies"}` +
        (m.thread.last_reply_at ? ` · last ${timeLabel(m.thread.last_reply_at)}` : "")
      : null;
  const openThread = (m: ChannelMessage) => setView({ thread: m.id, tab: "chat" });

  return (
    <div className="flex h-full min-h-0">
    <div className={cn("flex min-w-0 flex-1 flex-col", view.thread && "hidden md:flex")}>
      <ChannelHeader
        channel={channel}
        searchOpen={searchOpen}
        onToggleSearch={() => setSearchOpen((open) => !open)}
        pinsOpen={pinsOpen}
        onTogglePins={() => setPinsOpen((open) => !open)}
        onFeeds={amAdmin && channel.channel_type === "channel" ? () => setFeedsOpen(true) : undefined}
        onCatchup={canAiCatchup ? () => setCatchupKey((k) => k + 1) : undefined}
        catchupUnread={openedWith?.unread ?? 0}
        onDeleteChannel={amAdmin && !isDm ? () => setDeleteConfirmOpen(true) : undefined}
        onManageMembers={() => setManageMembersOpen(true)}
        onInvite={() => setInviteOpen(true)}
        canAudit={canAudit}
        onLegalHold={() => setHoldOpen(true)}
        onSettings={amAdmin && isChannel ? () => setSettingsOpen(true) : undefined}
      />

      <div className="flex gap-1 border-b border-border bg-card px-4" role="tablist">
        {(["chat", "files"] as const).map((tab) => (
          <button
            key={tab}
            role="tab"
            aria-selected={view.tab === tab}
            onClick={() => setView({ tab })}
            className={cn(
              "-mb-px border-b-2 px-3 py-2 text-xs font-medium",
              view.tab === tab
                ? "border-primary text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {tab === "chat" ? "Chat" : "Shared files"}
          </button>
        ))}
      </div>

      {view.tab === "files" ? (
        <SharedFilesPanel channelId={channelId} />
      ) : (
      <>
      {catchupKey > 0 && (
        <CatchupPanel
          key={catchupKey}
          channelId={channelId}
          since={openedWith?.since ?? null}
          onClose={() => setCatchupKey(0)}
        />
      )}
      {pinsOpen && (
        <PinnedPanel
          channelId={channelId}
          timeLabel={timeLabel}
          onJump={(m) => {
            setPinsOpen(false);
            jumpToMessage(m);
          }}
          onClose={() => setPinsOpen(false)}
        />
      )}
      {searchOpen && (
        <ChannelSearch
          channelId={channelId}
          onJump={jumpToMessage}
          onClose={() => setSearchOpen(false)}
        />
      )}

      <MessageList
        scrollRef={scrollRef}
        messages={messages}
        hasOlder={hasOlder}
        loadingOlder={loadingOlder}
        onLoadOlder={loadOlderKeepingPosition}
        detached={detached}
        onJumpToLatest={jumpToLatest}
        myId={myId}
        myUser={myUser}
        amAdmin={amAdmin}
        highlightedId={highlightedId}
        dayKey={dayKey}
        timeLabel={timeLabel}
        onReply={setReplyTo}
        onSaveEdit={saveEdit}
        onRequestDelete={setConfirmDeleteId}
        onShowHistory={canAudit ? setHistoryFor : undefined}
        onToggleReaction={react}
        onOpenThread={openThread}
        threadLabel={threadLabel}
        onTogglePin={togglePin}
        cards={cards}
        registerRef={registerMessageRef}
        layout={postsLayout ? "posts" : "chat"}
        isChannel={isChannel}
      />

      <TypingIndicator names={typingNames} />
      {channel.can_post ? (
        <Composer
          channelId={channelId}
          placeholder={
            postsLayout
              ? `Start a post in #${title || "channel"}`
              : `Message ${isDm ? title : "#" + (title || "channel")}`
          }
          replyTo={replyTo}
          onCancelReply={() => setReplyTo(null)}
          onSend={send}
          error={error}
          initialDraft={channel.draft_body}
          persistDraft
          enterToSend={enterToSend}
          members={mentionable}
          allowSubject={isChannel}
          subjectByDefault={postsLayout}
        />
      ) : (
        <p className="border-t border-border bg-card px-4 py-3 text-center text-xs text-muted-foreground">
          Only channel admins can start new posts here. You can reply in a thread.
        </p>
      )}
      </>
      )}
    </div>

      {view.thread && (
        <ThreadPane
          key={view.thread}
          channelId={channelId}
          rootId={view.thread}
          myId={myId}
          myUser={myUser}
          amAdmin={amAdmin}
          dayKey={dayKey}
          timeLabel={timeLabel}
          onClose={() => setView({ thread: "" })}
          enterToSend={enterToSend}
          members={mentionable}
          onReplyPosted={(reply) => {
            const root = messages.find((m) => m.id === view.thread);
            bumpThread(
              view.thread,
              {
                reply_count: (root?.thread?.reply_count ?? 0) + 1,
                last_reply_at: reply.created_at,
                following: true,
                recent_replies: postsLayout
                  ? [...(root?.thread?.recent_replies ?? []), replyPreview(reply)].slice(
                      -POST_PREVIEW_REPLIES,
                    )
                  : [],
              },
              true,
            );
          }}
          onReplyChanged={patchReplyPreview}
        />
      )}

      {inviteOpen && (
        <InvitePeopleDialog
          channelId={channelId}
          existingIds={memberIds}
          pendingInvites={channel.pending_invites}
          onClose={() => setInviteOpen(false)}
          onInvited={(ch) => {
            setChannel(ch);
            setInviteOpen(false);
          }}
        />
      )}

      {manageMembersOpen && (
        <ManageMembersDialog
          channel={channel}
          myId={myId ?? ""}
          amAdmin={amAdmin}
          onClose={() => setManageMembersOpen(false)}
          onMemberRemoved={(updated) => {
            setChannel(updated);
            setManageMembersOpen(false);
          }}
          onChannelUpdated={setChannel}
        />
      )}

      {deleteConfirmOpen && (
        <DeleteChannelDialog
          channel={channel}
          onClose={() => setDeleteConfirmOpen(false)}
          onDelete={async () => {
            await deleteChannel(channelId);
            router.push("/synapse");
          }}
        />
      )}

      {settingsOpen && (
        <ChannelSettingsDialog
          channel={channel}
          onClose={() => setSettingsOpen(false)}
          onSaved={(updated) => {
            setChannel(updated);
            setSettingsOpen(false);
          }}
        />
      )}

      {feedsOpen && (
        <ChannelFeedsDialog channelId={channelId} onClose={() => setFeedsOpen(false)} />
      )}

      {holdOpen && (
        <LegalHoldDialog
          channel={channel}
          onClose={() => setHoldOpen(false)}
          onChanged={() => {
            getChannel(channelId)
              .then(setChannel)
              .catch(() => {});
          }}
        />
      )}

      {historyFor && (
        <RevisionHistoryDialog
          channelId={channelId}
          message={historyFor}
          onClose={() => setHistoryFor(null)}
        />
      )}

      <ConfirmDialog
        open={confirmDeleteId !== null}
        title="Delete message"
        message="Delete this message? Everyone in the conversation will see “This message was deleted”."
        confirmLabel="Delete"
        destructive
        onConfirm={() => {
          const id = confirmDeleteId;
          setConfirmDeleteId(null);
          if (id) removeMessage(id);
        }}
        onCancel={() => setConfirmDeleteId(null)}
      />
    </div>
  );
}
