"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  Archive,
  ChevronLeft,
  ChevronRight,
  Loader2,
  Plus,
  Search,
  Sparkles,
  X,
} from "lucide-react";

import {
  createConversation,
  getConversation,
  listConversations,
  updateConversation,
} from "@/lib/ai-assistant";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useDebouncedValue } from "@/lib/use-list-state";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";

import { cn } from "@/lib/utils";

import { ChatThread } from "./ChatThread";

import { ApprovalsInbox } from "./ApprovalsInbox";
import { MemoryButton } from "./MemoryDialog";

const PAGE_SIZE = 30;

/** Conversation search + page live in the URL (CB-16). */
const FILTER_DEFAULTS = { q: "", page: 1 };

export function AssistantContent() {
  const qc = useQueryClient();
  const searchParams = useSearchParams();

  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const page = filters.page;
  const setPage = (next: number) => setFilters({ page: next });
  const search = useDebouncedValue(filters.q.trim(), 300);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [archiveTarget, setArchiveTarget] = useState<{
    id: string;
    title: string;
  } | null>(null);

  // ── data ────────────────────────────────────────────────────────────────
  const { data: conversationsPage, isLoading: loadingList } = useQuery({
    queryKey: queryKeys.aiAssistant.conversations.list({ page, q: search || null }),
    queryFn: () =>
      listConversations({ page, size: PAGE_SIZE, q: search || undefined }),
  });
  const conversations = conversationsPage?.items ?? [];
  const totalPages = conversationsPage?.pages ?? 1;

  // Same key as ChatThread's own query — react-query dedupes the fetch; the
  // page only needs the title and the pinned provider for its header.
  const { data: detail } = useQuery({
    queryKey: queryKeys.aiAssistant.conversations.detail(selectedId ?? ""),
    queryFn: () => getConversation(selectedId as string),
    enabled: !!selectedId,
    staleTime: 0,
  });


  // ── mutations ───────────────────────────────────────────────────────────
  const { mutate: startConversation, isPending: creating } = useMutation({
    mutationFn: () => createConversation({}),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: queryKeys.aiAssistant.conversations.all() });
      setSelectedId(created.id);
    },
  });

  const {
    mutate: archive,
    isPending: archiving,
    error: archiveError,
    reset: resetArchive,
  } = useMutation({
    mutationFn: (id: string) => updateConversation(id, { archived: true }),
    onSuccess: (_, id) => {
      qc.invalidateQueries({ queryKey: queryKeys.aiAssistant.conversations.all() });
      if (selectedId === id) setSelectedId(null);
      setArchiveTarget(null);
    },
  });

  // ?new=1 (sidebar CTA) starts a fresh conversation once.
  const wantsNew = searchParams.get("new") === "1";
  useEffect(() => {
    if (wantsNew && !creating && !selectedId) startConversation();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wantsNew]);

  return (
    <div className="flex h-full">
      {/* ── Conversation sidebar ── */}
      <aside className="flex w-64 shrink-0 flex-col border-r border-border bg-card/30">
        <div className="flex items-center justify-between px-4 py-3.5 border-b border-border">
          <div>
            <p className="text-[11px] text-muted-foreground">AI Assistant</p>
            <h1 className="text-base font-semibold text-foreground leading-tight">
              Conversations
            </h1>
          </div>
          <PermissionGate appId="ai_assistant" action="create">
            <button
              type="button"
              onClick={() => startConversation()}
              disabled={creating}
              className="flex items-center justify-center size-7 rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
              title="New conversation"
              aria-label="New conversation"
            >
              {creating ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Plus className="size-3.5" />
              )}
            </button>
          </PermissionGate>
        </div>

        <div className="border-b border-border px-3 py-2">
          <div className="relative">
            <Search
              className="absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground"
              aria-hidden="true"
            />
            <input
              type="search"
              value={filters.q}
              onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
              placeholder="Search conversations"
              aria-label="Search conversations"
              maxLength={200}
              className="h-8 w-full rounded-lg border border-border bg-card pl-8 pr-7 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
            />
            {filters.q && (
              <button
                type="button"
                onClick={() => setFilters({ q: "", page: 1 })}
                aria-label="Clear search"
                title="Clear search"
                className="absolute right-1.5 top-1/2 -translate-y-1/2 flex items-center justify-center size-5 rounded text-muted-foreground hover:text-foreground"
              >
                <X className="size-3" />
              </button>
            )}
          </div>
        </div>

        <ApprovalsInbox selectedId={selectedId} onOpen={setSelectedId} />

        <div className="flex-1 overflow-y-auto">
          {loadingList ? (
            <div className="flex flex-col gap-2 p-3">
              {Array.from({ length: 6 }).map((_, i) => (
                <div key={i} className="h-9 rounded-lg bg-muted animate-pulse" />
              ))}
            </div>
          ) : conversations.length === 0 ? (
            <div className="flex flex-col items-center gap-2 px-4 py-12 text-center">
              <Sparkles className="size-8 text-primary/20" />
              <p className="text-xs text-muted-foreground">
                {search
                  ? "No conversations match this search."
                  : "No conversations yet. Start one and ask about your data."}
              </p>
            </div>
          ) : (
            <ul className="p-2">
              {conversations.map((conversation) => (
                <li key={conversation.id} className="group relative">
                  <button
                    type="button"
                    onClick={() => setSelectedId(conversation.id)}
                    title={conversation.title ?? "New conversation"}
                    className={cn(
                      "w-full rounded-lg px-3 py-2 pr-8 text-left text-xs transition-colors",
                      selectedId === conversation.id
                        ? "bg-muted text-foreground"
                        : "text-muted-foreground hover:bg-muted/50 hover:text-foreground",
                    )}
                  >
                    <span className="line-clamp-2">
                      {conversation.title ?? "New conversation"}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      resetArchive();
                      setArchiveTarget({
                        id: conversation.id,
                        title: conversation.title ?? "New conversation",
                      });
                    }}
                    className="absolute right-1.5 top-1/2 -translate-y-1/2 hidden group-hover:flex group-focus-within:flex focus-visible:flex items-center justify-center size-6 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
                    title="Archive conversation"
                    aria-label="Archive conversation"
                  >
                    <Archive className="size-3" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        {totalPages > 1 && (
          <div className="flex items-center justify-between border-t border-border px-3 py-2 text-xs text-muted-foreground">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => setPage(page - 1)}
              aria-label="Previous page"
              title="Previous page"
              className="flex items-center justify-center size-6 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              <ChevronLeft className="size-3" />
            </button>
            <span>
              {page} / {totalPages}
            </span>
            <button
              type="button"
              disabled={page >= totalPages}
              onClick={() => setPage(page + 1)}
              aria-label="Next page"
              title="Next page"
              className="flex items-center justify-center size-6 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              <ChevronRight className="size-3" />
            </button>
          </div>
        )}
      </aside>

      {/* ── Chat pane ── */}
      <div className="flex min-w-0 flex-1 flex-col">
        {!selectedId ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-3 text-center px-6">
            <Sparkles className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">
              Ask about your records
            </p>
            <p className="max-w-sm text-xs text-muted-foreground">
              “Show me posted journal entries for Acme last month.” “Is Room 104
              free next week?” “Generate a P&amp;L for Q3.”
            </p>
            <PermissionGate appId="ai_assistant" action="create">
              <button
                onClick={() => startConversation()}
                disabled={creating}
                className="mt-2 flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
              >
                {creating ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Plus className="size-3.5" />
                )}
                New Conversation
              </button>
            </PermissionGate>
          </div>
        ) : (
          <>
            <div className="flex items-center justify-between px-5 py-3 border-b border-border bg-card/50 shrink-0">
              <h2
                className="truncate text-sm font-semibold text-foreground"
                title={detail?.title ?? undefined}
              >
                {detail?.title ?? "New conversation"}
              </h2>
              {/* The model is the administrator's choice (Settings →
                  Technical → AI Assistant), not the user's. */}
              <div className="flex shrink-0 items-center gap-1.5">
                <MemoryButton />
              </div>
            </div>
            <ChatThread key={selectedId} conversationId={selectedId} />
          </>
        )}
      </div>

      <ConfirmDialog
        open={archiveTarget !== null}
        title="Archive conversation"
        message={
          <>
            Archive <strong className="text-foreground">{archiveTarget?.title}</strong>? It
            leaves this list; its history is kept.
          </>
        }
        confirmLabel="Archive"
        pending={archiving}
        error={archiveError}
        onConfirm={() => archiveTarget && archive(archiveTarget.id)}
        onCancel={() => setArchiveTarget(null)}
      />
    </div>
  );
}
