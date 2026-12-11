"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Loader2, MessageCircle, Plus, Search } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { UserAvatar } from "@/components/shared/UserAvatar";
import { selectOnlineUserIds, useSynapseStore } from "@/store/synapse-store";
import {
  type ChannelSummary,
  type UserMini,
  channelTitle,
  listChannels,
  sortChats,
  listDirectory,
  conversationHref,
  openDm,
} from "@/lib/synapse";
import { ChatStateActions, ChatStateMarkers } from "./ChatStateActions";

function NewDmDialog({
  onClose,
  onPicked,
}: {
  onClose: () => void;
  onPicked: (userId: string) => void;
}) {
  const [search, setSearch] = useState("");
  const [users, setUsers] = useState<UserMini[]>([]);
  const [loading, setLoading] = useState(true);
  const onlineUserIds = useSynapseStore(selectOnlineUserIds);

  // Mounted only while open, so loading starts true and the fetch runs once.
  useEffect(() => {
    let cancelled = false;
    listDirectory()
      .then((u) => !cancelled && setUsers(u))
      .catch(() => {})
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, []);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return users;
    return users.filter(
      (u) =>
        (u.full_name && u.full_name.toLowerCase().includes(q)) ||
        (u.email && u.email.toLowerCase().includes(q)),
    );
  }, [users, search]);

  return (
    <Modal open onClose={onClose} title="New direct message">
      <div className="relative mb-3">
        <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
        <input
          autoFocus
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search people…"
          className="w-full rounded-lg border border-border bg-background py-2 pl-9 pr-3 text-sm outline-none focus:border-primary"
        />
      </div>
      <div className="max-h-72 overflow-y-auto">
        {loading ? (
          <div className="flex justify-center py-8 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        ) : filtered.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted-foreground">
            No people found.
          </p>
        ) : (
          filtered.map((u) => (
            <button
              key={u.id}
              onClick={() => onPicked(u.id)}
              className="flex w-full items-center gap-3 rounded-lg px-2 py-2 text-left hover:bg-muted"
            >
              <UserAvatar user={u} size="sm" online={onlineUserIds.has(u.id)} />
              <div className="min-w-0">
                <p className="truncate text-sm font-medium text-foreground">
                  {u.full_name || u.email}
                </p>
                {u.full_name && (
                  <p className="truncate text-xs text-muted-foreground">{u.email}</p>
                )}
              </div>
            </button>
          ))
        )}
      </div>
    </Modal>
  );
}

export function DmListContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [dms, setDms] = useState<ChannelSummary[]>([]);
  const [loading, setLoading] = useState(true);
  // `?new=1` (the top-bar chat menu's "New chat") opens the picker straight away.
  const wantsNew = searchParams.get("new") === "1";
  const [dialogOpen, setDialogOpen] = useState(wantsNew);
  // Also when already on this page as the top-bar chat menu's "New" is used.
  const [seenWantsNew, setSeenWantsNew] = useState(wantsNew);
  if (wantsNew !== seenWantsNew) {
    setSeenWantsNew(wantsNew);
    if (wantsNew) setDialogOpen(true);
  }
  const unreadByChannel = useSynapseStore((s) => s.unreadByChannel);
  const onlineUserIds = useSynapseStore(selectOnlineUserIds);

  useEffect(() => {
    listChannels()
      .then((all) => setDms(all.filter((c) => c.channel_type === "dm")))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  const startDm = useCallback(
    async (userId: string) => {
      try {
        const channel = await openDm(userId);
        setDialogOpen(false);
        router.push(conversationHref(channel.id, "dm"));
      } catch {
        setDialogOpen(false);
      }
    },
    [router],
  );

  return (
    <div className="mx-auto w-full max-w-3xl px-4 py-6 md:px-6">
      <div className="mb-5 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <div className="flex size-9 items-center justify-center rounded-xl bg-primary/10 text-primary">
            <MessageCircle className="size-5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold text-foreground">Direct Messages</h1>
            <p className="text-xs text-muted-foreground">Your private conversations</p>
          </div>
        </div>
        <button
          onClick={() => setDialogOpen(true)}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary/90"
        >
          <Plus className="size-4" /> New
        </button>
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-20 text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : dms.length === 0 ? (
        <div className="rounded-xl border border-dashed border-border py-20 text-center text-sm text-muted-foreground">
          No direct messages yet. Start one with the New button.
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-border bg-card">
          {dms.map((dm, idx) => {
            const unread = unreadByChannel[dm.id] ?? dm.unread_count;
            return (
              <div
                key={dm.id}
                className={`group relative ${idx > 0 ? "border-t border-border" : ""}`}
              >
              <button
                onClick={() => router.push(conversationHref(dm.id, "dm"))}
                className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-muted/60"
              >
                <UserAvatar
                  user={dm.counterpart}
                  size="md"
                  online={dm.counterpart ? onlineUserIds.has(dm.counterpart.id) : undefined}
                />
                <div className="min-w-0 flex-1">
                  <p className="flex min-w-0 items-center gap-1.5 text-sm font-medium text-foreground">
                    <span className="truncate">{channelTitle(dm)}</span>
                    <ChatStateMarkers chat={dm} />
                  </p>
                  <p className="truncate text-xs text-muted-foreground">
                    {dm.last_message ?? "No messages yet"}
                  </p>
                </div>
                {unread > 0 && !dm.is_muted && (
                  <span className="inline-flex min-w-5 items-center justify-center rounded-full bg-primary px-1.5 py-0.5 text-[11px] font-semibold text-primary-foreground">
                    {unread}
                  </span>
                )}
                <span className="w-16 shrink-0" aria-hidden="true" />
              </button>
              <ChatStateActions
                chat={dm}
                onChanged={(updated) =>
                  setDms((prev) =>
                    sortChats(prev.map((x) => (x.id === updated.id ? { ...x, ...updated } : x))),
                  )
                }
                className="absolute right-3 top-1/2 -translate-y-1/2 opacity-0 transition focus-within:opacity-100 group-hover:opacity-100"
              />
              </div>
            );
          })}
        </div>
      )}

      {dialogOpen && (
        <NewDmDialog onClose={() => setDialogOpen(false)} onPicked={startDm} />
      )}
    </div>
  );
}
