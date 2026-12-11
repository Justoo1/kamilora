"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AtSign,
  Bot,
  Check,
  CheckCheck,
  Hash,
  Inbox as InboxIcon,
  Loader2,
  Lock,
  MessageSquare,
  X,
} from "lucide-react";
import { UserAvatar } from "@/components/shared/UserAvatar";
import { markEverythingRead } from "./SynapseShortcuts";
import { useSettings } from "@/context/settings-context";
import { selectOnlineUserIds, useSynapseStore } from "@/store/synapse-store";
import {
  SYNAPSE_INBOX_REFRESH_EVENT,
  SYNAPSE_MESSAGE_EVENT,
  SYNAPSE_READ_EVENT,
} from "@/lib/use-synapse-events";
import {
  acceptInvite,
  notificationHref,
  declineInvite,
  getInbox,
  markNotificationRead,
  resModelLabel,
  type ChannelInviteItem,
  type ChatterNotificationItem,
  type InboxItem,
  conversationHref,
  type MentionInboxItem,
  type ThreadInboxItem,
} from "@/lib/synapse";

/** "now" / "5m" / "3h" / "2d" for the last week, then the company-format date
 *  (CB-04/05); the full company-format timestamp is the tooltip. */
function relativeTime(iso: string | null, formatDate: (iso: string) => string): string {
  if (!iso) return "";
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "now";
  if (mins < 60) return `${mins}m`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days}d`;
  return formatDate(iso);
}

export function InboxContent() {
  const { formatDate, formatDateTime } = useSettings();
  const router = useRouter();
  const [items, setItems] = useState<InboxItem[]>([]);
  const [invites, setInvites] = useState<ChannelInviteItem[]>([]);
  const [notifications, setNotifications] = useState<ChatterNotificationItem[]>([]);
  const [threads, setThreads] = useState<ThreadInboxItem[]>([]);
  const [mentions, setMentions] = useState<MentionInboxItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyInvite, setBusyInvite] = useState<string | null>(null);
  const onlineUserIds = useSynapseStore(selectOnlineUserIds);

  const refresh = useCallback(() => {
    getInbox()
      .then((inbox) => {
        setItems(inbox.items);
        setInvites(inbox.invites ?? []);
        setNotifications(inbox.notifications ?? []);
        setThreads(inbox.threads ?? []);
        setMentions(inbox.mentions ?? []);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    refresh();
    const onChange = () => refresh();
    window.addEventListener(SYNAPSE_MESSAGE_EVENT, onChange);
    window.addEventListener(SYNAPSE_READ_EVENT, onChange);
    window.addEventListener(SYNAPSE_INBOX_REFRESH_EVENT, onChange);
    return () => {
      window.removeEventListener(SYNAPSE_MESSAGE_EVENT, onChange);
      window.removeEventListener(SYNAPSE_READ_EVENT, onChange);
      window.removeEventListener(SYNAPSE_INBOX_REFRESH_EVENT, onChange);
    };
  }, [refresh]);

  // Re-seed the global unread store (and thus the top-bar badge) after a mutation.
  const reseedBadge = () =>
    window.dispatchEvent(new CustomEvent(SYNAPSE_INBOX_REFRESH_EVENT));

  const onAccept = async (invite: ChannelInviteItem) => {
    setBusyInvite(invite.invite_id);
    try {
      await acceptInvite(invite.invite_id);
      reseedBadge();
      router.push(`/synapse/channels/${invite.channel_id}`);
    } catch {
      setBusyInvite(null);
      refresh();
    }
  };

  const onDecline = async (invite: ChannelInviteItem) => {
    setBusyInvite(invite.invite_id);
    try {
      await declineInvite(invite.invite_id);
    } finally {
      setBusyInvite(null);
      refresh();
      reseedBadge();
    }
  };

  const onOpenNotification = async (n: ChatterNotificationItem) => {
    const href = notificationHref(n);
    markNotificationRead(n.notification_id).catch(() => {});
    reseedBadge();
    if (href) router.push(href);
    else refresh();
  };

  const isEmpty =
    items.length === 0 &&
    invites.length === 0 &&
    notifications.length === 0 &&
    threads.length === 0 &&
    mentions.length === 0;

  return (
    <div className="mx-auto w-full max-w-3xl px-4 py-6 md:px-6">
      <div className="mb-5 flex items-center gap-2.5">
        <div className="flex size-9 items-center justify-center rounded-xl bg-primary/10 text-primary">
          <InboxIcon className="size-5" />
        </div>
        <div className="min-w-0 flex-1">
          <h1 className="text-lg font-semibold text-foreground">Inbox</h1>
          <p className="text-xs text-muted-foreground">
            Messages, mentions and invites
          </p>
        </div>
        <button
          type="button"
          onClick={() => markEverythingRead()}
          disabled={items.length === 0 && threads.length === 0}
          className="flex shrink-0 items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-muted disabled:opacity-40"
          title={
            items.length === 0 && threads.length === 0
              ? "Nothing unread"
              : "Mark every chat and thread as read (Shift+Esc)"
          }
        >
          <CheckCheck className="size-3.5" /> Mark all as read
        </button>
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-20 text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : isEmpty ? (
        <div className="rounded-xl border border-dashed border-border py-20 text-center text-sm text-muted-foreground">
          You&apos;re all caught up 🎉
        </div>
      ) : (
        <div className="space-y-6">
          {/* Channel invites */}
          {invites.length > 0 && (
            <section>
              <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Invitations
              </h2>
              <div className="overflow-hidden rounded-xl border border-border bg-card">
                {invites.map((inv, idx) => (
                  <div
                    key={inv.invite_id}
                    className={`flex items-center gap-3 px-4 py-3 ${
                      idx > 0 ? "border-t border-border" : ""
                    }`}
                  >
                    <div className="flex size-9 items-center justify-center rounded-full bg-primary/10 text-primary">
                      {inv.is_private ? (
                        <Lock className="size-4" />
                      ) : (
                        <Hash className="size-4" />
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-foreground">
                        {inv.channel_name || "Channel"}
                      </p>
                      <p className="truncate text-xs text-muted-foreground">
                        {inv.invited_by?.full_name || inv.invited_by?.email || "Someone"}{" "}
                        invited you · {inv.member_count} member
                        {inv.member_count === 1 ? "" : "s"}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <button
                        onClick={() => onDecline(inv)}
                        disabled={busyInvite === inv.invite_id}
                        className="flex items-center gap-1 rounded-lg border border-border px-2.5 py-1 text-xs font-medium text-muted-foreground hover:bg-muted disabled:opacity-50"
                      >
                        <X className="size-3.5" /> Decline
                      </button>
                      <button
                        onClick={() => onAccept(inv)}
                        disabled={busyInvite === inv.invite_id}
                        className="flex items-center gap-1 rounded-lg bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                      >
                        {busyInvite === inv.invite_id ? (
                          <Loader2 className="size-3.5 animate-spin" />
                        ) : (
                          <Check className="size-3.5" />
                        )}
                        Join
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Chatter mentions / followed-record activity */}
          {notifications.length > 0 && (
            <section>
              <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Mentions &amp; activity
              </h2>
              <div className="overflow-hidden rounded-xl border border-border bg-card">
                {notifications.map((n, idx) => (
                  <button
                    key={n.notification_id}
                    onClick={() => onOpenNotification(n)}
                    className={`flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-muted/60 ${
                      idx > 0 ? "border-t border-border" : ""
                    }`}
                  >
                    <div
                      className={`flex size-9 items-center justify-center rounded-full ${
                        n.author
                          ? "bg-primary/10 text-primary"
                          : "bg-muted text-muted-foreground"
                      }`}
                    >
                      {n.author ? (
                        <AtSign className="size-4" />
                      ) : (
                        <Bot className="size-4" />
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-foreground">
                        {n.author?.full_name || n.author?.email || "System"} ·{" "}
                        <span className="font-normal text-muted-foreground">
                          {resModelLabel(n.res_model)}
                        </span>
                      </p>
                      <p className="truncate text-xs text-muted-foreground">
                        {n.preview || "New activity on a record you follow"}
                      </p>
                    </div>
                    <span
                      className="shrink-0 text-[11px] text-muted-foreground"
                      title={n.created_at ? formatDateTime(n.created_at) : undefined}
                    >
                      {relativeTime(n.created_at, formatDate)}
                    </span>
                  </button>
                ))}
              </div>
            </section>
          )}

          {/* Unread @mentions — shown even for muted chats (ADR 0001 D15) */}
          {mentions.length > 0 && (
            <section>
              <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Mentions
              </h2>
              <div className="overflow-hidden rounded-xl border border-border bg-card">
                {mentions.map((m, idx) => (
                  <button
                    key={m.message_id}
                    onClick={() =>
                      router.push(
                        conversationHref(
                          m.channel_id,
                          m.channel_type,
                          m.thread_root_id
                            ? `?thread=${m.thread_root_id}`
                            : `?m=${m.message_id}&mt=${encodeURIComponent(m.created_at)}`,
                        ),
                      )
                    }
                    className={`flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-muted/60 ${
                      idx > 0 ? "border-t border-border" : ""
                    }`}
                  >
                    <UserAvatar user={m.author} size="md" />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-sm font-medium text-foreground">
                          {m.author?.full_name ?? "Someone"} mentioned you
                          {m.channel_name ? ` in #${m.channel_name}` : ""}
                        </span>
                        <span
                          className="shrink-0 text-[11px] text-muted-foreground"
                          title={formatDateTime(m.created_at)}
                        >
                          {relativeTime(m.created_at, formatDate)}
                        </span>
                      </div>
                      <p className="truncate text-xs text-muted-foreground">{m.preview}</p>
                    </div>
                    <AtSign className="size-4 shrink-0 text-primary" />
                  </button>
                ))}
              </div>
            </section>
          )}

          {/* Followed threads with unread replies (ADR 0001 D4) */}
          {threads.length > 0 && (
            <section>
              <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Followed threads
              </h2>
              <div className="overflow-hidden rounded-xl border border-border bg-card">
                {threads.map((t, idx) => (
                  <button
                    key={t.root_id}
                    onClick={() =>
                      router.push(conversationHref(t.channel_id, t.channel_type, `?thread=${t.root_id}`))
                    }
                    className={`flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-muted/60 ${
                      idx > 0 ? "border-t border-border" : ""
                    }`}
                  >
                    <div className="flex size-9 items-center justify-center rounded-full bg-primary/10 text-primary">
                      <MessageSquare className="size-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-sm font-medium text-foreground">
                          {t.root_author?.full_name
                            ? `${t.root_author.full_name}'s thread`
                            : "Thread"}
                          {t.channel_name ? ` in #${t.channel_name}` : ""}
                        </span>
                        <span
                          className="shrink-0 text-[11px] text-muted-foreground"
                          title={t.last_reply_at ? formatDateTime(t.last_reply_at) : undefined}
                        >
                          {relativeTime(t.last_reply_at, formatDate)}
                        </span>
                      </div>
                      <p className="truncate text-xs text-muted-foreground">
                        {t.root_preview ?? "Message deleted"}
                      </p>
                    </div>
                    <span className="ml-1 inline-flex min-w-5 shrink-0 items-center justify-center rounded-full bg-primary px-1.5 py-0.5 text-[11px] font-semibold text-primary-foreground">
                      {t.unread_count}
                    </span>
                  </button>
                ))}
              </div>
            </section>
          )}

          {/* Unread conversations */}
          {items.length > 0 && (
            <section>
              <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Conversations
              </h2>
              <div className="overflow-hidden rounded-xl border border-border bg-card">
                {items.map((item, idx) => {
                  const title =
                    item.channel_name ||
                    item.counterpart?.full_name ||
                    item.counterpart?.email ||
                    "Conversation";
                  return (
                    <button
                      key={item.channel_id}
                      onClick={() =>
                        router.push(conversationHref(item.channel_id, item.channel_type))
                      }
                      className={`flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-muted/60 ${
                        idx > 0 ? "border-t border-border" : ""
                      }`}
                    >
                      {item.channel_type === "dm" ? (
                        <UserAvatar
                          user={item.counterpart}
                          size="md"
                          online={
                            item.counterpart
                              ? onlineUserIds.has(item.counterpart.id)
                              : undefined
                          }
                        />
                      ) : (
                        <div className="flex size-9 items-center justify-center rounded-full bg-primary/10 text-primary">
                          <Hash className="size-4" />
                        </div>
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate text-sm font-medium text-foreground">
                            {title}
                          </span>
                          <span
                            className="shrink-0 text-[11px] text-muted-foreground"
                            title={
                              item.last_activity_at
                                ? formatDateTime(item.last_activity_at)
                                : undefined
                            }
                          >
                            {relativeTime(item.last_activity_at, formatDate)}
                          </span>
                        </div>
                        <p className="truncate text-xs text-muted-foreground">
                          {item.last_author?.full_name
                            ? `${item.last_author.full_name}: `
                            : ""}
                          {item.last_message ?? "New activity"}
                        </p>
                      </div>
                      <span className="ml-1 inline-flex min-w-5 shrink-0 items-center justify-center rounded-full bg-primary px-1.5 py-0.5 text-[11px] font-semibold text-primary-foreground">
                        {item.unread_count}
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
}
