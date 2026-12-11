"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { AtSign, Loader2, MessageSquare, StickyNote, X } from "lucide-react";
import { UserAvatar } from "@/components/shared/UserAvatar";
import { listDirectory, type UserMini } from "@/lib/synapse";

type Mode = "comment" | "note";

interface Mention {
  id: string;
  name: string;
}

/** Compose a message: a comment (notifies the record's followers) or a log note
 *  (notifies no one but the people it @mentions), then send. */
export function Composer({
  onSend,
  disabled,
}: {
  onSend: (
    body: string,
    isInternal: boolean,
    mentionedUserIds: string[],
  ) => Promise<void>;
  disabled?: boolean;
}) {
  const [mode, setMode] = useState<Mode>("comment");
  const [body, setBody] = useState("");
  const [sending, setSending] = useState(false);
  const [mentions, setMentions] = useState<Mention[]>([]);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [people, setPeople] = useState<UserMini[]>([]);
  const [query, setQuery] = useState("");
  const pickerRef = useRef<HTMLDivElement | null>(null);

  // Lazy-load the directory the first time the picker is opened.
  useEffect(() => {
    if (!pickerOpen || people.length > 0) return;
    listDirectory().then(setPeople).catch(() => {});
  }, [pickerOpen, people.length]);

  // Close the picker on outside click.
  useEffect(() => {
    if (!pickerOpen) return;
    const onClick = (e: MouseEvent) => {
      if (pickerRef.current && !pickerRef.current.contains(e.target as Node)) {
        setPickerOpen(false);
      }
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, [pickerOpen]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const chosen = new Set(mentions.map((m) => m.id));
    return people
      .filter((p) => !chosen.has(p.id))
      .filter(
        (p) =>
          !q ||
          (p.full_name && p.full_name.toLowerCase().includes(q)) ||
          (p.email && p.email.toLowerCase().includes(q)),
      )
      .slice(0, 8);
  }, [people, query, mentions]);

  const addMention = (u: UserMini) => {
    const name = u.full_name || u.email || "user";
    setMentions((prev) => [...prev, { id: u.id, name }]);
    setBody((prev) => (prev ? `${prev} @${name} ` : `@${name} `));
    setPickerOpen(false);
    setQuery("");
  };

  const removeMention = (id: string) =>
    setMentions((prev) => prev.filter((m) => m.id !== id));

  const submit = async () => {
    const trimmed = body.trim();
    if (!trimmed || sending) return;
    setSending(true);
    try {
      await onSend(
        trimmed,
        mode === "note",
        mentions.map((m) => m.id),
      );
      setBody("");
      setMentions([]);
    } catch {
      // The parent surfaces WHY it failed; this only has to keep the draft, so
      // a message that never sent is not silently thrown away. Without the
      // catch the rejection escaped as an unhandled promise.
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="rounded-lg border bg-card">
      <div className="flex items-center gap-1 border-b px-2 py-1.5">
        <ModeTab
          active={mode === "comment"}
          onClick={() => setMode("comment")}
          icon={<MessageSquare className="size-3.5" />}
          label="Comment"
        />
        <ModeTab
          active={mode === "note"}
          onClick={() => setMode("note")}
          icon={<StickyNote className="size-3.5" />}
          label="Log note"
        />
        <div className="relative ml-auto" ref={pickerRef}>
          <button
            type="button"
            onClick={() => setPickerOpen((o) => !o)}
            className="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-muted-foreground hover:bg-muted"
          >
            <AtSign className="size-3.5" /> Mention
          </button>
          {pickerOpen && (
            <div className="absolute right-0 z-20 mt-1 w-60 rounded-lg border bg-popover p-1 shadow-md">
              <input
                autoFocus
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search people…"
                className="mb-1 w-full rounded-md border border-border bg-background px-2 py-1 text-xs outline-none focus:border-primary"
              />
              <div className="max-h-48 overflow-y-auto">
                {filtered.length === 0 ? (
                  <p className="px-2 py-2 text-xs text-muted-foreground">
                    No one to mention.
                  </p>
                ) : (
                  filtered.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => addMention(p)}
                      className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-muted"
                    >
                      <UserAvatar user={p} size="sm" />
                      <span className="truncate text-xs">
                        {p.full_name || p.email}
                      </span>
                    </button>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {mentions.length > 0 && (
        <div className="flex flex-wrap gap-1 px-3 pt-2">
          {mentions.map((m) => (
            <span
              key={m.id}
              className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2 py-0.5 text-xs text-primary"
            >
              @{m.name}
              <button type="button" onClick={() => removeMention(m.id)}>
                <X className="size-3" />
              </button>
            </span>
          ))}
        </div>
      )}

      <textarea
        value={body}
        onChange={(e) => setBody(e.target.value)}
        onKeyDown={(e) => {
          if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
            e.preventDefault();
            void submit();
          }
        }}
        rows={3}
        disabled={disabled || sending}
        placeholder={
          mode === "comment"
            ? "Write a comment (followers are notified)…"
            : "Log a note (only people you @mention are notified)…"
        }
        className={cn(
          "w-full resize-none bg-transparent px-3 py-2 text-sm outline-none",
          "placeholder:text-muted-foreground",
        )}
      />
      <div className="flex items-center justify-between px-2 pb-2">
        <span className="text-[11px] text-muted-foreground">
          ⌘/Ctrl + Enter to send
        </span>
        <Button
          type="button"
          size="sm"
          onClick={() => void submit()}
          disabled={disabled || sending || !body.trim()}
        >
          {sending ? <Loader2 className="size-3.5 animate-spin" /> : "Send"}
        </Button>
      </div>
    </div>
  );
}

function ModeTab({
  active,
  onClick,
  icon,
  label,
}: {
  active: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition",
        active ? "bg-primary/10 text-primary" : "text-muted-foreground hover:bg-muted",
      )}
    >
      {icon}
      {label}
    </button>
  );
}
