"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  AlertCircle,
  Check,
  FileDown,
  Loader2,
  Lock,
  MapPin,
  Send,
  Sparkles,
  Wrench,
  X,
} from "lucide-react";

import {
  type AIMessage,
  type AssistantPage,
  type ConversationDetail,
  type PendingAction,
  aiStreamUrl,
  approvePendingAction,
  getAssistantContext,
  getAssistantReportPdf,
  getConversation,
  rejectPendingAction,
  sendMessage,
  toolStep,
} from "@/lib/ai-assistant";
import { queryKeys } from "@/lib/query-keys";
import { holdActivity } from "@/lib/idle-tracker";
import { useAuth } from "@/context/auth-context";

import { PermissionGate } from "@/components/shared/PermissionGate";

import { DigestPanel } from "./DigestPanel";
import { AssistantText } from "./LinkedText";
import { type LiveStep, LiveTurnBubble, StepsSummary } from "./LiveReply";

import { cn } from "@/lib/utils";
import { getSupportSession } from "@/lib/support-session";

/** Live, not-yet-persisted state of the turn in flight. */
interface LiveTurn {
  conversationId: string;
  text: string;
  steps: LiveStep[];
  startedAt: number;
  error: string | null;
  /** How many messages the thread had once this turn's question was saved:
   *  everything from there on belongs to the turn and is shown live. */
  baseCount: number;
  /** Set on message_completed: the saved answer the bubble types out to. */
  doneMessageId: string | null;
}

function newLiveTurn(conversationId: string, baseCount: number): LiveTurn {
  return {
    conversationId,
    text: "",
    steps: [],
    startedAt: Date.now(),
    error: null,
    baseCount,
    doneMessageId: null,
  };
}

/**
 * One conversation's full chat surface — messages, streaming bubble, approval
 * cards, composer — self-contained (its own SSE subscription and send
 * mutation) so the full page and the floating widget share ONE implementation.
 * `compact` tightens spacing for the widget panel. `pagePath` is the page the
 * widget is open on: sent with each message so "this record" means the record
 * on screen, and used for the starter questions shown above the composer.
 */
export function ChatThread({
  conversationId,
  compact = false,
  pagePath = null,
}: {
  conversationId: string;
  compact?: boolean;
  pagePath?: string | null;
}) {
  const qc = useQueryClient();
  const { state } = useAuth();
  const accessToken = state.status === "authenticated" ? state.accessToken : null;

  const [draft, setDraft] = useState("");
  const [live, setLive] = useState<LiveTurn | null>(null);
  const [sendError, setSendError] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const { data: detail, isLoading: loadingDetail } = useQuery({
    queryKey: queryKeys.aiAssistant.conversations.detail(conversationId),
    queryFn: () => getConversation(conversationId),
    staleTime: 0,
  });

  const { data: context } = useQuery({
    queryKey: queryKeys.aiAssistant.context(pagePath),
    queryFn: () => getAssistantContext(pagePath),
    staleTime: 60_000,
  });

  // ── live events ─────────────────────────────────────────────────────────
  useEffect(() => {
    // Not in a support session: the stream would be the operator's own.
    if (!accessToken || getSupportSession()) return;
    const es = new EventSource(aiStreamUrl(accessToken));

    const parse = (ev: MessageEvent) => {
      try {
        return JSON.parse(ev.data)?.data ?? null;
      } catch {
        return null;
      }
    };

    const onToken = (ev: MessageEvent) => {
      const data = parse(ev);
      if (!data) return;
      setLive((prev) =>
        prev && prev.conversationId === data.conversation_id
          ? { ...prev, text: prev.text + (data.delta ?? "") }
          : prev,
      );
    };
    // A step starts: it becomes the progress line, and whatever the model
    // wrote before it (narration like "let me look that up") is dropped.
    const onToolStatus = (ev: MessageEvent) => {
      const data = parse(ev);
      if (!data) return;
      const { doing } = toolStep(data.tool, data);
      setLive((prev) =>
        prev && prev.conversationId === data.conversation_id
          ? {
              ...prev,
              text: "",
              steps: [
                ...prev.steps.map((step) =>
                  step.state === "running" ? { ...step, state: "done" as const } : step,
                ),
                { label: doing, state: "running" },
              ],
            }
          : prev,
      );
    };
    const onToolResult = (ev: MessageEvent) => {
      const data = parse(ev);
      if (!data) return;
      const failed = data.status !== "ok" && data.status !== "pending";
      setLive((prev) => {
        if (!prev || prev.conversationId !== data.conversation_id) return prev;
        const steps = [...prev.steps];
        const last = steps.length - 1;
        if (last >= 0 && steps[last].state === "running") {
          steps[last] = { ...steps[last], state: failed ? "failed" : "done" };
        }
        return { ...prev, steps };
      });
    };
    const onNarrationDropped = (ev: MessageEvent) => {
      const data = parse(ev);
      if (!data) return;
      setLive((prev) =>
        prev && prev.conversationId === data.conversation_id ? { ...prev, text: "" } : prev,
      );
    };
    // A turn the browser didn't start (the reply after an approval) still
    // gets the live progress line.
    const onTurnStarted = (ev: MessageEvent) => {
      const data = parse(ev);
      if (!data) return;
      setLive((prev) =>
        prev ??
        newLiveTurn(
          data.conversation_id,
          qc.getQueryData<ConversationDetail>(
            queryKeys.aiAssistant.conversations.detail(data.conversation_id),
          )?.messages.length ?? 0,
        ),
      );
    };
    const onCompleted = (ev: MessageEvent) => {
      const data = parse(ev);
      if (!data) return;
      qc.invalidateQueries({
        queryKey: queryKeys.aiAssistant.conversations.detail(data.conversation_id),
      });
      // Keep the bubble: it types out to the saved answer, then hands over.
      setLive((prev) =>
        prev && prev.conversationId === data.conversation_id
          ? { ...prev, doneMessageId: data.message_id ?? null }
          : prev,
      );
    };
    const onError = (ev: MessageEvent) => {
      const data = parse(ev);
      if (!data) return;
      qc.invalidateQueries({
        queryKey: queryKeys.aiAssistant.conversations.detail(data.conversation_id),
      });
      setLive((prev) =>
        prev && prev.conversationId === data.conversation_id
          ? { ...prev, error: data.detail ?? "The turn failed." }
          : prev,
      );
    };
    const onTitle = () => {
      qc.invalidateQueries({ queryKey: queryKeys.aiAssistant.conversations.all() });
    };
    // A proposal pauses the turn — the approval card is part of the refetched
    // detail; action outcomes likewise just refresh the thread.
    const onActionChanged = (ev: MessageEvent) => {
      const data = parse(ev);
      if (!data) return;
      qc.invalidateQueries({
        queryKey: queryKeys.aiAssistant.conversations.detail(data.conversation_id),
      });
      qc.invalidateQueries({ queryKey: queryKeys.aiAssistant.pendingActions() });
      setLive((prev) =>
        prev && prev.conversationId === data.conversation_id ? null : prev,
      );
    };

    es.addEventListener("token", onToken as EventListener);
    es.addEventListener("tool_status", onToolStatus as EventListener);
    es.addEventListener("tool_result", onToolResult as EventListener);
    es.addEventListener("narration_dropped", onNarrationDropped as EventListener);
    es.addEventListener("turn_started", onTurnStarted as EventListener);
    es.addEventListener("message_completed", onCompleted as EventListener);
    es.addEventListener("turn_error", onError as EventListener);
    es.addEventListener("title_updated", onTitle as EventListener);
    es.addEventListener("pending_action", onActionChanged as EventListener);
    es.addEventListener("action_executed", onActionChanged as EventListener);
    es.addEventListener("action_rejected", onActionChanged as EventListener);
    es.addEventListener("action_expired", onActionChanged as EventListener);
    es.onerror = () => {
      // Network blip / backend restart — EventSource retries on its own, and
      // the persisted conversation is refetched on message_completed anyway.
    };
    return () => {
      es.close();
    };
  }, [accessToken, qc]);

  // Auto-scroll as the answer streams or messages land.
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [detail?.messages.length, live?.text, live?.steps.length]);

  // Reconcile a stale live bubble against the refetched thread: if THIS
  // turn's outcome is already saved (an answer or error after our question)
  // but message_completed never arrived (backend restart, tab asleep), the
  // saved record wins. Only messages after the question count — the thread's
  // previous answer must never end a turn that has just started.
  useEffect(() => {
    if (!live || live.doneMessageId || !detail || live.conversationId !== detail.id) return;
    if (detail.messages.length <= live.baseCount) return;
    const last = detail.messages[detail.messages.length - 1];
    if (last && last.role === "assistant" && (last.content || last.error)) {
      // Guarded and convergent: sets null exactly once per settled turn.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setLive(null);
    }
  }, [detail, live]);

  const { mutate: submit, isPending: sending } = useMutation({
    mutationFn: (vars: { conversationId: string; content: string }) =>
      sendMessage(vars.conversationId, vars.content, pagePath),
    onMutate: (vars) => {
      setSendError(null);
      // The question becomes message n+1; everything after it is this turn.
      setLive(newLiveTurn(vars.conversationId, (detail?.messages.length ?? 0) + 1));
    },
    onSuccess: (_, vars) => {
      setDraft("");
      qc.invalidateQueries({
        queryKey: queryKeys.aiAssistant.conversations.detail(vars.conversationId),
      });
    },
    onError: (err) => {
      setLive(null);
      setSendError(err instanceof Error ? err.message : "Failed to send.");
    },
  });

  function handleSend(e: React.FormEvent) {
    e.preventDefault();
    const content = draft.trim();
    if (!content || sending || !!live) return;
    submit({ conversationId, content });
  }

  const turnInFlight =
    !!live && live.conversationId === conversationId && !live.error;
  // The saved answer the live bubble types out to, once it has arrived.
  const doneMessage = live?.doneMessageId
    ? detail?.messages.find((m) => m.id === live.doneMessageId)
    : undefined;
  const finalText = doneMessage ? doneMessage.content || "" : null;
  const finishLiveTurn = useCallback(() => setLive(null), []);
  const approvalOpen = (detail?.pending_actions.length ?? 0) > 0;
  const composerLocked = turnInFlight || approvalOpen;
  const page = context?.page ?? null;
  // Starter questions: on an empty thread, or any time a record is on screen
  // ("summarise this" is as useful mid-conversation).
  const suggestions =
    !composerLocked && !sending && (detail?.messages.length === 0 || !!page?.record_id)
      ? (context?.suggestions ?? [])
      : [];

  // An answer streaming in counts as the user being here, so the idle
  // timeout never signs someone out while they wait for it.
  useEffect(() => {
    if (!turnInFlight) return;
    return holdActivity();
  }, [turnInFlight]);

  return (
    <>
      <div className={cn("flex-1 overflow-y-auto", compact ? "px-3 py-3" : "px-5 py-4")}>
        <div
          className={cn(
            "flex flex-col gap-4",
            !compact && "mx-auto max-w-3xl",
          )}
        >
          {loadingDetail ? (
            <div className="flex flex-col gap-3">
              {Array.from({ length: 3 }).map((_, i) => (
                <div
                  key={i}
                  className={cn(
                    "h-14 rounded-xl bg-muted animate-pulse",
                    i % 2 === 0 ? "w-2/3 self-end" : "w-3/4",
                  )}
                />
              ))}
            </div>
          ) : (
            <MessageFlow
              detail={detail}
              upTo={turnInFlight && live ? live.baseCount : undefined}
            />
          )}

          {/* A fresh thread opens on today's digest. */}
          {detail?.messages.length === 0 && !live && (
            <DigestPanel
              compact={compact}
              onAsk={(question) => submit({ conversationId, content: question })}
            />
          )}

          {detail?.pending_actions.map((action) => (
            <ApprovalCard
              key={action.id}
              action={action}
              onDecided={() =>
                qc.invalidateQueries({
                  queryKey: queryKeys.aiAssistant.conversations.detail(
                    action.conversation_id,
                  ),
                })
              }
            />
          ))}

          {turnInFlight && live && (
            <LiveTurnBubble
              key={live.startedAt}
              text={live.text}
              finalText={finalText}
              steps={live.steps}
              startedAt={live.startedAt}
              onFinished={finishLiveTurn}
            />
          )}
          {live?.error && live.conversationId === conversationId && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {live.error}
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      </div>

      <div
        className={cn(
          "border-t border-border bg-card/50 shrink-0",
          compact ? "px-3 py-2" : "px-5 py-3",
        )}
      >
        {sendError && (
          <div
            className={cn(
              "mb-2 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive",
              !compact && "mx-auto max-w-3xl",
            )}
          >
            <AlertCircle className="size-3.5 shrink-0" />
            {sendError}
          </div>
        )}
        {(page || suggestions.length > 0) && (
          <div
            className={cn(
              "mb-2 flex flex-col gap-1.5",
              !compact && "mx-auto max-w-3xl",
            )}
          >
            {page && <PageNote page={page} />}
            {suggestions.length > 0 && (
              <PermissionGate appId="ai_assistant" action="create">
                <div className="flex flex-wrap gap-1.5">
                  {suggestions.map((suggestion) => (
                    <button
                      key={suggestion}
                      type="button"
                      onClick={() => submit({ conversationId, content: suggestion })}
                      title={suggestion}
                      className="max-w-full truncate rounded-full border border-border bg-card px-2.5 py-1 text-xs text-foreground hover:border-primary/40 hover:bg-primary/5 transition-colors"
                    >
                      {suggestion}
                    </button>
                  ))}
                </div>
              </PermissionGate>
            )}
          </div>
        )}
        <PermissionGate appId="ai_assistant" action="create">
          <form
            onSubmit={handleSend}
            className={cn("flex gap-2", !compact && "mx-auto max-w-3xl")}
          >
            <input
              type="text"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder={
                approvalOpen
                  ? "Approve or reject the pending action to continue…"
                  : turnInFlight
                    ? "The assistant is answering…"
                    : "Ask about journal entries, reports, room availability…"
              }
              disabled={composerLocked}
              maxLength={8000}
              className="min-w-0 flex-1 rounded-lg border border-border bg-card px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60"
            />
            <button
              type="submit"
              disabled={!draft.trim() || sending || composerLocked}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-2 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
            >
              {sending ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Send className="size-3.5" />
              )}
              {!compact && "Send"}
            </button>
          </form>
        </PermissionGate>
        <p
          className={cn(
            "mt-1.5 flex items-start gap-1 text-[10px] leading-snug text-muted-foreground",
            !compact && "mx-auto max-w-3xl",
          )}
        >
          <Sparkles className="mt-px size-3 shrink-0" aria-hidden />
          AI answers can be wrong. Check figures before acting on them. Changes
          you approve are saved under your name and marked &ldquo;via AI
          Assistant&rdquo;.
        </p>
      </div>
    </>
  );
}

/** What the assistant understands "this" to mean on the current page — or,
 *  when the page's area is out of the user's reach, the sentence saying so. */
function PageNote({ page }: { page: AssistantPage }) {
  if (page.notice) {
    return (
      <p className="flex items-center gap-1.5 text-xs text-amber-700 dark:text-amber-400">
        <Lock className="size-3.5 shrink-0" aria-hidden />
        <span className="min-w-0">{page.notice}</span>
      </p>
    );
  }
  const what = page.report
    ? page.report === "Reports"
      ? "these reports"
      : `the ${page.report} report`
    : page.record_id
    ? `this ${(page.entity_label ?? "record").toLowerCase()}`
    : page.entity_label
      ? `the ${page.entity_label.toLowerCase()} list`
      : "this page";
  const text = `Asking about ${what} in ${page.label}`;
  return (
    <p
      className="flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground"
      title={text}
    >
      <MapPin className="size-3.5 shrink-0" aria-hidden />
      <span className="truncate">{text}</span>
    </p>
  );
}

// ── Report PDF chip ───────────────────────────────────────────────────────────

/** Downloads the report through the EXISTING accounting PDF endpoint with the
 *  user's own session — accounting.read is re-enforced at click time. */
function PdfDownloadChip({ pdfPath }: { pdfPath: string }) {
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleDownload() {
    setDownloading(true);
    setError(null);
    try {
      const blob = await getAssistantReportPdf(pdfPath);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      // /accounting/reports/profit-and-loss/pdf?... → profit-and-loss.pdf
      const slug = pdfPath.split("/reports/")[1]?.split("/")[0] ?? "report";
      anchor.download = `${slug}.pdf`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Download failed.");
    } finally {
      setDownloading(false);
    }
  }

  return (
    <button
      onClick={handleDownload}
      disabled={downloading}
      title={error ?? pdfPath}
      className={cn(
        "flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium transition-colors disabled:opacity-60",
        error
          ? "bg-destructive/10 text-destructive"
          : "bg-primary/10 text-primary hover:bg-primary/20",
      )}
    >
      {downloading ? (
        <Loader2 className="size-3 animate-spin" />
      ) : (
        <FileDown className="size-3" />
      )}
      {error ? "Download failed — retry" : "Download PDF"}
    </button>
  );
}

// ── Approval card ─────────────────────────────────────────────────────────────

/** A proposed write action. The preview is deterministic backend text built
 *  from the exact arguments approval will run — never model prose. */
function ApprovalCard({
  action,
  onDecided,
}: {
  action: PendingAction;
  onDecided: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [remaining, setRemaining] = useState<string>("");

  useEffect(() => {
    const tick = () => {
      const ms = new Date(action.expires_at).getTime() - Date.now();
      if (ms <= 0) {
        setRemaining("expired");
        return;
      }
      const minutes = Math.floor(ms / 60000);
      const seconds = Math.floor((ms % 60000) / 1000);
      setRemaining(`${minutes}:${String(seconds).padStart(2, "0")}`);
    };
    tick();
    const interval = setInterval(tick, 1000);
    return () => clearInterval(interval);
  }, [action.expires_at]);

  const { mutate: decide, isPending: deciding } = useMutation({
    mutationFn: (approve: boolean) =>
      approve ? approvePendingAction(action.id) : rejectPendingAction(action.id),
    onSuccess: onDecided,
    onError: (err) =>
      setError(err instanceof Error ? err.message : "Failed to submit decision."),
  });

  const expired = remaining === "expired";

  return (
    <div className="rounded-xl border border-amber-300/60 bg-amber-50 dark:border-amber-700/50 dark:bg-amber-950/40">
      <div className="flex items-center justify-between gap-2 border-b border-amber-300/40 dark:border-amber-800/40 px-4 py-2">
        <span className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-amber-700 dark:text-amber-300">
          <Wrench className="size-3.5" />
          Approval needed
        </span>
        <span className="text-xs tabular-nums text-amber-700/80 dark:text-amber-300/80">
          {expired ? "Expired" : `Expires in ${remaining}`}
        </span>
      </div>
      <p className="whitespace-pre-wrap px-4 py-3 text-sm text-foreground">
        {action.preview}
      </p>
      {error && (
        <div className="mx-4 mb-2 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="size-3.5 shrink-0" />
          {error}
        </div>
      )}
      <PermissionGate appId="ai_assistant" action="create">
        <div className="flex justify-end gap-2 px-4 pb-3">
          <button
            onClick={() => decide(false)}
            disabled={deciding || expired}
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
          >
            <X className="size-3.5" />
            Reject
          </button>
          <button
            onClick={() => decide(true)}
            disabled={deciding || expired}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {deciding ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Check className="size-3.5" />
            )}
            Approve
          </button>
        </div>
      </PermissionGate>
    </div>
  );
}

// ── Message rendering ─────────────────────────────────────────────────────────

/** Tool traffic (role=tool rows, empty assistant tool-call hops) renders as
 *  small activity chips, not bubbles — the conversation stays readable. A tool
 *  result carrying `pdf_path` (report deep link) surfaces as a download chip. */
function MessageFlow({
  detail,
  upTo,
}: {
  detail: ConversationDetail | undefined;
  /** While a turn is live, only the messages before it (the live bubble
   *  shows the rest). */
  upTo?: number;
}) {
  const pdfByCallId = useMemo(() => {
    const map: Record<string, string> = {};
    for (const message of detail?.messages ?? []) {
      if (message.role !== "tool" || !message.tool_call_id) continue;
      try {
        const parsed = JSON.parse(message.content) as { pdf_path?: unknown };
        if (typeof parsed.pdf_path === "string") {
          map[message.tool_call_id] = parsed.pdf_path;
        }
      } catch {
        // not JSON (error text) — nothing to surface
      }
    }
    return map;
  }, [detail?.messages]);

  if (!detail) return null;
  const messages = upTo === undefined ? detail.messages : detail.messages.slice(0, upTo);

  // A reply's tool hops (assistant messages that only called tools, and the
  // tool results between them) fold into one "N steps — …" line in words.
  const blocks: React.ReactNode[] = [];
  let run: AIMessage[] = [];
  const flush = () => {
    if (run.length === 0) return;
    const calls = run.flatMap((m) => m.tool_calls ?? []);
    const steps: LiveStep[] = calls.map((call) => ({
      label: toolStep(call.name, (call.arguments ?? {}) as Record<string, unknown>).done,
      state: "done",
    }));
    const pdfs = calls.filter((call) => pdfByCallId[call.id]);
    blocks.push(
      <div key={`steps-${run[0].id}`} className="flex flex-col gap-1.5">
        <StepsSummary steps={steps} />
        {pdfs.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {pdfs.map((call) => (
              <PdfDownloadChip key={`${call.id}-pdf`} pdfPath={pdfByCallId[call.id]} />
            ))}
          </div>
        )}
      </div>,
    );
    run = [];
  };
  for (const message of messages) {
    if (message.role === "tool") continue;
    if (message.role === "assistant" && message.tool_calls?.length && !message.error) {
      run.push(message);
      continue;
    }
    flush();
    blocks.push(<MessageBubble key={message.id} message={message} />);
  }
  flush();
  return <>{blocks}</>;
}

/** One answer, question or error. A reply's tool hops never reach here —
 *  MessageFlow folds them into a steps line. */
function MessageBubble({ message }: { message: AIMessage }) {
  if (message.role === "tool") return null;
  if (message.role === "assistant" && message.error) {
    return (
      <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        <AlertCircle className="size-4 shrink-0" />
        {message.error}
      </div>
    );
  }
  if (message.role === "assistant") {
    if (!message.content) return null;
    return (
      <div className="max-w-[85%] rounded-xl border border-border bg-card px-4 py-3">
        <AssistantText text={message.content} />
      </div>
    );
  }
  // user
  return (
    <div className="max-w-[85%] self-end rounded-xl bg-primary/10 px-4 py-3">
      <p className="whitespace-pre-wrap text-sm text-foreground">{message.content}</p>
    </div>
  );
}

