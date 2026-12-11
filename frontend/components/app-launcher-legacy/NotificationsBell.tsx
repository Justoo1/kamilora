"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AtSign, Bell, Bot, Check, Hash, Loader2, Lock, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { UserAvatar } from "@/components/shared/UserAvatar";
import { selectTotalUnread, useSynapseStore } from "@/store/synapse-store";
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
} from "@/lib/synapse";
import { getVersion } from "@/lib/sop-tracker";

function relativeTime(iso: string | null): string {
  if (!iso) return "";
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "now";
  if (mins < 60) return `${mins}m`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h`;
  return `${Math.floor(hours / 24)}d`;
}

/**
 * Top-bar notifications dropdown. The unread badge is driven by the global
 * Synapse store (seeded + live-updated by SynapseRealtime, which is mounted in the
 * dashboard layout), so it works on every page — not just inside Synapse.
 */
export function NotificationsBell() {
  const router = useRouter();
  const total = useSynapseStore(selectTotalUnread);

  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [items, setItems] = useState<InboxItem[]>([]);
  const [invites, setInvites] = useState<ChannelInviteItem[]>([]);
  const [notifications, setNotifications] = useState<ChatterNotificationItem[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  const refresh = useCallback(() => {
    setLoading(true);
    getInbox()
      .then((inbox) => {
        setItems(inbox.items);
        setInvites(inbox.invites ?? []);
        setNotifications(inbox.notifications ?? []);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  // Fetch content when opened, and keep it fresh while open.
  useEffect(() => {
    if (!open) return;
    refresh();
    const onChange = () => refresh();
    window.addEventListener(SYNAPSE_INBOX_REFRESH_EVENT, onChange);
    window.addEventListener(SYNAPSE_MESSAGE_EVENT, onChange);
    window.addEventListener(SYNAPSE_READ_EVENT, onChange);
    return () => {
      window.removeEventListener(SYNAPSE_INBOX_REFRESH_EVENT, onChange);
      window.removeEventListener(SYNAPSE_MESSAGE_EVENT, onChange);
      window.removeEventListener(SYNAPSE_READ_EVENT, onChange);
    };
  }, [open, refresh]);

  // Close on outside click.
  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, [open]);

  // Re-seed the global unread store (and thus the badge) after a local mutation.
  const reseedBadge = () =>
    window.dispatchEvent(new CustomEvent(SYNAPSE_INBOX_REFRESH_EVENT));

  const go = (href: string) => {
    setOpen(false);
    router.push(href);
  };

  const onAccept = async (inv: ChannelInviteItem) => {
    setBusy(inv.invite_id);
    try {
      await acceptInvite(inv.invite_id);
      reseedBadge();
      go(`/synapse/channels/${inv.channel_id}`);
    } catch {
      setBusy(null);
      refresh();
    }
  };

  const onDecline = async (inv: ChannelInviteItem) => {
    setBusy(inv.invite_id);
    try {
      await declineInvite(inv.invite_id);
    } finally {
      setBusy(null);
      refresh();
      reseedBadge();
    }
  };

  const onNotification = async (n: ChatterNotificationItem) => {
    markNotificationRead(n.notification_id).catch(() => {});
    reseedBadge();

    // sop_versions res_id is a version UUID — look up the document_id to navigate
    if (n.res_model === "sop_versions") {
      try {
        const version = await getVersion(n.res_id);
        go(`/sop-tracker/documents/${version.document_id}`);
      } catch {
        go("/sop-tracker/documents");
      }
      return;
    }

    const href = notificationHref(n);
    go(href ?? "/synapse");
  };

  const isEmpty =
    items.length === 0 && invites.length === 0 && notifications.length === 0;

  return (
    <div className="relative" ref={ref}>
      <button
        aria-label="Notifications"
        onClick={() => setOpen((v) => !v)}
        className={cn(
          "relative flex items-center justify-center size-8 rounded-full",
          "bg-muted hover:bg-primary/20 text-muted-foreground hover:text-primary",
          "transition-colors duration-150",
          open && "bg-primary/20 text-primary",
        )}
      >
        <Bell className="size-4" />
        {total > 0 && (
          <span className="absolute -right-0.5 -top-0.5 inline-flex min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-bold leading-none text-primary-foreground ring-2 ring-card">
            {total > 99 ? "99+" : total}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 top-full z-50 mt-2 w-80 overflow-hidden rounded-xl border border-border bg-card shadow-xl">
          <div className="flex items-center justify-between border-b border-border px-4 py-2.5">
            <span className="text-sm font-semibold text-foreground">
              Notifications
            </span>
            <button
              onClick={() => go("/synapse")}
              className="text-xs font-medium text-primary hover:underline"
            >
              Open Synapse
            </button>
          </div>

          <div className="max-h-[60vh] overflow-y-auto">
            {loading && isEmpty ? (
              <div className="flex justify-center py-10 text-muted-foreground">
                <Loader2 className="size-5 animate-spin" />
              </div>
            ) : isEmpty ? (
              <p className="py-10 text-center text-sm text-muted-foreground">
                You&apos;re all caught up 🎉
              </p>
            ) : (
              <div className="divide-y divide-border">
                {/* Invites */}
                {invites.map((inv) => (
                  <div key={inv.invite_id} className="flex items-center gap-3 px-4 py-3">
                    <div className="flex size-8 items-center justify-center rounded-full bg-primary/10 text-primary">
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
                        {inv.invited_by?.full_name ||
                          inv.invited_by?.email ||
                          "Someone"}{" "}
                        invited you
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        onClick={() => onDecline(inv)}
                        disabled={busy === inv.invite_id}
                        className="rounded-md border border-border p-1 text-muted-foreground hover:bg-muted disabled:opacity-50"
                        aria-label="Decline"
                      >
                        <X className="size-3.5" />
                      </button>
                      <button
                        onClick={() => onAccept(inv)}
                        disabled={busy === inv.invite_id}
                        className="rounded-md bg-primary p-1 text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                        aria-label="Join"
                      >
                        {busy === inv.invite_id ? (
                          <Loader2 className="size-3.5 animate-spin" />
                        ) : (
                          <Check className="size-3.5" />
                        )}
                      </button>
                    </div>
                  </div>
                ))}

                {/* Chatter mentions / activity */}
                {notifications.map((n) => (
                  <button
                    key={n.notification_id}
                    onClick={() => onNotification(n)}
                    className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-muted/60"
                  >
                    <div
                      className={cn(
                        "flex size-8 items-center justify-center rounded-full",
                        n.author
                          ? "bg-primary/10 text-primary"
                          : "bg-muted text-muted-foreground",
                      )}
                    >
                      {n.author ? (
                        <AtSign className="size-4" />
                      ) : (
                        <Bot className="size-4" />
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-foreground">
                        {n.author?.full_name || n.author?.email || "System"}{" "}
                        <span className="font-normal text-muted-foreground">
                          · {resModelLabel(n.res_model)}
                        </span>
                      </p>
                      <p className="truncate text-xs text-muted-foreground">
                        {n.preview || "New activity"}
                      </p>
                    </div>
                    <span className="shrink-0 text-[11px] text-muted-foreground">
                      {relativeTime(n.created_at)}
                    </span>
                  </button>
                ))}

                {/* Unread conversations */}
                {items.map((item) => {
                  const title =
                    item.channel_name ||
                    item.counterpart?.full_name ||
                    item.counterpart?.email ||
                    "Conversation";
                  return (
                    <button
                      key={item.channel_id}
                      onClick={() => go(`/synapse/channels/${item.channel_id}`)}
                      className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-muted/60"
                    >
                      {item.channel_type === "dm" ? (
                        <UserAvatar user={item.counterpart} size="sm" />
                      ) : (
                        <div className="flex size-8 items-center justify-center rounded-full bg-primary/10 text-primary">
                          <Hash className="size-4" />
                        </div>
                      )}
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium text-foreground">
                          {title}
                        </p>
                        <p className="truncate text-xs text-muted-foreground">
                          {item.last_message ?? "New activity"}
                        </p>
                      </div>
                      <span className="inline-flex min-w-4 shrink-0 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold text-primary-foreground">
                        {item.unread_count}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
