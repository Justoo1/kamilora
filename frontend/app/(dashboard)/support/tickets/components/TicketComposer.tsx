"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Send } from "lucide-react";

import { postTicketReply } from "@/lib/support";
import { queryKeys } from "@/lib/query-keys";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";

import { ImageAttachButton } from "@/components/shared/ImageAttachButton";

export function TicketComposer({ ticketId }: { ticketId: string }) {
  const qc = useQueryClient();
  const [body, setBody] = useState("");

  const {
    mutate: send,
    isPending: sending,
    error,
    reset,
  } = useMutation({
    mutationFn: (text: string) => postTicketReply(ticketId, text),
    onSuccess: () => {
      setBody("");
      qc.invalidateQueries({ queryKey: queryKeys.support.tickets.messages(ticketId) });
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = body.trim();
    if (!trimmed || sending) return;
    send(trimmed);
  }

  // The body's own message (e.g. "Body is required.") or a banner for the rest (CB-18).
  const errorText = error
    ? (fieldErrorsFrom(error).body ?? formErrorFrom(error, "Couldn't send your reply."))
    : null;

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-2 pt-2">
      {errorText && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive"
        >
          <AlertCircle className="size-4 shrink-0" />
          {errorText}
        </div>
      )}
      <div className="flex items-end gap-2">
        <textarea
          value={body}
          onChange={(e) => {
            setBody(e.target.value);
            if (error) reset();
          }}
          aria-label="Reply"
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              handleSubmit(e);
            }
          }}
          placeholder="Add a reply…"
          rows={2}
          disabled={sending}
          className="flex-1 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary resize-none disabled:opacity-60"
        />
        <ImageAttachButton
          disabled={sending}
          onInsert={(markdown) => setBody((b) => b + markdown)}
        />
        <button
          type="submit"
          disabled={sending || !body.trim()}
          className="flex items-center justify-center size-9 shrink-0 rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          aria-label="Send reply"
          title={body.trim() ? "Send reply" : "Type a reply to send"}
        >
          {sending ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />}
        </button>
      </div>
    </form>
  );
}
