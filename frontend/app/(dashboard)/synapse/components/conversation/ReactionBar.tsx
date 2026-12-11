"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { SmilePlus } from "lucide-react";

import { type ReactionSummary, fetchReactionEmoji } from "@/lib/synapse";
import { queryKeys } from "@/lib/query-keys";

import { cn } from "@/lib/utils";

/** The curated emoji grid (ADR 0001 D3). Closes on pick, outside click or Escape. */
export function EmojiPicker({
  onPick,
  onClose,
  align = "left",
}: {
  onPick: (emoji: string) => void;
  onClose: () => void;
  align?: "left" | "right";
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const { data: emoji = [] } = useQuery({
    queryKey: queryKeys.synapse.reactionEmoji(),
    queryFn: fetchReactionEmoji,
    staleTime: Infinity,
  });

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey, true);
    };
  }, [onClose]);

  return (
    <div
      ref={ref}
      role="dialog"
      aria-label="Pick a reaction"
      className={cn(
        "absolute bottom-full z-30 mb-1 grid w-64 grid-cols-8 gap-0.5 rounded-xl border border-border bg-card p-2 shadow-lg",
        align === "right" ? "right-0" : "left-0",
      )}
    >
      {emoji.map((e) => (
        <button
          key={e}
          type="button"
          onClick={() => {
            onPick(e);
            onClose();
          }}
          className="flex size-7 items-center justify-center rounded-md text-base hover:bg-muted"
          aria-label={`React with ${e}`}
          title={e}
        >
          {e}
        </button>
      ))}
    </div>
  );
}

/** Reaction chips under a message: count, highlighted when mine, click to toggle. */
export function ReactionBar({
  reactions,
  myId,
  onToggle,
  align,
}: {
  reactions: ReactionSummary[];
  myId: string | null;
  onToggle: (emoji: string) => void;
  align: "left" | "right";
}) {
  const [picking, setPicking] = useState(false);
  if (reactions.length === 0) return null;
  return (
    <div className={cn("mt-1 flex flex-wrap items-center gap-1", align === "right" && "justify-end")}>
      {reactions.map((r) => {
        const mine = !!myId && r.user_ids.includes(myId);
        const others = r.count - r.user_names.length;
        const who = r.user_names.join(", ") + (others > 0 ? ` and ${others} more` : "");
        return (
          <button
            key={r.emoji}
            type="button"
            onClick={() => onToggle(r.emoji)}
            title={who}
            aria-label={`${r.emoji} ${r.count} — ${mine ? "remove your reaction" : "react"}`}
            aria-pressed={mine}
            className={cn(
              "flex items-center gap-1 rounded-full border px-1.5 py-0.5 text-xs tabular-nums",
              mine
                ? "border-primary/40 bg-primary/10 text-foreground"
                : "border-border bg-background text-muted-foreground hover:bg-muted",
            )}
          >
            <span>{r.emoji}</span>
            {r.count}
          </button>
        );
      })}
      <span className="relative">
        <button
          type="button"
          onClick={() => setPicking((p) => !p)}
          className="flex size-6 items-center justify-center rounded-full border border-border text-muted-foreground hover:bg-muted"
          aria-label="Add reaction"
          title="Add reaction"
        >
          <SmilePlus className="size-3.5" />
        </button>
        {picking && (
          <EmojiPicker align={align} onPick={onToggle} onClose={() => setPicking(false)} />
        )}
      </span>
    </div>
  );
}
