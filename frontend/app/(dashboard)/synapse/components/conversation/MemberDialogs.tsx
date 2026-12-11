"use client";

import { useEffect, useMemo, useState } from "react";

import { AlertCircle, Check, Loader2, Search, Shield, ShieldOff, X } from "lucide-react";

import { selectOnlineUserIds, useSynapseStore } from "@/store/synapse-store";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import {
  type ChannelDetail,
  type PendingInvite,
  cancelInvite,
  type UserMini,
  getChannel,
  inviteUsers,
  listDirectory,
  removeMember,
  setMemberAdmin,
} from "@/lib/synapse";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { UserAvatar } from "@/components/shared/UserAvatar";

import { cn } from "@/lib/utils";

export function InvitePeopleDialog({
  channelId,
  existingIds,
  pendingInvites = [],
  onClose,
  onInvited,
}: {
  channelId: string;
  existingIds: Set<string>;
  /** Already invited and waiting — shown, but can't be picked again. */
  pendingInvites?: PendingInvite[];
  onClose: () => void;
  onInvited: (channel: ChannelDetail) => void;
}) {
  const [search, setSearch] = useState("");
  const [users, setUsers] = useState<UserMini[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const onlineUserIds = useSynapseStore(selectOnlineUserIds);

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

  const { formatDateTime } = useSettings();
  const waiting = useMemo(
    () => new Map(pendingInvites.map((p) => [p.user.id, p])),
    [pendingInvites],
  );
  const waitingTitle = (id: string) => {
    const p = waiting.get(id);
    if (!p) return undefined;
    const by = p.invited_by ? ` by ${p.invited_by.full_name}` : "";
    const when = p.invited_at ? ` on ${formatDateTime(p.invited_at)}` : "";
    return `Already invited${by}${when} — waiting for them to accept.`;
  };

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return users
      .filter((u) => !existingIds.has(u.id))
      .filter(
        (u) =>
          !q ||
          (u.full_name && u.full_name.toLowerCase().includes(q)) ||
          (u.email && u.email.toLowerCase().includes(q)),
      );
  }, [users, search, existingIds]);

  const toggle = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const submit = async () => {
    if (selected.size === 0 || saving) return;
    setSaving(true);
    try {
      const channel = await inviteUsers(channelId, [...selected]);
      onInvited(channel);
    } catch {
      setSaving(false);
    }
  };

  return (
    <Modal open onClose={onClose} title="Add people">
      <p className="mb-3 text-xs text-muted-foreground">
        Invited people get an invitation in their inbox and join when they
        accept.
      </p>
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
      <div className="max-h-64 overflow-y-auto">
        {loading ? (
          <div className="flex justify-center py-8 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        ) : filtered.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted-foreground">
            No one left to add.
          </p>
        ) : (
          filtered.map((u) => {
            const checked = selected.has(u.id);
            return (
              <button
                key={u.id}
                onClick={() => !waiting.has(u.id) && toggle(u.id)}
                disabled={waiting.has(u.id)}
                title={waitingTitle(u.id)}
                className="flex w-full items-center gap-3 rounded-lg px-2 py-2 text-left hover:bg-muted disabled:cursor-not-allowed disabled:hover:bg-transparent"
              >
                <UserAvatar
                  user={u}
                  size="sm"
                  online={onlineUserIds.has(u.id)}
                />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-foreground">
                    {u.full_name || u.email}
                  </p>
                  {u.full_name && (
                    <p className="truncate text-xs text-muted-foreground">
                      {u.email}
                    </p>
                  )}
                </div>
                {waiting.has(u.id) ? (
                  <span className="shrink-0 rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-medium text-amber-700 dark:bg-amber-950 dark:text-amber-300">
                    Invited · waiting to join
                  </span>
                ) : (
                  <span
                    className={cn(
                      "flex size-5 items-center justify-center rounded-md border",
                      checked
                        ? "border-primary bg-primary text-primary-foreground"
                        : "border-border",
                    )}
                  >
                    {checked && <Check className="size-3.5" />}
                  </span>
                )}
              </button>
            );
          })
        )}
      </div>
      <div className="mt-3 flex justify-end gap-2">
        <button
          onClick={onClose}
          className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-muted"
        >
          Cancel
        </button>
        <button
          onClick={submit}
          disabled={selected.size === 0 || saving}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40"
        >
          {saving && <Loader2 className="size-4 animate-spin" />}
          Invite{selected.size > 0 ? ` (${selected.size})` : ""}
        </button>
      </div>
    </Modal>
  );
}

export function ManageMembersDialog({
  channel,
  myId,
  amAdmin,
  onClose,
  onMemberRemoved,
  onChannelUpdated,
}: {
  channel: ChannelDetail;
  myId: string;
  amAdmin: boolean;
  onClose: () => void;
  onMemberRemoved: (updated: ChannelDetail) => void;
  /** The channel changed but the dialog stays open (an invite was cancelled). */
  onChannelUpdated: (updated: ChannelDetail) => void;
}) {
  const [search, setSearch] = useState("");
  const [removingId, setRemovingId] = useState<string | null>(null);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const { formatDateTime } = useSettings();
  const [confirmCancel, setConfirmCancel] = useState<PendingInvite | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState<{
    id: string;
    name: string;
  } | null>(null);
  const onlineUserIds = useSynapseStore(selectOnlineUserIds);
  const [adminBusyId, setAdminBusyId] = useState<string | null>(null);
  const adminCount = channel.members.filter((m) => m.is_admin).length;

  const toggleAdmin = async (userId: string, makeAdmin: boolean) => {
    setAdminBusyId(userId);
    setRemoveError(null);
    try {
      onChannelUpdated(await setMemberAdmin(channel.id, userId, makeAdmin));
      toast(makeAdmin ? "Made an admin" : "No longer an admin");
    } catch (err) {
      setRemoveError(formErrorFrom(err, "Couldn't change their admin rights."));
    } finally {
      setAdminBusyId(null);
    }
  };

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return channel.members;
    return channel.members.filter(
      (m) =>
        (m.full_name && m.full_name.toLowerCase().includes(q)) ||
        (m.email && m.email.toLowerCase().includes(q)),
    );
  }, [channel.members, search]);

  const handleRemove = async (userId: string) => {
    setRemovingId(userId);
    setRemoveError(null);
    try {
      await removeMember(channel.id, userId);
      const updated = await getChannel(channel.id);
      setConfirmRemove(null);
      onMemberRemoved(updated);
    } catch (err) {
      setRemoveError(
        err instanceof Error ? err.message : "Failed to remove member.",
      );
      setRemovingId(null);
    }
  };

  return (
    <Modal open onClose={onClose} title="Members">
      <div className="relative mb-3">
        <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
        <input
          autoFocus
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search members…"
          className="w-full rounded-lg border border-border bg-background py-2 pl-9 pr-3 text-sm outline-none focus:border-primary"
        />
      </div>

      <div className="max-h-64 overflow-y-auto">
        {filtered.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted-foreground">
            No members found.
          </p>
        ) : (
          filtered.map((m) => (
            <div
              key={m.id}
              className="flex items-center gap-3 rounded-lg px-2 py-2"
            >
              <UserAvatar user={m} size="sm" online={onlineUserIds.has(m.id)} />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium text-foreground">
                  {m.full_name || m.email}
                  {m.is_admin && (
                    <span className="ml-1.5 rounded-sm bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary">
                      Admin
                    </span>
                  )}
                  {m.managed && (
                    <span
                      className="ml-1.5 rounded-sm bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                      title={`On the ${channel.linked?.label.toLowerCase() ?? "record"}'s team — membership follows the ${channel.linked?.label.toLowerCase() ?? "record"}.`}
                    >
                      Team
                    </span>
                  )}
                </p>
                {m.full_name && (
                  <p className="truncate text-xs text-muted-foreground">
                    {m.email}
                  </p>
                )}
              </div>
              {amAdmin && channel.channel_type !== "dm" && (
                <button
                  type="button"
                  onClick={() => toggleAdmin(m.id, !m.is_admin)}
                  disabled={adminBusyId === m.id || (m.is_admin && adminCount <= 1)}
                  title={
                    m.is_admin && adminCount <= 1
                      ? "A channel needs at least one admin. Make someone else an admin first."
                      : m.is_admin
                        ? m.id === myId
                          ? "Step down as admin"
                          : "Take away admin rights"
                        : "Make admin — admins manage the channel and can post when only admins may"
                  }
                  aria-label={m.is_admin ? "Remove admin" : "Make admin"}
                  className="flex size-7 shrink-0 items-center justify-center rounded-lg border border-border text-muted-foreground hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-transparent disabled:hover:text-muted-foreground"
                >
                  {adminBusyId === m.id ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : m.is_admin ? (
                    <ShieldOff className="size-3.5" />
                  ) : (
                    <Shield className="size-3.5" />
                  )}
                </button>
              )}
              {amAdmin && m.id !== myId && (
                <button
                  type="button"
                  onClick={() => {
                    setRemoveError(null);
                    setConfirmRemove({
                      id: m.id,
                      name: m.full_name || m.email || "this member",
                    });
                  }}
                  disabled={removingId === m.id || m.managed}
                  title={
                    m.managed
                      ? `On the ${channel.linked?.label.toLowerCase() ?? "record"}'s team. Change the team on the ${channel.linked?.label.toLowerCase() ?? "record"} to remove them.`
                      : undefined
                  }
                  className="flex items-center gap-1 rounded-lg border border-border px-2 py-1 text-xs text-muted-foreground hover:border-destructive/40 hover:text-destructive disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-border disabled:hover:text-muted-foreground"
                >
                  {removingId === m.id ? (
                    <Loader2 className="size-3 animate-spin" />
                  ) : (
                    <X className="size-3" />
                  )}
                  Remove
                </button>
              )}
            </div>
          ))
        )}
      </div>

      {channel.pending_invites.length > 0 && (
        <div className="mt-4 border-t border-border pt-3">
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Invited, not joined yet ({channel.pending_invites.length})
          </h3>
          <div className="max-h-48 overflow-y-auto">
            {channel.pending_invites.map((p) => {
              const canCancel = amAdmin || p.invited_by?.id === myId;
              return (
                <div key={p.invite_id} className="flex items-center gap-3 rounded-lg px-2 py-2">
                  <UserAvatar user={p.user} size="sm" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-foreground">
                      {p.user.full_name || p.user.email}
                    </p>
                    <p className="truncate text-xs text-muted-foreground">
                      Invited
                      {p.invited_by ? ` by ${p.invited_by.id === myId ? "you" : p.invited_by.full_name}` : ""}
                      {p.invited_at ? ` · ${formatDateTime(p.invited_at)}` : ""}
                    </p>
                  </div>
                  {canCancel && (
                    <button
                      type="button"
                      onClick={() => {
                        setCancelError(null);
                        setConfirmCancel(p);
                      }}
                      className="flex items-center gap-1 rounded-lg border border-border px-2 py-1 text-xs text-muted-foreground hover:border-destructive/40 hover:text-destructive"
                    >
                      <X className="size-3" /> Cancel invite
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      <ConfirmDialog
        open={confirmCancel !== null}
        title="Cancel invite"
        message={
          <>
            Cancel the invite to{" "}
            <strong className="text-foreground">
              {confirmCancel?.user.full_name || confirmCancel?.user.email}
            </strong>
            ? It disappears from their inbox; you can invite them again later.
          </>
        }
        confirmLabel="Cancel invite"
        destructive
        pending={cancelling}
        error={cancelError}
        onConfirm={async () => {
          if (!confirmCancel) return;
          setCancelling(true);
          setCancelError(null);
          try {
            const updated = await cancelInvite(channel.id, confirmCancel.invite_id);
            setConfirmCancel(null);
            onChannelUpdated(updated); // stays open: you may cancel several
            toast("Invite cancelled");
          } catch (err) {
            setCancelError(formErrorFrom(err, "Couldn't cancel the invite."));
          } finally {
            setCancelling(false);
          }
        }}
        onCancel={() => setConfirmCancel(null)}
      />

      {removeError && (
        <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {removeError}
        </div>
      )}

      <ConfirmDialog
        open={confirmRemove !== null}
        title="Remove member"
        message={
          <>
            Remove{" "}
            <strong className="text-foreground">{confirmRemove?.name}</strong>{" "}
            from <strong className="text-foreground">{channel.name}</strong>?
            They lose access to its messages until they are added again.
          </>
        }
        confirmLabel="Remove"
        destructive
        pending={removingId !== null}
        error={removeError}
        onConfirm={() => confirmRemove && handleRemove(confirmRemove.id)}
        onCancel={() => {
          setConfirmRemove(null);
          setRemoveError(null);
        }}
      />

    </Modal>
  );
}

export function DeleteChannelDialog({
  channel,
  onClose,
  onDelete,
}: {
  channel: ChannelDetail;
  onClose: () => void;
  onDelete: () => Promise<void>;
}) {
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  return (
    <Modal open onClose={onClose} title="Delete Channel">
      <p className="text-sm text-muted-foreground">
        Are you sure you want to delete{" "}
        <strong className="text-foreground">{channel.name}</strong>? All
        messages and members will be permanently removed. This cannot be undone.
      </p>
      {deleteError && (
        <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {deleteError}
        </div>
      )}
      <div className="mt-5 flex justify-end gap-2">
        <button
          onClick={onClose}
          className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
        >
          Cancel
        </button>
        <button
          onClick={async () => {
            setDeleting(true);
            setDeleteError(null);
            try {
              await onDelete();
            } catch (err) {
              setDeleteError(
                err instanceof Error
                  ? err.message
                  : "Failed to delete channel.",
              );
              setDeleting(false);
            }
          }}
          disabled={deleting}
          className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
        >
          {deleting && <Loader2 className="size-3.5 animate-spin" />}
          Delete
        </button>
      </div>
    </Modal>
  );
}
