"use client";

import { useEffect, useRef, useState } from "react";

import { AlertCircle, Loader2, Sparkles, X } from "lucide-react";

import { startCatchup } from "@/lib/synapse";
import { SYNAPSE_CATCHUP_EVENT } from "@/lib/use-synapse-events";
import { formErrorFrom } from "@/lib/api-errors";

type CatchupEvent = {
  request_id: string;
  channel_id: string;
  delta?: string;
  done?: boolean;
  text?: string;
  error?: string;
};

/**
 * "Catch me up" (ADR 0001 D12): asks the AI to summarise this chat's unread
 * messages and shows the answer as it streams in. Nothing is stored; closing
 * the panel discards it.
 */
export function CatchupPanel({
  channelId,
  since,
  onClose,
}: {
  channelId: string;
  /** Your read cursor when you opened the chat. */
  since: string | null;
  onClose: () => void;
}) {
  const [text, setText] = useState("");
  const [count, setCount] = useState<number | null>(null);
  const [mode, setMode] = useState<"unread" | "recent">("unread");
  const [status, setStatus] = useState<"starting" | "streaming" | "done" | "error">("starting");
  const [error, setError] = useState<string | null>(null);
  const requestId = useRef<string | null>(null);
  // Events can arrive before the POST returns its request id; hold them.
  const early = useRef<CatchupEvent[]>([]);
  // One request per panel. React runs effects twice in development, and a
  // second POST would hit the one-a-minute limit and show that as the result.
  const started = useRef<ReturnType<typeof startCatchup> | null>(null);

  useEffect(() => {
    const apply = (d: CatchupEvent) => {
      if (d.error) {
        setError(d.error);
        setStatus("error");
      } else if (d.done) {
        if (d.text) setText(d.text);
        setStatus("done");
      } else if (d.delta) {
        setText((t) => t + d.delta);
        setStatus("streaming");
      }
    };
    const onEvent = (ev: Event) => {
      const d = (ev as CustomEvent<CatchupEvent>).detail;
      if (d.channel_id !== channelId) return;
      if (requestId.current == null) early.current.push(d);
      else if (d.request_id === requestId.current) apply(d);
    };
    window.addEventListener(SYNAPSE_CATCHUP_EVENT, onEvent);

    let cancelled = false;
    started.current ??= startCatchup(channelId, since);
    started.current
      .then((r) => {
        if (cancelled) return;
        requestId.current = r.request_id;
        setCount(r.message_count);
        setMode(r.mode);
        early.current.filter((d) => d.request_id === r.request_id).forEach(apply);
        early.current = [];
      })
      .catch((err) => {
        if (cancelled) return;
        setError(formErrorFrom(err, "Couldn't start the catch-up."));
        setStatus("error");
      });
    return () => {
      cancelled = true;
      window.removeEventListener(SYNAPSE_CATCHUP_EVENT, onEvent);
    };
  }, [channelId, since]);

  return (
    <div className="border-b border-border bg-primary/5 px-4 py-3">
      <div className="mb-1.5 flex items-center gap-2">
        <Sparkles className="size-3.5 text-primary" />
        <h2 className="flex-1 text-xs font-semibold text-foreground">
          {mode === "recent" ? "Conversation recap" : "Catch-up"}
          {count != null && (
            <span className="font-normal text-muted-foreground">
              {" "}
              ·{" "}
              {mode === "recent"
                ? `last ${count} message${count === 1 ? "" : "s"}`
                : `${count} unread message${count === 1 ? "" : "s"}`}
            </span>
          )}
        </h2>
        <button
          onClick={onClose}
          className="rounded p-0.5 text-muted-foreground hover:bg-muted"
          aria-label="Close catch-up"
          title="Close catch-up"
        >
          <X className="size-3.5" />
        </button>
      </div>
      {status === "error" ? (
        <div className="flex items-center gap-2 text-xs text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {error}
        </div>
      ) : (
        <>
          {text ? (
            <p className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words text-sm text-foreground">
              {text}
            </p>
          ) : (
            <p className="flex items-center gap-2 text-xs text-muted-foreground">
              <Loader2 className="size-3.5 animate-spin" /> Reading the conversation…
            </p>
          )}
          {status === "done" && (
            <p className="mt-2 text-[11px] text-muted-foreground">
              Written by AI from{" "}
              {mode === "recent" ? "the latest messages" : "the unread messages"} — check the
              messages before acting on it.
            </p>
          )}
        </>
      )}
    </div>
  );
}
