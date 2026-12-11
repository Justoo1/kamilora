"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Hash, Loader2, Lock, Plus, Search, X } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { useSynapseStore } from "@/store/synapse-store";
import {
  CHANNEL_NAME_MAX,
  type ChannelSummary,
  createChannel,
  joinChannel,
  listChannels,
  sortChats,
} from "@/lib/synapse";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUrlFilters } from "@/lib/use-url-filters";
import { ChatStateActions, ChatStateMarkers } from "./ChatStateActions";

/** Channel search lives in the URL like every other list filter (CB-16). */
const FILTER_DEFAULTS = { q: "" };

function matches(channel: ChannelSummary, q: string): boolean {
  if (!q) return true;
  const needle = q.toLowerCase();
  return (
    (channel.name ?? "").toLowerCase().includes(needle) ||
    (channel.description ?? "").toLowerCase().includes(needle)
  );
}

function NewChannelDialog({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: (channelId: string) => void;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [isPrivate, setIsPrivate] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  const reset = () => {
    setName("");
    setDescription("");
    setIsPrivate(false);
    setError(null);
    setFieldErrors({});
  };

  const submit = async () => {
    if (saving) return;
    // Whitespace-only is empty → the normal required message, not a silent no-op.
    if (!name.trim()) {
      setFieldErrors({ name: "Name is required." });
      return;
    }
    setSaving(true);
    setError(null);
    setFieldErrors({});
    try {
      const channel = await createChannel({
        name: name.trim(),
        description: description.trim() || null,
        is_private: isPrivate,
      });
      reset();
      toast("Channel created");
      onCreated(channel.id);
    } catch (err) {
      // Each message under its own field; the banner only for the rest (CB-18).
      setFieldErrors(fieldErrorsFrom(err));
      setError(formErrorFrom(err, "Couldn't create the channel. Please try again."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={() => {
        reset();
        onClose();
      }}
      title="Create a channel"
    >
      <div className="space-y-3">
        <div>
          <label
            htmlFor="new-channel-name"
            className="mb-1 block text-xs font-medium text-muted-foreground"
          >
            Name<span className="ml-0.5 text-destructive">*</span>
          </label>
          <input
            id="new-channel-name"
            autoFocus
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setFieldErrors((prev) => clearField(prev, "name"));
            }}
            maxLength={CHANNEL_NAME_MAX}
            placeholder="e.g. general"
            aria-invalid={fieldErrors.name ? true : undefined}
            className={
              "w-full rounded-lg border bg-background px-3 py-2 text-sm outline-none focus:border-primary " +
              (fieldErrors.name ? "border-destructive" : "border-border")
            }
          />
          {fieldErrors.name && (
            <p className="mt-1 text-xs text-destructive">{fieldErrors.name}</p>
          )}
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-muted-foreground">
            Description <span className="text-muted-foreground/60">(optional)</span>
          </label>
          <input
            value={description}
            onChange={(e) => {
              setDescription(e.target.value);
              setFieldErrors((prev) => clearField(prev, "description"));
            }}
            placeholder="What's this channel about?"
            className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm outline-none focus:border-primary"
          />
          {fieldErrors.description && (
            <p className="mt-1 text-xs text-destructive">{fieldErrors.description}</p>
          )}
        </div>
        <label className="flex items-center gap-2 text-sm text-foreground">
          <input
            type="checkbox"
            checked={isPrivate}
            onChange={(e) => setIsPrivate(e.target.checked)}
            className="size-4 rounded border-border"
          />
          Private — only invited members can join
        </label>
        {error && <p className="text-xs text-destructive">{error}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button
            onClick={() => {
              reset();
              onClose();
            }}
            className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-muted"
          >
            Cancel
          </button>
          <button
            onClick={submit}
            disabled={saving}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40"
          >
            {saving && <Loader2 className="size-4 animate-spin" />}
            Create
          </button>
        </div>
      </div>
    </Modal>
  );
}

function ChannelRow({
  channel,
  unread,
  trailing,
  onClick,
}: {
  channel: ChannelSummary;
  unread?: number;
  trailing?: React.ReactNode;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-muted/60"
    >
      <div className="flex size-9 items-center justify-center rounded-full bg-primary/10 text-primary">
        {channel.is_private ? <Lock className="size-4" /> : <Hash className="size-4" />}
      </div>
      <div className="min-w-0 flex-1">
        <p className="flex min-w-0 items-center gap-1.5 text-sm font-medium text-foreground">
          <span className="truncate" title={channel.name ?? undefined}>
            {channel.name}
          </span>
          <ChatStateMarkers chat={channel} />
        </p>
        <p className="truncate text-xs text-muted-foreground" title={channel.description ?? undefined}>
          {channel.description || `${channel.member_count} member${
            channel.member_count === 1 ? "" : "s"
          }`}
        </p>
      </div>
      {unread != null && unread > 0 && !channel.is_muted && (
        <span className="inline-flex min-w-5 items-center justify-center rounded-full bg-primary px-1.5 py-0.5 text-[11px] font-semibold text-primary-foreground">
          {unread}
        </span>
      )}
      {trailing}
    </button>
  );
}

export function ChannelListContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const unreadByChannel = useSynapseStore((s) => s.unreadByChannel);

  const [mine, setMine] = useState<ChannelSummary[]>([]);
  const [discoverable, setDiscoverable] = useState<ChannelSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const wantsNew = searchParams.get("new") === "1";
  const [dialogOpen, setDialogOpen] = useState(wantsNew);
  // Also when already on this page as the top-bar chat menu's "New" is used.
  const [seenWantsNew, setSeenWantsNew] = useState(wantsNew);
  if (wantsNew !== seenWantsNew) {
    setSeenWantsNew(wantsNew);
    if (wantsNew) setDialogOpen(true);
  }
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const q = filters.q.trim();
  const shownMine = useMemo(() => mine.filter((c) => matches(c, q)), [mine, q]);
  const shownDiscoverable = useMemo(
    () => discoverable.filter((c) => matches(c, q)),
    [discoverable, q],
  );

  const refresh = useCallback(() => {
    Promise.all([listChannels(false), listChannels(true)])
      .then(([memberChannels, publicChannels]) => {
        setMine(memberChannels.filter((c) => c.channel_type !== "dm"));
        setDiscoverable(publicChannels);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const join = useCallback(
    async (channelId: string) => {
      await joinChannel(channelId).catch(() => {});
      router.push(`/synapse/channels/${channelId}`);
    },
    [router],
  );

  return (
    <div className="mx-auto w-full max-w-3xl px-4 py-6 md:px-6">
      <div className="mb-5 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <div className="flex size-9 items-center justify-center rounded-xl bg-primary/10 text-primary">
            <Hash className="size-5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold text-foreground">Channels</h1>
            <p className="text-xs text-muted-foreground">Group conversations</p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => setDialogOpen(true)}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary/90"
        >
          <Plus className="size-4" /> New
        </button>
      </div>

      <div className="relative mb-5">
        <Search
          className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
          aria-hidden="true"
        />
        <input
          type="search"
          value={filters.q}
          onChange={(e) => setFilters({ q: e.target.value })}
          placeholder="Search channels"
          aria-label="Search channels"
          maxLength={200}
          className="w-full rounded-lg border border-border bg-background py-2 pl-9 pr-9 text-sm outline-none focus:border-primary"
        />
        {filters.q && (
          <button
            type="button"
            onClick={() => setFilters({ q: "" })}
            aria-label="Clear search"
            title="Clear search"
            className="absolute right-2 top-1/2 -translate-y-1/2 flex size-6 items-center justify-center rounded text-muted-foreground hover:text-foreground"
          >
            <X className="size-4" />
          </button>
        )}
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-20 text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : (
        <div className="space-y-6">
          <section>
            <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              Your channels
            </h2>
            {shownMine.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border py-10 text-center text-sm text-muted-foreground">
                {q && mine.length > 0
                  ? "None of your channels match this search."
                  : "You haven\u2019t joined any channels yet."}
              </div>
            ) : (
              <div className="overflow-hidden rounded-xl border border-border bg-card">
                {shownMine.map((c) => (
                  <div key={c.id} className="group relative border-t border-border first:border-t-0">
                    <ChannelRow
                      channel={c}
                      unread={unreadByChannel[c.id] ?? c.unread_count}
                      onClick={() => router.push(`/synapse/channels/${c.id}`)}
                      trailing={<span className="w-16 shrink-0" aria-hidden="true" />}
                    />
                    <ChatStateActions
                      chat={c}
                      onChanged={(updated) =>
                        setMine((prev) =>
                          sortChats(prev.map((x) => (x.id === updated.id ? { ...x, ...updated } : x))),
                        )
                      }
                      className="absolute right-3 top-1/2 -translate-y-1/2 opacity-0 transition focus-within:opacity-100 group-hover:opacity-100"
                    />
                  </div>
                ))}
              </div>
            )}
          </section>

          {shownDiscoverable.length > 0 && (
            <section>
              <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Discover
              </h2>
              <div className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
                {shownDiscoverable.map((c) => (
                  <ChannelRow
                    key={c.id}
                    channel={c}
                    onClick={() => join(c.id)}
                    trailing={
                      <span className="rounded-lg border border-border px-2.5 py-1 text-xs font-medium text-foreground">
                        Join
                      </span>
                    }
                  />
                ))}
              </div>
            </section>
          )}
        </div>
      )}

      <NewChannelDialog
        open={dialogOpen}
        onClose={() => setDialogOpen(false)}
        onCreated={(channelId) => {
          setDialogOpen(false);
          router.push(`/synapse/channels/${channelId}`);
        }}
      />
    </div>
  );
}
