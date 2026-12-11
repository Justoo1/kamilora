"use client";

import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, ChevronLeft, Loader2 } from "lucide-react";

import { cn } from "@/lib/utils";
import {
  fetchTicketPagerPage,
  getTicket,
  SLACK_SYNC_STATUS_LABELS,
  SUPPORT_TICKET_PAGER_SCOPE,
  SUPPORT_TICKET_STATUS_LABELS,
  updateTicketStatus,
  type SupportTicketStatus,
} from "@/lib/support";
import { queryKeys } from "@/lib/query-keys";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";

import { TicketThread } from "./TicketThread";

const STATUS_CLASSES: Record<SupportTicketStatus, string> = {
  open: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  resolved: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  closed: "bg-muted text-muted-foreground",
};

const STATUS_OPTIONS: SupportTicketStatus[] = ["open", "resolved", "closed"];

export function TicketDetailContent({ ticketId }: { ticketId: string }) {
  const router = useRouter();
  const qc = useQueryClient();

  const {
    data: ticket,
    isLoading: loading,
    error,
  } = useQuery({
    queryKey: queryKeys.support.tickets.detail(ticketId),
    queryFn: () => getTicket(ticketId),
    staleTime: 0,
    // A deleted/unknown ticket shows the not-found state at once (CB-23).
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const {
    mutate: setStatus,
    isPending: updating,
    error: statusError,
  } = useMutation({
    mutationFn: (status: SupportTicketStatus) => updateTicketStatus(ticketId, status),
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.support.tickets.detail(ticketId), updated);
      qc.invalidateQueries({ queryKey: queryKeys.support.tickets.all() });
      // The status change is a tracking entry on the thread (CB-25).
      qc.invalidateQueries({ queryKey: queryKeys.support.tickets.messages(ticketId) });
      toast("Saved");
    },
  });

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full text-muted-foreground">
        <Loader2 className="size-6 animate-spin" />
      </div>
    );
  }

  if (isNotFound(error)) {
    return (
      <RecordNotFound listHref="/support/tickets" listLabel="My Tickets" what="ticket" />
    );
  }

  if (error || !ticket) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-3 text-center">
        <AlertTriangle className="size-10 text-destructive/60" />
        <p className="text-sm text-muted-foreground">
          {formErrorFrom(error, "Couldn't load this ticket. Please try again.")}
        </p>
        <button
          type="button"
          onClick={() => router.push("/support/tickets")}
          className="text-xs font-medium text-primary hover:underline"
        >
          Back to My Tickets
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-3 min-w-0 flex-1">
          <button
            type="button"
            onClick={() => router.push("/support/tickets")}
            className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted transition-colors shrink-0"
            aria-label="Back to My Tickets"
            title="Back to My Tickets"
          >
            <ChevronLeft className="size-4" />
          </button>
          <div className="min-w-0">
            <p className="text-[11px] text-muted-foreground">Support / My Tickets</p>
            <h1
              className="text-base font-semibold text-foreground leading-tight truncate"
              title={ticket.subject}
            >
              {ticket.subject}
            </h1>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {ticket.slack_sync_status === "pending" && (
            <span className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
              <Loader2 className="size-3 animate-spin" />
              {SLACK_SYNC_STATUS_LABELS.pending}…
            </span>
          )}
          {ticket.slack_sync_status === "failed" && (
            <span
              className="flex items-center gap-1.5 text-[11px] text-amber-700 dark:text-amber-400"
              title="This ticket wasn't synced to the support channel, but your reply is still saved here."
            >
              <AlertTriangle className="size-3" />
              {SLACK_SYNC_STATUS_LABELS.failed}
            </span>
          )}
          <select
            value={ticket.status}
            onChange={(e) => setStatus(e.target.value as SupportTicketStatus)}
            disabled={updating}
            className={cn(
              "h-8 rounded-md border-0 px-2.5 text-xs font-medium focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60",
              STATUS_CLASSES[ticket.status],
            )}
            aria-label="Ticket status"
          >
            {STATUS_OPTIONS.map((s) => (
              <option key={s} value={s}>
                {SUPPORT_TICKET_STATUS_LABELS[s]}
              </option>
            ))}
          </select>
          <RecordPager
            scope={SUPPORT_TICKET_PAGER_SCOPE}
            id={ticketId}
            fetchPage={fetchTicketPagerPage}
            hrefFor={(rid) => `/support/tickets/${rid}`}
          />
        </div>
      </div>

      {statusError && (
        <div
          role="alert"
          className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-5 py-2 text-xs text-destructive"
        >
          <AlertCircle className="size-3.5 shrink-0" />
          {formErrorFrom(statusError, "Couldn't change the status. Please try again.")}
        </div>
      )}

      {/* Body */}
      <div className="flex-1 overflow-auto px-4 py-5">
        <div className="max-w-3xl mx-auto rounded-xl border border-border bg-card p-4 sm:p-5">
          <TicketThread ticketId={ticketId} />
        </div>
      </div>
    </div>
  );
}
