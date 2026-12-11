"use client";

import { useEffect, useRef, useState } from "react";

import {
  AlertCircle,
  FileText,
  Loader2,
  Megaphone,
  Paperclip,
  Reply,
  Send,
  X,
} from "lucide-react";

import {
  ATTACHMENT_ACCEPT,
  type Attachment,
  type ChannelMessage,
  MAX_ATTACHMENT_BYTES,
  MAX_ATTACHMENTS_PER_MESSAGE,
  MAX_DRAFT_LENGTH,
  MAX_SUBJECT_LENGTH,
  formatFileSize,
  saveDraft,
  uploadAttachment,
} from "@/lib/synapse";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";

import { useTypingSignal } from "./useTyping";

export type MentionCandidate = {
  id: string;
  full_name: string | null;
  email: string | null;
};

/** A new post's subject and whether it's an announcement (named channels). */
export type PostOptions = { subject: string | null; isAnnouncement: boolean };

type Pending = {
  key: string;
  name: string;
  size: number;
  status: "uploading" | "done" | "error";
  attachment?: Attachment;
  error?: string;
};

/** The message box at the bottom of a conversation or thread. Owns the draft
 *  text and the staged files, so typing re-renders only the composer.
 *  Files upload one per request as soon as they're picked (ADR 0001 D2). */
export function Composer({
  channelId,
  threadRootId = null,
  placeholder,
  replyTo = null,
  onCancelReply,
  onSend,
  error,
  initialDraft = null,
  persistDraft = false,
  enterToSend = true,
  members = [],
  allowSubject = false,
  subjectByDefault = false,
}: {
  channelId: string;
  /** Set when this composer posts into a thread. */
  threadRootId?: string | null;
  placeholder: string;
  replyTo?: ChannelMessage | null;
  onCancelReply?: () => void;
  /** Resolves once the message is posted; the draft is cleared only then. */
  onSend: (
    body: string,
    attachmentIds: string[],
    mentionIds: string[],
    post?: PostOptions,
  ) => Promise<void>;
  error: string | null;
  /** The saved draft to start from (D6). */
  initialDraft?: string | null;
  /** Save the text to the server as a draft while typing (top-level chats). */
  persistDraft?: boolean;
  /** Off → Enter adds a line and Ctrl/Cmd+Enter sends. */
  enterToSend?: boolean;
  /** Who can be @mentioned here — the chat's other members (D15). */
  members?: MentionCandidate[];
  /** A new post in a named channel: offer a subject and "Announcement". */
  allowSubject?: boolean;
  /** Show the subject line without a click (the Posts layout). */
  subjectByDefault?: boolean;
}) {
  const [draft, setDraft] = useState(initialDraft ?? "");
  const [subjectOpen, setSubjectOpen] = useState(allowSubject && subjectByDefault);
  // The channel switched layout while open: follow its default.
  const [subjectDefault, setSubjectDefault] = useState(allowSubject && subjectByDefault);
  if (subjectDefault !== (allowSubject && subjectByDefault)) {
    setSubjectDefault(allowSubject && subjectByDefault);
    setSubjectOpen(allowSubject && subjectByDefault);
  }
  const [subject, setSubject] = useState("");
  const [announcement, setAnnouncement] = useState(false);
  const [subjectError, setSubjectError] = useState<string | null>(null);
  const textRef = useRef<HTMLTextAreaElement | null>(null);
  // @mention picker (D15): the "@query" being typed, and who was picked.
  const [mention, setMention] = useState<{ start: number; query: string } | null>(null);
  const [mentionIdx, setMentionIdx] = useState(0);
  const [picked, setPicked] = useState<Record<string, string>>({});
  const suggestions = mention
    ? members
        .filter((m) => {
          const q = mention.query.toLowerCase();
          return (
            !q ||
            (m.full_name ?? "").toLowerCase().includes(q) ||
            (m.email ?? "").toLowerCase().includes(q)
          );
        })
        .slice(0, 6)
    : [];

  const trackMention = (text: string, caret: number) => {
    const match = /(^|\s)@([^\s@]{0,30})$/.exec(text.slice(0, caret));
    if (match && members.length) {
      setMention({ start: caret - match[2].length - 1, query: match[2] });
      setMentionIdx(0);
    } else {
      setMention(null);
    }
  };

  const pickMention = (m: MentionCandidate) => {
    const el = textRef.current;
    if (!mention || !el) return;
    const name = m.full_name || m.email || "";
    const caret = el.selectionStart ?? draft.length;
    const next = `${draft.slice(0, mention.start)}@${name} ${draft.slice(caret)}`;
    setDraft(next);
    queueDraft(next);
    setPicked((prev) => ({ ...prev, [m.id]: name }));
    setMention(null);
    const pos = mention.start + name.length + 2;
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(pos, pos);
    });
  };
  // Debounced draft save (1.5 s after the last keystroke); flushed on unmount
  // so leaving the chat mid-sentence still keeps the text.
  const draftTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingDraft = useRef<string | null | undefined>(undefined);
  // Draft saves run one after another on this chain, and sending waits for it.
  // Otherwise a save still in flight can land AFTER the send has cleared the
  // server draft, and the sent text comes back as a draft next time.
  const saveChain = useRef<Promise<void>>(Promise.resolve());
  const flushDraft = useRef(() => {});
  flushDraft.current = () => {
    if (draftTimer.current) clearTimeout(draftTimer.current);
    draftTimer.current = null;
    if (pendingDraft.current === undefined) return;
    const body = pendingDraft.current;
    pendingDraft.current = undefined;
    saveChain.current = saveChain.current
      .then(() => saveDraft(channelId, body))
      .catch(() => {});
  };
  /** Drop any save not yet sent, and wait for one already on its way. */
  const settleDrafts = async () => {
    if (draftTimer.current) clearTimeout(draftTimer.current);
    draftTimer.current = null;
    pendingDraft.current = undefined;
    await saveChain.current;
  };
  const queueDraft = (text: string) => {
    if (!persistDraft) return;
    pendingDraft.current = text.trim() ? text : null;
    if (draftTimer.current) clearTimeout(draftTimer.current);
    draftTimer.current = setTimeout(() => flushDraft.current(), 1500);
  };
  useEffect(() => () => flushDraft.current(), []);
  const [sending, setSending] = useState(false);
  const [files, setFiles] = useState<Pending[]>([]);
  const [fileError, setFileError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const signalTyping = useTypingSignal(channelId, threadRootId);

  const uploading = files.some((f) => f.status === "uploading");
  const ready = files.filter((f) => f.status === "done" && f.attachment);
  const canSend = !sending && !uploading && (draft.trim().length > 0 || ready.length > 0);

  const addFiles = (picked: FileList | null) => {
    if (!picked) return;
    setFileError(null);
    const room = MAX_ATTACHMENTS_PER_MESSAGE - files.length;
    const list = Array.from(picked);
    if (list.length > room) {
      setFileError(`You can attach up to ${MAX_ATTACHMENTS_PER_MESSAGE} files to one message.`);
    }
    for (const file of list.slice(0, Math.max(room, 0))) {
      const key = `${file.name}-${file.size}-${Math.random().toString(36).slice(2)}`;
      if (file.size > MAX_ATTACHMENT_BYTES) {
        setFiles((prev) => [
          ...prev,
          {
            key,
            name: file.name,
            size: file.size,
            status: "error",
            error: `Too large — the limit is ${MAX_ATTACHMENT_BYTES / (1024 * 1024)} MB.`,
          },
        ]);
        continue;
      }
      setFiles((prev) => [...prev, { key, name: file.name, size: file.size, status: "uploading" }]);
      uploadAttachment(channelId, file)
        .then((attachment) =>
          setFiles((prev) =>
            prev.map((f) => (f.key === key ? { ...f, status: "done", attachment } : f)),
          ),
        )
        .catch((err) => {
          const message =
            fieldErrorsFrom(err).file ?? formErrorFrom(err, "Couldn't upload this file.");
          setFiles((prev) =>
            prev.map((f) =>
              f.key === key ? { ...f, status: "error", error: message ?? undefined } : f,
            ),
          );
        });
    }
  };

  const send = async () => {
    if (!canSend) return;
    const postSubject = subjectOpen ? subject.trim() : "";
    const isAnnouncement = subjectOpen && announcement;
    if (isAnnouncement && !postSubject) {
      setSubjectError("An announcement needs a subject.");
      return;
    }
    setSending(true);
    setSubjectError(null);
    try {
      const body = draft.trim();
      // Only people whose "@Name" is still in the text are mentioned.
      const mentionIds = Object.entries(picked)
        .filter(([, name]) => body.includes(`@${name}`))
        .map(([id]) => id);
      // Before posting: no draft save may land after the post clears the draft.
      await settleDrafts();
      try {
        await onSend(
          body,
          ready.map((f) => f.attachment!.id),
          mentionIds,
          allowSubject ? { subject: postSubject || null, isAnnouncement } : undefined,
        );
      } catch (err) {
        queueDraft(draft); // not sent — keep the text as a draft
        throw err;
      }
      setPicked({});
      setDraft("");
      setFiles([]);
      setFileError(null);
      setSubject("");
      setAnnouncement(false);
      setSubjectOpen(allowSubject && subjectByDefault);
    } catch (err) {
      // The parent shows the error; keep the draft and files so nothing is lost.
      // A subject problem goes under the subject (CB-18).
      setSubjectError(fieldErrorsFrom(err).subject ?? null);
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="border-t border-border bg-card px-4 py-3">
      {error && <p className="mb-2 text-xs text-destructive">{error}</p>}
      {replyTo && onCancelReply && (
        <div className="mb-2 flex items-center gap-2 rounded-lg border-l-2 border-primary/50 bg-muted/50 px-3 py-1.5 text-xs">
          <Reply className="size-3.5 text-muted-foreground" />
          <div className="min-w-0 flex-1">
            <span className="font-medium text-foreground">
              {replyTo.author?.full_name || replyTo.author?.email || "Unknown"}
            </span>
            <p className="truncate text-muted-foreground">{replyTo.body}</p>
          </div>
          <button
            onClick={onCancelReply}
            className="rounded p-0.5 text-muted-foreground hover:bg-muted"
            aria-label="Cancel reply"
            title="Cancel reply"
          >
            <X className="size-3.5" />
          </button>
        </div>
      )}

      {files.length > 0 && (
        <div className="mb-2 flex flex-wrap gap-1.5">
          {files.map((f) => (
            <div
              key={f.key}
              className={
                f.status === "error"
                  ? "flex max-w-60 items-center gap-1.5 rounded-lg border border-destructive/40 bg-destructive/5 px-2 py-1"
                  : "flex max-w-60 items-center gap-1.5 rounded-lg border border-border bg-background px-2 py-1"
              }
              title={f.error ?? f.name}
            >
              {f.status === "uploading" ? (
                <Loader2 className="size-3.5 shrink-0 animate-spin text-muted-foreground" />
              ) : f.status === "error" ? (
                <AlertCircle className="size-3.5 shrink-0 text-destructive" />
              ) : (
                <FileText className="size-3.5 shrink-0 text-primary" />
              )}
              <span className="min-w-0">
                <span className="block truncate text-xs text-foreground">{f.name}</span>
                <span
                  className={
                    f.status === "error"
                      ? "block truncate text-[10px] text-destructive"
                      : "text-[10px] text-muted-foreground"
                  }
                >
                  {f.error ?? formatFileSize(f.size)}
                </span>
              </span>
              <button
                type="button"
                onClick={() => setFiles((prev) => prev.filter((x) => x.key !== f.key))}
                className="rounded p-0.5 text-muted-foreground hover:bg-muted"
                aria-label={`Remove ${f.name}`}
                title={`Remove ${f.name}`}
              >
                <X className="size-3" />
              </button>
            </div>
          ))}
        </div>
      )}
      {fileError && <p className="mb-2 text-xs text-destructive">{fileError}</p>}

      {subjectOpen && (
        <div className="mb-2">
          <div className="flex items-center gap-2">
            <input
              value={subject}
              onChange={(e) => {
                setSubject(e.target.value);
                setSubjectError(null);
              }}
              maxLength={MAX_SUBJECT_LENGTH}
              placeholder={announcement ? "Headline (required)" : "Add a subject"}
              aria-label="Subject"
              aria-invalid={!!subjectError}
              className={
                subjectError
                  ? "h-9 min-w-0 flex-1 rounded-xl border border-destructive bg-background px-3 text-sm font-semibold outline-none"
                  : "h-9 min-w-0 flex-1 rounded-xl border border-border bg-background px-3 text-sm font-semibold outline-none focus:border-primary"
              }
            />
            <button
              type="button"
              onClick={() => {
                setAnnouncement((a) => !a);
                setSubjectError(null);
              }}
              aria-pressed={announcement}
              title={
                announcement
                  ? "Post normally"
                  : "Post as an announcement — shown with a headline banner"
              }
              className={
                announcement
                  ? "flex h-9 shrink-0 items-center gap-1.5 rounded-xl border border-primary bg-primary/10 px-2.5 text-xs font-medium text-primary"
                  : "flex h-9 shrink-0 items-center gap-1.5 rounded-xl border border-border px-2.5 text-xs font-medium text-muted-foreground hover:bg-muted"
              }
            >
              <Megaphone className="size-3.5" />
              Announcement
            </button>
          </div>
          {subjectError && (
            <p role="alert" className="mt-1 text-xs text-destructive">
              {subjectError}
            </p>
          )}
        </div>
      )}

      <div className="flex items-end gap-2">
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ATTACHMENT_ACCEPT}
          className="hidden"
          onChange={(e) => {
            addFiles(e.target.files);
            e.target.value = ""; // allow picking the same file again
          }}
        />
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          disabled={files.length >= MAX_ATTACHMENTS_PER_MESSAGE}
          className="flex size-10 shrink-0 items-center justify-center rounded-xl border border-border text-muted-foreground hover:bg-muted disabled:opacity-40"
          aria-label="Attach files"
          title={
            files.length >= MAX_ATTACHMENTS_PER_MESSAGE
              ? `You can attach up to ${MAX_ATTACHMENTS_PER_MESSAGE} files to one message.`
              : "Attach files (up to 4 MB each)"
          }
        >
          <Paperclip className="size-4" />
        </button>
        {allowSubject && (
          <button
            type="button"
            onClick={() => {
              setSubjectOpen((open) => !open);
              setSubjectError(null);
            }}
            aria-pressed={subjectOpen}
            className={
              subjectOpen
                ? "flex h-10 shrink-0 items-center rounded-xl border border-primary bg-primary/10 px-3 text-xs font-medium text-primary"
                : "flex h-10 shrink-0 items-center rounded-xl border border-border px-3 text-xs font-medium text-muted-foreground hover:bg-muted"
            }
            title={subjectOpen ? "Remove the subject" : "Add a subject or post an announcement"}
          >
            Subject
          </button>
        )}
        <div className="relative flex-1">
        {suggestions.length > 0 && (
          <ul
            role="listbox"
            aria-label="Mention someone"
            className="absolute bottom-full left-0 z-30 mb-1 w-64 overflow-hidden rounded-xl border border-border bg-card py-1 shadow-lg"
          >
            {suggestions.map((m, i) => (
              <li key={m.id} role="option" aria-selected={i === mentionIdx}>
                <button
                  type="button"
                  onMouseDown={(e) => {
                    e.preventDefault(); // keep focus in the textarea
                    pickMention(m);
                  }}
                  className={`flex w-full flex-col px-3 py-1.5 text-left ${
                    i === mentionIdx ? "bg-muted" : "hover:bg-muted/60"
                  }`}
                >
                  <span className="truncate text-sm text-foreground">{m.full_name || m.email}</span>
                  {m.full_name && m.email && (
                    <span className="truncate text-[11px] text-muted-foreground">{m.email}</span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        )}
        <textarea
          ref={textRef}
          value={draft}
          maxLength={MAX_DRAFT_LENGTH}
          onChange={(e) => {
            setDraft(e.target.value);
            queueDraft(e.target.value);
            trackMention(e.target.value, e.target.selectionStart ?? e.target.value.length);
            if (e.target.value) signalTyping();
          }}
          onBlur={() => setMention(null)}
          onKeyDown={(e) => {
            if (suggestions.length > 0) {
              if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                const step = e.key === "ArrowDown" ? 1 : -1;
                setMentionIdx((i) => (i + step + suggestions.length) % suggestions.length);
                return;
              }
              if (e.key === "Enter" || e.key === "Tab") {
                e.preventDefault();
                pickMention(suggestions[mentionIdx] ?? suggestions[0]);
                return;
              }
              if (e.key === "Escape") {
                // Close the picker, not whatever the composer sits in (CB-22).
                e.preventDefault();
                e.stopPropagation();
                setMention(null);
                return;
              }
            }
            if (e.key !== "Enter") return;
            const modifier = e.ctrlKey || e.metaKey;
            if (enterToSend ? !e.shiftKey : modifier) {
              e.preventDefault();
              send();
            }
          }}
          onPaste={(e) => {
            if (e.clipboardData.files.length > 0) {
              e.preventDefault();
              addFiles(e.clipboardData.files);
            }
          }}
          rows={1}
          placeholder={placeholder}
          title={enterToSend ? "Enter to send, Shift+Enter for a new line" : "Ctrl+Enter to send"}
          className="max-h-40 min-h-10 w-full resize-none rounded-xl border border-border bg-background px-3 py-2 text-sm outline-none focus:border-primary"
        />
        </div>
        <button
          onClick={send}
          disabled={!canSend}
          className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-40"
          aria-label="Send"
          title={uploading ? "Wait for the files to finish uploading" : "Send"}
        >
          {sending ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />}
        </button>
      </div>
    </div>
  );
}
