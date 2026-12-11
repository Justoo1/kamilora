"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bell,
  BellOff,
  Check,
  ChevronRight,
  Hash,
  Maximize2,
  MessageSquare,
  MessagesSquare,
  MoreHorizontal,
  Pin,
  PinOff,
  Plus,
  Search,
  Users,
  X,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { UserAvatar } from "@/components/shared/UserAvatar";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  selectChatUnread,
  selectOnlineUserIds,
  useSynapseStore,
} from "@/store/synapse-store";
import {
  SYNAPSE_INBOX_REFRESH_EVENT,
  SYNAPSE_MESSAGE_EVENT,
  SYNAPSE_READ_EVENT,
  SYNAPSE_RECONNECTED_EVENT,
} from "@/lib/use-synapse-events";
import {
  type ChannelSummary,
  type ThreadSummary,
  type UserMini,
  channelTitle,
  conversationHref,
  listChannels,
  listFollowedThreads,
  markRead,
  markThreadRead,
  setChannelMuted,
  setChannelPinned,
  unfollowThread,
} from "@/lib/synapse";

type Category = "chats" | "channels";
type Filter = "all" | "unread" | "thread";

type Row =
  | { kind: "chat"; key: string; chat: ChannelSummary; at: string; unread: number }
  | {
      kind: "thread";
      key: string;
      thread: ThreadSummary;
      parent: ChannelSummary | undefined;
      at: string;
      unread: number;
    };

const CATEGORIES: { id: Category; label: string; icon: React.ElementType }[] = [
  { id: "chats", label: "Chats", icon: Users },
  { id: "channels", label: "Channels", icon: Hash },
];

const FILTERS: { id: Filter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "unread", label: "Unread" },
  { id: "thread", label: "Thread" },
];

const SEARCH_MAX = 100;

/** Direct messages and group chats are "Chats"; named channels are "Channels". */
function categoryOf(type: ChannelSummary["channel_type"]): Category {
  return type === "channel" ? "channels" : "chats";
}

// A stable tint per conversation, so a channel keeps its colour between visits.
const TILE_COLORS = [
  "bg-teal-500",
  "bg-indigo-500",
  "bg-amber-600",
  "bg-emerald-600",
  "bg-sky-600",
  "bg-rose-500",
  "bg-violet-500",
  "bg-orange-500",
];

function tileColor(seed: string): string {
  let h = 0;
  for (let i = 0; i < seed.length; i++) h = (h * 31 + seed.charCodeAt(i)) >>> 0;
  return TILE_COLORS[h % TILE_COLORS.length];
}

function LetterTile({ seed, label }: { seed: string; label: string }) {
  return (
    <div
      className={cn(
        "flex size-9 shrink-0 items-center justify-center rounded-lg text-sm font-semibold text-white",
        tileColor(seed),
      )}
      aria-hidden
    >
      {(label.trim()[0] ?? "#").toUpperCase()}
    </div>
  );
}

function firstName(user: UserMini): string {
  return (user.full_name || user.email || "Someone").split(/\s+/)[0];
}

/** "You: …" for your own message, "Name: …" in a channel or group, nothing in a
 *  DM (the other person is already the row's title) or for a system post. */
function authorPrefix(
  author: UserMini | null,
  meId: string | undefined,
  type: ChannelSummary["channel_type"],
): string {
  if (!author) return "";
  if (author.id === meId) return "You: ";
  return type === "dm" ? "" : `${firstName(author)}: `;
}

/**
 * Top-bar chat menu, modelled on Odoo's messaging systray: a rail of
 * categories (Chats, Channels) with their unread counts, a search box,
 * All / Unread / Thread filters, and the conversation list with each one's
 * last message. Record notifications and invites stay in the bell next to it.
 *
 * The icon's badge comes from the global Synapse store (live over SSE); the
 * list itself is fetched when the menu opens and refetched on live events.
 */
export function MessagingMenu() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { state } = useAuth();
  const meId = state.status === "authenticated" ? state.user.id : undefined;
  const { formatTime, formatShortDate } = useSettings();
  const total = useSynapseStore(selectChatUnread);
  const online = useSynapseStore(selectOnlineUserIds);
  const clearUnread = useSynapseStore((s) => s.clearUnread);
  const setMutedInStore = useSynapseStore((s) => s.setChannelMuted);

  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState<Category>("chats");
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");

  const chatsQuery = useQuery({
    queryKey: queryKeys.synapse.chats(),
    queryFn: () => listChannels(),
    enabled: open,
  });
  const threadsQuery = useQuery({
    queryKey: queryKeys.synapse.followedThreads(),
    queryFn: listFollowedThreads,
    enabled: open,
  });

  // Live events mark the lists stale; they refetch now if the menu is open,
  // otherwise the next time it opens.
  useEffect(() => {
    const stale = () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.synapse.chats() });
      queryClient.invalidateQueries({ queryKey: queryKeys.synapse.followedThreads() });
    };
    const events = [
      SYNAPSE_MESSAGE_EVENT,
      SYNAPSE_READ_EVENT,
      SYNAPSE_INBOX_REFRESH_EVENT,
      SYNAPSE_RECONNECTED_EVENT,
    ];
    events.forEach((e) => window.addEventListener(e, stale));
    return () => events.forEach((e) => window.removeEventListener(e, stale));
  }, [queryClient]);

  const chats = useMemo(() => chatsQuery.data ?? [], [chatsQuery.data]);
  const threads = useMemo(() => threadsQuery.data ?? [], [threadsQuery.data]);
  const chatById = useMemo(() => new Map(chats.map((c) => [c.id, c])), [chats]);

  // Unread per category — muted chats raise no badge (ADR 0001 D6).
  const unreadIn = useMemo(() => {
    const counts: Record<Category, number> = { chats: 0, channels: 0 };
    for (const c of chats) {
      if (!c.is_muted) counts[categoryOf(c.channel_type)] += c.unread_count;
    }
    for (const t of threads) counts[categoryOf(t.channel_type)] += t.unread_count;
    return counts;
  }, [chats, threads]);

  const rows = useMemo<Row[]>(() => {
    const q = search.trim().toLowerCase();
    const has = (...parts: (string | null | undefined)[]) =>
      !q || parts.some((p) => p?.toLowerCase().includes(q));

    const chatRows: Row[] =
      filter === "thread"
        ? []
        : chats
            .filter((c) => categoryOf(c.channel_type) === category)
            .filter((c) => filter !== "unread" || (c.unread_count > 0 && !c.is_muted))
            .filter((c) => has(channelTitle(c), c.last_message))
            .map((c) => ({
              kind: "chat",
              key: `c:${c.id}`,
              chat: c,
              at: c.last_activity_at ?? "",
              unread: c.is_muted ? 0 : c.unread_count,
            }));

    const threadRows: Row[] = threads
      .filter((t) => categoryOf(t.channel_type) === category)
      .filter((t) => filter !== "unread" || t.unread_count > 0)
      .map((t) => ({ t, parent: chatById.get(t.channel_id) }))
      .filter(({ t, parent }) =>
        has(
          parent ? channelTitle(parent) : t.channel_name,
          t.root_preview,
          t.last_reply,
        ),
      )
      .map(({ t, parent }) => ({
        kind: "thread",
        key: `t:${t.root_id}`,
        thread: t,
        parent,
        at: t.last_reply_at ?? "",
        unread: t.unread_count,
      }));

    // Pinned chats first, then the most recent activity (chats and threads mixed).
    const pinned = (r: Row) => r.kind === "chat" && r.chat.is_pinned;
    return [...chatRows, ...threadRows].sort((a, b) => {
      if (pinned(a) !== pinned(b)) return pinned(a) ? -1 : 1;
      return b.at.localeCompare(a.at);
    });
  }, [chats, threads, chatById, category, filter, search]);

  const when = (iso: string): string => {
    if (!iso) return "";
    const d = new Date(iso);
    return formatShortDate(d) === formatShortDate(new Date())
      ? formatTime(d)
      : formatShortDate(d);
  };

  const go = (href: string) => {
    setOpen(false);
    router.push(href);
  };

  const refreshAll = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.synapse.chats() });
    queryClient.invalidateQueries({ queryKey: queryKeys.synapse.followedThreads() });
    // Re-seed the badge from the server (threads and notices live there).
    window.dispatchEvent(new CustomEvent(SYNAPSE_INBOX_REFRESH_EVENT));
  };

  const act = async (action: () => Promise<unknown>, failure: string) => {
    try {
      await action();
    } catch (err) {
      toast(formErrorFrom(err, failure) ?? failure, "error");
    } finally {
      refreshAll();
    }
  };

  const loading = (chatsQuery.isPending || threadsQuery.isPending) && open;
  const failed = chatsQuery.isError || threadsQuery.isError;
  const newLabel = category === "chats" ? "Chat" : "Channel";
  const newHref = category === "chats" ? "/synapse/dms?new=1" : "/synapse/channels?new=1";

  const emptyText = search.trim()
    ? `Nothing matches “${search.trim()}”.`
    : filter === "unread"
      ? "You're all caught up."
      : filter === "thread"
        ? "No threads you follow here yet."
        : category === "chats"
          ? "No direct messages or group chats yet."
          : "You haven't joined a channel yet.";

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          aria-label={total > 0 ? `Chats, ${total} unread` : "Chats"}
          title="Chats"
          className={cn(
            "relative flex items-center justify-center size-8 rounded-full",
            "bg-muted hover:bg-primary/20 text-muted-foreground hover:text-primary",
            "transition-colors duration-150",
            open && "bg-primary/20 text-primary",
          )}
        >
          <MessageSquare className="size-4" />
          {total > 0 && (
            <span className="absolute -right-0.5 -top-0.5 inline-flex min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-bold leading-none text-primary-foreground ring-2 ring-card">
              {total > 99 ? "99+" : total}
            </span>
          )}
        </button>
      </PopoverTrigger>

      <PopoverContent
        align="end"
        sideOffset={8}
        collisionPadding={8}
        className="flex w-[min(34rem,calc(100vw-1rem))] overflow-hidden rounded-xl bg-card p-0 shadow-xl"
      >
        {/* ── Category rail ─────────────────────────────────────────── */}
        <nav
          aria-label="Conversation types"
          className="flex w-[4.5rem] shrink-0 flex-col items-center gap-1 border-r border-border bg-muted/40 py-3"
        >
          {CATEGORIES.map(({ id, label, icon: Icon }) => {
            const active = category === id;
            const count = unreadIn[id];
            return (
              <button
                key={id}
                type="button"
                onClick={() => setCategory(id)}
                aria-pressed={active}
                className={cn(
                  "flex w-16 flex-col items-center gap-1 rounded-lg py-2 text-[11px] font-medium transition-colors",
                  active
                    ? "text-primary"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground",
                )}
              >
                <span
                  className={cn(
                    "relative flex h-8 w-11 items-center justify-center rounded-full",
                    active && "bg-primary/15",
                  )}
                >
                  <Icon className="size-4" />
                  {count > 0 && (
                    <span className="absolute -right-1 -top-1 inline-flex min-w-4 items-center justify-center rounded-full bg-destructive px-1 text-[10px] font-bold leading-4 text-white">
                      {count > 99 ? "99+" : count}
                    </span>
                  )}
                </span>
                {label}
              </button>
            );
          })}
        </nav>

        {/* ── List ──────────────────────────────────────────────────── */}
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="space-y-2 border-b border-border p-3">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => go(newHref)}
                className="inline-flex shrink-0 items-center gap-1 rounded-full bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground hover:bg-primary/90"
              >
                <Plus className="size-3.5" />
                {newLabel}
              </button>
              <div className="relative min-w-0 flex-1">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  maxLength={SEARCH_MAX}
                  placeholder="Search conversations"
                  aria-label="Search conversations"
                  className="h-8 w-full rounded-full border border-border bg-background pl-8 pr-7 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring"
                />
                {search && (
                  <button
                    type="button"
                    onClick={() => setSearch("")}
                    aria-label="Clear search"
                    title="Clear search"
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                  >
                    <X className="size-3.5" />
                  </button>
                )}
              </div>
              <button
                type="button"
                onClick={() => go("/synapse")}
                aria-label="Open Synapse"
                title="Open Synapse"
                className="flex size-8 shrink-0 items-center justify-center rounded-full text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                <Maximize2 className="size-3.5" />
              </button>
            </div>
            <div className="flex gap-1.5" role="group" aria-label="Filter">
              {FILTERS.map(({ id, label }) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setFilter(id)}
                  aria-pressed={filter === id}
                  className={cn(
                    "rounded-full border px-3 py-0.5 text-xs font-medium transition-colors",
                    filter === id
                      ? "border-primary/40 bg-primary/10 text-primary"
                      : "border-border text-muted-foreground hover:bg-muted",
                  )}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          <div className="max-h-[min(60vh,28rem)] min-h-48 overflow-y-auto py-1">
            {loading ? (
              Array.from({ length: 5 }).map((_, i) => <RowSkeleton key={i} />)
            ) : failed && rows.length === 0 ? (
              <p className="px-4 py-10 text-center text-sm text-muted-foreground">
                Couldn&apos;t load your conversations.{" "}
                <button
                  type="button"
                  onClick={refreshAll}
                  className="font-medium text-primary hover:underline"
                >
                  Try again
                </button>
              </p>
            ) : rows.length === 0 ? (
              <p className="px-4 py-10 text-center text-sm text-muted-foreground">
                {emptyText}
              </p>
            ) : (
              rows.map((row) => (
                <ConversationRow
                  key={row.key}
                  row={row}
                  meId={meId}
                  online={online}
                  when={when}
                  onOpen={go}
                  onMarkChatRead={(c) =>
                    act(async () => {
                      await markRead(c.id);
                      clearUnread(c.id);
                    }, "Couldn't mark this chat as read.")
                  }
                  onTogglePin={(c) =>
                    act(
                      () => setChannelPinned(c.id, !c.is_pinned),
                      "Couldn't update this chat.",
                    )
                  }
                  onToggleMute={(c) =>
                    act(async () => {
                      const updated = await setChannelMuted(c.id, !c.is_muted);
                      setMutedInStore(updated.id, updated.is_muted);
                    }, "Couldn't update this chat.")
                  }
                  onMarkThreadRead={(t) =>
                    act(
                      () => markThreadRead(t.channel_id, t.root_id),
                      "Couldn't mark this thread as read.",
                    )
                  }
                  onUnfollow={(t) =>
                    act(
                      () => unfollowThread(t.channel_id, t.root_id),
                      "Couldn't unfollow this thread.",
                    )
                  }
                />
              ))
            )}
          </div>
        </div>
      </PopoverContent>
    </Popover>
  );
}

function RowSkeleton() {
  return (
    <div className="flex animate-pulse items-center gap-3 px-4 py-2.5">
      <div className="size-9 shrink-0 rounded-lg bg-muted" />
      <div className="flex-1 space-y-1.5">
        <div className="h-3 w-32 rounded bg-muted" />
        <div className="h-2.5 w-48 rounded bg-muted" />
      </div>
    </div>
  );
}

function ConversationRow({
  row,
  meId,
  online,
  when,
  onOpen,
  onMarkChatRead,
  onTogglePin,
  onToggleMute,
  onMarkThreadRead,
  onUnfollow,
}: {
  row: Row;
  meId: string | undefined;
  online: ReadonlySet<string>;
  when: (iso: string) => string;
  onOpen: (href: string) => void;
  onMarkChatRead: (c: ChannelSummary) => void;
  onTogglePin: (c: ChannelSummary) => void;
  onToggleMute: (c: ChannelSummary) => void;
  onMarkThreadRead: (t: ThreadSummary) => void;
  onUnfollow: (t: ThreadSummary) => void;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const unread = row.unread > 0;

  // The conversation the row belongs to (itself, or a thread's parent).
  const type = row.kind === "chat" ? row.chat.channel_type : row.thread.channel_type;
  const counterpart =
    row.kind === "chat" ? row.chat.counterpart : (row.parent?.counterpart ?? null);
  const parentTitle =
    row.kind === "chat"
      ? channelTitle(row.chat)
      : row.parent
        ? channelTitle(row.parent)
        : (row.thread.channel_name ?? "Conversation");
  const seed = row.kind === "chat" ? row.chat.id : row.thread.channel_id;

  const href =
    row.kind === "chat"
      ? conversationHref(row.chat.id, type)
      : conversationHref(row.thread.channel_id, type, `?thread=${row.thread.root_id}`);

  const preview =
    row.kind === "chat"
      ? row.chat.last_message
        ? authorPrefix(row.chat.last_author, meId, type) + row.chat.last_message
        : row.chat.has_draft
          ? "Draft"
          : "No messages yet"
      : row.thread.last_reply
        ? authorPrefix(row.thread.last_reply_author, meId, type) + row.thread.last_reply
        : "No replies";

  const fullTitle =
    row.kind === "chat"
      ? parentTitle
      : `${parentTitle} › ${row.thread.root_preview ?? "Deleted message"}`;

  return (
    <div className="group relative px-1.5">
      <button
        type="button"
        onClick={() => onOpen(href)}
        title={fullTitle}
        className={cn(
          "flex w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-muted/70",
          menuOpen && "bg-muted/70",
        )}
      >
        {type === "dm" && counterpart ? (
          <UserAvatar user={counterpart} size="md" online={online.has(counterpart.id)} />
        ) : (
          <LetterTile seed={seed} label={parentTitle} />
        )}

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            {row.kind === "thread" ? (
              <p className="flex min-w-0 items-center gap-1 text-sm">
                <span className="max-w-[45%] shrink-0 truncate text-muted-foreground">
                  {parentTitle}
                </span>
                <ChevronRight className="size-3 shrink-0 text-muted-foreground" aria-hidden />
                <span
                  className={cn(
                    "truncate text-foreground",
                    unread ? "font-semibold" : "font-medium",
                  )}
                >
                  {row.thread.root_preview ?? "Deleted message"}
                </span>
              </p>
            ) : (
              <p
                className={cn(
                  "truncate text-sm text-foreground",
                  unread ? "font-semibold" : "font-medium",
                )}
              >
                {parentTitle}
              </p>
            )}
            {row.kind === "chat" && row.chat.is_pinned && (
              <Pin className="size-3 shrink-0 text-muted-foreground" aria-label="Pinned" />
            )}
            {row.kind === "chat" && row.chat.is_muted && (
              <BellOff className="size-3 shrink-0 text-muted-foreground" aria-label="Muted" />
            )}
            <span
              className={cn(
                "ml-auto shrink-0 pl-2 text-[11px] transition-opacity group-hover:opacity-0",
                menuOpen && "opacity-0",
                unread ? "font-semibold text-foreground" : "text-muted-foreground",
              )}
            >
              {when(row.at)}
            </span>
          </div>
          <div className="mt-0.5 flex items-center gap-2">
            <p
              className={cn(
                "min-w-0 flex-1 truncate text-xs",
                unread ? "text-foreground" : "text-muted-foreground",
              )}
            >
              {row.kind === "thread" && (
                <MessagesSquare className="mr-1 inline size-3 align-[-2px] text-muted-foreground" aria-label="Thread" />
              )}
              {preview}
            </p>
            {unread && (
              <span className="inline-flex min-w-4 shrink-0 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold leading-4 text-primary-foreground">
                {row.unread > 99 ? "99+" : row.unread}
              </span>
            )}
          </div>
        </div>
      </button>

      {/* Row actions — beside the row's button, not inside it (a button can't
          hold buttons); shown on hover, on keyboard focus and while open. */}
      <DropdownMenu open={menuOpen} onOpenChange={setMenuOpen}>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label={`Actions for ${fullTitle}`}
            title="More actions"
            className={cn(
              "absolute right-3.5 top-2 flex size-6 items-center justify-center rounded-full border border-border bg-card text-muted-foreground shadow-sm hover:text-foreground",
              "opacity-0 transition-opacity focus-visible:opacity-100 group-hover:opacity-100",
              menuOpen && "opacity-100",
            )}
          >
            <MoreHorizontal className="size-3.5" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {row.kind === "chat" ? (
            <>
              <DropdownMenuItem
                disabled={row.chat.unread_count === 0}
                onSelect={() => onMarkChatRead(row.chat)}
              >
                <Check /> Mark as read
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => onTogglePin(row.chat)}>
                {row.chat.is_pinned ? <PinOff /> : <Pin />}
                {row.chat.is_pinned ? "Unpin" : "Pin to top"}
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => onToggleMute(row.chat)}>
                {row.chat.is_muted ? <Bell /> : <BellOff />}
                {row.chat.is_muted ? "Unmute" : "Mute"}
              </DropdownMenuItem>
            </>
          ) : (
            <>
              <DropdownMenuItem
                disabled={row.thread.unread_count === 0}
                onSelect={() => onMarkThreadRead(row.thread)}
              >
                <Check /> Mark as read
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => onUnfollow(row.thread)}>
                <BellOff /> Unfollow thread
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
