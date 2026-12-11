"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";

import { AlertCircle, Hash, Loader2, MessageSquare, Paperclip, Search } from "lucide-react";

import { useSettings } from "@/context/settings-context";
import {
  type SearchHit,
  channelTitle,
  conversationHref,
  listChannels,
  searchAll,
} from "@/lib/synapse";
import { useAuth } from "@/context/auth-context";
import { queryKeys } from "@/lib/query-keys";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { useUrlFilters } from "@/lib/use-url-filters";

import { UserAvatar } from "@/components/shared/UserAvatar";
import { Pager } from "@/components/erp";
import { SearchableSelect } from "@/components/shared/SearchableSelect";

import { PersonFilter } from "./PersonFilter";

const PAGE_SIZE = 25;

/** Search every conversation you're in (ADR 0001 D8). Query and filters live in
 *  the URL, so a search is a shareable link and survives Back. */
export function SearchContent() {
  const router = useRouter();
  const { formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters({
    q: "",
    from: "",
    to: "",
    files: "",
    // Conversation and person filters (ADR 0001 D8). The person's name rides
    // along so a shared link shows who it's filtered to without a lookup.
    chat: "",
    by: "",
    byname: "",
    page: 1,
  });
  const { state } = useAuth();
  const me =
    state.status === "authenticated"
      ? { id: state.user.id, name: state.user.full_name || state.user.email || "You" }
      : null;
  const { data: chats = [] } = useQuery({
    queryKey: queryKeys.synapse.shareTargets(),
    queryFn: () => listChannels(false),
    staleTime: 60 * 1000,
  });
  const chatOptions = [
    { value: "", label: "All chats" },
    ...chats.map((c) => ({
      value: c.id,
      label: c.channel_type === "channel" ? `#${channelTitle(c)}` : channelTitle(c),
    })),
  ];
  const [text, setText] = useState(filters.q);
  const dateError =
    filters.from && filters.to && filters.to < filters.from
      ? "To must be on or after From."
      : null;

  const params = {
    q: filters.q.trim(),
    date_from: filters.from || undefined,
    date_to: filters.to || undefined,
    has_file: filters.files === "1" || undefined,
    channel_id: filters.chat || undefined,
    author_id: filters.by || undefined,
    page: filters.page,
    size: PAGE_SIZE,
  };
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: queryKeys.synapse.search(params),
    queryFn: () => searchAll(params),
    enabled: params.q.length > 0 && !dateError,
    placeholderData: (prev) => prev,
  });
  const serverDateError = error ? fieldErrorsFrom(error).date_to : undefined;

  const open = (hit: SearchHit) => {
    const m = hit.message;
    // A thread reply opens its thread; anything else scrolls to the message.
    router.push(
      conversationHref(
        hit.channel_id,
        hit.channel_type,
        m.thread_root_id
          ? `?thread=${m.thread_root_id}`
          : `?m=${m.id}&mt=${encodeURIComponent(m.created_at)}`,
      ),
    );
  };

  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-border bg-card/50 px-5 py-3.5">
        <p className="text-[11px] text-muted-foreground">Synapse</p>
        <h1 className="text-base font-semibold leading-tight text-foreground">Search</h1>
      </div>

      <form
        className="flex flex-col gap-3 border-b border-border bg-card/30 px-4 py-3 sm:flex-row sm:flex-wrap sm:items-start"
        onSubmit={(e) => {
          e.preventDefault();
          setFilters({ q: text.trim(), page: 1 });
        }}
      >
        <div className="relative min-w-[180px] flex-1">
          <Search className="absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            type="search"
            autoFocus
            value={text}
            maxLength={200}
            onChange={(e) => setText(e.target.value)}
            placeholder="Search messages in all your chats… (Enter)"
            aria-label="Search messages"
            className="w-full rounded-lg border border-border bg-card py-1.5 pl-8 pr-3 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex shrink-0 flex-col gap-1">
          <div className="flex items-center gap-2">
            <input
              type="date"
              value={filters.from}
              onChange={(e) => setFilters({ from: e.target.value, page: 1 })}
              aria-label="From date"
              className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
            />
            <span className="text-xs text-muted-foreground">–</span>
            <input
              type="date"
              value={filters.to}
              min={filters.from || undefined}
              onChange={(e) => setFilters({ to: e.target.value, page: 1 })}
              aria-label="To date"
              className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          {(dateError || serverDateError) && (
            <p role="alert" className="text-xs text-destructive">
              {dateError ?? serverDateError}
            </p>
          )}
        </div>
        <div className="w-full shrink-0 sm:w-52">
          <SearchableSelect
            value={filters.chat}
            onChange={(chat) => setFilters({ chat, page: 1 })}
            options={chatOptions}
            placeholder="All chats"
            searchPlaceholder="Search chats…"
          />
        </div>
        <PersonFilter
          value={filters.by ? { id: filters.by, name: filters.byname || "Someone" } : null}
          onChange={(p) => setFilters({ by: p?.id ?? "", byname: p?.name ?? "", page: 1 })}
          me={me}
        />
        <label className="flex h-8 shrink-0 items-center gap-2 text-xs text-foreground">
          <input
            type="checkbox"
            checked={filters.files === "1"}
            onChange={(e) => setFilters({ files: e.target.checked ? "1" : "", page: 1 })}
          />
          Has files
        </label>
      </form>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {!params.q ? (
          <div className="flex flex-col items-center justify-center gap-3 py-24 text-center">
            <Search className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">Search all your conversations</p>
            <p className="text-xs text-muted-foreground">
              Channels, direct messages, group chats and threads you&apos;re in.
            </p>
          </div>
        ) : error && !serverDateError ? (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formErrorFrom(error, "Search failed.")}
          </div>
        ) : isLoading ? (
          <div className="flex justify-center py-16 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        ) : !data || data.items.length === 0 ? (
          <p className="py-16 text-center text-sm text-muted-foreground">
            No messages match &ldquo;{params.q}&rdquo;
            {filters.chat || filters.by || filters.from || filters.to || filters.files
              ? " with these filters"
              : ""}
            .
          </p>
        ) : (
          <div className="overflow-hidden rounded-xl border border-border bg-card">
            {data.items.map((hit, idx) => (
              <button
                key={hit.message.id}
                type="button"
                onClick={() => open(hit)}
                className={`flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-muted/60 ${
                  idx > 0 ? "border-t border-border" : ""
                }`}
              >
                <UserAvatar user={hit.message.author} size="sm" />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 text-xs">
                    <span className="truncate font-medium text-foreground">
                      {hit.message.author?.full_name || hit.message.author?.email || "Former member"}
                    </span>
                    <span className="flex min-w-0 items-center gap-1 text-muted-foreground">
                      {hit.channel_type === "channel" ? (
                        <Hash className="size-3 shrink-0" />
                      ) : (
                        <MessageSquare className="size-3 shrink-0" />
                      )}
                      <span className="truncate" title={hit.channel_title}>
                        {hit.channel_title}
                      </span>
                      {hit.message.thread_root_id && <span className="shrink-0">· in a thread</span>}
                    </span>
                    <span className="ml-auto shrink-0 text-[11px] text-muted-foreground">
                      {formatDateTime(hit.message.created_at)}
                    </span>
                  </div>
                  <p className="mt-0.5 line-clamp-2 whitespace-pre-wrap break-words text-sm text-foreground">
                    {hit.message.body}
                  </p>
                  {hit.message.attachments.length > 0 && (
                    <p className="mt-0.5 flex items-center gap-1 text-[11px] text-muted-foreground">
                      <Paperclip className="size-3" />
                      {hit.message.attachments.map((a) => a.file_name).join(", ")}
                    </p>
                  )}
                </div>
              </button>
            ))}
          </div>
        )}
      </div>

      {data && data.total > 0 && params.q && (
        <div className="border-t border-border px-4 py-2.5">
          <Pager
            page={data.page}
            pages={data.pages}
            size={data.size}
            total={data.total}
            busy={isFetching}
            onPage={(page) => setFilters({ page })}
            noun="messages"
          />
        </div>
      )}
    </div>
  );
}
