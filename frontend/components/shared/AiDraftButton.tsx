"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { AlertCircle, Loader2, Sparkles } from "lucide-react";

import { getDraft, startDraft } from "@/lib/ai-assistant";
import { isAppEnabledForRegion } from "@/lib/apps-registry";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useAuth } from "@/context/auth-context";

import { Modal } from "@/components/shared/Modal";

/**
 * "Draft with AI" beside a form field. The assistant writes a draft from the
 * record (read as the user) and their instructions; the user reads it and
 * chooses Insert, which only puts the text in the field — they still edit
 * and Save it themselves. Every draft is logged by the assistant. Hidden for
 * users without the assistant, and where it is not enabled.
 */
export function AiDraftButton({
  fieldLabel,
  currentText,
  record,
  maxWords,
  onInsert,
}: {
  fieldLabel: string;
  /** What the field says now, as plain text. */
  currentText?: string;
  /** The saved record the field belongs to, if any. */
  record?: { module: string; entity: string; recordId: string };
  maxWords?: number;
  onInsert: (text: string) => void;
}) {
  const { state } = useAuth();
  const perms = useAppPermissions("ai_assistant");
  const [open, setOpen] = useState(false);
  // A fresh dialog each time it opens (CB-20).
  const [session, setSession] = useState(0);

  const regionEnabled =
    state.status !== "authenticated" ||
    isAppEnabledForRegion("ai-assistant", state.user.enabled_apps);
  if (!perms.canCreate || !regionEnabled) return null;

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setSession((n) => n + 1);
          setOpen(true);
        }}
        title={`Draft ${fieldLabel} with the AI Assistant`}
        className="flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium text-primary hover:bg-primary/10 transition-colors"
      >
        <Sparkles className="size-3" aria-hidden />
        Draft with AI
      </button>
      <Modal open={open} onClose={() => setOpen(false)} title={`Draft: ${fieldLabel}`}>
        <DraftDialog
          key={session}
          fieldLabel={fieldLabel}
          currentText={currentText}
          record={record}
          maxWords={maxWords}
          onInsert={(text) => {
            onInsert(text);
            setOpen(false);
          }}
          onCancel={() => setOpen(false)}
        />
      </Modal>
    </>
  );
}

function DraftDialog({
  fieldLabel,
  currentText,
  record,
  maxWords,
  onInsert,
  onCancel,
}: {
  fieldLabel: string;
  currentText?: string;
  record?: { module: string; entity: string; recordId: string };
  maxWords?: number;
  onInsert: (text: string) => void;
  onCancel: () => void;
}) {
  const [instructions, setInstructions] = useState("");
  const [draftId, setDraftId] = useState<string | null>(null);

  const {
    mutate: request,
    isPending: requesting,
    error: requestError,
  } = useMutation({
    mutationFn: () =>
      startDraft({
        field_label: fieldLabel,
        instructions: instructions.trim() || null,
        current_text: currentText?.trim() || null,
        module: record?.module ?? null,
        entity: record?.entity ?? null,
        record_id: record?.recordId ?? null,
        max_words: maxWords,
      }),
    onSuccess: (started) => setDraftId(started.draft_id),
  });

  const { data: draft } = useQuery({
    queryKey: queryKeys.aiAssistant.draft(draftId ?? ""),
    queryFn: () => getDraft(draftId!),
    enabled: !!draftId,
    refetchInterval: (query) =>
      query.state.data?.status === "pending" || !query.state.data ? 1500 : false,
  });

  const drafting = requesting || (!!draftId && (!draft || draft.status === "pending"));
  const error =
    (requestError instanceof Error ? requestError.message : null) ??
    (draft?.status === "error" ? draft.error : null);

  return (
    <div className="flex flex-col gap-3">
      <label className="flex flex-col gap-1">
        <span className="text-xs font-medium text-muted-foreground">
          What should it cover? (optional)
        </span>
        <textarea
          value={instructions}
          onChange={(e) => setInstructions(e.target.value)}
          maxLength={1000}
          rows={2}
          disabled={drafting}
          placeholder="e.g. Impact on study data and animal welfare"
          className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60"
        />
      </label>

      {drafting && (
        <p className="flex items-center gap-2 text-xs text-muted-foreground">
          <Loader2 className="size-3.5 animate-spin" aria-hidden />
          Drafting from the record…
        </p>
      )}
      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="size-3.5 shrink-0" aria-hidden />
          {error}
        </div>
      )}
      {draft?.status === "done" && draft.text && (
        <div className="flex flex-col gap-1.5">
          <div className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-muted/30 px-3 py-2 text-sm text-foreground">
            {draft.text}
          </div>
          <p className="text-[11px] text-amber-700 dark:text-amber-400">
            AI draft — check every fact before you save. &ldquo;[to confirm]&rdquo; marks
            what the record doesn&rsquo;t say.
          </p>
        </div>
      )}

      <div className="flex justify-end gap-2">
        <button
          type="button"
          onClick={onCancel}
          className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
        >
          Cancel
        </button>
        <button
          type="button"
          onClick={() => request()}
          disabled={drafting}
          className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
        >
          {draft?.status === "done" || draft?.status === "error" ? "Try again" : "Draft"}
        </button>
        {draft?.status === "done" && draft.text && (
          <button
            type="button"
            onClick={() => onInsert(draft.text!)}
            className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            Insert
          </button>
        )}
      </div>
    </div>
  );
}
