"use client";

import { useMemo, useRef, useSyncExternalStore, type ReactNode } from "react";

import { Paperclip } from "lucide-react";

import type { PlanSeverity, PlanSource } from "@/lib/facility-planner";

import { cn } from "@/lib/utils";

// Small pieces the study planner's screens share. Ported from Alf Botchway's
// Study Scheduler (V2Parts.tsx, ui.tsx) and restyled to Facility's own cards.

export const inputCls =
  "rounded-lg border border-border bg-background px-2.5 py-1.5 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

export const BUTTON_PRIMARY =
  "inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 disabled:cursor-not-allowed transition-colors";
export const BUTTON_SECONDARY =
  "inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 disabled:cursor-not-allowed transition-colors";
export const BUTTON_SMALL =
  "rounded-md border border-border px-2 py-0.5 text-xs text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors";

export function SectionCard({
  title,
  action,
  children,
  className,
}: {
  title: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("rounded-xl border border-border bg-card", className)}>
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">{title}</h2>
        {action}
      </div>
      <div className="px-4 py-4">{children}</div>
    </div>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={cn("rounded-xl border border-border bg-card", className)}>{children}</div>;
}

export function SectionHeader({
  title,
  hint,
  actions,
}: {
  title: string;
  hint?: string;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-2">
      <div>
        <h3 className="text-sm font-semibold text-foreground">{title}</h3>
        {hint ? <p className="text-xs text-muted-foreground">{hint}</p> : null}
      </div>
      {actions}
    </div>
  );
}

const PILL_TONES = {
  slate: "bg-muted text-muted-foreground",
  amber: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  red: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
  emerald: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  blue: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
} as const;

export function Pill({
  tone = "slate",
  children,
  title,
}: {
  tone?: keyof typeof PILL_TONES;
  children: ReactNode;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={cn("inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium", PILL_TONES[tone])}
    >
      {children}
    </span>
  );
}

const SEVERITY_LABELS: Record<PlanSeverity, string> = {
  error: "Must fix",
  decision: "Decision",
  note: "Note",
};

export function SeverityPill({ severity }: { severity: PlanSeverity }) {
  const tone = severity === "error" ? "red" : severity === "decision" ? "amber" : "slate";
  return <Pill tone={tone}>{SEVERITY_LABELS[severity]}</Pill>;
}

/** Where in the design something was read from. */
export function Quote({ source }: { source: PlanSource | null | undefined }) {
  if (!source || (!source.text && !source.section)) return null;
  return (
    <blockquote className="mt-1 border-l-2 border-border pl-2 text-xs text-muted-foreground break-words">
      {source.section ? <span className="font-medium">{source.section}: </span> : null}
      {source.text ? `“${source.text.length > 400 ? `${source.text.slice(0, 400)}…` : source.text}”` : null}
    </blockquote>
  );
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
}: {
  tabs: { key: T; label: ReactNode }[];
  value: T;
  onChange: (key: T) => void;
}) {
  return (
    <div role="tablist" className="flex flex-wrap items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 w-fit">
      {tabs.map((t) => (
        <button
          key={t.key}
          type="button"
          role="tab"
          aria-selected={value === t.key}
          onClick={() => onChange(t.key)}
          className={cn(
            "rounded-md px-3 py-1 text-xs font-medium transition-colors",
            value === t.key ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
          )}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

// ── study days ──────────────────────────────────────────────────────────────

/** Study days as short text: [1,2,3,4,8] -> "1 to 4, 8". */
export function daysText(days: number[] | null | undefined): string {
  if (!days || days.length === 0) return "";
  const sorted = [...new Set(days)].sort((a, b) => a - b);
  const out: string[] = [];
  let start = sorted[0];
  let prev = sorted[0];
  for (const d of sorted.slice(1).concat([Number.NaN])) {
    if (d === (prev === -1 ? 1 : prev + 1)) {
      prev = d;
      continue;
    }
    out.push(start === prev ? `${start}` : `${start} to ${prev}`);
    start = d;
    prev = d;
  }
  return out.join(", ");
}

/** Study days from text: "1 to 28, 35", "1-28", "-7, -1". There is no Day 0.
 *  Returns null when the text can't be read. */
export function parseDays(text: string): number[] | null {
  const t = text.trim();
  if (!t) return [];
  const out = new Set<number>();
  for (const part of t.split(/[,;]+/)) {
    const p = part.trim();
    if (!p) continue;
    const range = p.match(/^(-?\d+)\s*(?:to|–|—|\.\.|-)\s*(-?\d+)$/i);
    if (range) {
      const a = Number(range[1]);
      const b = Number(range[2]);
      if (b < a || b - a > 2000) return null;
      for (let d = a; d <= b; d++) if (d !== 0) out.add(d);
      continue;
    }
    if (/^-?\d+$/.test(p)) {
      const d = Number(p);
      if (d === 0) return null;
      out.add(d);
      continue;
    }
    return null;
  }
  return [...out].sort((a, b) => a - b);
}

/** Numbers from text: "1, 2, 4" or "1 to 4". */
export function parseNumbers(text: string): number[] | null {
  const t = text.trim().replace(/\s*(?:to|–|-)\s*/gi, "-");
  if (!t) return [];
  const out = new Set<number>();
  for (const p of t.split(/[,;\s]+/)) {
    if (!p) continue;
    const range = p.match(/^(\d+)-(\d+)$/);
    if (range) {
      const a = Number(range[1]);
      const b = Number(range[2]);
      if (b < a || b - a > 500) return null;
      for (let n = a; n <= b; n++) out.add(n);
      continue;
    }
    if (!/^\d+$/.test(p)) return null;
    out.add(Number(p));
  }
  return [...out].sort((a, b) => a - b);
}

// ── the design as read: shown as written, with only layout tags kept ───────

const KEEP = new Set([
  "p", "br", "strong", "b", "em", "i", "u", "sup", "sub", "span", "div",
  "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6",
  "table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption",
]);
const DROP_WITH_CONTENT = new Set([
  "script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "math",
]);

function clean(node: Node, doc: Document): Node | null {
  if (node.nodeType === Node.TEXT_NODE) return doc.createTextNode(node.textContent ?? "");
  if (node.nodeType !== Node.ELEMENT_NODE) return null;
  const el = node as Element;
  const tag = el.tagName.toLowerCase();
  if (DROP_WITH_CONTENT.has(tag)) return null;
  const kids = Array.from(el.childNodes)
    .map((c) => clean(c, doc))
    .filter((c): c is Node => c !== null);
  if (!KEEP.has(tag)) {
    const frag = doc.createDocumentFragment();
    kids.forEach((k) => frag.appendChild(k));
    return frag;
  }
  const out = doc.createElement(tag);
  for (const attr of ["rowspan", "colspan"]) {
    const v = el.getAttribute(attr);
    if (v && /^\d{1,3}$/.test(v)) out.setAttribute(attr, v);
  }
  kids.forEach((k) => out.appendChild(k));
  return out;
}

/** Allow-list sanitiser: layout tags only, no attribute but rowspan/colspan. */
export function sanitizeDesignHtml(html: string): string {
  const doc = new DOMParser().parseFromString(html, "text/html");
  const out = document.implementation.createHTMLDocument("");
  const wrap = out.createElement("div");
  Array.from(doc.body.childNodes).forEach((n) => {
    const c = clean(n, out);
    if (c) wrap.appendChild(c);
  });
  return wrap.innerHTML;
}

const subscribeNothing = () => () => {};

/** The design as the engine read it. Built in the browser only (DOMParser). */
export function DesignText({ html }: { html: string }) {
  const inBrowser = useSyncExternalStore(subscribeNothing, () => true, () => false);
  const safe = useMemo(() => (inBrowser ? sanitizeDesignHtml(html || "") : null), [inBrowser, html]);
  if (safe === null) return <p className="text-sm text-muted-foreground">Loading the design…</p>;
  if (!safe.trim()) return <p className="text-sm text-muted-foreground">No design text.</p>;
  return (
    <div
      className="max-w-none space-y-2 text-sm text-foreground [&_table]:my-2 [&_table]:border-collapse [&_td]:border [&_td]:border-border [&_td]:px-2 [&_td]:py-1 [&_th]:border [&_th]:border-border [&_th]:bg-muted/40 [&_th]:px-2 [&_th]:py-1 [&_h1]:text-lg [&_h1]:font-semibold [&_h2]:font-semibold [&_h3]:font-semibold [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5"
      // Cleaned above: only layout tags, no attributes except rowspan/colspan.
      dangerouslySetInnerHTML={{ __html: safe }}
    />
  );
}

/** Choose a file with a real button (the browser's own picker reads as plain
 *  text): opens the file dialog, then shows the file's name. */
export function FileChooser({
  inputKey,
  accept,
  label,
  file,
  onPick,
  disabled,
}: {
  inputKey: number;
  accept: string;
  label: string;
  file: File | null;
  onPick: (f: File | null) => void;
  disabled?: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <div className="flex flex-wrap items-center gap-2 min-w-0">
      <input
        key={inputKey}
        ref={input}
        type="file"
        accept={accept}
        aria-label={label}
        tabIndex={-1}
        className="sr-only"
        onChange={(e) => onPick(e.target.files?.[0] ?? null)}
      />
      <button type="button" className={BUTTON_SECONDARY} disabled={disabled} onClick={() => input.current?.click()}>
        <Paperclip className="size-3.5" /> {file ? "Change file" : "Choose a file…"}
      </button>
      <span className="truncate max-w-[240px] text-xs text-muted-foreground" title={file?.name}>
        {file ? file.name : "No file chosen"}
      </span>
    </div>
  );
}
