"use client";

import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";

import { listTicketMessages } from "@/lib/support";
import { queryKeys } from "@/lib/query-keys";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";

import { MessageItem } from "@/components/shared/Chatter/MessageItem";
import { TicketComposer } from "./TicketComposer";

/**
 * A ticket's conversation thread. Not the generic `<Chatter>` component —
 * support tickets have no permission group, so they can't use the generic
 * `/chatter/{res_model}/...` routes (those inherit RBAC from a registered
 * app_name). This hits the ticket-scoped `/support/tickets/{id}/messages`
 * endpoints instead, reusing only `MessageItem` for rendering.
 */
export function TicketThread({ ticketId }: { ticketId: string }) {
  const qc = useQueryClient();

  const {
    data: messages = [],
    isLoading: loading,
    error,
  } = useQuery({
    queryKey: queryKeys.support.tickets.messages(ticketId),
    queryFn: () => listTicketMessages(ticketId, { limit: 100 }),
  });

  // Live-refresh when a Slack reply lands — same pattern as the generic
  // Chatter widget's SYNAPSE_CHATTER_EVENT listener.
  useEffect(() => {
    const onChatter = (ev: Event) => {
      const data = (ev as CustomEvent).detail;
      if (data?.res_model === "support_tickets" && data?.res_id === ticketId) {
        qc.invalidateQueries({ queryKey: queryKeys.support.tickets.messages(ticketId) });
      }
    };
    window.addEventListener(SYNAPSE_CHATTER_EVENT, onChatter);
    return () => window.removeEventListener(SYNAPSE_CHATTER_EVENT, onChatter);
  }, [ticketId, qc]);

  return (
    <div className="flex flex-col gap-3">
      <h3 className="text-sm font-semibold text-foreground">Activity</h3>

      {loading ? (
        <div className="flex items-center justify-center py-8 text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : error ? (
        <div className="py-6 text-center text-sm text-destructive">
          Couldn&apos;t load the conversation.
        </div>
      ) : messages.length === 0 ? (
        <div className="py-8 text-center text-sm text-muted-foreground">
          No messages yet.
        </div>
      ) : (
        <div className="divide-y">
          {messages.map((m) => (
            <MessageItem key={m.id} message={m} />
          ))}
        </div>
      )}

      <TicketComposer ticketId={ticketId} />
    </div>
  );
}
