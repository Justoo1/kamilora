"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { AlertCircle, BookA, Loader2, Plus, Trash2 } from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  createWordException,
  deleteWordException,
  getWordExceptions,
} from "@/lib/sop-tracker";

export default function WordExceptionsPage() {
  return (
    <PermissionGate appId="sop_tracker" action="configure" fallback={<AccessDenied />}>
      <WordExceptionsContent />
    </PermissionGate>
  );
}

function WordExceptionsContent() {
  // Word-exception create/delete are gated on `configure`, not the document
  // CRUD verbs — same mismatch as the document-types screen.
  const { has } = useAppPermissions("sop_tracker");
  const canConfigure = has("configure");
  const qc = useQueryClient();

  const [newWord, setNewWord] = useState("");

  const { data: words = [], isLoading: loading, error } = useQuery({
    queryKey: queryKeys.sopTracker.wordExceptions(),
    queryFn: () => getWordExceptions(),
    select: (data) => [...data].sort((a, b) => a.word.localeCompare(b.word)),
  });

  const { mutate: add, isPending: adding, error: addError } = useMutation({
    mutationFn: (word: string) => createWordException(word),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sopTracker.wordExceptions() });
      setNewWord("");
    },
  });

  const { mutate: remove, variables: deletingId, isPending: isDeleting } = useMutation({
    mutationFn: (id: string) => deleteWordException(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.sopTracker.wordExceptions() }),
  });

  const displayError = error?.message ?? addError?.message ?? null;

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6 sm:py-3">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Procedures</span>
          <span>/</span>
          <span>Configuration</span>
          <span>/</span>
          <span>Word Exceptions</span>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 sm:px-6 max-w-2xl">
        {displayError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-4 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {displayError}
          </div>
        )}

        <div className="flex items-center gap-3 mb-5">
          <div className="flex items-center justify-center size-10 rounded-xl bg-primary/10">
            <BookA className="size-5 text-primary" />
          </div>
          <div>
            <p className="text-lg font-bold text-foreground">
              {loading ? "—" : `${words.length} Word${words.length !== 1 ? "s" : ""}`}
            </p>
            <p className="text-xs text-muted-foreground">
              Spell-check allowlist — words the SOP editor should never flag.
            </p>
          </div>
        </div>

        {canConfigure && (
          <div className="flex items-center gap-2 mb-4">
            <Input
              value={newWord}
              onChange={(e) => setNewWord(e.target.value)}
              placeholder="Add a word…"
              disabled={adding}
              maxLength={64}
              onKeyDown={(e) => {
                if (e.key === "Enter" && newWord.trim()) add(newWord.trim());
              }}
            />
            <Button size="sm" onClick={() => { if (newWord.trim()) add(newWord.trim()); }} disabled={adding || !newWord.trim()}>
              {adding ? (
                <Loader2 className="size-3.5 mr-1.5 animate-spin" />
              ) : (
                <Plus className="size-3.5 mr-1.5" />
              )}
              Add
            </Button>
          </div>
        )}

        {loading ? (
          <div className="flex items-center justify-center py-16">
            <Loader2 className="size-6 text-muted-foreground animate-spin" />
          </div>
        ) : words.length === 0 ? (
          <div className="rounded-xl border border-border bg-muted/30 p-10 text-center text-sm text-muted-foreground">
            No word exceptions yet.
          </div>
        ) : (
          <div className="flex flex-wrap gap-2">
            {words.map((w) => (
              <span
                key={w.id}
                className="inline-flex items-center gap-1.5 rounded-full border border-border bg-card pl-3 pr-1.5 py-1 text-sm"
              >
                {w.word}
                {canConfigure && (
                  <button
                    onClick={() => remove(w.id)}
                    disabled={isDeleting && deletingId === w.id}
                    className="flex items-center justify-center size-5 rounded-full text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors"
                    aria-label={`Remove ${w.word}`}
                  >
                    {isDeleting && deletingId === w.id ? (
                      <Loader2 className="size-3 animate-spin" />
                    ) : (
                      <Trash2 className="size-3" />
                    )}
                  </button>
                )}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
