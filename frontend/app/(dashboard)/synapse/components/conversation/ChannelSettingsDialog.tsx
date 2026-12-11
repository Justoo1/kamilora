"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { AlertCircle, LayoutList, Loader2, MessagesSquare } from "lucide-react";

import {
  CHANNEL_LAYOUT_LABELS,
  type ChannelDetail,
  type ChannelLayout,
  POSTING_POLICY_LABELS,
  type PostingPolicy,
  updateChannelSettings,
} from "@/lib/synapse";
import { formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";

import { Modal } from "@/components/shared/Modal";

import { cn } from "@/lib/utils";

const LAYOUT_HELP: Record<ChannelLayout, string> = {
  chat: "Messages flow like a chat. Replies open beside the conversation.",
  posts: "Each post is a card with a subject and its latest replies under it.",
};

const POLICY_HELP: Record<PostingPolicy, string> = {
  everyone: "Any member can start a new post.",
  admins: "Only channel admins start posts. Everyone can still reply in a thread.",
};

function Choice<T extends string>({
  name,
  value,
  options,
  labels,
  help,
  icons,
  onChange,
}: {
  name: string;
  value: T;
  options: T[];
  labels: Record<T, string>;
  help: Record<T, string>;
  icons?: Record<T, React.ReactNode>;
  onChange: (value: T) => void;
}) {
  return (
    <div role="radiogroup" aria-label={name} className="grid gap-2 sm:grid-cols-2">
      {options.map((option) => (
        <button
          key={option}
          type="button"
          role="radio"
          aria-checked={value === option}
          onClick={() => onChange(option)}
          className={cn(
            "flex flex-col gap-1 rounded-lg border px-3 py-2.5 text-left transition-colors",
            value === option
              ? "border-primary bg-primary/5"
              : "border-border hover:bg-muted/50",
          )}
        >
          <span className="flex items-center gap-1.5 text-sm font-medium text-foreground">
            {icons?.[option]}
            {labels[option]}
          </span>
          <span className="text-xs text-muted-foreground">{help[option]}</span>
        </button>
      ))}
    </div>
  );
}

/** A channel admin's settings: how the channel looks, and who starts posts
 *  (Teams' channel moderation). */
export function ChannelSettingsDialog({
  channel,
  onClose,
  onSaved,
}: {
  channel: ChannelDetail;
  onClose: () => void;
  onSaved: (channel: ChannelDetail) => void;
}) {
  const [layout, setLayout] = useState<ChannelLayout>(channel.layout);
  const [policy, setPolicy] = useState<PostingPolicy>(channel.posting_policy);
  const dirty = layout !== channel.layout || policy !== channel.posting_policy;

  const save = useMutation({
    mutationFn: () =>
      updateChannelSettings(channel.id, { layout, posting_policy: policy }),
    onSuccess: (updated) => {
      toast("Saved");
      onSaved(updated);
    },
  });

  return (
    <Modal open onClose={onClose} title="Channel settings">
      <div className="flex flex-col gap-5">
        <section className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Layout
          </h3>
          <Choice
            name="Layout"
            value={layout}
            options={["chat", "posts"]}
            labels={CHANNEL_LAYOUT_LABELS}
            help={LAYOUT_HELP}
            icons={{
              chat: <MessagesSquare className="size-4 text-muted-foreground" />,
              posts: <LayoutList className="size-4 text-muted-foreground" />,
            }}
            onChange={setLayout}
          />
        </section>
        <section className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Who can start new posts
          </h3>
          <Choice
            name="Who can start new posts"
            value={policy}
            options={["everyone", "admins"]}
            labels={POSTING_POLICY_LABELS}
            help={POLICY_HELP}
            onChange={setPolicy}
          />
          <p className="text-xs text-muted-foreground">
            Make someone an admin from Members. Posts from other modules (feeds) always
            come through.
          </p>
        </section>

        {save.error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formErrorFrom(save.error, "Couldn't save the settings.")}
          </div>
        )}

        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-muted/50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => save.mutate()}
            disabled={!dirty || save.isPending}
            title={dirty ? undefined : "Nothing has changed"}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-60"
          >
            {save.isPending && <Loader2 className="size-3.5 animate-spin" />}
            Save
          </button>
        </div>
      </div>
    </Modal>
  );
}
