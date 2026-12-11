"use client";

import { useQuery } from "@tanstack/react-query";

import { Clock } from "lucide-react";

import { listPendingActions } from "@/lib/ai-assistant";
import { queryKeys } from "@/lib/query-keys";

import { cn } from "@/lib/utils";

/** Minutes left before a proposal expires, in words. */
function expiresIn(iso: string): string {
  const minutes = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
  if (minutes <= 0) return "expiring now";
  return `expires in ${minutes} min`;
}

/**
 * Every assistant action waiting for this user's approval, across all their
 * conversations — so a proposal made in the floating widget, or in a thread
 * they've scrolled away from, isn't lost before it expires. Choosing one opens
 * its conversation, where the approval card is. Hidden when nothing waits.
 */
export function ApprovalsInbox({
  selectedId,
  onOpen,
}: {
  selectedId: string | null;
  onOpen: (conversationId: string) => void;
}) {
  const { data: actions = [] } = useQuery({
    queryKey: queryKeys.aiAssistant.pendingActions(),
    queryFn: listPendingActions,
    refetchInterval: 60_000,
  });
  if (actions.length === 0) return null;

  return (
    <section
      aria-label="Waiting for your approval"
      className="border-b border-border bg-amber-50/60 px-2 py-2 dark:bg-amber-950/20"
    >
      <h2 className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wide text-amber-700 dark:text-amber-400">
        Waiting for your approval ({actions.length})
      </h2>
      <ul className="flex flex-col gap-1">
        {actions.map((action) => (
          <li key={action.id}>
            <button
              type="button"
              onClick={() => onOpen(action.conversation_id)}
              title={action.preview}
              className={cn(
                "w-full rounded-lg px-2 py-1.5 text-left text-xs transition-colors hover:bg-amber-100/70 dark:hover:bg-amber-900/30",
                selectedId === action.conversation_id && "bg-amber-100/70 dark:bg-amber-900/30",
              )}
            >
              <span className="line-clamp-2 text-foreground">{action.preview}</span>
              <span className="mt-0.5 flex items-center gap-1 text-[10px] text-muted-foreground">
                <Clock className="size-3 shrink-0" aria-hidden />
                <span className="truncate">
                  {action.conversation_title ?? "New conversation"} · {expiresIn(action.expires_at)}
                </span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
