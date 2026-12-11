"use client";

import { useRouter } from "next/navigation";

import Link from "next/link";

import {
  ArrowLeft,
  ExternalLink,
  Hash,
  Pin,
  Rss,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";

import { selectOnlineUserIds, useSynapseStore } from "@/store/synapse-store";
import { type ChannelDetail, channelTitle } from "@/lib/synapse";

import { UserAvatar } from "@/components/shared/UserAvatar";

import { useAuth } from "@/context/auth-context";

import { CallButton, GroupCallButton } from "@/app/(dashboard)/synapse/components/calls/CallButton";

import { cn } from "@/lib/utils";

export function ChannelHeader({
  channel,
  searchOpen,
  onToggleSearch,
  onManageMembers,
  onInvite,
  canAudit,
  onLegalHold,
  pinsOpen,
  onTogglePins,
  onFeeds,
  onCatchup,
  catchupUnread = 0,
  onDeleteChannel,
  onSettings,
}: {
  channel: ChannelDetail;
  searchOpen: boolean;
  onToggleSearch: () => void;
  onManageMembers: () => void;
  onInvite: () => void;
  /** Holder of the Synapse ``audit`` verb — may place/release a legal hold. */
  canAudit: boolean;
  onLegalHold: () => void;
  pinsOpen: boolean;
  onTogglePins: () => void;
  /** Set for a channel admin of a named channel: manage module feeds (D10). */
  onFeeds?: () => void;
  /** Set when AI catch-up is on for this user (D12). */
  onCatchup?: () => void;
  /** Messages that were unread when the chat was opened. */
  catchupUnread?: number;
  /** Set for a channel admin of a named channel or group chat. */
  onDeleteChannel?: () => void;
  /** Set for a channel admin of a named channel: layout and moderation. */
  onSettings?: () => void;
}) {
  const router = useRouter();
  const onlineUserIds = useSynapseStore(selectOnlineUserIds);
  const { state: auth } = useAuth();
  const myId = auth.status === "authenticated" ? auth.user.id : "";
  const isDm = channel.channel_type === "dm";
  const title = channelTitle(channel);

  return (
    <div className="flex items-center gap-3 border-b border-border bg-card px-4 py-3">
      <button
        onClick={() => router.back()}
        className="flex size-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted md:hidden"
        aria-label="Back"
        title="Back"
      >
        <ArrowLeft className="size-4" />
      </button>
      {isDm && channel.counterpart ? (
        <UserAvatar
          user={channel.counterpart}
          size="sm"
          online={onlineUserIds.has(channel.counterpart.id)}
        />
      ) : (
        <div className="flex size-8 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Hash className="size-4" />
        </div>
      )}
      <div className="min-w-0 flex-1">
        <div className="flex min-w-0 items-center gap-2">
        <h1
          className="truncate text-sm font-semibold text-foreground"
          title={title}
        >
          {title}
        </h1>
        {channel.legal_hold && (
          <span
            className="shrink-0 rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-medium text-amber-700 dark:bg-amber-950 dark:text-amber-300"
            title={`On legal hold: ${channel.legal_hold.reason}`}
          >
            Legal hold
          </span>
        )}
        </div>
        <p className="flex min-w-0 items-center gap-2 text-xs text-muted-foreground">
          <span className="shrink-0">
            {isDm
              ? channel.counterpart?.email
              : `${channel.member_count ?? 0} member${channel.member_count === 1 ? "" : "s"}` +
                (channel.pending_invites?.length
                  ? ` · ${channel.pending_invites.length} invited`
                  : "")}
          </span>
          {channel.channel_type === "channel" && channel.posting_policy === "admins" && (
            <span
              className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground"
              title="Only channel admins start new posts. Everyone can reply in a thread."
            >
              Moderated
            </span>
          )}
          {channel.linked?.href && (
            <Link
              href={channel.linked.href}
              className="flex min-w-0 items-center gap-1 text-primary hover:underline"
              title={`Open the ${channel.linked.label.toLowerCase()}`}
            >
              <span className="truncate">Open {channel.linked.label.toLowerCase()}</span>
              <ExternalLink className="size-3 shrink-0" />
            </Link>
          )}
        </p>
      </div>
      <div className="flex flex-wrap items-center justify-end gap-2">
        {isDm && channel.counterpart && (
          <CallButton
            person={channel.counterpart}
            online={onlineUserIds.has(channel.counterpart.id)}
          />
        )}
        {!isDm && channel.is_member && channel.members?.length > 1 && (
          <GroupCallButton members={channel.members} me={myId} online={onlineUserIds} />
        )}
        {onCatchup && (
          <button
            onClick={onCatchup}
            className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
            title={
              catchupUnread === 0
                ? "Recap this conversation (AI)"
                : "Summarise what you haven't read (AI)"
            }
          >
            <Sparkles className="size-3.5 text-primary" /> Catch me up
          </button>
        )}
        {onFeeds && (
          <button
            onClick={onFeeds}
            className="flex items-center justify-center size-8 rounded-lg border border-border text-muted-foreground hover:bg-muted"
            aria-label="Channel feeds"
            title="Feeds — posts from other modules (e.g. Environmental alarms)"
          >
            <Rss className="size-4" />
          </button>
        )}
        <button
          onClick={onTogglePins}
          className={cn(
            "flex items-center justify-center size-8 rounded-lg border border-border text-muted-foreground hover:bg-muted",
            pinsOpen && "bg-muted text-foreground",
          )}
          aria-label="Pinned messages"
          title="Pinned messages"
        >
          <Pin className="size-4" />
        </button>
        <button
          onClick={onToggleSearch}
          className={cn(
            "flex items-center justify-center size-8 rounded-lg border border-border text-muted-foreground hover:bg-muted",
            searchOpen && "bg-muted text-foreground",
          )}
          aria-label="Search messages"
          title="Search messages"
        >
          <Search className="size-4" />
        </button>
        {canAudit && (
          <button
            onClick={onLegalHold}
            className={cn(
              "flex items-center justify-center size-8 rounded-lg border border-border text-muted-foreground hover:bg-muted",
              channel.legal_hold && "text-amber-600 dark:text-amber-400",
            )}
            aria-label="Legal hold"
            title={channel.legal_hold ? "Legal hold — release or view history" : "Place legal hold"}
          >
            <ShieldCheck className="size-4" />
          </button>
        )}
        {!isDm && (
          <>
            <button
              onClick={onManageMembers}
              className="flex items-center justify-center size-8 rounded-lg border border-border text-muted-foreground hover:bg-muted"
              aria-label="Manage members"
              title="Manage members"
            >
              <Users className="size-4" />
            </button>
            <button
              onClick={onInvite}
              className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-muted"
            >
              <UserPlus className="size-3.5" /> Add people
            </button>
          </>
        )}
        {onSettings && (
          <button
            onClick={onSettings}
            className="flex items-center justify-center size-8 rounded-lg border border-border text-muted-foreground hover:bg-muted"
            aria-label="Channel settings"
            title="Channel settings — layout and who can start posts"
          >
            <Settings2 className="size-4" />
          </button>
        )}
        {onDeleteChannel && (
          <button
            onClick={onDeleteChannel}
            disabled={channel.legal_hold != null}
            className="flex items-center justify-center size-8 rounded-lg border border-destructive/30 text-destructive hover:bg-destructive/5 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
            aria-label="Delete channel"
            title={
              channel.legal_hold
                ? "On legal hold — a Synapse administrator must release the hold before this channel can be deleted."
                : "Delete channel"
            }
          >
            <Trash2 className="size-4" />
          </button>
        )}
      </div>
    </div>
  );
}
