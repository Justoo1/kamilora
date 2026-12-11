"use client";

import { useEffect, useState } from "react";

import { Check, ChevronDown, ChevronRight, X } from "lucide-react";

import { cn } from "@/lib/utils";

import { AssistantText } from "./LinkedText";

/** One step of a reply in flight, already in words (``toolStep``). */
export interface LiveStep {
  label: string;
  state: "running" | "done" | "failed";
}

/**
 * Text that types out at a steady pace whatever size the chunks arrive in:
 * each tick reveals a share of what is still hidden, so a long burst catches
 * up quickly and a trickle reads like typing. When the target shrinks (the
 * model's narration before a tool call is dropped) it starts over from there.
 */
export function useTypewriter(target: string, startAt = 0): string {
  const [shown, setShown] = useState(startAt);
  const visible = Math.min(shown, target.length);
  useEffect(() => {
    if (visible >= target.length) return;
    const id = setTimeout(() => {
      const backlog = target.length - visible;
      setShown(Math.min(target.length, visible + Math.max(1, Math.ceil(backlog / 25))));
    }, 25);
    return () => clearTimeout(id);
  }, [visible, target]);
  return target.slice(0, visible);
}

function useElapsedSeconds(since: number, running: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [running]);
  return Math.max(0, Math.floor((now - since) / 1000));
}

/**
 * The line above a reply in flight — what the assistant is doing right now
 * ("Searching Procedures for “gowning”…"), softly pulsing, with the seconds
 * so far; open it to see every step taken.
 */
export function ProgressLine({
  steps,
  startedAt,
  running,
  writing,
}: {
  steps: LiveStep[];
  startedAt: number;
  running: boolean;
  writing: boolean;
}) {
  const [open, setOpen] = useState(false);
  const seconds = useElapsedSeconds(startedAt, running);
  const current = steps.length ? steps[steps.length - 1] : null;
  const label = writing
    ? "Writing the answer"
    : current && current.state === "running"
      ? current.label
      : steps.length
        ? "Putting it together"
        : "Thinking";

  return (
    <div className="flex flex-col gap-1">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        disabled={steps.length === 0}
        aria-expanded={open}
        aria-label={steps.length ? `${label} — show the steps` : label}
        className="flex w-fit items-center gap-2 text-xs text-muted-foreground disabled:cursor-default"
      >
        <span className="relative flex size-2">
          {running && (
            <span className="absolute inline-flex size-full animate-ping rounded-full bg-primary/60" />
          )}
          <span className="relative inline-flex size-2 rounded-full bg-primary" />
        </span>
        <span className={cn("text-foreground/80", running && "animate-pulse")}>{label}…</span>
        <span className="tabular-nums">{seconds}s</span>
        {steps.length > 0 &&
          (open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />)}
      </button>
      {open && steps.length > 0 && <StepList steps={steps} />}
    </div>
  );
}

function StepList({ steps }: { steps: LiveStep[] }) {
  return (
    <ul className="ml-1 flex flex-col gap-0.5 border-l border-border pl-3">
      {steps.map((step, i) => (
        <li key={`${i}-${step.label}`} className="flex items-center gap-1.5 text-xs text-muted-foreground">
          {step.state === "failed" ? (
            <X className="size-3 text-destructive" aria-label="Didn't work" />
          ) : step.state === "done" ? (
            <Check className="size-3 text-emerald-600" aria-label="Done" />
          ) : (
            <span className="size-3 animate-pulse rounded-full bg-primary/40" aria-label="Running" />
          )}
          <span className="truncate" title={step.label}>
            {step.label}
          </span>
        </li>
      ))}
    </ul>
  );
}

/**
 * A finished reply's steps, folded into one quiet line ("3 steps — Searched
 * Procedures · Read the deviation"), opened on click. Replaces the tool-name
 * chips; the model's own narration around them is never shown.
 */
export function StepsSummary({ steps }: { steps: LiveStep[] }) {
  const [open, setOpen] = useState(false);
  if (steps.length === 0) return null;
  const unique = Array.from(new Set(steps.map((s) => s.label)));
  return (
    <div className="flex flex-col gap-1">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-fit max-w-full items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground"
        title={unique.join(" · ")}
      >
        {open ? <ChevronDown className="size-3.5 shrink-0" /> : <ChevronRight className="size-3.5 shrink-0" />}
        <span className="truncate">
          {steps.length} step{steps.length === 1 ? "" : "s"} — {unique.join(" · ")}
        </span>
      </button>
      {open && <StepList steps={steps} />}
    </div>
  );
}

/**
 * The reply in flight: progress line, then the answer typing out. When the
 * saved reply arrives (``finalText``) it keeps typing from where it was and
 * hands over (``onFinished``) only once everything is shown — no jump.
 */
export function LiveTurnBubble({
  text,
  finalText,
  steps,
  startedAt,
  onFinished,
}: {
  text: string;
  finalText: string | null;
  steps: LiveStep[];
  startedAt: number;
  onFinished: () => void;
}) {
  const target = finalText ?? text;
  const shown = useTypewriter(target);
  const finished = finalText !== null && shown.length >= finalText.length;

  useEffect(() => {
    if (finished) onFinished();
  }, [finished, onFinished]);

  return (
    <div className="flex flex-col gap-2">
      <ProgressLine
        steps={steps}
        startedAt={startedAt}
        running={finalText === null}
        writing={target.length > 0}
      />
      {shown && (
        <div className="max-w-[85%] rounded-xl border border-border bg-card px-4 py-3">
          <AssistantText text={shown} />
          {!finished && (
            <span
              aria-hidden
              className="mt-1 inline-block h-4 w-1.5 animate-pulse bg-foreground/60"
            />
          )}
        </div>
      )}
    </div>
  );
}
