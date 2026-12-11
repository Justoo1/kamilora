import { cn } from "@/lib/utils";
import { UserAvatar } from "@/components/shared/UserAvatar";
import { Bot, History, Sparkles, Trash2 } from "lucide-react";
import { API_BASE } from "@/lib/api-client";
import type { ChatterMessage } from "@/lib/chatter";
import { useOptionalSettings } from "@/context/settings-context";

/** "3h ago" for the last week, then the date in the company's format. The
 *  exact date and time is always in the tooltip (an audit trail entry must
 *  say when, not only how long ago). */
function timeAgo(iso: string): string | null {
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  if (days < 7) return `${days}d ago`;
  return null;
}

function MessageTime({ iso }: { iso: string }) {
  const settings = useOptionalSettings();
  const exact = settings
    ? settings.formatDateTime(iso)
    : new Date(iso).toISOString().replace("T", " ").slice(0, 16);
  const shown =
    timeAgo(iso) ?? (settings ? settings.formatDate(iso) : exact.slice(0, 10));
  return (
    <time dateTime={iso} title={exact} className="text-xs text-muted-foreground">
      {shown}
    </time>
  );
}

/** Which related thread a message came from ("Rev 2"), when it isn't this one. */
function ThreadLabel({ label }: { label?: string | null }) {
  if (!label) return null;
  return (
    <span className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-[10px] font-medium text-muted-foreground">
      {label}
    </span>
  );
}

/** Marks an entry written by a change the user approved in the AI Assistant. */
function ViaBadge({ via }: { via?: string | null }) {
  if (via !== "ai_assistant") return null;
  return (
    <span
      className="inline-flex items-center gap-1 rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary"
      title="Made through the AI Assistant and approved by this user"
    >
      <Sparkles className="size-3" aria-hidden />
      via AI Assistant
    </span>
  );
}

function authorName(message: ChatterMessage): string {
  return message.author?.full_name || message.author?.email || "System";
}

function resolveUrl(url: string): string {
  return url.startsWith("http") ? url : `${API_BASE}${url}`;
}

/** Render the small set of markdown a message body ever carries: `**bold**`
 *  (e.g. a Slack-originated reply's "**Name (Support Team):**" prefix) and
 *  `![alt](url)` image attachments (ticket screenshots). */
function renderBody(body: string): React.ReactNode {
  const parts = body.split(/(\*\*[^*]+\*\*|!\[[^\]]*\]\([^)]+\))/g);
  return parts.map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return <strong key={i}>{part.slice(2, -2)}</strong>;
    }
    const image = part.match(/^!\[([^\]]*)\]\(([^)]+)\)$/);
    if (image) {
      const [, alt, url] = image;
      return (
        <a
          key={i}
          href={resolveUrl(url)}
          target="_blank"
          rel="noopener noreferrer"
          className="block mt-1.5"
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={resolveUrl(url)}
            alt={alt || "attachment"}
            className="max-h-64 rounded-lg border border-border"
          />
        </a>
      );
    }
    return part;
  });
}

/** A single thread entry. `tracking` messages render the field old→new list; user
 *  messages render their body. */
export function MessageItem({
  message,
  canDelete,
  onDelete,
}: {
  message: ChatterMessage;
  canDelete?: boolean;
  onDelete?: (id: string) => void;
}) {
  if (message.message_type === "tracking") {
    return (
      <div className="flex gap-3 px-1 py-2">
        <div className="flex size-9 shrink-0 items-center justify-center rounded-full bg-muted text-muted-foreground">
          <History className="size-4" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-xs text-muted-foreground">
            <ThreadLabel label={message.thread_label} />{" "}
            <span className="font-medium text-foreground">
              {authorName(message)}
            </span>{" "}
            updated {message.tracking_values.length === 1 ? "a field" : "fields"}
            {" · "}
            <MessageTime iso={message.created_at} />{" "}
            <ViaBadge via={message.via} />
          </div>
          <ul className="mt-1 space-y-0.5">
            {message.tracking_values.map((tv) => (
              <li key={tv.field_name} className="text-sm">
                <span className="font-medium">{tv.field_label}:</span>{" "}
                <span className="text-muted-foreground line-through">
                  {tv.old_value ?? "—"}
                </span>
                <span className="mx-1 text-muted-foreground">→</span>
                <span className="text-foreground">{tv.new_value ?? "—"}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    );
  }

  return (
    <div className="group flex gap-3 px-1 py-2">
      {message.author ? (
        <UserAvatar user={message.author} size="md" />
      ) : (
        <div className="flex size-9 shrink-0 items-center justify-center rounded-full bg-muted text-muted-foreground">
          <Bot className="size-4" />
        </div>
      )}
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium">{authorName(message)}</span>
          {message.is_internal && (
            <span className="rounded bg-amber-400/15 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-amber-700">
              Note
            </span>
          )}
          <ThreadLabel label={message.thread_label} />
          <MessageTime iso={message.created_at} />
          <ViaBadge via={message.via} />
          {canDelete && onDelete && (
            <button
              type="button"
              onClick={() => onDelete(message.id)}
              className="ml-auto opacity-0 transition group-hover:opacity-100"
              aria-label="Delete message"
            >
              <Trash2 className="size-3.5 text-muted-foreground hover:text-destructive" />
            </button>
          )}
        </div>
        <div
          className={cn(
            "mt-0.5 whitespace-pre-wrap break-words text-sm",
            message.is_internal && "text-muted-foreground",
          )}
        >
          {message.body && renderBody(message.body)}
        </div>
      </div>
    </div>
  );
}
