"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";

import { AlertCircle, Loader2, Send } from "lucide-react";

import {
  MAX_DRAFT_LENGTH,
  channelTitle,
  checkShare,
  listChannels,
  shareRecord,
} from "@/lib/synapse";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";

/**
 * Post a record into a Synapse chat as a card (ADR 0001 D9). Everyone in the
 * chat sees the card through their own permissions on the record, so a chat
 * where someone couldn't open it is refused: the dialog asks as soon as a chat
 * is picked and says who, and the server refuses the share the same way.
 */
export function ShareToSynapseDialog({
  resModel,
  resId,
  onClose,
}: {
  resModel: string;
  resId: string;
  onClose: () => void;
}) {
  const router = useRouter();
  const [channelId, setChannelId] = useState("");
  const [comment, setComment] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);
  const { data: chats = [], isLoading } = useQuery({
    queryKey: queryKeys.synapse.shareTargets(),
    queryFn: () => listChannels(false),
  });
  // Who in the picked chat couldn't open the record — asked at once, not on Share.
  const check = useQuery({
    queryKey: queryKeys.synapse.shareCheck(channelId, resModel, resId),
    queryFn: () => checkShare({ channel_id: channelId, res_model: resModel, res_id: resId }),
    enabled: !!channelId,
    staleTime: 0,
  });
  const checking = !!channelId && check.isPending;
  const blockedReason = check.data && !check.data.allowed ? check.data.message : null;
  const checkError = check.error ? formErrorFrom(check.error) : null;

  const mutation = useMutation({
    mutationFn: () =>
      shareRecord({ channel_id: channelId, res_model: resModel, res_id: resId, comment }),
    onSuccess: () => {
      toast("Shared to Synapse", "success", {
        link: { label: "Open chat", href: `/synapse/channels/${channelId}` },
      });
      onClose();
    },
  });

  const submit = () => {
    if (!channelId) {
      setFieldError("Chat is required.");
      return;
    }
    setFieldError(null);
    mutation.mutate();
  };

  const serverField = mutation.error ? fieldErrorsFrom(mutation.error).channel_id : undefined;
  const chatProblem = fieldError ?? serverField ?? blockedReason ?? checkError;
  const formError = mutation.error && !serverField ? formErrorFrom(mutation.error) : null;

  return (
    <Modal open onClose={onClose} title="Share to Synapse">
      <label className="block text-xs font-medium text-muted-foreground">
        Chat<span className="ml-0.5 text-destructive">*</span>
      </label>
      <div className="mt-1">
        <SearchableSelect
          value={channelId}
          onChange={(v) => {
            setChannelId(v);
            setFieldError(null);
            mutation.reset();
          }}
          options={chats.map((c) => ({
            value: c.id,
            label: c.channel_type === "channel" ? `#${channelTitle(c)}` : channelTitle(c),
          }))}
          placeholder={isLoading ? "Loading chats…" : "Pick a chat"}
          searchPlaceholder="Search chats…"
        />
      </div>
      {checking && (
        <p className="mt-1 flex items-center gap-1.5 text-xs text-muted-foreground">
          <Loader2 className="size-3 animate-spin" /> Checking who in this chat can open it…
        </p>
      )}
      {chatProblem && (
        <p role="alert" className="mt-1 text-xs text-destructive">
          {chatProblem}
        </p>
      )}

      <label className="mt-4 block text-xs font-medium text-muted-foreground" htmlFor="share-comment">
        Comment
      </label>
      <textarea
        id="share-comment"
        value={comment}
        maxLength={MAX_DRAFT_LENGTH}
        rows={3}
        onChange={(e) => setComment(e.target.value)}
        placeholder="Add a note (optional)"
        className="mt-1 w-full resize-none rounded-lg border border-border bg-background px-3 py-2 text-sm outline-none focus:border-primary"
      />
      {formError && (
        <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {formError}
        </div>
      )}
      <div className="mt-4 flex justify-end gap-2">
        <button
          onClick={onClose}
          className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50"
        >
          Cancel
        </button>
        <button
          onClick={submit}
          disabled={mutation.isPending || checking || !!blockedReason}
          title={
            blockedReason
              ? "Someone in this chat can't open this record"
              : checking
                ? "Checking who in this chat can open it"
                : undefined
          }
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
        >
          {mutation.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Send className="size-3.5" />}
          Share
        </button>
      </div>
      {chats.length === 0 && !isLoading && (
        <p className="mt-3 text-xs text-muted-foreground">
          You aren&apos;t in any chats yet.{" "}
          <button className="text-primary hover:underline" onClick={() => router.push("/synapse/channels")}>
            Find a channel
          </button>
        </p>
      )}
    </Modal>
  );
}
