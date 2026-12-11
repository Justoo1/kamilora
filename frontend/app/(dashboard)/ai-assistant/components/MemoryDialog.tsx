"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Brain, Loader2, Plus, Trash2 } from "lucide-react";

import {
  type AssistantMemory,
  addMemory,
  deleteMemory,
  getAssistantPreferences,
  listMemories,
  updateAssistantPreferences,
} from "@/lib/ai-assistant";
import { clearField, fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

import { Modal } from "@/components/shared/Modal";

const MAX_CHARS = 300; // AIUserMemory.text
const MAX_NOTES = 20;

/**
 * "What the assistant remembers": short notes about the user that every
 * answer takes as preferences ("My default study is 2126-0051"). Only the user
 * adds or deletes them, here — the assistant can't write one itself. Switching
 * memory off keeps the notes but stops them reaching any answer.
 */
export function MemoryButton() {
  const [open, setOpen] = useState(false);
  const [session, setSession] = useState(0);
  return (
    <>
      <button
        type="button"
        onClick={() => {
          setSession((n) => n + 1);
          setOpen(true);
        }}
        aria-label="What the assistant remembers"
        title="What the assistant remembers"
        className="flex size-7 items-center justify-center rounded-lg text-muted-foreground hover:bg-primary/10 hover:text-primary transition-colors"
      >
        <Brain className="size-4" />
      </button>
      <Modal open={open} onClose={() => setOpen(false)} title="What the assistant remembers">
        <MemoryManager key={session} />
      </Modal>
    </>
  );
}

function MemoryManager() {
  const qc = useQueryClient();
  const [draft, setDraft] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [confirmTarget, setConfirmTarget] = useState<AssistantMemory | null>(null);

  const { data: notes = [], isLoading } = useQuery({
    queryKey: queryKeys.aiAssistant.memories(),
    queryFn: listMemories,
  });
  const { data: prefs } = useQuery({
    queryKey: queryKeys.aiAssistant.preferences(),
    queryFn: getAssistantPreferences,
  });

  const add = useMutation({
    mutationFn: (text: string) => addMemory(text),
    onSuccess: () => {
      setDraft("");
      setFieldErrors({});
      qc.invalidateQueries({ queryKey: queryKeys.aiAssistant.memories() });
      toast("Saved");
    },
    onError: (err) => setFieldErrors(fieldErrorsFrom(err)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => deleteMemory(id),
    onSuccess: () => {
      setConfirmTarget(null);
      qc.invalidateQueries({ queryKey: queryKeys.aiAssistant.memories() });
      toast("Deleted");
    },
  });
  const toggle = useMutation({
    mutationFn: (on: boolean) => updateAssistantPreferences({ use_memory: on }),
    onSuccess: (saved) => {
      qc.setQueryData(queryKeys.aiAssistant.preferences(), saved);
    },
  });

  if (confirmTarget) {
    return (
      <div className="flex flex-col gap-4">
        <p className="text-sm text-muted-foreground">
          Forget &ldquo;{confirmTarget.text}&rdquo;? The assistant stops using it from your
          next question.
        </p>
        {remove.error && (
          <p className="flex items-center gap-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {formErrorFrom(remove.error, "Could not delete the note.")}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={() => {
              remove.reset();
              setConfirmTarget(null);
            }}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => remove.mutate(confirmTarget.id)}
            disabled={remove.isPending}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {remove.isPending && <Loader2 className="size-3.5 animate-spin" />}
            Delete
          </button>
        </div>
      </div>
    );
  }

  const full = notes.length >= MAX_NOTES;
  const textError = fieldErrors.text;
  const formError = add.error && !textError ? formErrorFrom(add.error, "Could not save.") : null;

  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-muted-foreground">
        Notes about you that the assistant uses as preferences in every answer — a default
        study, the currency you think in, your site. They never change what you can open.
      </p>

      <label className="flex items-center gap-2 text-xs text-foreground">
        <input
          type="checkbox"
          checked={prefs?.use_memory ?? true}
          disabled={!prefs || toggle.isPending}
          onChange={(e) => toggle.mutate(e.target.checked)}
          className="size-3.5 accent-primary"
        />
        Use these in answers
      </label>

      {isLoading ? (
        <div className="h-16 animate-pulse rounded-lg bg-muted" aria-label="Loading" />
      ) : notes.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border px-3 py-3 text-center text-xs text-muted-foreground">
          Nothing yet.
        </p>
      ) : (
        <ul className="flex max-h-64 flex-col divide-y divide-border overflow-y-auto rounded-lg border border-border">
          {notes.map((note) => (
            <li key={note.id} className="flex items-start gap-2 px-3 py-2">
              <span className="min-w-0 flex-1 break-words text-sm text-foreground">{note.text}</span>
              <button
                type="button"
                onClick={() => setConfirmTarget(note)}
                aria-label={`Forget: ${note.text}`}
                title="Forget this"
                className="shrink-0 text-muted-foreground hover:text-destructive"
              >
                <Trash2 className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          const text = draft.trim();
          if (!text) return setFieldErrors({ text: "Note is required." });
          add.mutate(text);
        }}
        className="flex flex-col gap-1"
      >
        <div className="flex gap-2">
          <input
            type="text"
            value={draft}
            maxLength={MAX_CHARS}
            disabled={full}
            onChange={(e) => {
              setDraft(e.target.value);
              setFieldErrors((prev) => clearField(prev, "text"));
            }}
            placeholder={full ? "Delete a note to add another" : "e.g. My default study is 2126-0051"}
            aria-label="New note"
            className="min-w-0 flex-1 rounded-lg border border-border bg-background px-3 py-1.5 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={add.isPending || full || !draft.trim()}
            title={full ? `You can keep up to ${MAX_NOTES} notes` : undefined}
            className="flex items-center gap-1 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {add.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Plus className="size-3.5" />}
            Remember
          </button>
        </div>
        {(textError || formError) && (
          <p className="text-xs text-destructive">{textError ?? formError}</p>
        )}
        <p className="text-[11px] text-muted-foreground">
          {notes.length} of {MAX_NOTES} notes
        </p>
      </form>
    </div>
  );
}
