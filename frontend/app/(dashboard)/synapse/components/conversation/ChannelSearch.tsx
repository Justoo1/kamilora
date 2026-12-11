"use client";

import { useCallback, useState } from "react";

import { Loader2, Search, X } from "lucide-react";

import { useSettings } from "@/context/settings-context";
import { type ChannelMessage, searchMessages } from "@/lib/synapse";

import { UserAvatar } from "@/components/shared/UserAvatar";

/** The in-conversation search bar and its result list. Picking a result hands
 *  the message to ``onJump``; the parent loads it into view. */
export function ChannelSearch({
  channelId,
  onJump,
  onClose,
}: {
  channelId: string;
  onJump: (message: ChannelMessage) => void;
  onClose: () => void;
}) {
  const { formatTime } = useSettings();
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<ChannelMessage[] | null>(
    null,
  );
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);

  const runSearch = useCallback(async () => {
    const q = searchQuery.trim();
    if (!q) {
      setSearchResults(null);
      return;
    }
    setSearching(true);
    setSearchError(null);
    try {
      setSearchResults(await searchMessages(channelId, q));
    } catch (err) {
      setSearchError(err instanceof Error ? err.message : "Search failed");
    } finally {
      setSearching(false);
    }
  }, [channelId, searchQuery]);

  return (
    <div className="border-b border-border bg-card/50 px-4 py-2.5">
      <div className="relative">
        <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
        <input
          type="text"
          autoFocus
          value={searchQuery}
          maxLength={200}
          onChange={(e) => setSearchQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") runSearch();
            if (e.key === "Escape") onClose();
          }}
          placeholder="Search in this conversation…"
          className="w-full rounded-lg border border-border bg-background pl-8 pr-8 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        />
        {(searchQuery || searchResults) && (
          <button
            onClick={onClose}
            className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
            aria-label="Close search"
            title="Close search"
          >
            <X className="size-3.5" />
          </button>
        )}
      </div>
      {searchError && (
        <p className="mt-2 text-xs text-destructive">{searchError}</p>
      )}
      {searching && (
        <div className="mt-2 flex items-center gap-1.5 text-xs text-muted-foreground">
          <Loader2 className="size-3 animate-spin" /> Searching…
        </div>
      )}
      {searchResults && !searching && (
        <div className="mt-2 max-h-64 space-y-1 overflow-y-auto">
          {searchResults.length === 0 ? (
            <p className="px-1 py-2 text-xs text-muted-foreground">
              No messages match &ldquo;{searchQuery}&rdquo;.
            </p>
          ) : (
            searchResults.map((m) => (
              <button
                key={m.id}
                type="button"
                onClick={() => onJump(m)}
                className="flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left hover:bg-muted/50"
              >
                <UserAvatar user={m.author} size="sm" />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <span className="text-xs font-medium text-foreground">
                      {m.author?.full_name ||
                        m.author?.email ||
                        "Former member"}
                    </span>
                    <span className="text-[10px] text-muted-foreground">
                      {formatTime(new Date(m.created_at))}
                    </span>
                  </div>
                  <p className="truncate text-xs text-muted-foreground">
                    {m.body}
                  </p>
                </div>
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}
