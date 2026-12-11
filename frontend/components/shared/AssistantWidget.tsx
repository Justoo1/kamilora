"use client";

import { useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Loader2, Maximize2, Plus, Sparkles, X } from "lucide-react";

import {
  createConversation,
  listConversations,
  listPendingActions,
} from "@/lib/ai-assistant";
import { isAppEnabledForRegion } from "@/lib/apps-registry";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useAuth } from "@/context/auth-context";

import { ChatThread } from "@/app/(dashboard)/ai-assistant/components/ChatThread";

import { cn } from "@/lib/utils";
import { PRODUCT_NAME } from "@/lib/product";

/**
 * Floating assistant, available on every dashboard page: a launcher bubble
 * that opens a compact chat panel hosting the SAME ChatThread as the full
 * page — streaming, tool chips, approval cards and all. Hidden on the
 * assistant's own pages, for users without the ai_assistant app, and in
 * regions where the app isn't enabled.
 */
export function AssistantWidget() {
  const pathname = usePathname();
  const router = useRouter();
  const qc = useQueryClient();
  const { state } = useAuth();
  const perms = useAppPermissions("ai_assistant");

  const [open, setOpen] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(null);

  // The list is only fetched once the panel opens (`enabled`), so the bubble
  // itself costs nothing on every page.
  const { data: conversationsPage, isLoading: loadingList } = useQuery({
    queryKey: queryKeys.aiAssistant.conversations.list({ page: 1, widget: true }),
    queryFn: () => listConversations({ page: 1, size: 20 }),
    enabled: open,
  });
  const conversations = conversationsPage?.items ?? [];

  // Proposals waiting for approval show as a count on the bubble, so one made
  // and left in a closed panel isn't forgotten before it expires.
  const assistantUsable = perms.canRead && perms.canCreate;
  const { data: pending = [] } = useQuery({
    queryKey: queryKeys.aiAssistant.pendingActions(),
    queryFn: listPendingActions,
    enabled: assistantUsable,
    staleTime: 60_000,
    refetchInterval: 120_000,
  });
  const activeId = conversationId ?? conversations[0]?.id ?? null;

  const { mutate: startConversation, isPending: creating } = useMutation({
    mutationFn: () => createConversation({}),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: queryKeys.aiAssistant.conversations.all() });
      setConversationId(created.id);
    },
  });

  const regionEnabled =
    state.status !== "authenticated" ||
    isAppEnabledForRegion("ai-assistant", state.user.enabled_apps);
  if (!perms.canRead || !perms.canCreate || !regionEnabled) return null;
  if (pathname.startsWith("/ai-assistant")) return null;

  if (!open) {
    return (
      <button
        onClick={() => setOpen(true)}
        aria-label={
          pending.length > 0
            ? `Open AI Assistant (${pending.length} waiting for your approval)`
            : "Open AI Assistant"
        }
        title="AI Assistant"
        className="fixed bottom-5 right-5 z-50 flex size-12 items-center justify-center rounded-full bg-primary text-primary-foreground shadow-lg hover:bg-primary/90 transition-colors"
      >
        <Sparkles className="size-5" />
        {pending.length > 0 && (
          <span
            className="absolute -right-0.5 -top-0.5 flex min-w-5 items-center justify-center rounded-full bg-amber-500 px-1 text-[10px] font-semibold text-white"
            aria-hidden
            title={`${pending.length} assistant action${pending.length === 1 ? "" : "s"} waiting for your approval`}
          >
            {pending.length}
          </span>
        )}
      </button>
    );
  }

  return (
    <div
      className={cn(
        "fixed bottom-5 right-5 z-50 flex flex-col overflow-hidden",
        "h-[36rem] max-h-[calc(100vh-6rem)] w-[24rem] max-w-[calc(100vw-2.5rem)]",
        "rounded-2xl border border-border bg-background shadow-2xl",
      )}
    >
      {/* Header */}
      <div className="flex items-center gap-2 border-b border-border bg-card/80 px-3 py-2 shrink-0">
        <span className="flex size-6 items-center justify-center rounded-lg bg-primary/10">
          <Sparkles className="size-3.5 text-primary" />
        </span>
        <select
          value={activeId ?? ""}
          onChange={(e) => setConversationId(e.target.value || null)}
          className="min-w-0 flex-1 truncate rounded-lg border border-border bg-card px-2 py-1 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        >
          {conversations.length === 0 && <option value="">AI Assistant</option>}
          {conversations.map((conversation) => (
            <option key={conversation.id} value={conversation.id}>
              {conversation.title ?? "New conversation"}
            </option>
          ))}
        </select>
        <button
          onClick={() => startConversation()}
          disabled={creating}
          aria-label="New conversation"
          title="New conversation"
          className="flex size-7 items-center justify-center rounded-lg text-muted-foreground hover:text-primary hover:bg-primary/10 disabled:opacity-60 transition-colors"
        >
          {creating ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <Plus className="size-3.5" />
          )}
        </button>
        <button
          onClick={() => {
            setOpen(false);
            router.push("/ai-assistant");
          }}
          aria-label="Open full page"
          title="Open full page"
          className="flex size-7 items-center justify-center rounded-lg text-muted-foreground hover:text-primary hover:bg-primary/10 transition-colors"
        >
          <Maximize2 className="size-3.5" />
        </button>
        <button
          onClick={() => setOpen(false)}
          aria-label="Close"
          className="flex size-7 items-center justify-center rounded-lg text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
        >
          <X className="size-3.5" />
        </button>
      </div>

      {/* Body */}
      {activeId ? (
        <ChatThread
          key={activeId}
          conversationId={activeId}
          compact
          pagePath={pathname}
        />
      ) : (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-6 text-center">
          <Sparkles className="size-10 text-primary/20" />
          <p className="text-xs text-muted-foreground">
            {loadingList
              ? "Loading conversations…"
              : `Ask about records, reports and reservations — anywhere in ${PRODUCT_NAME}.`}
          </p>
          {!loadingList && (
            <button
              onClick={() => startConversation()}
              disabled={creating}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
            >
              {creating ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Plus className="size-3.5" />
              )}
              Start a conversation
            </button>
          )}
        </div>
      )}
    </div>
  );
}
