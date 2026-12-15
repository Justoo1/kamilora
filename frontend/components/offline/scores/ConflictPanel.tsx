"use client";

/**
 * Scores somebody else changed before this device's changes were sent: one
 * choice per cell, mine or theirs, then the choices go back in the queue
 * (`resolveScores`) to be sent at the next sync.
 */

import { useState } from "react";

import { GhostButton, PrimaryButton } from "@/components/erp";
import { cellKey, resolveScores } from "@/lib/offline/outbox";
import type { ScoreConflict } from "@/lib/offline/types";
import { toast } from "@/lib/toast";

import { describeCell } from "./cells";

type Pick = "mine" | "theirs";

export function ConflictPanel({
  entryId,
  conflicts,
}: {
  entryId: string;
  conflicts: ScoreConflict[];
}) {
  const [picks, setPicks] = useState<Record<string, Pick>>({});
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const keys = conflicts.map((c) => cellKey(c.assessment_id, c.student_id));
  const left = keys.filter((k) => !picks[k]).length;

  const pickAll = (pick: Pick) => {
    setPicks(Object.fromEntries(keys.map((k) => [k, pick])));
    setError(null);
  };

  const send = async () => {
    if (left > 0) return;
    setSending(true);
    setError(null);
    try {
      await resolveScores(entryId, picks);
      toast("Choices saved. They're sent when this device is connected.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't keep the choices on this device.");
    } finally {
      setSending(false);
    }
  };

  return (
    <section
      aria-labelledby="offline-conflicts-title"
      className="mx-6 mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm"
    >
      <h2 id="offline-conflicts-title" className="font-medium text-foreground">
        {conflicts.length === 1
          ? "1 score was changed by someone else first"
          : `${conflicts.length} scores were changed by someone else first`}
      </h2>
      <p className="mt-0.5 text-muted-foreground">
        Choose which to keep for each. Keeping yours replaces theirs when it is sent.
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <GhostButton onClick={() => pickAll("mine")}>Keep all mine</GhostButton>
        <GhostButton onClick={() => pickAll("theirs")}>Keep all theirs</GhostButton>
      </div>
      <ul className="mt-3 space-y-2">
        {conflicts.map((c, i) => {
          const key = keys[i];
          const name = `conflict-${i}`;
          return (
            <li key={key} data-testid={`conflict-${key}`} className="rounded-md border border-border bg-card px-3 py-2">
              <fieldset>
                <legend className="max-w-full truncate font-medium text-foreground" title={`${c.student_name} · ${c.assessment_name}`}>
                  {c.student_name} · {c.assessment_name}
                </legend>
                <div className="mt-1 flex flex-wrap gap-x-6 gap-y-1">
                  {(["mine", "theirs"] as Pick[]).map((pick) => {
                    const text = describeCell(pick === "mine" ? c.yours : c.theirs);
                    return (
                      <label key={pick} className="flex min-w-0 items-center gap-2">
                        <input
                          type="radio"
                          name={name}
                          checked={picks[key] === pick}
                          onChange={() => {
                            setPicks((prev) => ({ ...prev, [key]: pick }));
                            setError(null);
                          }}
                        />
                        <span className="text-muted-foreground">{pick === "mine" ? "Yours:" : "Theirs:"}</span>
                        <span className="truncate tabular-nums text-foreground" title={text}>
                          {text}
                        </span>
                      </label>
                    );
                  })}
                </div>
              </fieldset>
            </li>
          );
        })}
      </ul>
      {error && (
        <p role="alert" className="mt-2 text-destructive">
          {error}
        </p>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <PrimaryButton
          onClick={() => void send()}
          disabled={sending || left > 0}
          title={
            sending
              ? "Saving…"
              : left > 0
                ? `Choose for ${left === 1 ? "the 1 score" : `all ${left} scores`} left first`
                : undefined
          }
        >
          {sending ? "Saving…" : "Send with these choices"}
        </PrimaryButton>
        {left > 0 && (
          <span className="text-[13px] text-muted-foreground">
            {left} of {conflicts.length} still to choose
          </span>
        )}
      </div>
    </section>
  );
}
